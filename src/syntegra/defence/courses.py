"""Army education for the Army's own people (ADR-051): the Nigerian Army Education Corps' course
catalogue with its sittings and personnel course records, and the programmes of the Nigerian
Army College of Education with their intakes and students.

* The **catalogue** is loaded from ``data/army-reference.json``, each course marked confirmed or
  to confirm; the Corps adds or corrects courses there or on the screen.
* A **sitting** is one running of a course at a school or college of the Army. Members of the
  Army whose rank group the course is for are enrolled up to its capacity; each gets a result
  (passed or failed against the course's pass mark, or withdrawn) and the sitting closes when
  every result is in. A member's **course record** is every sitting they were on.
* A **NACOE programme** is an NCE, or a degree in affiliation with a university, at the
  existing tertiary levels (``nce``, ``degree``). An **intake** opens a programme for a session
  with a quota. A student is admitted through the learners module (a learner enrolled at
  NCE 1 or 100 Level of the College), with a matriculation number; a serving member of the Army
  is linked to their service record.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import year
from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.defence import rules as dom
from syntegra.defence.models import (
    MilitarySchool,
    NacoeIntake,
    NacoeProgramme,
    NacoeStudent,
    NaecCourse,
    NaecEnrolment,
    NaecSitting,
    ServicePerson,
)
from syntegra.defence.personnel import (
    BYPASS,
    EventView,
    PersonView,
    _clean,
    _event,
    _one_of,
    _pview,
    _sponsor,
    trail,
)
from syntegra.institutions.models import Institution
from syntegra.learners import api as lrn
from syntegra.learners.models import Enrolment
from syntegra.platform.crypto import FieldCrypto

# --------------------------------------------------------------------------- catalogue


@dataclass(frozen=True, slots=True)
class CourseIn:
    code: str
    title: str
    category: str
    course_for: str
    weeks: int
    pass_mark: int = 50
    verification: str = "to_confirm"
    note: str | None = None


@dataclass(frozen=True, slots=True)
class CourseView:
    id: uuid.UUID
    code: str
    title: str
    category: str
    course_for: str
    weeks: int
    pass_mark: int
    verification: str
    note: str | None
    sittings: int
    trained: int  # passed, across every sitting


def _categories() -> list[str]:
    return list(dom.reference()["course_categories"])


async def add_course(session: AsyncSession, data: CourseIn) -> CourseView:
    """Add a course to the Corps' catalogue (at the caller's level; the router checks
    naec_course:manage)."""
    ctx = current_context()
    code = dom.code(data.code)
    if code is None:
        raise ValidationFailed("a course code is 2 to 20 letters, digits or hyphens")
    title = _clean(data.title, 160)
    if not title or len(title) < 3:
        raise ValidationFailed("give the course title")
    _one_of(data.category, tuple(_categories()), "category")
    _one_of(data.course_for, dom.COURSE_FOR, "the course is for")
    _one_of(data.verification, dom.VERIFICATION, "verification")
    if not 1 <= data.weeks <= 156:
        raise ValidationFailed("a course runs from 1 to 156 weeks")
    if not 0 <= data.pass_mark <= 100:
        raise ValidationFailed("the pass mark is from 0 to 100")
    dup = (
        await session.execute(
            select(NaecCourse.id)
            .where(NaecCourse.tenant_id == ctx.tenant_id, NaecCourse.code == code)
            .execution_options(**BYPASS)
        )
    ).first()
    if dup:
        raise Conflict(f"course {code} is already in the catalogue")
    c = NaecCourse(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        code=code,
        title=title,
        category=data.category,
        course_for=data.course_for,
        weeks=data.weeks,
        pass_mark=data.pass_mark,
        verification=data.verification,
        note=_clean(data.note, 500),
    )
    session.add(c)
    await session.flush()
    return (await _cviews(session, [c]))[0]


async def load_catalogue(session: AsyncSession) -> list[str]:
    """The Corps' courses from the reference file. Courses already there are kept."""
    ctx = current_context()
    have = set(
        (
            await session.execute(
                select(NaecCourse.code)
                .where(NaecCourse.tenant_id == ctx.tenant_id)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    added = []
    for c in dom.reference()["naec_courses"]:
        if c["code"] in have:
            continue
        await add_course(
            session,
            CourseIn(
                c["code"], c["title"], c["category"], c["for"], int(c["weeks"]),
                int(c["pass_mark"]), c["verification"], c.get("note"),
            ),
        )  # fmt: skip
        added.append(c["code"])
    return added


async def _cviews(session: AsyncSession, rows: list[NaecCourse]) -> list[CourseView]:
    ids = [c.id for c in rows]
    sittings = dict(
        (
            await session.execute(
                select(NaecSitting.course_id, func.count())
                .where(NaecSitting.course_id.in_(ids))
                .group_by(NaecSitting.course_id)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    trained = dict(
        (
            await session.execute(
                select(NaecSitting.course_id, func.count())
                .join(NaecEnrolment, NaecEnrolment.sitting_id == NaecSitting.id)
                .where(NaecSitting.course_id.in_(ids), NaecEnrolment.result == "passed")
                .group_by(NaecSitting.course_id)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    return [
        CourseView(
            c.id, c.code, c.title, c.category, c.course_for, c.weeks, c.pass_mark,
            c.verification, c.note, sittings.get(c.id, 0), trained.get(c.id, 0),
        )
        for c in rows
    ]  # fmt: skip


async def courses(session: AsyncSession) -> list[CourseView]:
    """The catalogue, which every officer of the service may read."""
    ctx = current_context()
    rows = list(
        (
            await session.execute(
                select(NaecCourse)
                .where(NaecCourse.tenant_id == ctx.tenant_id, NaecCourse.active.is_(True))
                .order_by(NaecCourse.code)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    return await _cviews(session, rows)


async def _course(session: AsyncSession, course_id: uuid.UUID) -> NaecCourse:
    ctx = current_context()
    c = (
        await session.execute(
            select(NaecCourse)
            .where(NaecCourse.id == course_id, NaecCourse.tenant_id == ctx.tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("course not found")
    return c


# --------------------------------------------------------------------------- sittings


@dataclass(frozen=True, slots=True)
class SittingIn:
    course_id: uuid.UUID
    institution_id: uuid.UUID
    name: str
    starts_on: date
    ends_on: date
    capacity: int


@dataclass(frozen=True, slots=True)
class EnrolmentLine:
    id: uuid.UUID
    person: PersonView
    result: str
    score: int | None
    remarks: str | None
    recorded_at: datetime | None


@dataclass(frozen=True, slots=True)
class SittingView:
    id: uuid.UUID
    course_id: uuid.UUID
    course_code: str
    course_title: str
    institution_id: uuid.UUID
    institution_name: str
    name: str
    starts_on: date
    ends_on: date
    capacity: int
    status: str
    enrolled: int
    results: dict[str, int]
    students: list[EnrolmentLine] = field(default_factory=list)
    trail: list[EventView] = field(default_factory=list)


async def open_sitting(session: AsyncSession, data: SittingIn) -> SittingView:
    """Run a course at one of the Army's schools or colleges."""
    ctx = current_context()
    c = await _course(session, data.course_id)
    school = (
        await session.execute(
            select(MilitarySchool).where(MilitarySchool.institution_id == data.institution_id)
        )
    ).scalar_one_or_none()
    if school is None:
        raise NotFound("the Army school or college was not found at your level")
    name = _clean(data.name, 40)
    if not name:
        raise ValidationFailed("name the sitting (e.g. 2027/1)")
    if data.ends_on <= data.starts_on:
        raise ValidationFailed("a sitting ends after it starts")
    if not 1 <= data.capacity <= 500:
        raise ValidationFailed("a sitting takes from 1 to 500 students")
    dup = (
        await session.execute(
            select(NaecSitting.id)
            .where(NaecSitting.course_id == c.id, NaecSitting.name == name)
            .execution_options(**BYPASS)
        )
    ).first()
    if dup:
        raise Conflict(f"{c.code} {name} is already set")
    s = NaecSitting(
        tenant_id=ctx.tenant_id,
        scope_node_id=school.scope_node_id,
        course_id=c.id,
        institution_id=data.institution_id,
        name=name,
        starts_on=data.starts_on,
        ends_on=data.ends_on,
        capacity=data.capacity,
    )
    session.add(s)
    await session.flush()
    await _event(session, "sitting", s.id, "opened", s.scope_node_id, f"{c.code} {name}")
    return await sitting(session, s.id)


async def _sitting(session: AsyncSession, sitting_id: uuid.UUID) -> NaecSitting:
    s = (
        await session.execute(select(NaecSitting).where(NaecSitting.id == sitting_id))
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("sitting not found at your level")
    return s


async def _sviews(
    session: AsyncSession, rows: list[NaecSitting], detail: bool = False
) -> list[SittingView]:
    if not rows:
        return []
    ids = [s.id for s in rows]
    cs = {
        c.id: c
        for c in (
            await session.execute(
                select(NaecCourse)
                .where(NaecCourse.id.in_({s.course_id for s in rows}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    insts = dict(
        (
            await session.execute(
                select(Institution.id, Institution.name)
                .where(Institution.id.in_({s.institution_id for s in rows}))
                .execution_options(**BYPASS)
            )
        ).all()
    )
    lines: dict[uuid.UUID, list[EnrolmentLine]] = {}
    for e, p in (
        await session.execute(
            select(NaecEnrolment, ServicePerson)
            .join(ServicePerson, ServicePerson.id == NaecEnrolment.person_id)
            .where(NaecEnrolment.sitting_id.in_(ids))
            .order_by(ServicePerson.name)
            .execution_options(**BYPASS)
        )
    ).all():
        lines.setdefault(e.sitting_id, []).append(
            EnrolmentLine(e.id, _pview(p), e.result, e.score, e.remarks, e.recorded_at)
        )
    return [
        SittingView(
            s.id, s.course_id, cs[s.course_id].code, cs[s.course_id].title, s.institution_id,
            insts[s.institution_id], s.name, s.starts_on, s.ends_on, s.capacity, s.status,
            len(lines.get(s.id, [])), dict(Counter(x.result for x in lines.get(s.id, []))),
            lines.get(s.id, []) if detail else [],
            await trail(session, "sitting", s.id) if detail else [],
        )
        for s in rows
    ]  # fmt: skip


async def sitting(session: AsyncSession, sitting_id: uuid.UUID) -> SittingView:
    return (await _sviews(session, [await _sitting(session, sitting_id)], True))[0]


async def sittings(session: AsyncSession, course_id: uuid.UUID | None = None) -> list[SittingView]:
    q = select(NaecSitting).order_by(NaecSitting.starts_on.desc())
    if course_id:
        q = q.where(NaecSitting.course_id == course_id)
    return await _sviews(session, list((await session.execute(q)).scalars()))


async def enrol(session: AsyncSession, sitting_id: uuid.UUID, person_id: uuid.UUID) -> SittingView:
    """Put a member of the Army on a sitting: one the course is for, while it has room."""
    ctx = current_context()
    s = await _sitting(session, sitting_id)
    if s.status != "open":
        raise Conflict("the sitting is closed")
    c = await _course(session, s.course_id)
    p = await _sponsor(session, person_id)
    if p.service_status != "serving":
        raise ValidationFailed("only a serving member is put on a course")
    if not dom.may_attend(c.course_for, p.rank_group):
        raise ValidationFailed(f"{c.code} is for {c.course_for}")
    taken = (
        await session.execute(
            select(NaecEnrolment.person_id)
            .where(NaecEnrolment.sitting_id == s.id)
            .execution_options(**BYPASS)
        )
    ).scalars()
    taken_ = set(taken)
    if p.id in taken_:
        raise Conflict(f"{p.name} is already on this sitting")
    if len(taken_) >= s.capacity:
        raise Conflict("the sitting is full")
    session.add(
        NaecEnrolment(
            tenant_id=ctx.tenant_id,
            scope_node_id=s.scope_node_id,
            sitting_id=s.id,
            person_id=p.id,
        )
    )
    await session.flush()
    await _event(session, "sitting", s.id, "enrolled", s.scope_node_id, f"{p.army_number}")
    return await sitting(session, s.id)


async def record_result(
    session: AsyncSession,
    enrolment_id: uuid.UUID,
    *,
    score: int | None = None,
    withdrawn: bool = False,
    remarks: str | None = None,
) -> SittingView:
    ctx = current_context()
    e = (
        await session.execute(select(NaecEnrolment).where(NaecEnrolment.id == enrolment_id))
    ).scalar_one_or_none()
    if e is None:
        raise NotFound("course enrolment not found at your level")
    s = await _sitting(session, e.sitting_id)
    if s.status != "open":
        raise Conflict("the sitting is closed: its results are final")
    c = await _course(session, s.course_id)
    try:
        e.result = dom.course_result(score, c.pass_mark, withdrawn=withdrawn)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    e.score = None if withdrawn else score
    e.remarks = _clean(remarks, 255)
    e.recorded_by, e.recorded_at = ctx.user_id, utcnow()
    await session.flush()
    await _event(session, "sitting", s.id, f"result: {e.result}", s.scope_node_id, e.remarks)
    return await sitting(session, s.id)


async def close_sitting(session: AsyncSession, sitting_id: uuid.UUID) -> SittingView:
    """Close a sitting once every student has a result; its results are then final."""
    s = await _sitting(session, sitting_id)
    if s.status != "open":
        raise Conflict("the sitting is already closed")
    pending = (
        await session.execute(
            select(func.count())
            .select_from(NaecEnrolment)
            .where(NaecEnrolment.sitting_id == s.id, NaecEnrolment.result == "enrolled")
        )
    ).scalar_one()
    if pending:
        raise Conflict(f"{pending} student(s) have no result yet")
    s.status = "closed"
    await session.flush()
    await _event(session, "sitting", s.id, "closed", s.scope_node_id)
    return await sitting(session, s.id)


@dataclass(frozen=True, slots=True)
class CourseRecordLine:
    course_code: str
    course_title: str
    sitting: str
    institution: str
    starts_on: date
    ends_on: date
    result: str
    score: int | None


@dataclass(frozen=True, slots=True)
class CourseRecord:
    person: PersonView
    courses: list[CourseRecordLine]


async def course_record(session: AsyncSession, person_id: uuid.UUID) -> CourseRecord:
    """A member's personnel course record: every NAEC course sitting they were on."""
    p = await _sponsor(session, person_id)
    rows = (
        await session.execute(
            select(NaecEnrolment, NaecSitting, NaecCourse, Institution.name)
            .join(NaecSitting, NaecSitting.id == NaecEnrolment.sitting_id)
            .join(NaecCourse, NaecCourse.id == NaecSitting.course_id)
            .join(Institution, Institution.id == NaecSitting.institution_id)
            .where(NaecEnrolment.person_id == p.id)
            .order_by(NaecSitting.starts_on)
            .execution_options(**BYPASS)
        )
    ).all()
    return CourseRecord(
        _pview(p),
        [
            CourseRecordLine(
                c.code, c.title, s.name, iname, s.starts_on, s.ends_on, e.result, e.score
            )
            for e, s, c, iname in rows
        ],
    )


# --------------------------------------------------------------------------- NACOE


@dataclass(frozen=True, slots=True)
class ProgrammeIn:
    institution_id: uuid.UUID
    code: str
    name: str
    award: str
    level: str
    years: int
    affiliate: str | None = None
    verification: str = "to_confirm"


@dataclass(frozen=True, slots=True)
class IntakeView:
    id: uuid.UUID
    session_id: uuid.UUID
    session_name: str
    quota: int
    admitted: int
    status: str


@dataclass(frozen=True, slots=True)
class ProgrammeView:
    id: uuid.UUID
    institution_id: uuid.UUID
    code: str
    name: str
    award: str
    level: str
    entry_year: str
    years: int
    affiliate: str | None
    verification: str
    students: int
    intakes: list[IntakeView]


async def _college(session: AsyncSession, institution_id: uuid.UUID) -> MilitarySchool:
    m = (
        await session.execute(
            select(MilitarySchool).where(MilitarySchool.institution_id == institution_id)
        )
    ).scalar_one_or_none()
    if m is None or m.school_type != "NACOE":
        raise NotFound("the Army college of education was not found at your level")
    return m


async def add_programme(session: AsyncSession, data: ProgrammeIn) -> ProgrammeView:
    """A programme of the College at one of the levels it offers (NCE, or a degree run in
    affiliation with a university, which is then named)."""
    ctx = current_context()
    m = await _college(session, data.institution_id)
    code = dom.code(data.code)
    if code is None:
        raise ValidationFailed("a programme code is 2 to 20 letters, digits or hyphens")
    _one_of(data.level, dom.NACOE_LEVELS, "level")
    if data.level not in await academic.institution_levels(session, m.institution_id):
        raise ValidationFailed(f"the College does not offer {data.level.upper()} yet")
    _one_of(data.verification, dom.VERIFICATION, "verification")
    name, award = _clean(data.name, 160), _clean(data.award, 20)
    if not name or not award:
        raise ValidationFailed("give the programme's name and award")
    affiliate = _clean(data.affiliate, 160)
    if data.level == "degree" and not affiliate:
        raise ValidationFailed("a degree is run in affiliation: name the university")
    if not 1 <= data.years <= 6:
        raise ValidationFailed("a programme runs from 1 to 6 years")
    dup = (
        await session.execute(
            select(NacoeProgramme.id).where(
                NacoeProgramme.institution_id == m.institution_id, NacoeProgramme.code == code
            )
        )
    ).first()
    if dup:
        raise Conflict(f"programme {code} is already offered")
    p = NacoeProgramme(
        tenant_id=ctx.tenant_id,
        scope_node_id=m.scope_node_id,
        institution_id=m.institution_id,
        code=code,
        name=name,
        award=award,
        level=data.level,
        years=data.years,
        affiliate=affiliate,
        verification=data.verification,
    )
    session.add(p)
    await session.flush()
    return (await _pviews(session, [p]))[0]


async def load_programmes(session: AsyncSession, institution_id: uuid.UUID) -> list[str]:
    """The College's programmes from the reference file; those already offered are kept."""
    ref = dom.reference()["nacoe"]
    have = {p.code for p in await programmes(session, institution_id)}
    added = []
    for p in ref["programmes"]:
        if p["code"] in have:
            continue
        await add_programme(
            session,
            ProgrammeIn(
                institution_id, p["code"], p["name"], p["award"], p["level"], int(p["years"]),
                ref["affiliate"] if p.get("affiliate") else None, p["verification"],
            ),
        )  # fmt: skip
        added.append(p["code"])
    return added


async def _pviews(session: AsyncSession, rows: list[NacoeProgramme]) -> list[ProgrammeView]:
    ids = [p.id for p in rows]
    intakes: dict[uuid.UUID, list[IntakeView]] = {}
    counts = dict(
        (
            await session.execute(
                select(NacoeStudent.intake_id, func.count())
                .join(NacoeIntake, NacoeIntake.id == NacoeStudent.intake_id)
                .where(NacoeIntake.programme_id.in_(ids), NacoeStudent.status != "withdrawn")
                .group_by(NacoeStudent.intake_id)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    sessions = {s.id: s.name for s in await academic.sessions(session)}
    for i in (
        await session.execute(
            select(NacoeIntake).where(NacoeIntake.programme_id.in_(ids)).execution_options(**BYPASS)
        )
    ).scalars():
        intakes.setdefault(i.programme_id, []).append(
            IntakeView(
                i.id, i.session_id, sessions.get(i.session_id, ""), i.quota,
                counts.get(i.id, 0), i.status,
            )
        )  # fmt: skip
    return [
        ProgrammeView(
            p.id, p.institution_id, p.code, p.name, p.award, p.level, dom.ENTRY_YEAR[p.level],
            p.years, p.affiliate, p.verification,
            sum(x.admitted for x in intakes.get(p.id, [])),
            sorted(intakes.get(p.id, []), key=lambda x: x.session_name, reverse=True),
        )
        for p in rows
    ]  # fmt: skip


async def programmes(session: AsyncSession, institution_id: uuid.UUID) -> list[ProgrammeView]:
    await _college(session, institution_id)
    rows = list(
        (
            await session.execute(
                select(NacoeProgramme)
                .where(
                    NacoeProgramme.institution_id == institution_id,
                    NacoeProgramme.active.is_(True),
                )
                .order_by(NacoeProgramme.level.desc(), NacoeProgramme.code)
            )
        ).scalars()
    )
    return await _pviews(session, rows)


async def _programme(session: AsyncSession, programme_id: uuid.UUID) -> NacoeProgramme:
    p = (
        await session.execute(select(NacoeProgramme).where(NacoeProgramme.id == programme_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("programme not found at your level")
    return p


async def open_intake(
    session: AsyncSession, programme_id: uuid.UUID, session_id: uuid.UUID, quota: int
) -> ProgrammeView:
    """Open a programme for a session (two semesters) with its quota."""
    ctx = current_context()
    p = await _programme(session, programme_id)
    sess = await academic.get_session(session, session_id)
    if len(sess.parts) != 2:
        raise ValidationFailed("a college intake is for a session of two semesters")
    if not 1 <= quota <= 2000:
        raise ValidationFailed("a quota is from 1 to 2,000 places")
    dup = (
        await session.execute(
            select(NacoeIntake.id).where(
                NacoeIntake.programme_id == p.id, NacoeIntake.session_id == session_id
            )
        )
    ).first()
    if dup:
        raise Conflict(f"{p.code} already has an intake for {sess.name}")
    i = NacoeIntake(
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        programme_id=p.id,
        session_id=session_id,
        quota=quota,
    )
    session.add(i)
    await session.flush()
    await _event(session, "intake", i.id, "opened", i.scope_node_id, f"{p.code} {sess.name}")
    return (await _pviews(session, [p]))[0]


async def _intake(session: AsyncSession, intake_id: uuid.UUID) -> NacoeIntake:
    i = (
        await session.execute(select(NacoeIntake).where(NacoeIntake.id == intake_id))
    ).scalar_one_or_none()
    if i is None:
        raise NotFound("intake not found at your level")
    return i


async def close_intake(session: AsyncSession, intake_id: uuid.UUID) -> ProgrammeView:
    i = await _intake(session, intake_id)
    if i.status != "open":
        raise Conflict("the intake is already closed")
    i.status = "closed"
    await session.flush()
    await _event(session, "intake", i.id, "closed", i.scope_node_id)
    return (await _pviews(session, [await _programme(session, i.programme_id)]))[0]


@dataclass(frozen=True, slots=True)
class StudentView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_number: str
    name: str
    matric_number: str
    programme_code: str
    programme_name: str
    award: str
    session_name: str
    year_name: str
    enrolment_status: str
    status: str
    service: PersonView | None
    demo: bool


async def admit(
    session: AsyncSession,
    crypto: FieldCrypto,
    intake_id: uuid.UUID,
    pupil: lrn.PupilIn,
    *,
    service_person_id: uuid.UUID | None = None,
    mode: str = "full_time",
) -> StudentView:
    """Admit a student to an open intake within its quota: enrolled at the College at the
    programme's entry year through the learners module, with a matriculation number."""
    ctx = current_context()
    i = await _intake(session, intake_id)
    if i.status != "open":
        raise Conflict("the intake is closed")
    p = await _programme(session, i.programme_id)
    taken = (
        await session.execute(
            select(func.count())
            .select_from(NacoeStudent)
            .where(NacoeStudent.intake_id == i.id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    admitted = (
        await session.execute(
            select(func.count())
            .select_from(NacoeStudent)
            .where(NacoeStudent.intake_id == i.id, NacoeStudent.status != "withdrawn")
        )
    ).scalar_one()
    if admitted >= i.quota:
        raise Conflict(f"the {p.code} intake is full ({i.quota} places)")
    service = await _sponsor(session, service_person_id) if service_person_id else None
    sess = await academic.get_session(session, i.session_id)
    matric = dom.matric_number(sess.name, p.code, int(taken) + 1)
    e = await lrn.register_direct(
        session,
        crypto,
        p.institution_id,
        pupil,
        lrn.EnrolIn(i.session_id, dom.ENTRY_YEAR[p.level], admission_number=matric, mode=mode),
    )
    st = NacoeStudent(
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        intake_id=i.id,
        learner_id=e.learner_id,
        enrolment_id=e.id,
        matric_number=matric,
        status="admitted",
        service_person_id=service.id if service else None,
    )
    session.add(st)
    await session.flush()
    await _event(session, "intake", i.id, "admitted", i.scope_node_id, matric)
    return (await _stviews(session, [st]))[0]


async def _stviews(session: AsyncSession, rows: list[NacoeStudent]) -> list[StudentView]:
    if not rows:
        return []
    enrol = {
        e.id: e
        for e in (
            await session.execute(
                select(Enrolment)
                .where(Enrolment.id.in_([s.enrolment_id for s in rows]))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    intakes = {
        i.id: (i, p)
        for i, p in (
            await session.execute(
                select(NacoeIntake, NacoeProgramme)
                .join(NacoeProgramme, NacoeProgramme.id == NacoeIntake.programme_id)
                .where(NacoeIntake.id.in_({s.intake_id for s in rows}))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    sessions = {s.id: s.name for s in await academic.sessions(session)}
    out = []
    for s in rows:
        ln = await lrn.get_learner(session, s.learner_id)
        e = enrol[s.enrolment_id]
        i, p = intakes[s.intake_id]
        sp = await _sponsor(session, s.service_person_id) if s.service_person_id else None
        out.append(
            StudentView(
                s.id, ln.id, ln.learner_number,
                " ".join(x for x in (ln.first_name, ln.other_names, ln.surname) if x),
                s.matric_number, p.code, p.name, p.award, sessions.get(i.session_id, ""),
                year(e.year_code).name, e.status, s.status, _pview(sp) if sp else None, ln.demo,
            )
        )  # fmt: skip
    return sorted(out, key=lambda v: v.matric_number)


async def students(
    session: AsyncSession, programme_id: uuid.UUID | None = None
) -> list[StudentView]:
    q = select(NacoeStudent)
    if programme_id:
        q = q.join(NacoeIntake, NacoeIntake.id == NacoeStudent.intake_id).where(
            NacoeIntake.programme_id == programme_id
        )
    return await _stviews(session, list((await session.execute(q)).scalars()))


async def set_student_status(
    session: AsyncSession, student_id: uuid.UUID, status: str, reason: str
) -> StudentView:
    """A student withdraws or graduates: their enrolment at the College ends with it."""
    s = (
        await session.execute(select(NacoeStudent).where(NacoeStudent.id == student_id))
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("student not found at your level")
    _one_of(status, ("withdrawn", "graduated"), "status")
    if s.status != "admitted":
        raise Conflict(f"the student has already {s.status}")
    await lrn.end_enrolment(session, s.enrolment_id, status=status, reason=reason)
    s.status = status
    await session.flush()
    await _event(session, "intake", s.intake_id, status, s.scope_node_id, s.matric_number)
    return (await _stviews(session, [s]))[0]
