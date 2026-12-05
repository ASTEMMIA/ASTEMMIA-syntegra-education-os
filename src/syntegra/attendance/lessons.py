"""Lesson-by-lesson registers (CEDA §5, ADR-035).

A subject teacher takes a register at each lesson: the subject (an offering), the day and the
period (1 to 12). Everyone taking the subject that day is marked, as at the class register
(present, late, absent, excused with a reason). The rules on days follow the class register: a
school day of the subject's term, up to ``LATE_DAYS`` late, corrections after the day need
``attendance:amend`` and a reason and are kept as evidential corrections.

A learner present at the class register that day and absent from a lesson is a **missed lesson**:
the class teacher is told at once.

**What was taught, and by whom (ADR-037).** Where the subject has a scheme of work for the term,
the register names the topic taught, from that scheme. Anyone other than the subject's assigned
teacher (the class teacher, the head, a colleague) who takes the lesson gives the reason (cover);
the head sees both on the curriculum oversight.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import scheme
from syntegra.academic.models import AcademicPeriod, ClassGroup, Offering, SchemeTopic, Subject
from syntegra.assessment import api as assessment
from syntegra.attendance import absence
from syntegra.attendance import api as att
from syntegra.attendance.models import (
    LEARNER_STATUSES,
    LearnerMark,
    LessonCorrection,
    LessonMark,
    LessonRegister,
    Register,
)
from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.mdm.models import Person

BYPASS = att.BYPASS
MAX_PERIOD = 12


@dataclass(frozen=True, slots=True)
class LessonMarkView:
    learner_id: uuid.UUID
    name: str
    status: str | None
    reason: str | None
    at_registration: str | None  # the learner's class-register mark that day, if taken
    request: str | None  # "Illness (approved)"
    demo: bool


@dataclass(frozen=True, slots=True)
class LessonView:
    offering_id: uuid.UUID
    subject: str
    class_name: str
    on_date: date
    period_no: int
    taken: bool
    taken_at: datetime | None
    closed_reason: str | None
    marks: list[LessonMarkView]
    counts: dict[str, int]
    topic_id: uuid.UUID | None  # ADR-037: the topic of the scheme of work taught
    topic: str | None
    cover_reason: str | None
    assigned: bool  # whether the signed-in user is the subject's assigned teacher
    week_now: int | None
    scheme: list[scheme.TopicView]  # the topics of the term, for choosing what was taught


async def _offering(session: AsyncSession, offering_id: uuid.UUID) -> tuple[Offering, str, str]:
    o = (
        await session.execute(select(Offering).where(Offering.id == offering_id))
    ).scalar_one_or_none()
    if o is None:
        raise NotFound("subject not found in your scope")
    subject = (
        await session.execute(
            select(Subject.name).where(Subject.id == o.subject_id).execution_options(**BYPASS)
        )
    ).scalar_one()
    label = o.year_code
    if o.class_group_id:
        label = (
            await session.execute(
                select(ClassGroup.name)
                .where(ClassGroup.id == o.class_group_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    return o, subject, label


async def _day(
    session: AsyncSession, o: Offering, on: date
) -> tuple[str | None, AcademicPeriod | None]:
    """(why there is no lesson, the term): weekends, outside the term, closures."""
    if on.weekday() >= 5:
        return "it is a weekend", None
    period = (
        await session.execute(
            select(AcademicPeriod)
            .where(AcademicPeriod.id == o.period_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    if period.kind == "session":
        term = await att.term_on(session, period.id, on)
    else:  # a course runs in its own semester
        term = period if period.starts_on <= on <= period.ends_on else None
    if term is None:
        return "it is not in a term of the subject", None
    why = await att.closure_on(session, o.scope_node_id, on)
    if why:
        return f"the school is closed ({why})", term
    return None, term


async def members(
    session: AsyncSession, o: Offering, on: date, term: AcademicPeriod | None
) -> list[tuple[uuid.UUID, uuid.UUID, Person]]:
    """(learner, enrolment, person) of everyone taking the subject on the day."""
    if o.class_group_id is not None and o.kind == "core":
        return await att.members_on(session, o.class_group_id, on)
    if term is None:
        return []
    return await assessment.takers(session, o, term)


async def my_staff(session: AsyncSession) -> list[uuid.UUID]:
    """The signed-in user's staff records."""
    from syntegra.academic import api as acad
    from syntegra.iam import api as iam

    person = await iam.person_of_user(session, current_context().user_id)
    return await acad.staff_of_person(session, person) if person else []


async def _class_marks(
    session: AsyncSession, learner_ids: set[uuid.UUID], on: date
) -> dict[uuid.UUID, str]:
    """Each learner's class-register mark that day (the afternoon's if both were taken)."""
    if not learner_ids:
        return {}
    rows = await session.execute(
        select(LearnerMark.learner_id, LearnerMark.status, Register.session)
        .join(Register, Register.id == LearnerMark.register_id)
        .where(LearnerMark.learner_id.in_(learner_ids), Register.on_date == on)
        .order_by(Register.session)
        .execution_options(**BYPASS)
    )
    out: dict[uuid.UUID, str] = {}
    for lid, status, _s in rows.all():
        out[lid] = status
    return out


async def _register(
    session: AsyncSession, o: Offering, on: date, period_no: int
) -> LessonRegister | None:
    return (
        await session.execute(
            select(LessonRegister)
            .where(
                LessonRegister.offering_id == o.id,
                LessonRegister.on_date == on,
                LessonRegister.period_no == period_no,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


def _check_period(period_no: int) -> None:
    if not 1 <= period_no <= MAX_PERIOD:
        raise ValidationFailed(f"the period is 1 to {MAX_PERIOD}")


async def get_lesson(
    session: AsyncSession, offering_id: uuid.UUID, on: date, period_no: int
) -> LessonView:
    """A lesson's register: the marks if taken, the list of learners if not."""
    from syntegra.mdm.api import is_demo

    _check_period(period_no)
    o, subject, label = await _offering(session, offering_id)
    why, term = await _day(session, o, on)
    reg = await _register(session, o, on, period_no)
    marks: dict[uuid.UUID, LessonMark] = {}
    if reg:
        for m in (
            await session.execute(
                select(LessonMark)
                .where(LessonMark.lesson_register_id == reg.id)
                .execution_options(**BYPASS)
            )
        ).scalars():
            marks[m.learner_id] = m
    people = await members(session, o, on, term)
    ids = {lid for lid, _, _ in people}
    at_reg = await _class_marks(session, ids, on)
    requests = await absence.covering(session, ids, on)
    views = []
    for lid, _eid, p in people:
        mk = marks.get(lid)
        views.append(
            LessonMarkView(
                lid,
                att._name(p),
                mk.status if mk else None,
                mk.reason if mk else None,
                at_reg.get(lid),
                absence.note_for(requests.get(lid)),
                is_demo(p.source_system),
            )
        )
    counts = {s: sum(1 for v in views if v.status == s) for s in LEARNER_STATUSES}
    sch = await scheme.offering_scheme(session, o, term, on) if term else None
    topic = None
    if reg and reg.topic_id:
        topic = (
            await session.execute(
                select(SchemeTopic.title)
                .where(SchemeTopic.id == reg.topic_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    return LessonView(
        o.id,
        subject,
        label,
        on,
        period_no,
        reg is not None,
        reg.taken_at if reg else None,
        why,
        views,
        counts,
        reg.topic_id if reg else None,
        topic,
        reg.cover_reason if reg else None,
        await assessment.teaches(session, await my_staff(session), o.id),
        sch.week_now if sch else None,
        sch.topics if sch else [],
    )


async def take_lesson(
    session: AsyncSession,
    offering_id: uuid.UUID,
    on: date,
    period_no: int,
    marks: list[att.MarkIn],
    *,
    may_amend: bool = False,
    amend_reason: str | None = None,
    topic_id: uuid.UUID | None = None,
    cover_reason: str | None = None,
) -> LessonView:
    """Take (or retake on the day) a lesson's register. Everyone taking the subject is marked;
    the topic taught is named from the scheme of work, and cover is explained (ADR-037)."""
    from syntegra.notifications import api as ntf

    ctx = current_context()
    _check_period(period_no)
    now = att.local_now().date()
    if on > now:
        raise ValidationFailed("a register cannot be taken for a day that has not come")
    o, subject, _label = await _offering(session, offering_id)
    why, term = await _day(session, o, on)
    if why or term is None:
        raise ValidationFailed(f"no lesson on {on:%a %d %b %Y}: {why}")
    people = await members(session, o, on, term)
    if not people:
        raise ValidationFailed("nobody takes this subject on that day")
    given = {m.learner_id: m for m in marks}
    if set(given) - {lid for lid, _, _ in people}:
        raise ValidationFailed(
            f"{len(set(given) - {lid for lid, _, _ in people})} of the learners marked do not take"
            " this subject"
        )
    missing = [att._name(p) for lid, _, p in people if lid not in given]
    if missing:
        raise ValidationFailed(
            f"mark every learner: {len(missing)} not marked ({', '.join(missing[:5])}"
            + ("…" if len(missing) > 5 else "")
            + ")"
        )
    for mi in marks:
        if mi.status not in LEARNER_STATUSES:
            raise ValidationFailed(f"status is one of {', '.join(LEARNER_STATUSES)}")
        if mi.status == "excused" and not (mi.reason or "").strip():
            raise ValidationFailed("an excused absence needs a reason (sick, bereavement, …)")
    approved = {
        lid: r
        for lid, r in (await absence.covering(session, set(given), on)).items()
        if r.status == "approved"
    }
    wanted: dict[uuid.UUID, tuple[str, str | None]] = {}
    for lid, g in given.items():
        if g.status == "absent" and lid in approved:
            wanted[lid] = ("excused", absence.excuse_reason(approved[lid]))
        else:
            wanted[lid] = (g.status, (g.reason or "").strip()[:200] or None)
    reg = await _register(session, o, on, period_no)
    past = on < now
    if reg is None or not past:  # what was taught, and by whom, is set when the lesson is taken
        sch = await scheme.offering_scheme(session, o, term, on)
        if sch.topics and topic_id is None:
            raise ValidationFailed(
                "say which topic of the scheme of work was taught",
                next_action="Choose it from the topics of this term.",
            )
        if topic_id is not None and topic_id not in {t.id for t in sch.topics}:
            raise ValidationFailed("that topic is not in this subject's scheme of work this term")
        cover = " ".join((cover_reason or "").split())[:200] or None
        if await assessment.teaches(session, await my_staff(session), o.id):
            cover = None
        elif cover is None or len(cover) < 5:
            raise ValidationFailed(
                "you are not this subject's teacher: say why you are taking the lesson",
                next_action="For example: covering for Mrs Okeke, who is on leave.",
            )
    if reg is None:
        if (now - on).days > att.LATE_DAYS and not may_amend:
            raise Forbidden(
                f"registers can be taken up to {att.LATE_DAYS} days late",
                next_action="Ask the head teacher to record it.",
            )
        reg = LessonRegister(
            tenant_id=o.tenant_id,
            scope_node_id=o.scope_node_id,
            institution_id=o.institution_id,
            offering_id=o.id,
            term_id=term.id,
            on_date=on,
            period_no=period_no,
            taken_by=ctx.user_id,
            topic_id=topic_id,
            cover_reason=cover,
        )
        session.add(reg)
        await session.flush()
        existing: dict[uuid.UUID, LessonMark] = {}
    else:
        existing = {
            m.learner_id: m
            for m in (
                await session.execute(
                    select(LessonMark)
                    .where(LessonMark.lesson_register_id == reg.id)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        }
    changed = [
        lid for lid, m in existing.items() if lid in wanted and wanted[lid] != (m.status, m.reason)
    ]
    why_amend = " ".join((amend_reason or "").split())
    if past and changed:
        if not may_amend:
            raise Forbidden(
                "a register cannot be changed after the day",
                next_action="Ask the head teacher to correct it, with the reason.",
            )
        if len(why_amend) < 5:
            raise ValidationFailed("say why the register is being corrected")
    newly_absent: dict[uuid.UUID, Person] = {}
    for lid, eid, p in people:
        status, reason = wanted[lid]
        cur = existing.get(lid)
        if cur is None:
            session.add(
                LessonMark(
                    tenant_id=o.tenant_id,
                    scope_node_id=o.scope_node_id,
                    lesson_register_id=reg.id,
                    learner_id=lid,
                    enrolment_id=eid,
                    status=status,
                    reason=reason,
                )
            )
            if status == "absent":
                newly_absent[lid] = p
        elif (cur.status, cur.reason) != (status, reason):
            if past and cur.status != status:
                session.add(
                    LessonCorrection(
                        tenant_id=o.tenant_id,
                        mark_id=cur.id,
                        old_status=cur.status,
                        new_status=status,
                        reason=why_amend[:200],
                        by_user=ctx.user_id,
                    )
                )
            if status == "absent" and cur.status != "absent":
                newly_absent[lid] = p
            cur.status, cur.reason = status, reason
    if not past:
        reg.taken_by, reg.taken_at = ctx.user_id, utcnow()
        reg.topic_id, reg.cover_reason = topic_id, cover
    await session.flush()
    if on == now and newly_absent:
        at_reg = await _class_marks(session, set(newly_absent), on)
        missed = {
            lid: p for lid, p in newly_absent.items() if at_reg.get(lid) in ("present", "late")
        }
        by_teacher: dict[uuid.UUID, list[str]] = defaultdict(list)
        for lid, p in missed.items():
            c = await absence.class_on(session, lid, on)
            if c is None:  # pragma: no cover - present at a class register means in a class
                continue
            for u in await absence.staff_users(
                session, (c.class_teacher_staff_id, c.assistant_staff_id)
            ):
                by_teacher[u].append(f"{p.given_name} {p.family_name}")
        for user, names in by_teacher.items():
            await ntf.notify(
                session,
                {user},
                category="attendance",
                title=(
                    f"{names[0]} missed {subject}, period {period_no}"
                    if len(names) == 1
                    else f"{len(names)} learners missed {subject}, period {period_no}"
                ),
                body="Present at registration today, absent from the lesson: "
                + ", ".join(names)
                + ".",
                link="/attendance",
                source=("lesson_register", reg.id),
            )
    return await get_lesson(session, o.id, on, period_no)


@dataclass(frozen=True, slots=True)
class LessonSlot:
    offering_id: uuid.UUID
    subject: str
    class_name: str
    periods_taken: list[int]


async def my_lessons(
    session: AsyncSession, staff_ids: list[uuid.UUID], on: date
) -> list[LessonSlot]:
    """The subjects a teacher teaches, and which periods' registers are taken on a day."""
    taught = await assessment.taught_by(session, staff_ids)
    if not taught:
        return []
    taken: dict[uuid.UUID, list[int]] = defaultdict(list)
    for oid, n in (
        await session.execute(
            select(LessonRegister.offering_id, LessonRegister.period_no)
            .where(
                LessonRegister.offering_id.in_({t.offering_id for t in taught}),
                LessonRegister.on_date == on,
            )
            .order_by(LessonRegister.period_no)
            .execution_options(**BYPASS)
        )
    ).all():
        taken[oid].append(n)
    return [
        LessonSlot(
            t.offering_id, t.subject, t.class_name or t.year_code, taken.get(t.offering_id, [])
        )
        for t in taught
    ]


@dataclass(frozen=True, slots=True)
class LessonLine:
    on_date: date
    period_no: int
    subject: str
    status: str
    reason: str | None


async def learner_lessons(
    session: AsyncSession, learner_id: uuid.UUID, start: date, end: date
) -> list[LessonLine]:
    """A learner's lesson marks between two days, newest first."""
    rows = await session.execute(
        select(LessonRegister.on_date, LessonRegister.period_no, Subject.name, LessonMark)
        .join(LessonRegister, LessonRegister.id == LessonMark.lesson_register_id)
        .join(Offering, Offering.id == LessonRegister.offering_id)
        .join(Subject, Subject.id == Offering.subject_id)
        .where(
            LessonMark.learner_id == learner_id,
            LessonRegister.on_date >= start,
            LessonRegister.on_date <= end,
        )
        .order_by(LessonRegister.on_date.desc(), LessonRegister.period_no)
        .execution_options(**BYPASS)
    )
    return [LessonLine(d, n, s, m.status, m.reason) for d, n, s, m in rows.all()]
