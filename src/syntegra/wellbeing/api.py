"""Behaviour, wellbeing checks and interventions (CEDA §8.6, ADR-042).

* **Behaviour.** Staff at a learner's school (``behaviour:record``) record positive and negative
  events with 1 to 5 points, and set warnings and detentions. Internal exclusions and suspensions
  are the head's decision (``behaviour:exclude``). An event recorded in error is withdrawn with a
  reason, by the person who recorded it or the head; nothing is deleted.
* **Telling people.** Parents are told of every detention, exclusion and suspension, and when
  their child's reward points pass each 50. When a learner has three negative events in seven
  days, their class teacher and the school's intervention leads are told, so that a person can
  decide whether to act. Nothing is decided automatically.
* **Wellbeing checks.** A learner gives their mood (1 to 5) once a day in the portal, or staff
  record one (``wellbeing:record``). A mood of 1 or 2, or a wish to talk, is flagged; pastoral
  staff (``wellbeing:follow_up``) are told and record what they did.
* **Interventions.** A pastoral lead (``intervention:manage``) starts a plan for a learner with a
  measure: attendance, negative points or mood over the six weeks before. The platform takes the
  baseline, sets a review every six weeks, records the measure at each review and at the close,
  and shows reviews that are overdue.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.models import ClassGroup
from syntegra.attendance import absence
from syntegra.attendance import api as attendance
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.learners.models import Enrolment, Learner
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.wellbeing.models import (
    AREAS,
    MEASURES,
    NEGATIVE,
    NOTE_KINDS,
    OUTCOMES,
    POSITIVE,
    BehaviourEvent,
    Intervention,
    InterventionNote,
    Sanction,
    WellbeingCheck,
)

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
RECORD = "behaviour:record"
EXCLUDE = "behaviour:exclude"
CHECK = "wellbeing:record"
FOLLOW_UP = "wellbeing:follow_up"
MANAGE = "intervention:manage"

WATCH_COUNT = 3  # negative events in WATCH_DAYS that bring a learner to staff's attention
WATCH_DAYS = 7
MILESTONE = 50  # parents are told each time reward points pass a multiple of this
REVIEW_EVERY = timedelta(days=42)
WINDOW = timedelta(days=42)  # the period a measure is taken over
LOW_MOOD = 2
DETENTION_MINUTES = (10, 180)
SUSPENSION_DAYS = (1, 20)
# Sanctions parents are told of. A warning is between the school and the learner.
TOLD = ("detention", "internal_exclusion", "suspension")
HEAD_ONLY = ("internal_exclusion", "suspension")


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class EventView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    kind: str
    category: str
    points: int
    note: str | None
    occurred_at: datetime
    class_name: str | None
    recorded_by_name: str | None
    withdrawn: bool
    withdrawn_reason: str | None
    can_withdraw: bool


@dataclass(frozen=True, slots=True)
class SanctionView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    kind: str
    reason: str
    on_date: date
    minutes: int | None
    days: int | None
    status: str
    decided_by_name: str | None
    parents_told: bool
    closing_note: str | None


@dataclass(frozen=True, slots=True)
class Totals:
    positive: int
    negative: int
    positive_30_days: int
    negative_30_days: int


@dataclass(frozen=True, slots=True)
class CheckView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    checked_on: date
    given_by: str
    mood: int
    wants_to_talk: bool
    note: str | None
    flagged: bool
    recorded_by_name: str | None
    followed_up_by_name: str | None
    followed_up_at: datetime | None
    follow_up_note: str | None


@dataclass(frozen=True, slots=True)
class NoteView:
    id: uuid.UUID
    kind: str
    on_date: date
    text: str
    value: float | None
    recorded_by_name: str | None


@dataclass(frozen=True, slots=True)
class InterventionRow:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    area: str
    reason: str
    owner_id: uuid.UUID
    owner_name: str | None
    measure: str
    baseline: float | None
    target: float | None
    started_on: date
    review_due: date
    overdue: bool
    status: str
    outcome: str | None
    outcome_value: float | None


@dataclass(frozen=True, slots=True)
class InterventionView:
    intervention: InterventionRow
    plan: str
    current: float | None
    closed_on: date | None
    outcome_note: str | None
    notes: list[NoteView]


@dataclass(frozen=True, slots=True)
class WatchItem:
    learner_id: uuid.UUID
    learner_name: str
    negative_events: int
    open_intervention: bool


@dataclass(frozen=True, slots=True)
class SchoolView:
    recent: list[EventView]
    sanctions: list[SanctionView]
    watch: list[WatchItem]


@dataclass(frozen=True, slots=True)
class LearnerView:
    learner_id: uuid.UUID
    learner_name: str
    institution_name: str
    class_name: str | None
    totals: Totals
    events: list[EventView]
    sanctions: list[SanctionView]
    can_exclude: bool
    # Only for those who follow up wellbeing, and those who run interventions.
    checks: list[CheckView] | None
    interventions: list[InterventionRow] | None


@dataclass(frozen=True, slots=True)
class FamilyView:
    """What a parent, or the learner, sees: no withdrawn events, no wellbeing checks of others."""

    learner_id: uuid.UUID
    learner_name: str
    totals: Totals
    events: list[EventView]
    sanctions: list[SanctionView]


@dataclass(frozen=True, slots=True)
class Summary:
    """Counts only (§13)."""

    positive_points_30_days: int
    negative_points_30_days: int
    detentions_30_days: int
    suspensions_30_days: int
    checks_30_days: int
    checks_to_follow_up: int
    open_interventions: int
    reviews_overdue: int
    closed_90_days: int
    met_90_days: int


# --------------------------------------------------------------------------- helpers


def _text(value: str | None, what: str, low: int = 1, high: int = 500) -> str:
    v = (value or "").strip()
    if not low <= len(v) <= high:
        raise ValidationFailed(f"{what} is {low} to {high} characters")
    return v


def _optional(value: str | None, what: str, high: int = 500) -> str | None:
    v = (value or "").strip()
    if len(v) > high:
        raise ValidationFailed(f"{what} is at most {high} characters")
    return v or None


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    user = current_context().user_id
    if user is None:
        return False
    d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)
    return d.allowed


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    return (
        await session.execute(
            select(Institution).where(Institution.id == institution_id).execution_options(**BYPASS)
        )
    ).scalar_one()


async def school_of(session: AsyncSession, learner_id: uuid.UUID) -> Institution:
    """The school the learner is enrolled at now."""
    enrolment = (
        await session.execute(
            select(Enrolment)
            .where(
                Enrolment.learner_id == learner_id,
                Enrolment.tenant_id == current_context().tenant_id,
                Enrolment.status == "active",
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if enrolment is None:
        raise NotFound("this learner is not enrolled at a school")
    return await _institution(session, enrolment.institution_id)


async def _school_for(session: AsyncSession, learner_id: uuid.UUID, permission: str) -> Institution:
    inst = await school_of(session, learner_id)
    if not await _holds(session, permission, inst.scope_node_id):
        raise Forbidden("you can do this only for learners at your own school")
    return inst


async def _learner_names(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Learner.id, Person.given_name, Person.family_name)
        .join(Person, Person.id == Learner.person_id)
        .where(Learner.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {i: f"{g} {f}" for i, g, f in rows.all()}


async def _given_name(session: AsyncSession, learner_id: uuid.UUID) -> str:
    return str(
        (
            await session.execute(
                select(Person.given_name)
                .join(Learner, Learner.person_id == Person.id)
                .where(Learner.id == learner_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    )


async def _class_names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[Any, str]:
    wanted = [i for i in set(ids) if i is not None]
    if not wanted:
        return {}
    rows = await session.execute(
        select(ClassGroup.id, ClassGroup.name)
        .where(ClassGroup.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {i: n for i, n in rows.all()}


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    return await iam.user_names(
        session, current_context().tenant_id, [i for i in set(ids) if i is not None]
    )


async def _class_teachers(session: AsyncSession, learner_id: uuid.UUID) -> set[uuid.UUID]:
    cg = await absence.class_on(session, learner_id, today())
    if cg is None:
        return set()
    return await absence.staff_users(session, [cg.class_teacher_staff_id, cg.assistant_staff_id])


async def _parents(session: AsyncSession, learner_id: uuid.UUID) -> set[uuid.UUID]:
    return (await notifications.guardian_users(session, {learner_id})).get(learner_id, set())


def _points() -> Any:
    return func.coalesce(func.sum(BehaviourEvent.points), 0)


async def _sum_points(
    session: AsyncSession,
    learner_id: uuid.UUID,
    kind: str,
    since: datetime | None = None,
    institution_id: uuid.UUID | None = None,
) -> int:
    q = select(_points()).where(
        BehaviourEvent.learner_id == learner_id,
        BehaviourEvent.kind == kind,
        BehaviourEvent.withdrawn_at.is_(None),
    )
    if since is not None:
        q = q.where(BehaviourEvent.occurred_at >= since)
    if institution_id is not None:
        q = q.where(BehaviourEvent.institution_id == institution_id)
    return int((await session.execute(q.execution_options(**BYPASS))).scalar_one())


async def _totals(session: AsyncSession, learner_id: uuid.UUID) -> Totals:
    since = utcnow() - timedelta(days=30)
    return Totals(
        positive=await _sum_points(session, learner_id, "positive"),
        negative=await _sum_points(session, learner_id, "negative"),
        positive_30_days=await _sum_points(session, learner_id, "positive", since),
        negative_30_days=await _sum_points(session, learner_id, "negative", since),
    )


async def _negative_count(session: AsyncSession, learner_id: uuid.UUID) -> int:
    since = utcnow() - timedelta(days=WATCH_DAYS)
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(BehaviourEvent)
                .where(
                    BehaviourEvent.learner_id == learner_id,
                    BehaviourEvent.kind == "negative",
                    BehaviourEvent.withdrawn_at.is_(None),
                    BehaviourEvent.occurred_at >= since,
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    )


async def _open_interventions(session: AsyncSession, learner_ids: list[uuid.UUID]) -> set[Any]:
    if not learner_ids:
        return set()
    rows = await session.execute(
        select(Intervention.learner_id)
        .where(Intervention.learner_id.in_(learner_ids), Intervention.status == "open")
        .execution_options(**BYPASS)
    )
    return set(rows.scalars())


async def _event_views(
    session: AsyncSession, items: list[BehaviourEvent], *, can_exclude: bool = False
) -> list[EventView]:
    learners = await _learner_names(session, (e.learner_id for e in items))
    classes = await _class_names(session, (e.class_group_id for e in items))
    people = await _names(session, (e.recorded_by for e in items))
    me = current_context().user_id
    return [
        EventView(
            e.id,
            e.learner_id,
            learners.get(e.learner_id, ""),
            e.kind,
            e.category,
            e.points,
            e.note,
            e.occurred_at,
            classes.get(e.class_group_id),
            people.get(e.recorded_by) if e.recorded_by else None,
            e.withdrawn_at is not None,
            e.withdrawn_reason,
            e.withdrawn_at is None and (can_exclude or (me is not None and e.recorded_by == me)),
        )
        for e in items
    ]


async def _sanction_views(session: AsyncSession, items: list[Sanction]) -> list[SanctionView]:
    learners = await _learner_names(session, (s.learner_id for s in items))
    people = await _names(session, (s.decided_by for s in items))
    return [
        SanctionView(
            s.id,
            s.learner_id,
            learners.get(s.learner_id, ""),
            s.kind,
            s.reason,
            s.on_date,
            s.minutes,
            s.days,
            s.status,
            people.get(s.decided_by) if s.decided_by else None,
            s.parents_told_at is not None,
            s.closing_note,
        )
        for s in items
    ]


async def _check_views(session: AsyncSession, items: list[WellbeingCheck]) -> list[CheckView]:
    learners = await _learner_names(session, (c.learner_id for c in items))
    people = await _names(
        session, [c.recorded_by for c in items] + [c.followed_up_by for c in items]
    )
    return [
        CheckView(
            c.id,
            c.learner_id,
            learners.get(c.learner_id, ""),
            c.checked_on,
            c.given_by,
            c.mood,
            c.wants_to_talk,
            c.note,
            c.flagged,
            people.get(c.recorded_by) if c.recorded_by and c.given_by == "staff" else None,
            people.get(c.followed_up_by) if c.followed_up_by else None,
            c.followed_up_at,
            c.follow_up_note,
        )
        for c in items
    ]


# --------------------------------------------------------------------------- behaviour


async def record_event(
    session: AsyncSession,
    *,
    learner_id: uuid.UUID,
    kind: str,
    category: str,
    points: int = 1,
    note: str | None = None,
    class_group_id: uuid.UUID | None = None,
    occurred_at: datetime | None = None,
    link: str | None = None,
) -> EventView:
    if kind not in ("positive", "negative"):
        raise ValidationFailed("an event is positive or negative")
    allowed = POSITIVE if kind == "positive" else (*NEGATIVE, "other")
    if category not in allowed:
        raise ValidationFailed(f"a {kind} event is one of {', '.join(allowed)}")
    if not 1 <= points <= 5:
        raise ValidationFailed("points are 1 to 5")
    now = utcnow()
    at = (occurred_at or now).replace(tzinfo=None, microsecond=0)
    if at > now + timedelta(minutes=5):
        raise ValidationFailed("an event cannot be in the future")
    text = _optional(note, "the note")
    inst = await _school_for(session, learner_id, RECORD)
    if class_group_id is None:
        cg = await absence.class_on(session, learner_id, at.date())
        class_group_id = cg.id if cg else None
    ctx = current_context()
    before = await _sum_points(session, learner_id, "positive", institution_id=inst.id)
    e = BehaviourEvent(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        learner_id=learner_id,
        class_group_id=class_group_id,
        kind=kind,
        category=category,
        points=points,
        note=text,
        occurred_at=at,
        recorded_by=ctx.user_id,
        created_by=ctx.user_id,
    )
    session.add(e)
    await session.flush()
    name = await _given_name(session, learner_id)
    if kind == "positive":
        after = before + points
        if after // MILESTONE > before // MILESTONE:
            await notifications.notify(
                session,
                await _parents(session, learner_id),
                category="behaviour",
                title=f"{name} has reached {after // MILESTONE * MILESTONE} reward points",
                body=f"Well done from {inst.name}.",
                link="/my-behaviour",
                source=("behaviour_event", e.id),
            )
    elif await _negative_count(session, learner_id) == WATCH_COUNT and not (
        await _open_interventions(session, [learner_id])
    ):
        staff = await _class_teachers(session, learner_id)
        staff |= await iam.users_with(session, MANAGE, inst.scope_node_id)
        await notifications.notify(
            session,
            staff - {ctx.user_id} if ctx.user_id else staff,
            category="behaviour",
            title=(
                f"{(await _learner_names(session, [learner_id]))[learner_id]} has had "
                f"{WATCH_COUNT} behaviour incidents this week"
            ),
            body="You may want to talk with them, or start an intervention.",
            link=link,
            source=("behaviour_event", e.id),
        )
    return (await _event_views(session, [e]))[0]


async def _event(session: AsyncSession, event_id: uuid.UUID) -> BehaviourEvent:
    e = (
        await session.execute(
            select(BehaviourEvent)
            .where(
                BehaviourEvent.id == event_id,
                BehaviourEvent.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if e is None:
        raise NotFound("behaviour event not found")
    return e


async def withdraw_event(session: AsyncSession, event_id: uuid.UUID, *, reason: str) -> EventView:
    """By the person who recorded it, or the head. The event stays, marked withdrawn."""
    why = _text(reason, "the reason", 5)
    e = await _event(session, event_id)
    me = current_context().user_id
    head = await _holds(session, EXCLUDE, e.scope_node_id)
    mine = e.recorded_by == me and await _holds(session, RECORD, e.scope_node_id)
    if not (head or mine):
        raise Forbidden("only the person who recorded it, or the head, can withdraw an event")
    if e.withdrawn_at is not None:
        raise Conflict("the event is already withdrawn")
    e.withdrawn_at = utcnow()
    e.withdrawn_by = me
    e.withdrawn_reason = why
    e.updated_by = me
    await session.flush()
    return (await _event_views(session, [e], can_exclude=head))[0]


async def set_sanction(
    session: AsyncSession,
    *,
    learner_id: uuid.UUID,
    kind: str,
    reason: str,
    on_date: date | None = None,
    minutes: int | None = None,
    days: int | None = None,
    event_id: uuid.UUID | None = None,
    link: str | None = None,
) -> SanctionView:
    if kind not in ("warning", "detention", *HEAD_ONLY):
        raise ValidationFailed(
            "a sanction is a warning, detention, internal exclusion or suspension"
        )
    why = _text(reason, "the reason", 5)
    when = on_date or today()
    if when < today():
        raise ValidationFailed("a sanction cannot be set in the past")
    if kind == "detention":
        low, high = DETENTION_MINUTES
        if minutes is None or not low <= minutes <= high:
            raise ValidationFailed(f"a detention is {low} to {high} minutes")
    else:
        minutes = None
    if kind == "suspension":
        low, high = SUSPENSION_DAYS
        if days is None or not low <= days <= high:
            raise ValidationFailed(f"a suspension is {low} to {high} school days")
    else:
        days = None
    inst = await _school_for(session, learner_id, RECORD)
    if kind in HEAD_ONLY and not await _holds(session, EXCLUDE, inst.scope_node_id):
        raise Forbidden("only the head can exclude or suspend a learner")
    if event_id is not None:
        e = await _event(session, event_id)
        if e.learner_id != learner_id or e.kind != "negative" or e.withdrawn_at is not None:
            raise ValidationFailed("the sanction must follow one of this learner's incidents")
    ctx = current_context()
    now = utcnow()
    s = Sanction(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        learner_id=learner_id,
        event_id=event_id,
        kind=kind,
        reason=why,
        on_date=when,
        minutes=minutes,
        days=days,
        status="set",
        decided_by=ctx.user_id,
        decided_at=now,
        created_by=ctx.user_id,
    )
    session.add(s)
    await session.flush()
    if kind in TOLD:
        parents = await _parents(session, learner_id)
        if parents:
            name = await _given_name(session, learner_id)
            what = {
                "detention": f"a {minutes}-minute detention on {when:%d %B}",
                "internal_exclusion": f"an internal exclusion on {when:%d %B}",
                "suspension": f"a suspension of {days} school days from {when:%d %B}",
            }[kind]
            await notifications.notify(
                session,
                parents,
                category="behaviour",
                title=f"{name} has {what}",
                body=f"{inst.name}: {why}",
                link="/my-behaviour",
                source=("behaviour_sanction", s.id),
            )
            s.parents_told_at = now
    return (await _sanction_views(session, [s]))[0]


async def close_sanction(
    session: AsyncSession, sanction_id: uuid.UUID, *, status: str, note: str | None = None
) -> SanctionView:
    """Served or missed (staff at the school, on or after the day), or cancelled (the person who
    set it, or the head). A missed or cancelled sanction needs a note."""
    if status not in ("served", "missed", "cancelled"):
        raise ValidationFailed("a sanction is served, missed or cancelled")
    text = _text(note, "the note", 5) if status != "served" else _optional(note, "the note")
    s = (
        await session.execute(
            select(Sanction)
            .where(Sanction.id == sanction_id, Sanction.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("sanction not found")
    me = current_context().user_id
    if not await _holds(session, RECORD, s.scope_node_id):
        raise Forbidden("only staff at the learner's school can do this")
    if s.status != "set":
        raise Conflict(f"the sanction is already {s.status}")
    if status == "cancelled":
        if s.decided_by != me and not await _holds(session, EXCLUDE, s.scope_node_id):
            raise Forbidden("only the person who set it, or the head, can cancel a sanction")
    elif s.kind == "warning":
        raise ValidationFailed("a warning is not served; it can only be cancelled")
    elif s.on_date > today():
        raise ValidationFailed("a sanction is marked on or after its day")
    s.status = status
    s.closed_by = me
    s.closed_at = utcnow()
    s.closing_note = text
    s.updated_by = me
    await session.flush()
    return (await _sanction_views(session, [s]))[0]


async def school_behaviour(session: AsyncSession) -> SchoolView:
    """Beneath the caller's active scope: the last 50 events, sanctions from the last week on,
    and learners with three or more incidents this week."""
    events = list(
        (
            await session.execute(
                select(BehaviourEvent).order_by(BehaviourEvent.occurred_at.desc()).limit(50)
            )
        ).scalars()
    )
    sanctions = list(
        (
            await session.execute(
                select(Sanction)
                .where(Sanction.status == "set", Sanction.on_date >= today() - timedelta(days=7))
                .order_by(Sanction.on_date)
                .limit(100)
            )
        ).scalars()
    )
    since = utcnow() - timedelta(days=WATCH_DAYS)
    rows = (
        await session.execute(
            select(BehaviourEvent.learner_id, func.count())
            .where(
                BehaviourEvent.kind == "negative",
                BehaviourEvent.withdrawn_at.is_(None),
                BehaviourEvent.occurred_at >= since,
            )
            .group_by(BehaviourEvent.learner_id)
            .having(func.count() >= WATCH_COUNT)
        )
    ).all()
    names = await _learner_names(session, (r[0] for r in rows))
    open_ = await _open_interventions(session, [r[0] for r in rows])
    watch = sorted(
        (WatchItem(lid, names.get(lid, ""), int(n), lid in open_) for lid, n in rows),
        key=lambda w: (-w.negative_events, w.learner_name),
    )
    return SchoolView(
        await _event_views(session, events),
        await _sanction_views(session, sanctions),
        watch,
    )


async def learner_behaviour(session: AsyncSession, learner_id: uuid.UUID) -> LearnerView:
    inst = await _school_for(session, learner_id, RECORD)
    can_exclude = await _holds(session, EXCLUDE, inst.scope_node_id)
    events = list(
        (
            await session.execute(
                select(BehaviourEvent)
                .where(BehaviourEvent.learner_id == learner_id)
                .order_by(BehaviourEvent.occurred_at.desc(), BehaviourEvent.id.desc())
                .limit(200)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    sanctions = list(
        (
            await session.execute(
                select(Sanction)
                .where(Sanction.learner_id == learner_id)
                .order_by(Sanction.on_date.desc())
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    checks = None
    if await _holds(session, FOLLOW_UP, inst.scope_node_id):
        checks = await _check_views(
            session,
            list(
                (
                    await session.execute(
                        select(WellbeingCheck)
                        .where(WellbeingCheck.learner_id == learner_id)
                        .order_by(WellbeingCheck.checked_at.desc(), WellbeingCheck.id.desc())
                        .limit(60)
                        .execution_options(**BYPASS)
                    )
                ).scalars()
            ),
        )
    interventions = None
    if await _holds(session, MANAGE, inst.scope_node_id):
        interventions = await _rows(
            session,
            list(
                (
                    await session.execute(
                        select(Intervention)
                        .where(Intervention.learner_id == learner_id)
                        .order_by(Intervention.started_on.desc())
                        .execution_options(**BYPASS)
                    )
                ).scalars()
            ),
        )
    cg = await absence.class_on(session, learner_id, today())
    return LearnerView(
        learner_id,
        (await _learner_names(session, [learner_id]))[learner_id],
        inst.name,
        cg.name if cg else None,
        await _totals(session, learner_id),
        await _event_views(session, events, can_exclude=can_exclude),
        await _sanction_views(session, sanctions),
        can_exclude,
        checks,
        interventions,
    )


async def family_behaviour(session: AsyncSession, learner_ids: Iterable[uuid.UUID]) -> list[Any]:
    """For a parent's children, or a learner themselves. The caller decides whose."""
    out: list[FamilyView] = []
    names = await _learner_names(session, learner_ids)
    for lid in sorted(names, key=lambda i: names[i]):
        events = list(
            (
                await session.execute(
                    select(BehaviourEvent)
                    .where(BehaviourEvent.learner_id == lid, BehaviourEvent.withdrawn_at.is_(None))
                    .order_by(BehaviourEvent.occurred_at.desc(), BehaviourEvent.id.desc())
                    .limit(50)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        sanctions = list(
            (
                await session.execute(
                    select(Sanction)
                    .where(
                        Sanction.learner_id == lid,
                        Sanction.status != "cancelled",
                        Sanction.kind.in_(TOLD),
                    )
                    .order_by(Sanction.on_date.desc())
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        out.append(
            FamilyView(
                lid,
                names[lid],
                await _totals(session, lid),
                await _event_views(session, events),
                await _sanction_views(session, sanctions),
            )
        )
    return out


# --------------------------------------------------------------------------- wellbeing


async def check_in(
    session: AsyncSession,
    *,
    learner_id: uuid.UUID,
    mood: int,
    wants_to_talk: bool = False,
    note: str | None = None,
    by_learner: bool = False,
    link: str | None = None,
) -> CheckView:
    """By the learner (the caller has checked it is them), once a day; or by staff at the
    learner's school."""
    if not 1 <= mood <= 5:
        raise ValidationFailed("mood is 1 to 5")
    text = _optional(note, "the note")
    if by_learner:
        inst = await school_of(session, learner_id)
        already = (
            await session.execute(
                select(WellbeingCheck.id)
                .where(
                    WellbeingCheck.learner_id == learner_id,
                    WellbeingCheck.checked_on == today(),
                    WellbeingCheck.given_by == "learner",
                )
                .execution_options(**BYPASS)
            )
        ).first()
        if already is not None:
            raise Conflict("you have already checked in today")
    else:
        inst = await _school_for(session, learner_id, CHECK)
    ctx = current_context()
    now = utcnow()
    c = WellbeingCheck(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        learner_id=learner_id,
        checked_on=now.date(),
        checked_at=now,
        given_by="learner" if by_learner else "staff",
        recorded_by=ctx.user_id,
        mood=mood,
        wants_to_talk=wants_to_talk,
        note=text,
        flagged=mood <= LOW_MOOD or wants_to_talk,
        created_by=ctx.user_id,
    )
    session.add(c)
    await session.flush()
    if c.flagged:
        name = (await _learner_names(session, [learner_id]))[learner_id]
        await notifications.notify(
            session,
            await iam.users_with(session, FOLLOW_UP, inst.scope_node_id),
            category="behaviour",
            title=(
                f"{name} would like to talk to someone"
                if wants_to_talk
                else f"{name} is not feeling good today"
            ),
            body="Open Wellbeing to follow it up.",
            link=link,
            source=("wellbeing_check", c.id),
        )
    return (await _check_views(session, [c]))[0]


async def checks_to_follow_up(session: AsyncSession) -> list[CheckView]:
    """Flagged checks beneath the caller's active scope that nobody has followed up yet."""
    items = list(
        (
            await session.execute(
                select(WellbeingCheck)
                .where(WellbeingCheck.flagged.is_(True), WellbeingCheck.followed_up_at.is_(None))
                .order_by(WellbeingCheck.checked_at, WellbeingCheck.id)
            )
        ).scalars()
    )
    return await _check_views(session, items)


async def follow_up(session: AsyncSession, check_id: uuid.UUID, *, note: str) -> CheckView:
    text = _text(note, "what you did", 5)
    c = (
        await session.execute(
            select(WellbeingCheck)
            .where(
                WellbeingCheck.id == check_id,
                WellbeingCheck.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("check not found")
    if not await _holds(session, FOLLOW_UP, c.scope_node_id):
        raise Forbidden("only pastoral staff at the learner's school can follow up a check")
    if c.followed_up_at is not None:
        raise Conflict("this check has already been followed up")
    me = current_context().user_id
    c.followed_up_by = me
    c.followed_up_at = utcnow()
    c.follow_up_note = text
    c.updated_by = me
    await session.flush()
    return (await _check_views(session, [c]))[0]


async def my_checks(session: AsyncSession, learner_id: uuid.UUID) -> list[CheckView]:
    """A learner's own check-ins (moods only: what staff wrote is not shown)."""
    items = list(
        (
            await session.execute(
                select(WellbeingCheck)
                .where(
                    WellbeingCheck.learner_id == learner_id, WellbeingCheck.given_by == "learner"
                )
                .order_by(WellbeingCheck.checked_at.desc(), WellbeingCheck.id.desc())
                .limit(30)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    views = await _check_views(session, items)
    return [
        CheckView(
            v.id,
            v.learner_id,
            v.learner_name,
            v.checked_on,
            v.given_by,
            v.mood,
            v.wants_to_talk,
            v.note,
            v.flagged,
            None,
            None,
            v.followed_up_at,
            None,
        )
        for v in views
    ]


# --------------------------------------------------------------------------- interventions


async def measure_value(
    session: AsyncSession, learner_id: uuid.UUID, measure: str, on: date
) -> float | None:
    """The measure over the six weeks up to a day."""
    since = on - WINDOW
    if measure == "attendance_rate":
        return await attendance.learner_rate(session, learner_id, since, on)
    if measure == "negative_points":
        start = datetime.combine(since, datetime.min.time())
        end = datetime.combine(on + timedelta(days=1), datetime.min.time())
        total = (
            await session.execute(
                select(_points())
                .where(
                    BehaviourEvent.learner_id == learner_id,
                    BehaviourEvent.kind == "negative",
                    BehaviourEvent.withdrawn_at.is_(None),
                    BehaviourEvent.occurred_at >= start,
                    BehaviourEvent.occurred_at < end,
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        return float(total)
    if measure == "wellbeing_mood":
        avg = (
            await session.execute(
                select(func.avg(WellbeingCheck.mood))
                .where(
                    WellbeingCheck.learner_id == learner_id,
                    WellbeingCheck.checked_on > since,
                    WellbeingCheck.checked_on <= on,
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        return round(float(avg), 3) if avg is not None else None
    return None


def _check_target(measure: str, target: float | None) -> float | None:
    if measure == "none":
        return None
    if target is None:
        raise ValidationFailed("say what the intervention aims for")
    low, high = {
        "attendance_rate": (0.0, 1.0),
        "negative_points": (0.0, 999.0),
        "wellbeing_mood": (1.0, 5.0),
    }[measure]
    if not low <= target <= high:
        raise ValidationFailed(f"the target is {low:g} to {high:g}")
    return round(target, 3)


async def _rows(session: AsyncSession, items: list[Intervention]) -> list[InterventionRow]:
    learners = await _learner_names(session, (i.learner_id for i in items))
    people = await _names(session, (i.owner_id for i in items))
    now = today()
    return [
        InterventionRow(
            i.id,
            i.learner_id,
            learners.get(i.learner_id, ""),
            i.area,
            i.reason,
            i.owner_id,
            people.get(i.owner_id),
            i.measure,
            i.baseline,
            i.target,
            i.started_on,
            i.review_due,
            i.status == "open" and i.review_due < now,
            i.status,
            i.outcome,
            i.outcome_value,
        )
        for i in items
    ]


async def start_intervention(
    session: AsyncSession,
    *,
    learner_id: uuid.UUID,
    area: str,
    reason: str,
    plan: str,
    measure: str,
    target: float | None = None,
    owner_id: uuid.UUID | None = None,
    link: str | None = None,
) -> InterventionView:
    if area not in AREAS:
        raise ValidationFailed(f"the area is one of {', '.join(AREAS)}")
    if measure not in MEASURES:
        raise ValidationFailed(f"the measure is one of {', '.join(MEASURES)}")
    why = _text(reason, "the reason", 5)
    how = _text(plan, "the plan", 10, 2000)
    aim = _check_target(measure, target)
    inst = await _school_for(session, learner_id, MANAGE)
    ctx = current_context()
    owner = owner_id or ctx.user_id
    if (
        owner is None
        or not (
            await iam.check(
                session, user_id=owner, permission=MANAGE, target_scope_id=inst.scope_node_id
            )
        ).allowed
    ):
        raise ValidationFailed("the owner must be someone who runs interventions at the school")
    start = today()
    i = Intervention(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        learner_id=learner_id,
        area=area,
        reason=why,
        plan=how,
        owner_id=owner,
        measure=measure,
        baseline=await measure_value(session, learner_id, measure, start),
        target=aim,
        started_on=start,
        review_due=start + REVIEW_EVERY,
        status="open",
        created_by=ctx.user_id,
    )
    session.add(i)
    await session.flush()
    if owner != ctx.user_id:
        name = (await _learner_names(session, [learner_id]))[learner_id]
        await notifications.notify(
            session,
            {owner},
            category="behaviour",
            title=f"You are the lead for an intervention for {name}",
            body=f"{area.capitalize()}: {why}",
            link=link,
            source=("intervention", i.id),
        )
    return await get_intervention(session, i.id)


async def _intervention(session: AsyncSession, intervention_id: uuid.UUID) -> Intervention:
    i = (
        await session.execute(
            select(Intervention)
            .where(
                Intervention.id == intervention_id,
                Intervention.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if i is None:
        raise NotFound("intervention not found")
    if not await _holds(session, MANAGE, i.scope_node_id):
        raise Forbidden("only those who run interventions at the learner's school can see this")
    return i


async def get_intervention(session: AsyncSession, intervention_id: uuid.UUID) -> InterventionView:
    i = await _intervention(session, intervention_id)
    notes = list(
        (
            await session.execute(
                select(InterventionNote)
                .where(InterventionNote.intervention_id == i.id)
                .order_by(InterventionNote.on_date.desc(), InterventionNote.created_at.desc())
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    people = await _names(session, (n.recorded_by for n in notes))
    current = (
        await measure_value(session, i.learner_id, i.measure, today())
        if i.status == "open"
        else i.outcome_value
    )
    return InterventionView(
        (await _rows(session, [i]))[0],
        i.plan,
        current,
        i.closed_on,
        i.outcome_note,
        [
            NoteView(
                n.id,
                n.kind,
                n.on_date,
                n.text,
                n.value,
                people.get(n.recorded_by) if n.recorded_by else None,
            )
            for n in notes
        ],
    )


async def add_note(
    session: AsyncSession,
    intervention_id: uuid.UUID,
    *,
    kind: str,
    text: str,
    on_date: date | None = None,
) -> InterventionView:
    """A session or a note; a review also records the measure and sets the next review."""
    if kind not in NOTE_KINDS:
        raise ValidationFailed(f"a note is one of {', '.join(NOTE_KINDS)}")
    body = _text(text, "the note", 2, 2000)
    when = on_date or today()
    if when > today():
        raise ValidationFailed("a note cannot be dated in the future")
    i = await _intervention(session, intervention_id)
    if i.status != "open":
        raise Conflict("the intervention is closed")
    if when < i.started_on:
        raise ValidationFailed("a note cannot be dated before the intervention started")
    ctx = current_context()
    value = (
        await measure_value(session, i.learner_id, i.measure, when) if kind == "review" else None
    )
    session.add(
        InterventionNote(
            id=uuid7(),
            tenant_id=ctx.tenant_id,
            scope_node_id=i.scope_node_id,
            intervention_id=i.id,
            kind=kind,
            on_date=when,
            text=body,
            value=value,
            recorded_by=ctx.user_id,
            created_by=ctx.user_id,
        )
    )
    if kind == "review":
        i.review_due = when + REVIEW_EVERY
        i.updated_by = ctx.user_id
    await session.flush()
    return await get_intervention(session, i.id)


async def close_intervention(
    session: AsyncSession, intervention_id: uuid.UUID, *, outcome: str, note: str
) -> InterventionView:
    if outcome not in OUTCOMES:
        raise ValidationFailed(f"the outcome is one of {', '.join(OUTCOMES)}")
    text = _text(note, "what came of it", 5, 1000)
    i = await _intervention(session, intervention_id)
    if i.status != "open":
        raise Conflict("the intervention is already closed")
    me = current_context().user_id
    i.outcome_value = await measure_value(session, i.learner_id, i.measure, today())
    i.status = "closed"
    i.closed_on = today()
    i.closed_by = me
    i.outcome = outcome
    i.outcome_note = text
    i.updated_by = me
    await session.flush()
    return await get_intervention(session, i.id)


async def interventions(
    session: AsyncSession, *, include_closed: bool = False
) -> list[InterventionRow]:
    """Beneath the caller's active scope, overdue reviews first."""
    q = select(Intervention).order_by(Intervention.review_due)
    if not include_closed:
        q = q.where(Intervention.status == "open")
    items = list((await session.execute(q)).scalars())
    rows = await _rows(session, items)
    return sorted(rows, key=lambda r: (r.status != "open", not r.overdue, r.review_due))


# --------------------------------------------------------------------------- monitoring


async def summary(
    session: AsyncSession,
    institution_ids: list[uuid.UUID],
    tenants: set[uuid.UUID] | None = None,
) -> Summary:
    """Counts beneath the caller's scope for the monitoring dashboard: the caller's tenant and
    the private schools' own tenants under it (``tenants``), for these institutions only."""
    if not institution_ids:
        return Summary(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    within = tenants or {current_context().tenant_id}
    now = utcnow()
    since = now - timedelta(days=30)

    async def one(q: Any) -> int:
        return int((await session.execute(q.execution_options(**BYPASS))).scalar_one() or 0)

    def points(kind: str) -> Any:
        return select(func.coalesce(func.sum(BehaviourEvent.points), 0)).where(
            BehaviourEvent.tenant_id.in_(within),
            BehaviourEvent.institution_id.in_(institution_ids),
            BehaviourEvent.kind == kind,
            BehaviourEvent.withdrawn_at.is_(None),
            BehaviourEvent.occurred_at >= since,
        )

    def sanctions(kind: str) -> Any:
        return (
            select(func.count())
            .select_from(Sanction)
            .where(
                Sanction.tenant_id.in_(within),
                Sanction.institution_id.in_(institution_ids),
                Sanction.kind == kind,
                Sanction.status != "cancelled",
                Sanction.decided_at >= since,
            )
        )

    checks = (
        select(func.count())
        .select_from(WellbeingCheck)
        .where(
            WellbeingCheck.tenant_id.in_(within),
            WellbeingCheck.institution_id.in_(institution_ids),
        )
    )
    plans = (
        select(func.count())
        .select_from(Intervention)
        .where(
            Intervention.tenant_id.in_(within),
            Intervention.institution_id.in_(institution_ids),
        )
    )
    closed = plans.where(
        Intervention.status == "closed", Intervention.closed_on >= today() - timedelta(days=90)
    )
    return Summary(
        positive_points_30_days=await one(points("positive")),
        negative_points_30_days=await one(points("negative")),
        detentions_30_days=await one(sanctions("detention")),
        suspensions_30_days=await one(sanctions("suspension")),
        checks_30_days=await one(checks.where(WellbeingCheck.checked_at >= since)),
        checks_to_follow_up=await one(
            checks.where(WellbeingCheck.flagged.is_(True), WellbeingCheck.followed_up_at.is_(None))
        ),
        open_interventions=await one(plans.where(Intervention.status == "open")),
        reviews_overdue=await one(
            plans.where(Intervention.status == "open", Intervention.review_due < today())
        ),
        closed_90_days=await one(closed),
        met_90_days=await one(closed.where(Intervention.outcome == "met")),
    )
