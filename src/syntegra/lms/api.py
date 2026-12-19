"""The learning management system (CEDA §24.2, ADR-048).

Who does what is decided from the course's offering, as for result sheets (ADR-032):

* **The subject's teacher** (a current teaching assignment on the offering) opens the course,
  adds resources, sets assignments, grades, releases grades and posts them to the term's result
  sheet. The school's head (``results:approve``) reads every course and gradebook of the school.
* **A learner** who takes the subject (their student account, ADR-039) reads published resources
  and set assignments, and submits work. Each submission is a new version; nothing is replaced.
* **A parent** with parental responsibility (and no court order) reads their child's
  assignments, submissions and released grades, but cannot submit.

A grade is a draft for the teacher until it is **released**. Posting writes each released grade,
scaled to the result-sheet part's maximum, through :func:`assessment.enter_scores`, so the
sheet's rules, its open/submitted/approved state and the head's approval still apply; the
gradebook keeps what was posted.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.academic import api as academic
from syntegra.academic.models import (
    AcademicPeriod,
    ClassGroup,
    Offering,
    Subject,
    TeachingAssignment,
)
from syntegra.assessment import api as assessment
from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.learners.models import Learner
from syntegra.lms.models import (
    LATE_POLICIES,
    RESOURCE_KINDS,
    Assignment,
    Course,
    Grade,
    LearningResource,
    LmsEvent,
    Rubric,
    RubricCriterion,
    Submission,
)
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications
from syntegra.platform import media
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.scanning import Scanner, ScannerUnavailable
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
APPROVE = "results:approve"
MARK = "markbook:edit"
MAX_FILES = 5
MAX_FILE_BYTES = 10 * 1024 * 1024
CENT = Decimal("0.01")


def _q(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _s(v: Decimal | None) -> str | None:
    return None if v is None else str(_q(v))


@dataclass(frozen=True, slots=True)
class FileIn:
    content: bytes
    mime: str
    filename: str


# --------------------------------------------------------------------------- who is asking


@dataclass(frozen=True, slots=True)
class Access:
    role: str  # teacher · head · learner · parent
    learners: frozenset[uuid.UUID]  # whose work this viewer sees (everyone's for staff)


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    user = current_context().user_id
    if user is None:
        return False
    d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)
    return d.allowed


async def _person(session: AsyncSession) -> uuid.UUID | None:
    return await iam.person_of_user(session, current_context().user_id)


async def _staff_ids(session: AsyncSession) -> list[uuid.UUID]:
    person = await _person(session)
    return await academic.staff_of_person(session, person) if person else []


async def _own_learner(session: AsyncSession, person: uuid.UUID | None) -> uuid.UUID | None:
    if person is None:
        return None
    return (
        await session.execute(
            select(Learner.id)
            .where(Learner.person_id == person, Learner.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def _offering(session: AsyncSession, offering_id: uuid.UUID) -> Offering:
    o = (
        await session.execute(
            select(Offering)
            .where(Offering.id == offering_id, Offering.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if o is None:
        raise NotFound("subject not found")
    return o


async def _period(session: AsyncSession, period_id: uuid.UUID) -> AcademicPeriod:
    return (
        await session.execute(
            select(AcademicPeriod).where(AcademicPeriod.id == period_id).execution_options(**BYPASS)
        )
    ).scalar_one()


async def _members(session: AsyncSession, o: Offering) -> list[tuple[uuid.UUID, Person]]:
    """Everyone taking the subject in its session (or semester)."""
    rows = await assessment.takers(session, o, await _period(session, o.period_id))
    return [(lid, p) for lid, _eid, p in rows]


async def _access(session: AsyncSession, o: Offering) -> Access:
    """How the signed-in user stands to a course, or NotFound when they have no part in it."""
    inst = await academic.institution(session, o.institution_id)
    if await assessment.teaches(session, await _staff_ids(session), o.id):
        return Access("teacher", frozenset())
    if await _holds(session, APPROVE, inst.scope_node_id):
        return Access("head", frozenset())
    members = {lid for lid, _ in await _members(session, o)}
    person = await _person(session)
    own = await _own_learner(session, person)
    if own is not None and own in members:
        return Access("learner", frozenset({own}))
    children = await assessment.children_of(session, person) & members
    if children:
        return Access("parent", frozenset(children))
    raise NotFound("course not found")


def _staff(a: Access) -> bool:
    return a.role in ("teacher", "head")


def _teacher(a: Access) -> None:
    if a.role != "teacher":
        raise Forbidden("only the subject's teacher can do this")


def _name(p: Person) -> str:
    return " ".join(x for x in (p.given_name, p.other_names, p.family_name) if x)


async def _users_of(session: AsyncSession, learner_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """The accounts to tell about a learner's work: their guardians' and their own."""
    if not learner_ids:
        return set()
    guardians = await notifications.guardian_users(session, learner_ids)
    people = set(
        (
            await session.execute(
                select(Learner.person_id)
                .where(Learner.id.in_(learner_ids))
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    own = set(
        (
            await session.execute(
                select(AppUser.id)
                .where(
                    AppUser.tenant_id == current_context().tenant_id,
                    AppUser.person_id.in_(people),
                )
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    return {u for us in guardians.values() for u in us} | own


async def _event(
    session: AsyncSession,
    a: Assignment,
    kind: str,
    learner_id: uuid.UUID | None = None,
    note: str | None = None,
) -> None:
    session.add(
        LmsEvent(
            tenant_id=a.tenant_id,
            scope_node_id=a.scope_node_id,
            assignment_id=a.id,
            learner_id=learner_id,
            kind=kind,
            at=utcnow(),
            by=current_context().user_id,
            note=note,
        )
    )


# --------------------------------------------------------------------------- courses


@dataclass(frozen=True, slots=True)
class CourseCard:
    offering_id: uuid.UUID
    course_id: uuid.UUID | None  # None: the teacher has not opened it yet
    title: str
    subject: str
    class_name: str | None
    year_code: str
    open_assignments: int
    learners: list[str] = field(default_factory=list)  # whose courses these are (families)


async def _subject_and_class(session: AsyncSession, o: Offering) -> tuple[str, str | None]:
    subject = (
        await session.execute(
            select(Subject.name).where(Subject.id == o.subject_id).execution_options(**BYPASS)
        )
    ).scalar_one()
    cls = None
    if o.class_group_id:
        cls = (
            await session.execute(
                select(ClassGroup.name)
                .where(ClassGroup.id == o.class_group_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    return subject, cls


async def _course_of(session: AsyncSession, offering_id: uuid.UUID) -> Course | None:
    return (
        await session.execute(
            select(Course)
            .where(
                Course.offering_id == offering_id,
                Course.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def _open_count(session: AsyncSession, course_id: uuid.UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(Assignment)
                .where(Assignment.course_id == course_id, Assignment.status == "set")
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    )


async def _card(session: AsyncSession, o: Offering, learners: list[str]) -> CourseCard:
    subject, cls = await _subject_and_class(session, o)
    c = await _course_of(session, o.id)
    return CourseCard(
        o.id,
        c.id if c else None,
        c.title if c else f"{subject}" + (f", {cls}" if cls else ""),
        subject,
        cls,
        o.year_code,
        await _open_count(session, c.id) if c else 0,
        learners,
    )


async def my_courses(session: AsyncSession) -> list[CourseCard]:
    """A teacher's subjects (opened or not); a learner's or a parent's children's courses."""
    taught = await assessment.taught_by(session, await _staff_ids(session))
    if taught:
        return [await _card(session, await _offering(session, t.offering_id), []) for t in taught]
    person = await _person(session)
    learners = set(await assessment.children_of(session, person))
    own = await _own_learner(session, person)
    if own is not None:
        learners.add(own)
    by_offering: dict[uuid.UUID, list[str]] = {}
    for lid in sorted(learners):
        for _c, o in await _learner_courses(session, lid):
            by_offering.setdefault(o.id, []).append(await _learner_name(session, lid))
    out = [
        await _card(session, await _offering(session, oid), names)
        for oid, names in by_offering.items()
    ]
    return sorted(out, key=lambda c: (c.subject, c.class_name or ""))


async def _learner_name(session: AsyncSession, learner_id: uuid.UUID) -> str:
    p = (
        await session.execute(
            select(Person)
            .join(Learner, Learner.person_id == Person.id)
            .where(Learner.id == learner_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    return _name(p)


async def _learner_courses(
    session: AsyncSession, learner_id: uuid.UUID
) -> list[tuple[Course, Offering]]:
    """The opened courses of the subjects a learner takes."""
    rows = (
        await session.execute(
            select(Course, Offering)
            .join(Offering, Offering.id == Course.offering_id)
            .where(
                Course.tenant_id == current_context().tenant_id,
                Course.status == "active",
                Offering.active.is_(True),
            )
            .execution_options(**BYPASS)
        )
    ).all()
    out = []
    for c, o in rows:
        if learner_id in {lid for lid, _ in await _members(session, o)}:
            out.append((c, o))
    return out


@dataclass(frozen=True, slots=True)
class ResourceView:
    id: uuid.UUID
    kind: str
    title: str
    note: str | None
    url: str | None
    filename: str | None
    size: int | None
    sha256: str | None
    scan_status: str | None
    published: bool


@dataclass(frozen=True, slots=True)
class AssignmentCard:
    id: uuid.UUID
    title: str
    due_at: datetime
    status: str
    max_score: str
    component: str | None
    term_id: uuid.UUID | None
    submitted: int  # staff: learners with work in; families: 0
    graded: int
    mine: list[dict[str, Any]]  # families: each learner's status and released grade


@dataclass(frozen=True, slots=True)
class CourseView:
    id: uuid.UUID
    offering_id: uuid.UUID
    institution_id: uuid.UUID
    title: str
    description: str | None
    subject: str
    class_name: str | None
    year_code: str
    role: str
    learners: int
    resources: list[ResourceView]
    assignments: list[AssignmentCard]
    terms: list[dict[str, Any]]  # where grades can be posted (staff)


def _rview(r: LearningResource) -> ResourceView:
    return ResourceView(
        r.id,
        r.kind,
        r.title,
        r.note,
        r.url,
        r.filename,
        r.size,
        r.sha256,
        r.scan_status,
        r.published,
    )


async def open_course(
    session: AsyncSession, offering_id: uuid.UUID, title: str, description: str | None
) -> CourseView:
    o = await _offering(session, offering_id)
    _teacher(await _access(session, o))
    if await _course_of(session, o.id):
        raise Conflict("this subject's course is already open")
    inst = await academic.institution(session, o.institution_id)
    c = Course(
        tenant_id=o.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=o.institution_id,
        offering_id=o.id,
        title=title.strip(),
        description=(description or "").strip() or None,
        status="active",
    )
    session.add(c)
    await session.flush()
    return await get_course(session, c.id)


async def _course(session: AsyncSession, course_id: uuid.UUID) -> tuple[Course, Offering, Access]:
    c = (
        await session.execute(
            select(Course)
            .where(Course.id == course_id, Course.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("course not found")
    o = await _offering(session, c.offering_id)
    return c, o, await _access(session, o)


async def get_course(session: AsyncSession, course_id: uuid.UUID) -> CourseView:
    c, o, a = await _course(session, course_id)
    staff = _staff(a)
    resources = (
        await session.execute(
            select(LearningResource)
            .where(LearningResource.course_id == c.id)
            .order_by(LearningResource.created_at)
            .execution_options(**BYPASS)
        )
    ).scalars()
    assignments = (
        await session.execute(
            select(Assignment)
            .where(Assignment.course_id == c.id)
            .order_by(Assignment.due_at.desc())
            .execution_options(**BYPASS)
        )
    ).scalars()
    cards = []
    for x in assignments:
        if not staff and x.status == "draft":
            continue
        cards.append(await _acard(session, x, a))
    subject, cls = await _subject_and_class(session, o)
    terms: list[dict[str, Any]] = []
    if staff:
        period = await _period(session, o.period_id)
        if period.kind == "session":
            rows = (
                await session.execute(
                    select(AcademicPeriod)
                    .where(AcademicPeriod.parent_id == period.id)
                    .order_by(AcademicPeriod.starts_on)
                    .execution_options(**BYPASS)
                )
            ).scalars()
            terms = [{"id": t.id, "name": t.name} for t in rows]
        else:
            terms = [{"id": period.id, "name": period.name}]
        for t in terms:  # the parts of each term's sheet an assignment can count towards
            rules = (await assessment.get_sheet(session, o.id, t["id"])).rules
            t["parts"] = [
                {"code": cm["code"], "name": cm["name"], "max_score": cm["max_score"]}
                for cm in rules["components"]
            ]
    return CourseView(
        c.id,
        o.id,
        o.institution_id,
        c.title,
        c.description,
        subject,
        cls,
        o.year_code,
        a.role,
        len(await _members(session, o)),
        [_rview(r) for r in resources if staff or (r.published and r.scan_status != "infected")],
        cards,
        terms,
    )


# --------------------------------------------------------------------------- resources


async def _scan(scanner: Scanner, data: bytes) -> str:
    """Malware is refused; a scanner that cannot be reached leaves the file pending, and nobody
    opens it until a later scan finds it clean (ADR-034)."""
    try:
        result = await scanner.scan(data)
    except ScannerUnavailable:
        return "pending"
    if not result.clean:
        raise ValidationFailed(f"the file contains malware ({result.signature}) and was refused")
    return "clean"


def _check_file(f: FileIn) -> None:
    if not f.content:
        raise ValidationFailed(f"{f.filename} is empty")
    if len(f.content) > MAX_FILE_BYTES:
        raise ValidationFailed(f"{f.filename} is larger than 10 MB")
    media.refuse_video(f.content, f.filename)


async def _store(
    store: BlobStore, scanner: Scanner, f: FileIn, tenant_id: uuid.UUID
) -> dict[str, Any]:
    _check_file(f)
    status = await _scan(scanner, f.content)
    sha = hashlib.sha256(f.content).hexdigest()
    key = f"{tenant_id}/lms/{uuid7()}-{sha[:12]}"
    await store.put(key, f.content, content_type=f.mime or "application/octet-stream", sha256=sha)
    return {
        "filename": f.filename[:255],
        "mime": (f.mime or "application/octet-stream")[:100],
        "size": len(f.content),
        "sha256": sha,
        "blob_key": key,
        "scan_status": status,
    }


async def add_resource(
    session: AsyncSession,
    course_id: uuid.UUID,
    *,
    kind: str,
    title: str,
    note: str | None,
    url: str | None,
    file: FileIn | None,
    store: BlobStore,
    scanner: Scanner,
    publish: bool,
) -> ResourceView:
    c, _o, a = await _course(session, course_id)
    _teacher(a)
    if kind not in RESOURCE_KINDS:
        raise ValidationFailed(f"kind must be one of {', '.join(RESOURCE_KINDS)}")
    stored: dict[str, Any] = {}
    if kind == "document":
        if file is None:
            raise ValidationFailed("attach the document")
        stored = await _store(store, scanner, file, c.tenant_id)
        url = None
    else:
        if not url or not url.startswith(("https://", "http://")):
            raise ValidationFailed("give the address, starting https://")
    r = LearningResource(
        tenant_id=c.tenant_id,
        scope_node_id=c.scope_node_id,
        course_id=c.id,
        kind=kind,
        title=title.strip(),
        note=(note or "").strip() or None,
        url=url,
        published=publish,
        **stored,
    )
    session.add(r)
    await session.flush()
    return _rview(r)


async def _resource(
    session: AsyncSession, resource_id: uuid.UUID
) -> tuple[LearningResource, Access]:
    r = (
        await session.execute(
            select(LearningResource)
            .where(
                LearningResource.id == resource_id,
                LearningResource.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("resource not found")
    _c, _o, a = await _course(session, r.course_id)
    if not _staff(a) and not r.published:
        raise NotFound("resource not found")
    return r, a


async def publish_resource(
    session: AsyncSession, resource_id: uuid.UUID, published: bool
) -> ResourceView:
    r, a = await _resource(session, resource_id)
    _teacher(a)
    r.published = published
    await session.flush()
    return _rview(r)


async def _download(store: BlobStore, meta: dict[str, Any]) -> tuple[str, str, bytes]:
    if meta["scan_status"] != "clean":
        raise Conflict(
            "the file is still being checked for malware"
            if meta["scan_status"] == "pending"
            else "the file was refused"
        )
    return meta["filename"], meta["mime"], await store.get(meta["blob_key"])


async def resource_file(
    session: AsyncSession, resource_id: uuid.UUID, store: BlobStore
) -> tuple[str, str, bytes]:
    r, _a = await _resource(session, resource_id)
    if r.kind != "document":
        raise NotFound("this resource is a link, not a document")
    return await _download(
        store,
        {
            "filename": r.filename,
            "mime": r.mime,
            "blob_key": r.blob_key,
            "scan_status": r.scan_status,
        },
    )


# --------------------------------------------------------------------------- rubrics


@dataclass(frozen=True, slots=True)
class CriterionView:
    id: uuid.UUID
    title: str
    levels: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class RubricView:
    id: uuid.UUID
    title: str
    description: str | None
    max_points: str
    criteria: list[CriterionView]
    assignments: int = 0  # assignments marked by it
    graded: int = 0  # grades given with it: once there is one, it is not changed in place


async def _criteria(session: AsyncSession, rubric_id: uuid.UUID) -> list[RubricCriterion]:
    """Every criterion ever on the rubric, those taken out (a position below 1) included."""
    return list(
        (
            await session.execute(
                select(RubricCriterion)
                .where(RubricCriterion.rubric_id == rubric_id)
                .order_by(RubricCriterion.position)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )


async def _use(session: AsyncSession, rubric_id: uuid.UUID) -> tuple[list[Assignment], int]:
    xs = list(
        (
            await session.execute(
                select(Assignment)
                .where(Assignment.rubric_id == rubric_id)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    graded = 0
    if xs:
        graded = (
            await session.execute(
                select(func.count())
                .select_from(Grade)
                .where(Grade.assignment_id.in_([x.id for x in xs]))
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    return xs, graded


async def _rubric_view(session: AsyncSession, r: Rubric) -> RubricView:
    crit = [c for c in await _criteria(session, r.id) if c.position > 0]
    top = sum((max(Decimal(lv["points"]) for lv in c.levels) for c in crit), Decimal(0))
    xs, graded = await _use(session, r.id)
    return RubricView(
        r.id,
        r.title,
        r.description,
        str(_q(top)),
        [CriterionView(c.id, c.title, c.levels) for c in crit],
        len(xs),
        graded,
    )


def _levels(raw: list[dict[str, Any]], where: str) -> list[dict[str, Any]]:
    if not 2 <= len(raw) <= 6:
        raise ValidationFailed(f"{where} needs between 2 and 6 levels")
    out = []
    for lv in raw:
        label = str(lv.get("label", "")).strip()
        try:
            points = _q(Decimal(str(lv.get("points"))))
        except InvalidOperation:
            raise ValidationFailed(f"{where}: points must be a number") from None
        if not label or points < 0:
            raise ValidationFailed(f"{where}: every level needs a label and points of 0 or more")
        out.append(
            {
                "label": label[:60],
                "points": str(points),
                "descriptor": str(lv.get("descriptor", "")).strip()[:300],
            }
        )
    return out


def _clean(
    criteria: list[dict[str, Any]],
) -> list[tuple[str | None, str, list[dict[str, Any]]]]:
    """(the id of the criterion it keeps, if any; its title; its levels), in the rubric's
    order."""
    if not 1 <= len(criteria) <= 10:
        raise ValidationFailed("a rubric needs between 1 and 10 criteria")
    out = []
    for i, c in enumerate(criteria, 1):
        name = str(c.get("title", "")).strip()
        if not name:
            raise ValidationFailed(f"criterion {i} needs a title")
        kept = c.get("id")
        out.append(
            (
                str(kept) if kept else None,
                name[:160],
                _levels(list(c.get("levels", [])), f"criterion {i}"),
            )
        )
    return out


async def create_rubric(
    session: AsyncSession,
    institution_id: uuid.UUID,
    title: str,
    description: str | None,
    criteria: list[dict[str, Any]],
) -> RubricView:
    inst = await academic.institution(session, institution_id)
    if not await _holds(session, MARK, inst.scope_node_id):
        raise Forbidden("only the school's teachers can do this")
    cleaned = [(name, levels) for _id, name, levels in _clean(criteria)]
    r = Rubric(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        title=title.strip(),
        description=(description or "").strip() or None,
    )
    session.add(r)
    await session.flush()
    for i, (name, levels) in enumerate(cleaned, 1):
        session.add(
            RubricCriterion(
                tenant_id=r.tenant_id,
                scope_node_id=r.scope_node_id,
                rubric_id=r.id,
                position=i,
                title=name,
                levels=levels,
            )
        )
    await session.flush()
    return await _rubric_view(session, r)


async def update_rubric(
    session: AsyncSession,
    rubric_id: uuid.UUID,
    title: str,
    description: str | None,
    criteria: list[dict[str, Any]],
) -> RubricView:
    """Change a rubric in place: its title, its criteria (kept, added, reordered or taken out)
    and their levels. Once any work has been graded with it the rubric is not changed, so a
    grade always shows the rubric it was given by: make a copy instead. While assignments use
    it, its highest total must stay what they are marked out of."""
    r = (
        await session.execute(
            select(Rubric)
            .where(Rubric.id == rubric_id, Rubric.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None or not await _holds(session, MARK, r.scope_node_id):
        raise NotFound("rubric not found")
    cleaned = _clean(criteria)
    xs, graded = await _use(session, r.id)
    if graded:
        raise Conflict(
            "work has been graded with this rubric, so it is kept as it is",
            next_action="Make a copy of the rubric and change the copy.",
        )
    top = _q(sum((max(Decimal(lv["points"]) for lv in lvs) for *_, lvs in cleaned), Decimal(0)))
    if xs and top != xs[0].max_score:
        raise ValidationFailed(
            f"{len(xs)} assignment(s) are marked out of {_q(xs[0].max_score)} with this rubric;"
            " keep its highest total at that, or make a copy"
        )
    rows = await _criteria(session, r.id)
    by_id = {str(c.id): c for c in rows if c.position > 0}
    kept = [k for k, *_ in cleaned if k is not None]
    if len(set(kept)) != len(kept) or not set(kept) <= set(by_id):
        raise ValidationFailed("a criterion can be kept only once, and only from this rubric")
    # Positions are unique on the rubric: move every row out of the way first, then place the
    # rubric's criteria at 1, 2, ... and keep the ones taken out below 1, never shown.
    for i, c in enumerate(rows):
        c.position = -100_000 - i
    await session.flush()
    for pos, (k, name, levels) in enumerate(cleaned, 1):
        if k is None:
            session.add(
                RubricCriterion(
                    tenant_id=r.tenant_id,
                    scope_node_id=r.scope_node_id,
                    rubric_id=r.id,
                    position=pos,
                    title=name,
                    levels=levels,
                )
            )
        else:
            c = by_id[k]
            c.position, c.title, c.levels = pos, name, levels
    out = [c for c in rows if str(c.id) not in kept]
    for i, c in enumerate(out, 1):
        c.position = -i
    r.title, r.description = title.strip(), (description or "").strip() or None
    await session.flush()
    return await _rubric_view(session, r)


async def rubrics(session: AsyncSession, institution_id: uuid.UUID) -> list[RubricView]:
    inst = await academic.institution(session, institution_id)
    if not (
        await _holds(session, MARK, inst.scope_node_id)
        or await _holds(session, APPROVE, inst.scope_node_id)
    ):
        raise Forbidden("only the school's teachers can do this")
    rows = (
        await session.execute(
            select(Rubric)
            .where(Rubric.institution_id == inst.id)
            .order_by(Rubric.title)
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [await _rubric_view(session, r) for r in rows]


async def _rubric(session: AsyncSession, rubric_id: uuid.UUID, institution_id: uuid.UUID) -> Rubric:
    r = (
        await session.execute(
            select(Rubric)
            .where(Rubric.id == rubric_id, Rubric.institution_id == institution_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None:
        raise ValidationFailed("that rubric is not one of this school's")
    return r


# --------------------------------------------------------------------------- assignments


@dataclass(frozen=True, slots=True)
class AssignmentIn:
    title: str
    instructions: str
    due_at: datetime
    max_score: Decimal
    late_policy: str = "accept"
    rubric_id: uuid.UUID | None = None
    term_id: uuid.UUID | None = None
    component: str | None = None
    time_limit_minutes: int | None = None  # set: an online test (SMIS-ASM-012)


async def _validate(session: AsyncSession, o: Offering, data: AssignmentIn) -> Decimal:
    if data.late_policy not in LATE_POLICIES:
        raise ValidationFailed("late work is either accepted (marked late) or refused")
    try:
        top = _q(Decimal(data.max_score))
    except InvalidOperation:
        raise ValidationFailed("the maximum score must be a number") from None
    if not Decimal(0) < top <= Decimal(1000):
        raise ValidationFailed("the maximum score must be more than 0 and at most 1000")
    if data.time_limit_minutes is not None:
        if not 5 <= data.time_limit_minutes <= 240:
            raise ValidationFailed("an online test lasts 5 minutes to 4 hours")
        if data.rubric_id is not None:
            raise ValidationFailed("an online test is marked from its answers, not a rubric")
    if data.rubric_id is not None:
        r = await _rubric_view(session, await _rubric(session, data.rubric_id, o.institution_id))
        if Decimal(r.max_points) != top:
            raise ValidationFailed(
                f"with this rubric the assignment is out of {r.max_points}, its highest total"
            )
    if data.component is not None:
        if data.term_id is None:
            raise ValidationFailed("choose the term whose result sheet it counts towards")
        sheet = await assessment.get_sheet(session, o.id, data.term_id)
        if data.component not in {c["code"] for c in sheet.rules["components"]}:
            raise ValidationFailed(f"{data.component} is not a part of the {sheet.term_name} sheet")
    return top


async def create_assignment(
    session: AsyncSession, course_id: uuid.UUID, data: AssignmentIn
) -> AssignmentView:
    c, o, a = await _course(session, course_id)
    _teacher(a)
    top = await _validate(session, o, data)
    x = Assignment(
        tenant_id=c.tenant_id,
        scope_node_id=c.scope_node_id,
        course_id=c.id,
        title=data.title.strip(),
        instructions=data.instructions.strip(),
        due_at=data.due_at,
        late_policy=data.late_policy,
        max_score=top,
        rubric_id=data.rubric_id,
        term_id=data.term_id if data.component else None,
        component=data.component,
        status="draft",
        time_limit_minutes=data.time_limit_minutes,
    )
    session.add(x)
    await session.flush()
    return await get_assignment(session, x.id)


async def _assignment(
    session: AsyncSession, assignment_id: uuid.UUID
) -> tuple[Assignment, Course, Offering, Access]:
    x = (
        await session.execute(
            select(Assignment)
            .where(
                Assignment.id == assignment_id,
                Assignment.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if x is None:
        raise NotFound("assignment not found")
    c, o, a = await _course(session, x.course_id)
    if not _staff(a) and x.status == "draft":
        raise NotFound("assignment not found")
    return x, c, o, a


async def update_assignment(
    session: AsyncSession, assignment_id: uuid.UUID, data: AssignmentIn
) -> AssignmentView:
    x, _c, o, a = await _assignment(session, assignment_id)
    _teacher(a)
    if x.status != "draft":
        raise Conflict("an assignment can be changed only while it is a draft")
    x.max_score = await _validate(session, o, data)
    x.title, x.instructions, x.due_at = data.title.strip(), data.instructions.strip(), data.due_at
    x.late_policy, x.rubric_id = data.late_policy, data.rubric_id
    x.term_id, x.component = (data.term_id if data.component else None), data.component
    x.time_limit_minutes = data.time_limit_minutes
    await session.flush()
    return await get_assignment(session, x.id)


async def set_assignment(session: AsyncSession, assignment_id: uuid.UUID) -> AssignmentView:
    """Give the assignment to the class: learners and their families are told."""
    x, c, o, a = await _assignment(session, assignment_id)
    _teacher(a)
    if x.status != "draft":
        raise Conflict(f"the assignment is already {x.status}")
    if x.time_limit_minutes is not None:
        from syntegra.lms import online_tests

        await online_tests.check_ready(session, x)
    x.status, x.set_at, x.set_by = "set", utcnow(), current_context().user_id
    await _event(session, x, "set")
    learners = {lid for lid, _ in await _members(session, o)}
    await notifications.notify(
        session,
        await _users_of(session, learners),
        category="announcement",
        title=f"New assignment: {x.title}",
        body=f"{c.title}. Due {x.due_at:%d %b %Y %H:%M} UTC.",
        link=f"/courses/{c.id}/assignments/{x.id}",
    )
    await session.flush()
    return await get_assignment(session, x.id)


async def close_assignment(session: AsyncSession, assignment_id: uuid.UUID) -> AssignmentView:
    x, _c, _o, a = await _assignment(session, assignment_id)
    _teacher(a)
    if x.status != "set":
        raise Conflict("only a set assignment can be closed")
    x.status = "closed"
    await _event(session, x, "closed")
    await session.flush()
    return await get_assignment(session, x.id)


@dataclass(frozen=True, slots=True)
class SubmissionView:
    id: uuid.UUID
    version_no: int
    submitted_at: datetime
    text: str | None
    files: list[dict[str, Any]]  # filename, mime, size, sha256, scan_status
    status: str


@dataclass(frozen=True, slots=True)
class GradeView:
    score: str
    out_of: str
    percent: str
    rubric_scores: list[dict[str, Any]]
    feedback: str | None
    status: str
    graded_at: datetime
    released_at: datetime | None
    posted_at: datetime | None
    posted_score: str | None


@dataclass(frozen=True, slots=True)
class WorkLine:
    learner_id: uuid.UUID
    name: str
    status: str  # not_submitted · submitted · late · resubmit · graded
    submissions: list[SubmissionView]
    grade: GradeView | None


@dataclass(frozen=True, slots=True)
class AssignmentView:
    id: uuid.UUID
    course_id: uuid.UUID
    course_title: str
    title: str
    instructions: str
    due_at: datetime
    late_policy: str
    max_score: str
    status: str
    term_id: uuid.UUID | None
    component: str | None
    component_max: int | None
    rubric: RubricView | None
    role: str
    open: bool  # still accepting work
    work: list[WorkLine]
    events: list[dict[str, Any]] = field(default_factory=list)
    time_limit_minutes: int | None = None  # an online test


def _sview(s: Submission) -> SubmissionView:
    return SubmissionView(
        s.id,
        s.version_no,
        s.submitted_at,
        s.text,
        [{k: f[k] for k in ("filename", "mime", "size", "sha256", "scan_status")} for f in s.files],
        s.status,
    )


def _gview(g: Grade, x: Assignment, *, staff: bool) -> GradeView | None:
    if not staff and g.status != "released":
        return None
    return GradeView(
        str(_q(g.score)),
        str(_q(x.max_score)),
        str(_q(g.score * 100 / x.max_score)),
        g.rubric_scores,
        g.feedback,
        g.status,
        g.graded_at,
        g.released_at,
        g.posted_at,
        _s(g.posted_score),
    )


async def _work(
    session: AsyncSession, x: Assignment, learner_ids: set[uuid.UUID] | None
) -> dict[uuid.UUID, tuple[list[Submission], Grade | None]]:
    subs = select(Submission).where(Submission.assignment_id == x.id)
    grades = select(Grade).where(Grade.assignment_id == x.id)
    if learner_ids is not None:
        subs = subs.where(Submission.learner_id.in_(learner_ids))
        grades = grades.where(Grade.learner_id.in_(learner_ids))
    out: dict[uuid.UUID, tuple[list[Submission], Grade | None]] = {}
    for s in (
        await session.execute(subs.order_by(Submission.version_no).execution_options(**BYPASS))
    ).scalars():
        out.setdefault(s.learner_id, ([], None))[0].append(s)
    for g in (await session.execute(grades.execution_options(**BYPASS))).scalars():
        out[g.learner_id] = (out.get(g.learner_id, ([], None))[0], g)
    return out


def _status(subs: list[Submission], g: Grade | None) -> str:
    if subs:
        return subs[-1].status
    return "graded" if g is not None else "not_submitted"


def _open(x: Assignment) -> bool:
    return x.status == "set" and (x.late_policy == "accept" or utcnow() <= x.due_at)


async def _acard(session: AsyncSession, x: Assignment, a: Access) -> AssignmentCard:
    staff = _staff(a)
    work = await _work(session, x, None if staff else set(a.learners))
    mine = []
    if not staff:
        for lid in sorted(a.learners):
            subs, g = work.get(lid, ([], None))
            gv = _gview(g, x, staff=False) if g else None
            mine.append(
                {
                    "learner_id": lid,
                    "name": await _learner_name(session, lid),
                    "status": _status(subs, g),
                    "score": gv.score if gv else None,
                }
            )
    return AssignmentCard(
        x.id,
        x.title,
        x.due_at,
        x.status,
        str(_q(x.max_score)),
        x.component,
        x.term_id,
        sum(1 for subs, _ in work.values() if subs) if staff else 0,
        sum(1 for _, g in work.values() if g is not None) if staff else 0,
        mine,
    )


async def get_assignment(session: AsyncSession, assignment_id: uuid.UUID) -> AssignmentView:
    x, c, o, a = await _assignment(session, assignment_id)
    staff = _staff(a)
    members = await _members(session, o)
    shown = [(lid, p) for lid, p in members if staff or lid in a.learners]
    work = await _work(session, x, None if staff else set(a.learners))
    lines = []
    for lid, p in shown:
        subs, g = work.get(lid, ([], None))
        lines.append(
            WorkLine(
                lid,
                _name(p),
                _status(subs, g),
                [_sview(s) for s in subs],
                _gview(g, x, staff=staff) if g else None,
            )
        )
    rubric = (
        await _rubric_view(session, await _rubric(session, x.rubric_id, o.institution_id))
        if x.rubric_id
        else None
    )
    component_max = None
    if x.component and x.term_id:
        sheet = await assessment.get_sheet(session, o.id, x.term_id)
        component_max = next(
            int(cm["max_score"]) for cm in sheet.rules["components"] if cm["code"] == x.component
        )
    events: list[dict[str, Any]] = []
    if staff:
        rows = list(
            (
                await session.execute(
                    select(LmsEvent)
                    .where(LmsEvent.assignment_id == x.id)
                    .order_by(LmsEvent.at)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        names = await iam.user_names(session, x.tenant_id, [e.by for e in rows if e.by])
        events = [
            {
                "kind": e.kind,
                "at": e.at,
                "by": names.get(e.by) if e.by else None,
                "learner_id": e.learner_id,
                "note": e.note,
            }
            for e in rows
        ]
    return AssignmentView(
        x.id,
        c.id,
        c.title,
        x.title,
        x.instructions,
        x.due_at,
        x.late_policy,
        str(_q(x.max_score)),
        x.status,
        x.term_id,
        x.component,
        component_max,
        rubric,
        a.role,
        _open(x),
        lines,
        events,
        x.time_limit_minutes,
    )


# --------------------------------------------------------------------------- submissions


async def submit(
    session: AsyncSession,
    assignment_id: uuid.UUID,
    *,
    text: str | None,
    files: list[FileIn],
    store: BlobStore,
    scanner: Scanner,
) -> AssignmentView:
    """A learner hands in work: a new version every time, never replacing the last."""
    x, _c, _o, a = await _assignment(session, assignment_id)
    if a.role != "learner":
        raise Forbidden("only the learner hands in their own work")
    if x.time_limit_minutes is not None:
        raise Conflict("this is an online test: answer it on screen")
    learner_id = next(iter(a.learners))
    text = (text or "").strip() or None
    if text is None and not files:
        raise ValidationFailed("write your answer or attach your work")
    if len(files) > MAX_FILES:
        raise ValidationFailed(f"attach at most {MAX_FILES} files")
    subs, g = (await _work(session, x, {learner_id})).get(learner_id, ([], None))
    again = bool(subs) and subs[-1].status == "resubmit"
    if x.status != "set" and not (again and x.status == "closed"):
        raise Conflict("this assignment is not accepting work")
    if g is not None and not again:
        raise Conflict("your work has been graded; ask your teacher if you need to resubmit")
    late = utcnow() > x.due_at
    if late and x.late_policy == "refuse" and not again:
        raise Conflict("the due time has passed and this assignment does not take late work")
    for f in files:
        _check_file(f)
    stored = [await _store(store, scanner, f, x.tenant_id) for f in files]
    s = Submission(
        tenant_id=x.tenant_id,
        scope_node_id=x.scope_node_id,
        assignment_id=x.id,
        learner_id=learner_id,
        version_no=(subs[-1].version_no + 1) if subs else 1,
        submitted_at=utcnow(),
        submitted_by=current_context().user_id,
        text=text,
        files=stored,
        scan_pending=any(f["scan_status"] == "pending" for f in stored),
        status="late" if late and not again else "submitted",
    )
    session.add(s)
    await _event(session, x, "submitted", learner_id, f"version {s.version_no}")
    await session.flush()
    return await get_assignment(session, x.id)


async def submission_file(
    session: AsyncSession, submission_id: uuid.UUID, index: int, store: BlobStore
) -> tuple[str, str, bytes]:
    s = (
        await session.execute(
            select(Submission)
            .where(
                Submission.id == submission_id,
                Submission.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("submission not found")
    _x, _c, _o, a = await _assignment(session, s.assignment_id)
    if not _staff(a) and s.learner_id not in a.learners:
        raise NotFound("submission not found")
    if not 0 <= index < len(s.files):
        raise NotFound("file not found")
    return await _download(store, s.files[index])


# --------------------------------------------------------------------------- grading


async def _member(session: AsyncSession, o: Offering, learner_id: uuid.UUID) -> None:
    if learner_id not in {lid for lid, _ in await _members(session, o)}:
        raise ValidationFailed("that learner does not take this subject")


async def grade(
    session: AsyncSession,
    assignment_id: uuid.UUID,
    learner_id: uuid.UUID,
    *,
    score: Decimal | None,
    levels: list[int] | None,
    feedback: str | None,
) -> AssignmentView:
    """Grade one learner's work: the rubric levels chosen (one per criterion, best first) or a
    score. A grade already posted to the result sheet is changed there, not here."""
    x, _c, o, a = await _assignment(session, assignment_id)
    _teacher(a)
    if x.status == "draft":
        raise Conflict("set the assignment before grading it")
    if x.time_limit_minutes is not None:
        raise Conflict("an online test is marked automatically from the learner's answers")
    await _member(session, o, learner_id)
    scores: list[dict[str, Any]] = []
    if x.rubric_id is not None:
        r = await _rubric_view(session, await _rubric(session, x.rubric_id, o.institution_id))
        if levels is None or len(levels) != len(r.criteria):
            raise ValidationFailed("choose one level for every criterion of the rubric")
        for crit, lv in zip(r.criteria, levels, strict=True):
            if not 0 <= lv < len(crit.levels):
                raise ValidationFailed(f"choose a level of {crit.title}")
            chosen = crit.levels[lv]
            scores.append(
                {
                    "criterion_id": str(crit.id),
                    "criterion": crit.title,
                    "level": lv,
                    "label": chosen["label"],
                    "points": chosen["points"],
                }
            )
        value = _q(sum((Decimal(s["points"]) for s in scores), Decimal(0)))
    else:
        if score is None:
            raise ValidationFailed("give a score")
        try:
            value = _q(Decimal(score))
        except InvalidOperation:
            raise ValidationFailed("the score must be a number") from None
        if value != Decimal(score) or not Decimal(0) <= value <= x.max_score:
            raise ValidationFailed(f"the score is out of {_q(x.max_score)}, to two decimal places")
    subs, g = (await _work(session, x, {learner_id})).get(learner_id, ([], None))
    if g is not None and g.posted_at is not None:
        raise Conflict(
            "this grade is on the result sheet; change it there and keep the two in step"
        )
    now = utcnow()
    if g is None:
        g = Grade(
            tenant_id=x.tenant_id,
            scope_node_id=x.scope_node_id,
            assignment_id=x.id,
            learner_id=learner_id,
            status="draft",
        )
        session.add(g)
    g.submission_id = subs[-1].id if subs else None
    g.score, g.rubric_scores = value, scores
    g.feedback = (feedback or "").strip() or None
    g.graded_by, g.graded_at = current_context().user_id, now
    if subs:
        subs[-1].status = "graded"
    await _event(session, x, "graded", learner_id, f"{value} out of {_q(x.max_score)}")
    await session.flush()
    return await get_assignment(session, x.id)


async def ask_resubmission(
    session: AsyncSession, assignment_id: uuid.UUID, learner_id: uuid.UUID, note: str
) -> AssignmentView:
    """Hand the work back: the learner may submit a new version, even after the due time."""
    x, c, o, a = await _assignment(session, assignment_id)
    _teacher(a)
    await _member(session, o, learner_id)
    note = note.strip()
    if not note:
        raise ValidationFailed("say what needs to change")
    subs, g = (await _work(session, x, {learner_id})).get(learner_id, ([], None))
    if not subs:
        raise Conflict("there is no work to hand back")
    if g is not None and g.posted_at is not None:
        raise Conflict("this grade is already on the result sheet")
    subs[-1].status = "resubmit"
    await _event(session, x, "resubmit", learner_id, note)
    await notifications.notify(
        session,
        await _users_of(session, {learner_id}),
        category="results",
        title=f"Please resubmit: {x.title}",
        body=f"{c.title}. {note}",
        link=f"/courses/{c.id}/assignments/{x.id}",
    )
    await session.flush()
    return await get_assignment(session, x.id)


async def release(session: AsyncSession, assignment_id: uuid.UUID) -> AssignmentView:
    """Show every draft grade to the learners and their families."""
    x, c, _o, a = await _assignment(session, assignment_id)
    _teacher(a)
    drafts = [
        g
        for g in (
            await session.execute(
                select(Grade)
                .where(Grade.assignment_id == x.id, Grade.status == "draft")
                .execution_options(**BYPASS)
            )
        ).scalars()
    ]
    if not drafts:
        raise Conflict("there are no new grades to release")
    now = utcnow()
    for g in drafts:
        g.status, g.released_at = "released", now
    await _event(session, x, "released", note=f"{len(drafts)} grades")
    await notifications.notify(
        session,
        await _users_of(session, {g.learner_id for g in drafts}),
        category="results",
        title=f"Graded: {x.title}",
        body=f"{c.title}. The grade and the teacher's feedback are ready.",
        link=f"/courses/{c.id}/assignments/{x.id}",
    )
    await session.flush()
    return await get_assignment(session, x.id)


@dataclass(frozen=True, slots=True)
class PostingLine:
    learner_id: uuid.UUID
    name: str
    score: str | None  # the grade, out of the assignment's maximum
    grade_status: str | None  # draft · released
    to_post: str | None  # the grade scaled to the part's maximum
    on_sheet: str | None  # what the sheet holds for the part now
    outcome: str  # ready · posted · skipped
    reason: str | None  # why it is skipped


@dataclass(frozen=True, slots=True)
class PostingView:
    assignment_id: uuid.UUID
    term_id: uuid.UUID
    term_name: str
    component: str
    component_name: str
    component_max: int
    out_of: str
    sheet_status: str  # open · submitted · approved ...: only an open sheet takes scores
    pass_mark: int
    parts: list[dict[str, Any]]  # the sheet's parts: code, name, max_score
    can_post: bool
    ready: int
    lines: list[PostingLine]


async def _posting(
    session: AsyncSession, assignment_id: uuid.UUID
) -> tuple[Assignment, Offering, Access, PostingView, list[Grade]]:
    x, _c, o, a = await _assignment(session, assignment_id)
    if not _staff(a):
        raise Forbidden("posting to the result sheet is for the subject's teacher and the head")
    if not x.component or not x.term_id:
        raise Conflict("this assignment does not count towards a result sheet")
    sheet = await assessment.get_sheet(session, o.id, x.term_id)
    part = next(cm for cm in sheet.rules["components"] if cm["code"] == x.component)
    top = Decimal(part["max_score"])
    on_sheet = {ln.learner_id: ln.scores.get(x.component, {}).get("score") for ln in sheet.lines}
    work = await _work(session, x, None)
    lines, ready = [], []
    for lid, p in await _members(session, o):
        g = work.get(lid, ([], None))[1]
        reason = None
        if g is None:
            reason = "not graded"
        elif g.status != "released":
            reason = "the grade is not released yet"
        elif g.posted_at is None and lid not in on_sheet:
            reason = "not on this term's sheet: not in the class during the term"
        elif g.posted_at is None:
            ready.append(g)
        lines.append(
            PostingLine(
                lid,
                _name(p),
                str(_q(g.score)) if g else None,
                g.status if g else None,
                (_s(g.posted_score) if g.posted_at else str(_q(g.score * top / x.max_score)))
                if g
                else None,
                on_sheet.get(lid),
                "posted" if g and g.posted_at else ("skipped" if reason else "ready"),
                reason,
            )
        )
    view = PostingView(
        x.id,
        x.term_id,
        sheet.term_name,
        x.component,
        part["name"],
        int(part["max_score"]),
        str(_q(x.max_score)),
        sheet.status,
        int(sheet.rules["pass_mark"]),
        [
            {"code": cm["code"], "name": cm["name"], "max_score": cm["max_score"]}
            for cm in sheet.rules["components"]
        ],
        a.role == "teacher",
        len(ready),
        lines,
    )
    return x, o, a, view, ready


async def posting(session: AsyncSession, assignment_id: uuid.UUID) -> PostingView:
    """What posting would write to the term's result sheet, learner by learner: ready (the
    score it would write, and what the sheet holds now), already posted, or skipped and why."""
    return (await _posting(session, assignment_id))[3]


async def post_to_results(session: AsyncSession, assignment_id: uuid.UUID) -> AssignmentView:
    """Write each released grade not yet posted into the term's result sheet, scaled to the
    part's maximum. The sheet's own rules apply: it must be open, and a learner who was not in
    the class during the term is skipped (see :func:`posting`)."""
    x, o, a, view, ready = await _posting(session, assignment_id)
    _teacher(a)
    assert x.component and x.term_id
    top = Decimal(view.component_max)
    if not ready:
        raise Conflict("there are no released grades waiting to be posted")
    scaled = {g.learner_id: _q(g.score * top / x.max_score) for g in ready}
    await assessment.enter_scores(
        session,
        o.id,
        x.term_id,
        [
            assessment.ScoreIn(learner_id=lid, component=x.component, score=v)
            for lid, v in scaled.items()
        ],
    )
    now = utcnow()
    for g in ready:
        g.posted_at, g.posted_score = now, scaled[g.learner_id]
    await _event(
        session, x, "posted", note=f"{len(ready)} grades to {x.component} ({view.term_name})"
    )
    await session.flush()
    return await get_assignment(session, x.id)


# --------------------------------------------------------------------------- the gradebook


@dataclass(frozen=True, slots=True)
class GradebookRow:
    learner_id: uuid.UUID
    name: str
    cells: dict[str, dict[str, Any]]  # assignment id -> {status, score, percent, released}
    average_percent: str | None
    missing: int


@dataclass(frozen=True, slots=True)
class Gradebook:
    course_id: uuid.UUID
    title: str
    assignments: list[dict[str, Any]]
    rows: list[GradebookRow]


async def gradebook(session: AsyncSession, course_id: uuid.UUID) -> Gradebook:
    """Every learner against every set assignment: one gradebook for the course."""
    c, o, a = await _course(session, course_id)
    if not _staff(a):
        raise Forbidden("the gradebook is for the subject's teacher and the head")
    xs = list(
        (
            await session.execute(
                select(Assignment)
                .where(Assignment.course_id == c.id, Assignment.status != "draft")
                .order_by(Assignment.due_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    work = {x.id: await _work(session, x, None) for x in xs}
    now = utcnow()
    rows = []
    for lid, p in await _members(session, o):
        cells: dict[str, dict[str, Any]] = {}
        percents: list[Decimal] = []
        missing = 0
        for x in xs:
            subs, g = work[x.id].get(lid, ([], None))
            st = _status(subs, g)
            if st == "not_submitted" and x.due_at < now:
                missing += 1
            if g is not None:
                percents.append(g.score * 100 / x.max_score)
            cells[str(x.id)] = {
                "status": st,
                "score": _s(g.score) if g else None,
                "released": bool(g and g.status == "released"),
                "posted": bool(g and g.posted_at),
            }
        rows.append(
            GradebookRow(
                lid,
                _name(p),
                cells,
                _s(sum(percents, Decimal(0)) / len(percents)) if percents else None,
                missing,
            )
        )
    return Gradebook(
        c.id,
        c.title,
        [
            {
                "id": x.id,
                "title": x.title,
                "due_at": x.due_at,
                "max_score": str(_q(x.max_score)),
                "component": x.component,
                "term_id": x.term_id,
                "status": x.status,
            }
            for x in xs
        ],
        rows,
    )


# --------------------------------------------------------------------------- Learner 360


@dataclass(frozen=True, slots=True)
class CourseworkLine:
    assignment_id: uuid.UUID
    course_id: uuid.UUID
    course: str
    title: str
    due_at: datetime
    status: str
    score: str | None
    out_of: str
    feedback: str | None


async def coursework_for(session: AsyncSession, learner_id: uuid.UUID) -> list[CourseworkLine]:
    """A learner's set assignments in every course, with their status and released grade. The
    caller has checked that the viewer may see the learner (Learner 360)."""
    out = []
    for c, _o in await _learner_courses(session, learner_id):
        xs = (
            await session.execute(
                select(Assignment)
                .where(Assignment.course_id == c.id, Assignment.status != "draft")
                .execution_options(**BYPASS)
            )
        ).scalars()
        for x in xs:
            subs, g = (await _work(session, x, {learner_id})).get(learner_id, ([], None))
            released = g is not None and g.status == "released"
            out.append(
                CourseworkLine(
                    x.id,
                    c.id,
                    c.title,
                    x.title,
                    x.due_at,
                    _status(subs, g),
                    _s(g.score) if g and released else None,
                    str(_q(x.max_score)),
                    g.feedback if g and released else None,
                )
            )
    return sorted(out, key=lambda w: w.due_at, reverse=True)


# --------------------------------------------------------------------------- held files


async def scan_pending(
    sessionmaker: async_sessionmaker[AsyncSession],
    store: BlobStore,
    scanner: Scanner,
    *,
    batch: int = 50,
) -> int:
    """Scan resources and submitted files held as pending while the scanner was down. Returns
    how many files were scanned; stops quietly while the scanner is still unavailable."""
    done = 0
    async with sessionmaker() as session, session.begin():
        resources = (
            await session.execute(
                select(LearningResource)
                .where(LearningResource.scan_status == "pending")
                .order_by(LearningResource.id)
                .limit(batch)
                .execution_options(**BYPASS)
            )
        ).scalars()
        for r in resources:
            try:
                result = await scanner.scan(await store.get(r.blob_key or ""))
            except ScannerUnavailable:
                return done
            with use_context(RequestContext(r.tenant_id, r.scope_node_id, None, system=True)):
                r.scan_status = "clean" if result.clean else "infected"
                await session.flush()
            done += 1
        subs = (
            await session.execute(
                select(Submission)
                .where(Submission.scan_pending.is_(True))
                .order_by(Submission.id)
                .limit(batch)
                .execution_options(**BYPASS)
            )
        ).scalars()
        for sub in subs:
            files = []
            for f in sub.files:
                if f["scan_status"] == "pending":
                    try:
                        result = await scanner.scan(await store.get(f["blob_key"]))
                    except ScannerUnavailable:
                        return done
                    f = {**f, "scan_status": "clean" if result.clean else "infected"}
                    done += 1
                files.append(f)
            with use_context(RequestContext(sub.tenant_id, sub.scope_node_id, None, system=True)):
                sub.files, sub.scan_pending = files, False
                await session.flush()
    return done


# --------------------------------------------------------------------------- the school's summary


@dataclass(frozen=True, slots=True)
class TeachingSummary:
    """Assignments at a school (ADR-061), for the head's dashboard: counts only, no learner."""

    institution_id: uuid.UUID
    courses: int
    teachers: int
    assignments_set: int
    open_now: int
    submissions: int
    marked: int
    waiting_to_mark: int
    released: int
    posted_to_results: int
    average_percent: float | None  # released marks, as a percentage of each maximum


async def teaching_summary(session: AsyncSession, institution_id: uuid.UUID) -> TeachingSummary:
    inst = await academic.institution(session, institution_id)
    courses = (
        await session.execute(
            select(Course.id, Course.offering_id)
            .where(Course.institution_id == inst.id, Course.status == "active")
            .execution_options(**BYPASS)
        )
    ).all()
    course_ids = [c for c, _o in courses]
    teachers = (
        await session.execute(
            select(func.count(func.distinct(TeachingAssignment.staff_id)))
            .where(
                TeachingAssignment.offering_id.in_([o for _c, o in courses]),
                TeachingAssignment.valid_to.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    xs = (
        (
            await session.execute(
                select(Assignment)
                .where(Assignment.course_id.in_(course_ids), Assignment.status != "draft")
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .all()
    )
    ids = [x.id for x in xs]
    tops = {x.id: x.max_score for x in xs}
    handed = (
        await session.execute(
            select(Submission.assignment_id, Submission.learner_id)
            .where(Submission.assignment_id.in_(ids))
            .distinct()
            .execution_options(**BYPASS)
        )
    ).all()
    grades = (
        (
            await session.execute(
                select(Grade).where(Grade.assignment_id.in_(ids)).execution_options(**BYPASS)
            )
        )
        .scalars()
        .all()
    )
    graded = {(g.assignment_id, g.learner_id) for g in grades}
    released = [g for g in grades if g.status == "released"]
    now = utcnow()
    return TeachingSummary(
        inst.id,
        len(courses),
        int(teachers or 0),
        len(xs),
        sum(1 for x in xs if x.status == "set" and x.due_at >= now),
        len(handed),
        len(grades),
        sum(1 for h in handed if (h[0], h[1]) not in graded),
        len(released),
        sum(1 for g in released if g.posted_at is not None),
        round(
            float(sum(g.score / tops[g.assignment_id] for g in released) / len(released) * 100), 1
        )
        if released
        else None,
    )
