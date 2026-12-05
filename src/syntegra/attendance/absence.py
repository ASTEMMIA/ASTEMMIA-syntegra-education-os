"""Absence requests and absence alerts (CEDA §5, ADR-035).

* **Requests.** A parent with parental responsibility asks for a child to be absent (from one day
  up to ``MAX_DAYS``), saying why. The class teacher, or anyone who may correct registers, approves
  or declines it (declining needs a reason). The parent may withdraw it until it starts.
* **Approved means excused.** An absence covered by an approved request is recorded as excused,
  with the request's reason, when the register is taken; registers already taken are corrected
  when it is approved (after the day, as an evidential correction).
* **Alerts.** When a learner is marked absent at a register taken on the day itself and nothing
  excuses it, the parents are told once that day: guardians with an account by notification
  (their own channels: app, push, text), and, if none of them has an account, the main contact by
  text message. A school (or the State) can turn alerts off with ``attendance.absence_alerts``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.models import ClassGroup
from syntegra.attendance.models import (
    ABSENCE_CATEGORIES,
    AbsenceAlert,
    AbsenceRequest,
    AttendanceCorrection,
    LearnerMark,
    LessonCorrection,
    LessonMark,
    LessonRegister,
    Register,
)
from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.hr.models import Staff
from syntegra.iam.models import AppUser
from syntegra.institutions.models import Institution
from syntegra.learners.models import ClassMembership, Learner, LearnerGuardian
from syntegra.mdm.models import Person, PersonContact
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.platform.sms import normalise_phone, queue_sms

BYPASS = {PLATFORM_BYPASS: True}
MAX_DAYS = 30  # longest request, in calendar days
AHEAD_DAYS = 90  # how far ahead a request may start
BACK_DAYS = 7  # a request for a day already past (a sick child): up to a week back
ALERT_SETTING = "attendance.absence_alerts"
CATEGORY_LABEL = {
    "illness": "Illness",
    "medical_appointment": "Medical appointment",
    "bereavement": "Bereavement",
    "religious_observance": "Religious observance",
    "family": "Family reasons",
    "other": "Other",
}
assert set(CATEGORY_LABEL) == set(ABSENCE_CATEGORIES)


def _today() -> date:
    from syntegra.attendance import api as att

    return att.local_now().date()


# --------------------------------------------------------------------------- lookups


async def class_on(session: AsyncSession, learner_id: uuid.UUID, on: date) -> ClassGroup | None:
    """The class a learner sits in on a day."""
    return (
        await session.execute(
            select(ClassGroup)
            .join(ClassMembership, ClassMembership.class_group_id == ClassGroup.id)
            .where(
                ClassMembership.learner_id == learner_id,
                ClassMembership.valid_from <= on,
                (ClassMembership.valid_to.is_(None)) | (ClassMembership.valid_to >= on),
            )
            .order_by(ClassMembership.valid_from.desc())
            .limit(1)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def covering(
    session: AsyncSession, learner_ids: Iterable[uuid.UUID], on: date
) -> dict[uuid.UUID, AbsenceRequest]:
    """The live request (approved before requested) covering each learner on a day."""
    ids = set(learner_ids)
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(AbsenceRequest)
            .where(
                AbsenceRequest.learner_id.in_(ids),
                AbsenceRequest.from_date <= on,
                AbsenceRequest.to_date >= on,
                AbsenceRequest.status.in_(("requested", "approved")),
            )
            .execution_options(**BYPASS)
        )
    ).scalars()
    out: dict[uuid.UUID, AbsenceRequest] = {}
    for r in rows:
        if r.learner_id not in out or r.status == "approved":
            out[r.learner_id] = r
    return out


def note_for(r: AbsenceRequest | None) -> str | None:
    """How a register shows a request: "Illness (approved)", "Bereavement (requested)"."""
    return f"{CATEGORY_LABEL[r.category]} ({r.status})" if r else None


def excuse_reason(r: AbsenceRequest) -> str:
    return f"{CATEGORY_LABEL[r.category]} (absence request approved)"


async def staff_users(
    session: AsyncSession, staff_ids: Iterable[uuid.UUID | None]
) -> set[uuid.UUID]:
    """The active accounts of these members of staff."""
    ids = {s for s in staff_ids if s}
    if not ids:
        return set()
    rows = await session.execute(
        select(AppUser.id)
        .join(Staff, Staff.person_id == AppUser.person_id)
        .where(Staff.id.in_(ids), AppUser.status == "active")
        .execution_options(**BYPASS)
    )
    return set(rows.scalars())


async def _names(session: AsyncSession, user_ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {u for u in user_ids if u}
    if not ids:
        return {}
    rows = await session.execute(
        select(AppUser.id, AppUser.display_name, AppUser.login)
        .where(AppUser.id.in_(ids))
        .execution_options(**BYPASS)
    )
    return {i: (d or login) for i, d, login in rows.all()}


# --------------------------------------------------------------------------- requests


@dataclass(frozen=True, slots=True)
class RequestView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    class_id: uuid.UUID
    class_name: str
    from_date: date
    to_date: date
    days: int  # school days are worked out by the registers; this is calendar days
    category: str
    category_label: str
    note: str | None
    status: str
    requested_by: str
    requested_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    mine: bool


async def _views(session: AsyncSession, rows: list[AbsenceRequest]) -> list[RequestView]:
    if not rows:
        return []
    ctx = current_context()
    learners = {
        lid: p
        for lid, p in (
            await session.execute(
                select(Learner.id, Person)
                .join(Person, Person.id == Learner.person_id)
                .where(Learner.id.in_({r.learner_id for r in rows}))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    classes = {
        c.id: c.name
        for c in (
            await session.execute(
                select(ClassGroup)
                .where(ClassGroup.id.in_({r.class_group_id for r in rows}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    who: set[uuid.UUID | None] = set()
    for r in rows:
        who |= {r.requested_by, r.decided_by}
    names = await _names(session, who)
    out = []
    for r in rows:
        p = learners[r.learner_id]
        out.append(
            RequestView(
                r.id,
                r.learner_id,
                f"{p.given_name} {p.family_name}",
                r.class_group_id,
                classes[r.class_group_id],
                r.from_date,
                r.to_date,
                (r.to_date - r.from_date).days + 1,
                r.category,
                CATEGORY_LABEL[r.category],
                r.note,
                r.status,
                names.get(r.requested_by, "a parent"),
                r.created_at,
                names.get(r.decided_by) if r.decided_by else None,
                r.decided_at,
                r.decision_note,
                r.requested_by == ctx.user_id,
            )
        )
    return out


async def _get(session: AsyncSession, request_id: uuid.UUID) -> AbsenceRequest:
    r = (
        await session.execute(
            select(AbsenceRequest)
            .where(AbsenceRequest.id == request_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None or r.tenant_id != current_context().tenant_id:
        raise NotFound("absence request not found")
    return r


async def request_absence(
    session: AsyncSession,
    learner_id: uuid.UUID,
    from_date: date,
    to_date: date,
    category: str,
    note: str | None,
    *,
    children: set[uuid.UUID],
) -> RequestView:
    """A parent asks for their child to be absent. ``children``: whom the caller is a parent of."""
    from syntegra.notifications import api as ntf

    ctx = current_context()
    if learner_id not in children:
        raise NotFound("learner not found")
    if category not in ABSENCE_CATEGORIES:
        raise ValidationFailed(f"the reason is one of {', '.join(ABSENCE_CATEGORIES)}")
    text = " ".join((note or "").split())[:500] or None
    if category == "other" and (not text or len(text) < 3):
        raise ValidationFailed("say what the absence is for")
    if to_date < from_date:
        raise ValidationFailed("the last day is before the first")
    if (to_date - from_date).days + 1 > MAX_DAYS:
        raise ValidationFailed(f"a request covers at most {MAX_DAYS} days; ask the school")
    today = _today()
    if from_date < today - timedelta(days=BACK_DAYS):
        raise ValidationFailed(f"a request can go back at most {BACK_DAYS} days")
    if from_date > today + timedelta(days=AHEAD_DAYS):
        raise ValidationFailed(f"a request can start at most {AHEAD_DAYS} days ahead")
    c = await class_on(session, learner_id, max(from_date, today)) or await class_on(
        session, learner_id, from_date
    )
    if c is None:
        raise ValidationFailed("your child is not in a class on those days")
    clash = (
        await session.execute(
            select(AbsenceRequest.id)
            .where(
                AbsenceRequest.learner_id == learner_id,
                AbsenceRequest.status.in_(("requested", "approved")),
                AbsenceRequest.from_date <= to_date,
                AbsenceRequest.to_date >= from_date,
            )
            .execution_options(**BYPASS)
        )
    ).first()
    if clash:
        raise Conflict("there is already a request covering some of those days")
    r = AbsenceRequest(
        tenant_id=ctx.tenant_id,
        scope_node_id=c.scope_node_id,
        learner_id=learner_id,
        class_group_id=c.id,
        from_date=from_date,
        to_date=to_date,
        category=category,
        note=text,
        requested_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    [v] = await _views(session, [r])
    teachers = await staff_users(session, (c.class_teacher_staff_id, c.assistant_staff_id))
    when = (
        f"{from_date:%a %d %b}"
        if from_date == to_date
        else f"{from_date:%a %d %b} to {to_date:%a %d %b}"
    )
    await ntf.notify(
        session,
        teachers,
        category="attendance",
        title=f"Absence request for {v.learner_name}",
        body=f"{CATEGORY_LABEL[category]}, {when}. Approve or decline it.",
        link="/absence-requests",
        source=("absence_request", r.id),
    )
    return v


async def withdraw(
    session: AsyncSession, request_id: uuid.UUID, *, children: set[uuid.UUID]
) -> RequestView:
    r = await _get(session, request_id)
    if r.learner_id not in children:
        raise NotFound("absence request not found")
    if r.status not in ("requested", "approved"):
        raise Conflict(f"the request is already {r.status}")
    if r.status == "approved" and r.from_date <= _today():
        raise Conflict(
            "the absence has started; it cannot be withdrawn",
            next_action="Tell the school if your child is coming back early.",
        )
    r.status = "withdrawn"
    await session.flush()
    [v] = await _views(session, [r])
    return v


async def excuse_taken(session: AsyncSession, r: AbsenceRequest) -> int:
    """Turn absences already recorded on the request's days into excused ones."""
    ctx = current_context()
    today = _today()
    reason = excuse_reason(r)
    n = 0
    for m, on in (
        await session.execute(
            select(LearnerMark, Register.on_date)
            .join(Register, Register.id == LearnerMark.register_id)
            .where(
                LearnerMark.learner_id == r.learner_id,
                LearnerMark.status == "absent",
                Register.on_date >= r.from_date,
                Register.on_date <= r.to_date,
            )
            .execution_options(**BYPASS)
        )
    ).all():
        if on < today:
            session.add(
                AttendanceCorrection(
                    tenant_id=ctx.tenant_id,
                    mark_id=m.id,
                    old_status="absent",
                    new_status="excused",
                    reason="absence request approved",
                    by_user=ctx.user_id,
                )
            )
        m.status, m.reason = "excused", reason
        n += 1
    for lm, on in (
        await session.execute(
            select(LessonMark, LessonRegister.on_date)
            .join(LessonRegister, LessonRegister.id == LessonMark.lesson_register_id)
            .where(
                LessonMark.learner_id == r.learner_id,
                LessonMark.status == "absent",
                LessonRegister.on_date >= r.from_date,
                LessonRegister.on_date <= r.to_date,
            )
            .execution_options(**BYPASS)
        )
    ).all():
        if on < today:
            session.add(
                LessonCorrection(
                    tenant_id=ctx.tenant_id,
                    mark_id=lm.id,
                    old_status="absent",
                    new_status="excused",
                    reason="absence request approved",
                    by_user=ctx.user_id,
                )
            )
        lm.status, lm.reason = "excused", reason
        n += 1
    await session.flush()
    return n


async def decide(
    session: AsyncSession,
    request_id: uuid.UUID,
    approve: bool,
    note: str | None,
    *,
    any_class: bool,
    staff_ids: list[uuid.UUID],
) -> RequestView:
    """The class teacher (or, with ``any_class``, the head) approves or declines a request."""
    from syntegra.notifications import api as ntf

    ctx = current_context()
    r = await _get(session, request_id)
    c = (
        await session.execute(select(ClassGroup).where(ClassGroup.id == r.class_group_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("absence request not found")
    if not any_class and not ({c.class_teacher_staff_id, c.assistant_staff_id} & set(staff_ids)):
        raise Forbidden("the class teacher or the head decides this request")
    if r.status != "requested":
        raise Conflict(f"the request is already {r.status}")
    why = " ".join((note or "").split())[:500] or None
    if not approve and (not why or len(why) < 3):
        raise ValidationFailed("say why the request is declined")
    r.status = "approved" if approve else "declined"
    r.decided_by, r.decided_at, r.decision_note = ctx.user_id, utcnow(), why
    await session.flush()
    if approve:
        await excuse_taken(session, r)
    [v] = await _views(session, [r])
    await ntf.notify(
        session,
        {r.requested_by},
        category="attendance",
        title=f"Absence request {r.status}",
        body=f"{v.learner_name}: {v.category_label}"
        + (f" ({why})" if why and not approve else "")
        + ".",
        link="/children",
        source=("absence_request", r.id),
    )
    return v


async def for_parent(session: AsyncSession, children: set[uuid.UUID]) -> list[RequestView]:
    if not children:
        return []
    rows = (
        await session.execute(
            select(AbsenceRequest)
            .where(AbsenceRequest.learner_id.in_(children))
            .order_by(AbsenceRequest.from_date.desc(), AbsenceRequest.created_at.desc())
            .limit(100)
            .execution_options(**BYPASS)
        )
    ).scalars()
    return await _views(session, list(rows))


async def for_staff(
    session: AsyncSession, class_ids: set[uuid.UUID] | None, status: str | None
) -> list[RequestView]:
    """Requests in the caller's scope; ``class_ids`` narrows them to a teacher's classes."""
    stmt = select(AbsenceRequest)
    if class_ids is not None:
        if not class_ids:
            return []
        stmt = stmt.where(AbsenceRequest.class_group_id.in_(class_ids))
    if status:
        stmt = stmt.where(AbsenceRequest.status == status)
    rows = (
        await session.execute(
            stmt.order_by(AbsenceRequest.from_date.desc(), AbsenceRequest.created_at.desc()).limit(
                200
            )
        )
    ).scalars()
    return await _views(session, list(rows))


async def class_teacher_of(session: AsyncSession, staff_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Classes where these members of staff are the class teacher or the assistant."""
    if not staff_ids:
        return set()
    rows = await session.execute(
        select(ClassGroup.id)
        .where(
            (ClassGroup.class_teacher_staff_id.in_(staff_ids))
            | (ClassGroup.assistant_staff_id.in_(staff_ids))
        )
        .execution_options(**BYPASS)
    )
    return set(rows.scalars())


# --------------------------------------------------------------------------- alerts


async def alerts_on(session: AsyncSession, scope_id: uuid.UUID) -> bool:
    v = await governance.resolve_config(session, scope_id, ALERT_SETTING)
    return not (v is False or (isinstance(v, str) and v.lower() in ("off", "false", "no")))


async def _main_contacts(
    session: AsyncSession, learner_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """For learners none of whose guardians has an account: the main contact's mobile number."""
    tenant = current_context().tenant_id
    rows = (
        await session.execute(
            select(LearnerGuardian)
            .where(
                LearnerGuardian.learner_id.in_(learner_ids),
                LearnerGuardian.parental_responsibility.is_(True),
                LearnerGuardian.court_order_flag.is_(False),
                LearnerGuardian.valid_to.is_(None),
            )
            .order_by(LearnerGuardian.contact_priority)
            .execution_options(**BYPASS)
        )
    ).scalars()
    first: dict[uuid.UUID, uuid.UUID] = {}
    for g in rows:
        first.setdefault(g.learner_id, g.guardian_person_id)
    if not first:
        return {}
    phones: dict[uuid.UUID, str] = {}
    for person, value in (
        await session.execute(
            select(PersonContact.person_id, PersonContact.value)
            .where(
                PersonContact.tenant_id == tenant,
                PersonContact.person_id.in_(set(first.values())),
                PersonContact.kind == "phone",
                PersonContact.valid_to.is_(None),
            )
            .order_by(PersonContact.is_primary.desc(), PersonContact.created_at)
            .execution_options(**BYPASS)
        )
    ).all():
        e164 = normalise_phone(value)
        if e164:
            phones.setdefault(person, e164)
    return {lid: phones[p] for lid, p in first.items() if p in phones}


async def alert_absences(
    session: AsyncSession, reg: Register, absent: dict[uuid.UUID, Person]
) -> list[AbsenceAlert]:
    """Tell the parents of learners marked absent at a register taken today (once a day each)."""
    from syntegra.notifications import api as ntf

    if not absent or reg.on_date != _today() or not await alerts_on(session, reg.scope_node_id):
        return []
    done = set(
        (
            await session.execute(
                select(AbsenceAlert.learner_id)
                .where(
                    AbsenceAlert.learner_id.in_(set(absent)), AbsenceAlert.on_date == reg.on_date
                )
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    todo = {lid: p for lid, p in absent.items() if lid not in done}
    if not todo:
        return []
    school = (
        await session.execute(
            select(Institution.name)
            .where(Institution.id == reg.institution_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    when = "morning" if reg.session == "am" else "afternoon"
    guardians = await ntf.guardian_users(session, set(todo))
    texts = await _main_contacts(session, {lid for lid in todo if not guardians.get(lid)})
    made = []
    for lid, p in todo.items():
        users = guardians.get(lid, set())
        alert = AbsenceAlert(
            tenant_id=reg.tenant_id,
            scope_node_id=reg.scope_node_id,
            learner_id=lid,
            register_id=reg.id,
            on_date=reg.on_date,
            in_app=len(users),
            texts=0,
        )
        session.add(alert)
        await session.flush()
        if users:
            await ntf.notify(
                session,
                users,
                category="attendance",
                title=f"{p.given_name} is absent from school today",
                body=f"{p.given_name} was marked absent at the {when} register at {school}. "
                "If you did not expect this, please contact the school.",
                link="/children",
                source=("absence_alert", alert.id),
            )
        elif lid in texts:
            queue_sms(
                session,
                tenant_id=reg.tenant_id,
                purpose="absence_alert",
                to=texts[lid],
                text=f"{p.given_name} was marked absent at the {when} register at {school} today, "
                f"{reg.on_date:%d %b}. If you did not expect this, please contact the school.",
                ref=str(alert.id),
            )
            alert.texts = 1
        made.append(alert)
    await session.flush()
    return made
