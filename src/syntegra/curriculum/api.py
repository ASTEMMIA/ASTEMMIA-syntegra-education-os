"""Lesson plans, the head's curriculum oversight and the term sign-off (CEDA §24, ADR-037).

**Lesson plans.** The subject's assigned teacher plans each topic of the scheme of work for the
class: objectives, activities, resources, how learning is checked. A plan is a draft until it is
submitted; the head (anyone with ``lesson_plan:approve`` at the school, other than its author)
approves it or returns it with a note. An approved plan is locked; reopening it needs a reason.
Every step is kept as an evidential event with a hash of what the plan said at the time.

**Oversight.** For each class's subject in a term the head sees who teaches it, whether the
curriculum lists it, the topics due by this week against those taught at lesson registers, lessons
taught without an approved plan, lessons with no topic, lessons covered by someone else and why,
and subjects with no register for a fortnight. Plans waiting for a decision and exam entries in
subjects the learner was not taught are listed too. Each problem is a **finding**; nothing is
hidden by a summary.

**Sign-off.** At the end of a term the head signs off teaching with a statement. The findings as
they stood are kept with it, so a later reader sees what the head saw. A term cannot be signed off
while plans wait for a decision.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import scheme
from syntegra.academic.models import (
    AcademicPeriod,
    ClassGroup,
    Offering,
    SchemeTopic,
    Subject,
    TeachingAssignment,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.curriculum.models import LessonPlan, LessonPlanEvent, TermReview
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
WAIT_DAYS = 3  # a plan waiting longer for a decision is a finding
QUIET_DAYS = 14  # a subject with no lesson register for this long is a finding
BEHIND = 2  # due topics not yet taught before a subject is behind
FLAG_LABELS = {
    "not_in_curriculum": "not in the class's curriculum",
    "no_scheme": "no scheme of work for the term",
    "no_teacher": "no teacher assigned",
    "behind": "behind the scheme of work",
    "skipped": "topics skipped",
    "unplanned": "lessons taught without an approved plan",
    "no_topic": "lessons with no topic recorded",
    "cover": "lessons taken by someone other than the teacher",
    "quiet": f"no lesson register for {QUIET_DAYS} days",
}


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class PlanEventView:
    action: str
    note: str | None
    by: str | None
    at: datetime
    content_sha256: str


@dataclass(frozen=True, slots=True)
class PlanView:
    id: uuid.UUID
    offering_id: uuid.UUID
    subject: str
    class_name: str
    topic_id: uuid.UUID
    topic: str
    outcomes: str | None
    term_id: uuid.UUID
    term_no: int
    week_no: int
    status: str
    objectives: str
    activities: str
    resources: str | None
    assessment: str | None
    author: str | None
    author_user_id: uuid.UUID | None
    submitted_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    events: list[PlanEventView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlanIn:
    objectives: str
    activities: str
    resources: str | None = None
    assessment: str | None = None


@dataclass(frozen=True, slots=True)
class TopicPlan:
    topic: scheme.TopicView
    plan_id: uuid.UUID | None
    status: str | None  # None: not planned yet
    taught: int  # lessons taught on this topic


@dataclass(frozen=True, slots=True)
class TeacherSubject:
    offering_id: uuid.UUID
    subject: str
    class_name: str
    term_id: uuid.UUID
    term_name: str
    in_curriculum: bool
    week_now: int | None
    weeks: int
    topics: list[TopicPlan]


@dataclass(frozen=True, slots=True)
class CoverageRow:
    offering_id: uuid.UUID
    subject: str
    class_name: str
    teachers: list[str]
    in_curriculum: bool
    topics: int  # in the scheme for the term
    due: int  # of those, due by this week
    taught: int  # topics of the scheme taught at a lesson register
    untaught_due: list[str]  # titles of due topics not yet taught (at most five)
    registers: int
    cover: int
    no_topic: int
    unplanned: int
    plans: dict[str, int]
    last_register: date | None
    flags: list[str]
    untaught: int = 0  # due topics not yet taught (all of them, for ADR-052)


@dataclass(frozen=True, slots=True)
class CoverLesson:
    offering_id: uuid.UUID
    subject: str
    class_name: str
    on_date: date
    period_no: int
    taken_by: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class WaitingPlan:
    id: uuid.UUID
    subject: str
    class_name: str
    topic: str
    author: str | None
    submitted_at: datetime | None
    days: int
    overdue: bool


@dataclass(frozen=True, slots=True)
class UntaughtEntry:
    learner_name: str
    exam: str
    subject: str
    reason: str
    by: str | None


@dataclass(frozen=True, slots=True)
class ReviewView:
    id: uuid.UUID
    statement: str
    findings: int
    by: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class Oversight:
    institution_id: uuid.UUID
    term_id: uuid.UUID
    term_name: str
    week_now: int | None
    weeks: int
    rows: list[CoverageRow]
    cover_lessons: list[CoverLesson]
    waiting: list[WaitingPlan]
    untaught_exams: list[UntaughtEntry]
    findings: int
    flag_labels: dict[str, str]
    reviews: list[ReviewView]


# --------------------------------------------------------------------------- helpers


async def _period(session: AsyncSession, period_id: uuid.UUID) -> AcademicPeriod:
    p = (
        await session.execute(
            select(AcademicPeriod)
            .where(
                AcademicPeriod.id == period_id,
                AcademicPeriod.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("term not found")
    return p


async def _offering(session: AsyncSession, offering_id: uuid.UUID) -> tuple[Offering, str, str]:
    o = (
        await session.execute(select(Offering).where(Offering.id == offering_id))
    ).scalar_one_or_none()
    if o is None:
        raise NotFound("subject not found in your scope")
    labels = await _labels(session, [o])
    return o, *labels[o.id]


async def _labels(
    session: AsyncSession, offerings: list[Offering]
) -> dict[uuid.UUID, tuple[str, str]]:
    """(subject, class) for each offering."""
    if not offerings:
        return {}
    subjects = dict(
        (
            await session.execute(
                select(Subject.id, Subject.name)
                .where(Subject.id.in_({o.subject_id for o in offerings}))
                .execution_options(**BYPASS)
            )
        ).all()
    )
    class_ids = {o.class_group_id for o in offerings if o.class_group_id}
    classes = (
        dict(
            (
                await session.execute(
                    select(ClassGroup.id, ClassGroup.name)
                    .where(ClassGroup.id.in_(class_ids))
                    .execution_options(**BYPASS)
                )
            ).all()
        )
        if class_ids
        else {}
    )
    return {
        o.id: (
            subjects[o.subject_id],
            classes.get(o.class_group_id, o.year_code) if o.class_group_id else o.year_code,
        )
        for o in offerings
    }


async def term_for_topic(session: AsyncSession, o: Offering, term_no: int) -> AcademicPeriod:
    """The term of the offering's session (or the offering's own semester) a topic is taught in."""
    period = await _period(session, o.period_id)
    if period.kind != "session":
        if period.seq != term_no:
            raise ValidationFailed("that topic is for another semester")
        return period
    term = (
        await session.execute(
            select(AcademicPeriod)
            .where(AcademicPeriod.parent_id == period.id, AcademicPeriod.seq == term_no)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if term is None:
        raise ValidationFailed(f"the session has no term {term_no} yet")
    return term


async def _names(session: AsyncSession, user_ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    from syntegra.iam import api as iam

    ids = [u for u in user_ids if u]
    return await iam.user_names(session, current_context().tenant_id, ids) if ids else {}


async def teachers(
    session: AsyncSession, offering_ids: list[uuid.UUID], start: date, end: date
) -> dict[uuid.UUID, list[str]]:
    """The names of the teachers assigned to each offering at any time between two days."""
    from syntegra.hr.models import Staff
    from syntegra.mdm.models import Person

    if not offering_ids:
        return {}
    rows = await session.execute(
        select(TeachingAssignment.offering_id, Person.given_name, Person.family_name)
        .join(Staff, Staff.id == TeachingAssignment.staff_id)
        .join(Person, Person.id == Staff.person_id)
        .where(
            TeachingAssignment.offering_id.in_(offering_ids),
            TeachingAssignment.valid_from <= end,
            (TeachingAssignment.valid_to.is_(None)) | (TeachingAssignment.valid_to >= start),
        )
        .order_by(Person.family_name)
        .execution_options(**BYPASS)
    )
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    for oid, given, family in rows.all():
        name = f"{given} {family}"
        if name not in out[oid]:
            out[oid].append(name)
    return out


def _digest(p: LessonPlan) -> str:
    content = {
        "topic_id": str(p.topic_id),
        "term_id": str(p.term_id),
        "status": p.status,
        "objectives": p.objectives,
        "activities": p.activities,
        "resources": p.resources,
        "assessment": p.assessment,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _event(p: LessonPlan, action: str, note: str | None = None) -> LessonPlanEvent:
    return LessonPlanEvent(
        tenant_id=p.tenant_id,
        plan_id=p.id,
        action=action,
        note=note,
        content_sha256=_digest(p),
        by_user=current_context().user_id,
    )


def _text(value: str | None, what: str, low: int, high: int) -> str:
    t = (value or "").strip()
    if not low <= len(t) <= high:
        raise ValidationFailed(f"{what}: {low} to {high:,} characters")
    return t


def _optional(value: str | None, what: str, high: int) -> str | None:
    t = (value or "").strip()
    if len(t) > high:
        raise ValidationFailed(f"{what}: at most {high:,} characters")
    return t or None


async def _plan_row(session: AsyncSession, plan_id: uuid.UUID) -> LessonPlan:
    p = (
        await session.execute(select(LessonPlan).where(LessonPlan.id == plan_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("lesson plan not found in your scope")
    return p


async def _views(session: AsyncSession, plans: list[LessonPlan], events: bool) -> list[PlanView]:
    if not plans:
        return []
    offerings = list(
        (
            await session.execute(
                select(Offering)
                .where(Offering.id.in_({p.offering_id for p in plans}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    labels = await _labels(session, offerings)
    topics = {
        t.id: t
        for t in (
            await session.execute(
                select(SchemeTopic)
                .where(SchemeTopic.id.in_({p.topic_id for p in plans}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    trail: dict[uuid.UUID, list[LessonPlanEvent]] = defaultdict(list)
    if events:
        for e in (
            await session.execute(
                select(LessonPlanEvent)
                .where(LessonPlanEvent.plan_id.in_([p.id for p in plans]))
                .order_by(LessonPlanEvent.at, LessonPlanEvent.id)
                .execution_options(**BYPASS)
            )
        ).scalars():
            trail[e.plan_id].append(e)
    names = await _names(
        session,
        {p.author_user_id for p in plans}
        | {p.decided_by for p in plans}
        | {e.by_user for es in trail.values() for e in es},
    )
    out = []
    for p in plans:
        t = topics[p.topic_id]
        subject, class_name = labels[p.offering_id]
        out.append(
            PlanView(
                p.id,
                p.offering_id,
                subject,
                class_name,
                t.id,
                t.title,
                t.outcomes,
                p.term_id,
                t.term_no,
                t.week_no,
                p.status,
                p.objectives,
                p.activities,
                p.resources,
                p.assessment,
                names.get(p.author_user_id) if p.author_user_id else None,
                p.author_user_id,
                p.submitted_at,
                names.get(p.decided_by) if p.decided_by else None,
                p.decided_at,
                p.decision_note,
                [
                    PlanEventView(
                        e.action,
                        e.note,
                        names.get(e.by_user) if e.by_user else None,
                        e.at,
                        e.content_sha256,
                    )
                    for e in trail[p.id]
                ],
            )
        )
    return out


async def get_plan(session: AsyncSession, plan_id: uuid.UUID) -> PlanView:
    [v] = await _views(session, [await _plan_row(session, plan_id)], events=True)
    return v


@dataclass(frozen=True, slots=True)
class LessonNote:
    """An approved lesson plan as learners and parents see it (ADR-039): what the lesson is
    about and what to bring or read. The teacher's activities and checks stay with staff."""

    plan_id: uuid.UUID
    offering_id: uuid.UUID
    subject: str
    topic: str
    outcomes: str | None
    term_no: int
    week_no: int
    objectives: str
    resources: str | None
    teacher: str | None
    approved_at: datetime | None


async def published_lessons(
    session: AsyncSession, offering_ids: list[uuid.UUID], term_id: uuid.UUID
) -> list[LessonNote]:
    """The approved plans of these subjects in a term, by week."""
    if not offering_ids:
        return []
    plans = list(
        (
            await session.execute(
                select(LessonPlan)
                .where(
                    LessonPlan.offering_id.in_(offering_ids),
                    LessonPlan.term_id == term_id,
                    LessonPlan.status == "approved",
                )
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    views = await _views(session, plans, events=False)
    notes = [
        LessonNote(
            v.id,
            v.offering_id,
            v.subject,
            v.topic,
            v.outcomes,
            v.term_no,
            v.week_no,
            v.objectives,
            v.resources,
            v.author,
            v.decided_at,
        )
        for v in views
    ]
    return sorted(notes, key=lambda n: (n.week_no, n.subject, n.topic))


# --------------------------------------------------------------------------- lesson plans


async def _must_teach(session: AsyncSession, staff_ids: list[uuid.UUID], o: Offering) -> None:
    from syntegra.assessment import api as assessment

    if not await assessment.teaches(session, staff_ids, o.id):
        raise Forbidden(
            "only the subject's assigned teacher plans its lessons",
            next_action="Ask the head to assign you to the subject.",
        )


async def plan_for(
    session: AsyncSession, offering_id: uuid.UUID, topic_id: uuid.UUID
) -> PlanView | None:
    """The class's plan for a topic, if one has been started."""
    o, _s, _c = await _offering(session, offering_id)
    t = await scheme.get_topic(session, topic_id)
    term = await term_for_topic(session, o, t.term_no)
    p = (
        await session.execute(
            select(LessonPlan).where(
                LessonPlan.offering_id == o.id,
                LessonPlan.topic_id == t.id,
                LessonPlan.term_id == term.id,
            )
        )
    ).scalar_one_or_none()
    return (await _views(session, [p], events=True))[0] if p else None


async def save_plan(
    session: AsyncSession,
    staff_ids: list[uuid.UUID],
    offering_id: uuid.UUID,
    topic_id: uuid.UUID,
    data: PlanIn,
) -> PlanView:
    """Write or rewrite the plan for a topic. A submitted or approved plan cannot be changed; a
    returned one goes back to draft."""
    o, _s, _c = await _offering(session, offering_id)
    await _must_teach(session, staff_ids, o)
    entry = await scheme.entry_for_offering(session, o)
    t = await scheme.get_topic(session, topic_id)
    if entry is None or t.entry_id != entry.id:
        raise ValidationFailed("that topic is not in this subject's scheme of work")
    term = await term_for_topic(session, o, t.term_no)
    objectives = _text(data.objectives, "the objectives", 10, 2000)
    activities = _text(data.activities, "the activities", 10, 4000)
    resources = _optional(data.resources, "the resources", 1000)
    check = _optional(data.assessment, "how learning is checked", 1000)
    p = (
        await session.execute(
            select(LessonPlan).where(
                LessonPlan.offering_id == o.id,
                LessonPlan.topic_id == t.id,
                LessonPlan.term_id == term.id,
            )
        )
    ).scalar_one_or_none()
    if p is None:
        p = LessonPlan(
            tenant_id=o.tenant_id,
            scope_node_id=o.scope_node_id,
            institution_id=o.institution_id,
            offering_id=o.id,
            topic_id=t.id,
            term_id=term.id,
            status="draft",
            objectives=objectives,
            activities=activities,
        )
        session.add(p)
    elif p.status in ("submitted", "approved"):
        raise Conflict(
            f"this plan is {p.status}, so it cannot be changed",
            next_action="Reopen it first, giving the reason."
            if p.status == "approved"
            else "Wait for the head's decision.",
        )
    p.objectives, p.activities, p.resources, p.assessment = (
        objectives,
        activities,
        resources,
        check,
    )
    p.status, p.author_user_id = "draft", current_context().user_id
    await session.flush()
    session.add(_event(p, "saved"))
    await session.flush()
    return await get_plan(session, p.id)


async def submit_plan(
    session: AsyncSession, staff_ids: list[uuid.UUID], plan_id: uuid.UUID
) -> PlanView:
    """Send a draft plan to the head for approval."""
    from syntegra.iam import api as iam
    from syntegra.notifications import api as ntf

    p = await _plan_row(session, plan_id)
    o, subject, class_name = await _offering(session, p.offering_id)
    await _must_teach(session, staff_ids, o)
    if p.status != "draft":
        raise Conflict(f"only a draft plan is submitted; this one is {p.status}")
    ctx = current_context()
    p.status, p.submitted_at = "submitted", utcnow()
    p.decided_by = p.decided_at = p.decision_note = None
    session.add(_event(p, "submitted"))
    await session.flush()
    approvers = await iam.users_with(session, "lesson_plan:approve", o.scope_node_id)
    approvers.discard(ctx.user_id)
    topic = await scheme.get_topic(session, p.topic_id)
    await ntf.notify(
        session,
        approvers,
        category="system",
        title=f"Lesson plan to approve: {subject}, {class_name}",
        body=f"{topic.title} (week {topic.week_no}). Approve it or return it with a note.",
        link="/lesson-plans?tab=approve",
        source=("lesson_plan", p.id),
    )
    return await get_plan(session, p.id)


async def decide_plan(
    session: AsyncSession, plan_id: uuid.UUID, *, approve: bool, note: str | None = None
) -> PlanView:
    """The head approves a submitted plan, or returns it with a note. Never the author's own."""
    from syntegra.notifications import api as ntf

    p = await _plan_row(session, plan_id)
    if p.status != "submitted":
        raise Conflict(f"only a submitted plan is decided; this one is {p.status}")
    ctx = current_context()
    if p.author_user_id == ctx.user_id:
        raise Forbidden(
            "you wrote this plan, so someone else decides it",
            next_action="Ask another member of the school's leadership to review it.",
        )
    text = (note or "").strip()
    if not approve and len(text) < 5:
        raise ValidationFailed("say what to change (at least 5 characters)")
    if len(text) > 500:
        raise ValidationFailed("the note is at most 500 characters")
    p.status = "approved" if approve else "returned"
    p.decided_by, p.decided_at, p.decision_note = ctx.user_id, utcnow(), text or None
    session.add(_event(p, "approved" if approve else "returned", text or None))
    await session.flush()
    _o, subject, class_name = await _offering(session, p.offering_id)
    if p.author_user_id:
        await ntf.notify(
            session,
            [p.author_user_id],
            category="system",
            title=f"Lesson plan {'approved' if approve else 'returned'}: {subject}, {class_name}",
            body=text,
            link=f"/lesson-plans?plan={p.id}",
            source=("lesson_plan", p.id),
        )
    return await get_plan(session, p.id)


async def reopen_plan(
    session: AsyncSession,
    staff_ids: list[uuid.UUID],
    plan_id: uuid.UUID,
    reason: str,
    *,
    may_approve: bool,
) -> PlanView:
    """Unlock an approved plan for changes (the teacher, or the head), giving the reason. It must
    be approved again before it counts."""
    p = await _plan_row(session, plan_id)
    if p.status != "approved":
        raise Conflict(f"only an approved plan is reopened; this one is {p.status}")
    if not may_approve:
        o, _s, _c = await _offering(session, p.offering_id)
        await _must_teach(session, staff_ids, o)
    why = _text(reason, "the reason", 5, 500)
    p.status = "draft"
    session.add(_event(p, "reopened", why))
    await session.flush()
    return await get_plan(session, p.id)


async def to_approve(session: AsyncSession) -> list[PlanView]:
    """Plans waiting for a decision in the active scope, the longest-waiting first."""
    rows = list(
        (
            await session.execute(
                select(LessonPlan)
                .where(LessonPlan.status == "submitted")
                .order_by(LessonPlan.submitted_at)
                .limit(200)
            )
        ).scalars()
    )
    return await _views(session, rows, events=False)


async def my_subjects(
    session: AsyncSession, staff_ids: list[uuid.UUID], on: date
) -> list[TeacherSubject]:
    """The signed-in teacher's subjects (assigned now) in the term running on a day, with each
    topic of the scheme of work and how far it has been planned and taught."""
    from syntegra.attendance.models import LessonRegister

    if not staff_ids:
        return []
    now = today()
    offerings = list(
        (
            await session.execute(
                select(Offering)
                .join(TeachingAssignment, TeachingAssignment.offering_id == Offering.id)
                .where(
                    TeachingAssignment.staff_id.in_(staff_ids),
                    TeachingAssignment.valid_from <= now,
                    (TeachingAssignment.valid_to.is_(None)) | (TeachingAssignment.valid_to >= now),
                    Offering.active.is_(True),
                )
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .unique()
    )
    labels = await _labels(session, offerings)
    out = []
    for o in sorted(offerings, key=lambda x: labels[x.id][::-1]):
        term = await _term_on(session, o, on)
        if term is None:
            continue
        sch = await scheme.offering_scheme(session, o, term, on)
        plans = {
            p.topic_id: p
            for p in (
                await session.execute(
                    select(LessonPlan)
                    .where(LessonPlan.offering_id == o.id, LessonPlan.term_id == term.id)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        }
        taught = dict(
            (
                await session.execute(
                    select(LessonRegister.topic_id, func.count())
                    .where(
                        LessonRegister.offering_id == o.id,
                        LessonRegister.term_id == term.id,
                        LessonRegister.topic_id.is_not(None),
                    )
                    .group_by(LessonRegister.topic_id)
                    .execution_options(**BYPASS)
                )
            ).all()
        )
        out.append(
            TeacherSubject(
                o.id,
                *labels[o.id],
                term.id,
                term.name,
                sch.entry_id is not None,
                sch.week_now,
                sch.weeks,
                [
                    TopicPlan(
                        t,
                        plans[t.id].id if t.id in plans else None,
                        plans[t.id].status if t.id in plans else None,
                        taught.get(t.id, 0),
                    )
                    for t in sch.topics
                ],
            )
        )
    return out


async def _term_on(session: AsyncSession, o: Offering, on: date) -> AcademicPeriod | None:
    """The offering's term running on a day, or else the next one to start."""
    period = await _period(session, o.period_id)
    if period.kind != "session":
        return period
    terms = list(
        (
            await session.execute(
                select(AcademicPeriod)
                .where(AcademicPeriod.parent_id == period.id)
                .order_by(AcademicPeriod.starts_on)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    for t in terms:
        if on <= t.ends_on:
            return t
    return terms[-1] if terms else None


# --------------------------------------------------------------------------- oversight


async def oversight(
    session: AsyncSession, institution_id: uuid.UUID, term_id: uuid.UUID, on: date | None = None
) -> Oversight:
    """Every class's subject in a term, measured against its scheme of work."""
    from syntegra.attendance.models import LessonRegister

    d = on or today()
    term = await _period(session, term_id)
    week_now = scheme.week_of(term, d)
    period_ids = [term.id] + ([term.parent_id] if term.parent_id else [])
    offerings = list(
        (
            await session.execute(
                select(Offering)
                .where(
                    Offering.institution_id == institution_id,
                    Offering.period_id.in_(period_ids),
                    Offering.active.is_(True),
                )
                .order_by(Offering.year_code)
            )
        ).scalars()
    )
    labels = await _labels(session, offerings)
    ids = [o.id for o in offerings]
    staff = await teachers(session, ids, term.starts_on, term.ends_on)
    registers: dict[uuid.UUID, list[LessonRegister]] = defaultdict(list)
    if ids:
        for r in (
            await session.execute(
                select(LessonRegister)
                .where(LessonRegister.offering_id.in_(ids), LessonRegister.term_id == term.id)
                .order_by(LessonRegister.on_date.desc(), LessonRegister.period_no)
                .execution_options(**BYPASS)
            )
        ).scalars():
            registers[r.offering_id].append(r)
    plans: dict[uuid.UUID, list[LessonPlan]] = defaultdict(list)
    if ids:
        for p in (
            await session.execute(
                select(LessonPlan)
                .where(LessonPlan.offering_id.in_(ids), LessonPlan.term_id == term.id)
                .execution_options(**BYPASS)
            )
        ).scalars():
            plans[p.offering_id].append(p)
    rows: list[CoverageRow] = []
    for o in offerings:
        sch = await scheme.offering_scheme(session, o, term, d)
        regs = registers[o.id]
        approved = {p.topic_id for p in plans[o.id] if p.status == "approved"}
        taught_ids = {r.topic_id for r in regs if r.topic_id}
        due = [t for t in sch.topics if week_now is not None and t.week_no <= week_now]
        untaught = [t for t in due if t.id not in taught_ids]
        order = {t.id: i for i, t in enumerate(sch.topics)}
        latest = max((order[t] for t in taught_ids if t in order), default=-1)
        counts: dict[str, int] = defaultdict(int)
        for p in plans[o.id]:
            counts[p.status] += 1
        cover = sum(1 for r in regs if r.cover_reason)
        no_topic = sum(1 for r in regs if not r.topic_id) if sch.topics else 0
        unplanned = sum(1 for r in regs if r.topic_id and r.topic_id not in approved)
        last = regs[0].on_date if regs else None
        flags = []
        if sch.entry_id is None:
            flags.append("not_in_curriculum")
        elif not sch.topics:
            flags.append("no_scheme")
        if not staff.get(o.id):
            flags.append("no_teacher")
        if len(untaught) >= BEHIND:
            flags.append("behind")
        if any(order[t.id] < latest for t in untaught):
            flags.append("skipped")
        if unplanned:
            flags.append("unplanned")
        if no_topic:
            flags.append("no_topic")
        if cover:
            flags.append("cover")
        started = term.starts_on <= d - timedelta(days=QUIET_DAYS)
        if started and d <= term.ends_on and (last is None or (d - last).days > QUIET_DAYS):
            flags.append("quiet")
        rows.append(
            CoverageRow(
                o.id,
                *labels[o.id],
                staff.get(o.id, []),
                sch.entry_id is not None,
                len(sch.topics),
                len(due),
                len(taught_ids & set(order)),
                [t.title for t in untaught[:5]],
                len(regs),
                cover,
                no_topic,
                unplanned,
                dict(counts),
                last,
                flags,
                len(untaught),
            )
        )
    rows.sort(key=lambda r: (-len(r.flags), r.class_name, r.subject))
    takers = await _names(
        session, {r.taken_by for rs in registers.values() for r in rs if r.cover_reason}
    )
    cover_lessons = sorted(
        (
            CoverLesson(
                r.offering_id,
                *labels[r.offering_id],
                r.on_date,
                r.period_no,
                takers.get(r.taken_by) if r.taken_by else None,
                r.cover_reason,
            )
            for rs in registers.values()
            for r in rs
            if r.cover_reason
        ),
        key=lambda c: (c.on_date, c.period_no),
        reverse=True,
    )[:50]
    waiting = await _waiting(session, institution_id, term.id)
    untaught_exams = await _untaught_exams(session, institution_id)
    findings = sum(len(r.flags) for r in rows) + sum(1 for w in waiting if w.overdue)
    findings += len(untaught_exams)
    return Oversight(
        institution_id,
        term.id,
        term.name,
        week_now,
        scheme.weeks_in(term),
        rows,
        cover_lessons,
        waiting,
        untaught_exams,
        findings,
        FLAG_LABELS,
        await reviews(session, institution_id, term.id),
    )


async def _waiting(
    session: AsyncSession, institution_id: uuid.UUID, term_id: uuid.UUID
) -> list[WaitingPlan]:
    rows = list(
        (
            await session.execute(
                select(LessonPlan)
                .where(
                    LessonPlan.institution_id == institution_id,
                    LessonPlan.term_id == term_id,
                    LessonPlan.status == "submitted",
                )
                .order_by(LessonPlan.submitted_at)
            )
        ).scalars()
    )
    now = utcnow()
    out = []
    for v in await _views(session, rows, events=False):
        days = (now - v.submitted_at).days if v.submitted_at else 0
        out.append(
            WaitingPlan(
                v.id,
                v.subject,
                v.class_name,
                v.topic,
                v.author,
                v.submitted_at,
                days,
                days > WAIT_DAYS,
            )
        )
    return out


async def _untaught_exams(session: AsyncSession, institution_id: uuid.UUID) -> list[UntaughtEntry]:
    """Exam entries in subjects the learner was not taught here, in series still to be sat or
    awaiting results."""
    from syntegra.assessment.models import ExamEntry, ExamEntrySubject, ExamSeries
    from syntegra.learners.models import Learner
    from syntegra.mdm.models import Person

    rows = (
        await session.execute(
            select(ExamEntrySubject, ExamSeries, Person)
            .join(ExamEntry, ExamEntry.id == ExamEntrySubject.entry_id)
            .join(ExamSeries, ExamSeries.id == ExamEntry.series_id)
            .join(Learner, Learner.id == ExamEntry.learner_id)
            .join(Person, Person.id == Learner.person_id)
            .where(
                ExamSeries.institution_id == institution_id,
                ExamEntry.status == "entered",
                ExamEntry.result_status != "released",
                ExamEntrySubject.untaught_reason.is_not(None),
            )
            .order_by(Person.family_name, Person.given_name)
            .limit(200)
            .execution_options(**BYPASS)
        )
    ).all()
    names = await _names(session, {x.untaught_by for x, _s, _p in rows})
    return [
        UntaughtEntry(
            f"{p.family_name}, {p.given_name}",
            f"{s.exam_code} {s.sitting} {s.year}",
            x.subject_name,
            x.untaught_reason or "",
            names.get(x.untaught_by) if x.untaught_by else None,
        )
        for x, s, p in rows
    ]


async def reviews(
    session: AsyncSession, institution_id: uuid.UUID, term_id: uuid.UUID
) -> list[ReviewView]:
    rows = list(
        (
            await session.execute(
                select(TermReview)
                .where(
                    TermReview.tenant_id == current_context().tenant_id,
                    TermReview.institution_id == institution_id,
                    TermReview.term_id == term_id,
                )
                .order_by(TermReview.at.desc())
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    names = await _names(session, {r.by_user for r in rows})
    return [
        ReviewView(r.id, r.statement, r.findings, names.get(r.by_user) if r.by_user else None, r.at)
        for r in rows
    ]


async def sign_off(
    session: AsyncSession,
    institution_id: uuid.UUID,
    term_id: uuid.UUID,
    statement: str,
    on: date | None = None,
) -> ReviewView:
    """The head signs off a term's teaching. The findings at that moment are kept with it."""
    text = _text(statement, "the statement", 10, 1000)
    view = await oversight(session, institution_id, term_id, on)
    if view.waiting:
        raise Conflict(
            f"{len(view.waiting)} lesson plan(s) wait for a decision",
            next_action="Approve or return them before signing off the term.",
        )
    snapshot = {
        "week": view.week_now,
        "rows": [
            {
                "subject": r.subject,
                "class": r.class_name,
                "teachers": r.teachers,
                "topics": r.topics,
                "due": r.due,
                "taught": r.taught,
                "registers": r.registers,
                "cover": r.cover,
                "unplanned": r.unplanned,
                "flags": r.flags,
            }
            for r in view.rows
        ],
        "untaught_exams": [asdict(u) for u in view.untaught_exams],
    }
    ctx = current_context()
    r = TermReview(
        tenant_id=ctx.tenant_id,
        institution_id=institution_id,
        term_id=view.term_id,
        statement=text,
        findings=view.findings,
        snapshot=json.dumps(snapshot, sort_keys=True),
        by_user=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    names = await _names(session, {ctx.user_id})
    return ReviewView(
        r.id, r.statement, r.findings, names.get(ctx.user_id) if ctx.user_id else None, r.at
    )
