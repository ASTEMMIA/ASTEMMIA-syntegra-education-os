"""SEND and inclusion: profiles, support plans, reviews, adjustments, access arrangements,
specialist involvement and handover (CEDA §13 and §23.2, ADR-043).

* **Who sees what.** The SENCO (``send:manage``) runs the school's SEND register. The head and
  the DSL (``send_profile:view``, partial) read a full profile only after saying why. A teacher
  (``send_adjustments:view``, own classes) sees the adjustments and access arrangements of the
  learners they teach, never the needs. A parent sees their own child's needs, plan, reviews and
  adjustments, without staff notes. The State sees counts, with small numbers suppressed.
* **Every reading of a profile** is written to the access log, with its purpose.
* **Plans.** The SENCO writes a plan and sends it to the head, who approves it or returns it with
  a note; whoever wrote a plan cannot decide it. An approved plan replaces the one before it, and
  parents are told. A review records progress against each outcome and the next review date.
* **Background and review notes** are encrypted with the SEND key.
* **Handover.** When the learner has transferred, the SENCO sends the profile to the receiving
  school; a SENCO there accepts it and the profile moves, with its plans and adjustments.
* **Statutory assessment (ADR-044).** The SENCO asks, with the parents' consent; a State SEND
  officer (``send_statutory:decide``) decides whether to assess, records the professionals'
  advice and issues the statutory plan, which replaces the school's plan. Every reading by the
  State is logged.
* **Exam boards (ADR-044).** The SENCO applies for an access arrangement in an exam series,
  downloads the list for the board and records the board's decision.
* **Parents' responses and the learner's view (ADR-044).** A parent agrees or disagrees with the
  active plan; a learner reads their own support, as a parent does, and the reading is logged.
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as acad
from syntegra.academic.models import ClassGroup
from syntegra.assessment.models import ExamEntry, ExamSeries
from syntegra.attendance import absence
from syntegra.core.canonical import canonical_json
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.iam.domain import Cell, Decision
from syntegra.inclusion.models import (
    ADJUSTMENTS,
    AGENCIES,
    ARRANGEMENTS,
    NEEDS,
    PLAN_KINDS,
    PROGRESS,
    STAGES,
    AccessArrangement,
    Adjustment,
    ArrangementApplication,
    Involvement,
    PlanResponse,
    PlanReview,
    ProfileAccess,
    ProfileHandover,
    SendProfile,
    StatutoryAdvice,
    StatutoryRequest,
    SupportPlan,
)
from syntegra.institutions.models import EducationBody, Institution
from syntegra.learners.models import ClassMembership, Enrolment, Learner, LearnerTransfer
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications
from syntegra.platform.crypto import FieldCipher
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
MANAGE = "send:manage"
VIEW = "send_profile:view"
ADJUST = "send_adjustments:view"
APPROVE = "send_plan:approve"
DECIDE = "send_statutory:decide"
# ADR-044: defaults until the State confirms its own timescales.
DECIDE_WITHIN = timedelta(weeks=6)
ISSUE_WITHIN = timedelta(weeks=20)
MAX_EVIDENCE = 10
OPEN_REQUEST = ("requested", "assessing")
REVIEW_AFTER = timedelta(weeks=12)  # a term, when the SENCO does not say
MAX_OUTCOMES = 8
SUPPRESS_BELOW = 5  # CEDA §13: cells under 5 are suppressed
FAMILY_ROLES = ("PAR", "STU")


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class ProfileRow:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    class_name: str | None
    stage: str
    status: str
    plan_status: str | None  # the newest plan's status
    review_due: date | None
    review_overdue: bool
    adjustments: int


@dataclass(frozen=True, slots=True)
class ReviewView:
    id: uuid.UUID
    held_on: date
    progress: list[dict[str, Any]]
    parent_views: str | None
    learner_views: str | None
    notes: str | None  # staff only
    next_review_due: date
    recorded_by: str | None


@dataclass(frozen=True, slots=True)
class ResponseView:
    who: str
    response: str  # agreed or disagreed
    comment: str | None
    at: datetime
    mine: bool


@dataclass(frozen=True, slots=True)
class PlanView:
    id: uuid.UUID
    version: int
    kind: str
    outcomes: list[str]
    provision: str
    starts_on: date
    review_due: date
    status: str
    written_by: str | None
    submitted_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    reviews: list[ReviewView]
    can_edit: bool = False
    can_decide: bool = False
    responses: list[ResponseView] = field(default_factory=list)  # newest first


@dataclass(frozen=True, slots=True)
class AdjustmentView:
    id: uuid.UUID
    learner_id: uuid.UUID
    category: str
    teacher_text: str
    starts_on: date
    ends_on: date | None
    added_by: str | None
    ended: bool
    end_reason: str | None


@dataclass(frozen=True, slots=True)
class ApplicationView:
    id: uuid.UUID
    series_id: uuid.UUID
    series_name: str
    candidate_number: str
    status: str
    applied_at: datetime
    body_reference: str | None
    decided_on: date | None
    note: str | None


@dataclass(frozen=True, slots=True)
class ArrangementView:
    id: uuid.UUID
    learner_id: uuid.UUID
    kind: str
    extra_time_percent: int | None
    evidence: str | None  # staff only
    starts_on: date
    ends_on: date | None
    ended: bool
    end_reason: str | None
    applications: list[ApplicationView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class InvolvementView:
    id: uuid.UUID
    agency: str
    professional: str | None  # staff only
    started_on: date
    ended_on: date | None
    note: str | None  # staff only


@dataclass(frozen=True, slots=True)
class AccessView:
    who: str
    mode: str
    purpose: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class HandoverView:
    id: uuid.UUID
    profile_id: uuid.UUID
    learner_name: str
    from_school: str
    to_school: str
    note: str | None
    sent_at: datetime
    status: str


@dataclass(frozen=True, slots=True)
class StatutoryRow:
    id: uuid.UUID
    profile_id: uuid.UUID
    learner_name: str
    school: str
    status: str
    requested_by: str | None
    requested_at: datetime
    parent_consent_on: date
    evidence: list[str]
    decide_by: date
    issue_by: date
    overdue: bool
    advice: int
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    plan_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class AdviceView:
    id: uuid.UUID
    agency: str
    professional: str
    received_on: date
    summary: str
    recorded_by: str | None


@dataclass(frozen=True, slots=True)
class EntryOption:
    """An exam series the learner is entered for, to apply for an arrangement in."""

    series_id: uuid.UUID
    series_name: str
    candidate_number: str


@dataclass(frozen=True, slots=True)
class ProfileView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    school: str
    class_name: str | None
    primary_need: str
    other_needs: list[str]
    stage: str
    status: str
    identified_on: date
    background: str | None
    opened_by: str | None
    closed_on: date | None
    closed_reason: str | None
    plans: list[PlanView]
    adjustments: list[AdjustmentView]
    arrangements: list[ArrangementView]
    involvement: list[InvolvementView]
    access_log: list[AccessView]  # the SENCO only
    handover: HandoverView | None
    access: str  # "manage", "purpose" or "state"
    can_hand_over: bool
    statutory: list[StatutoryRow] = field(default_factory=list)
    exam_entries: list[EntryOption] = field(default_factory=list)  # the SENCO only
    can_request_statutory: bool = False


@dataclass(frozen=True, slots=True)
class Register:
    profiles: list[ProfileRow]
    handovers: list[HandoverView]
    may_open: bool  # may open a profile (the SENCO)


@dataclass(frozen=True, slots=True)
class ApprovalRow:
    plan_id: uuid.UUID
    profile_id: uuid.UUID
    learner_name: str
    version: int
    kind: str
    written_by: str | None
    submitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class LearnerAdjustments:
    learner_id: uuid.UUID
    learner_name: str
    adjustments: list[AdjustmentView]
    arrangements: list[ArrangementView]


@dataclass(frozen=True, slots=True)
class ClassAdjustments:
    class_id: uuid.UUID | None
    class_name: str
    learners: list[LearnerAdjustments]


@dataclass(frozen=True, slots=True)
class FamilyView:
    learner_id: uuid.UUID
    learner_name: str
    primary_need: str
    other_needs: list[str]
    stage: str
    plan: PlanView | None
    adjustments: list[AdjustmentView]
    arrangements: list[ArrangementView]
    involvement: list[InvolvementView]
    statutory: str | None = None  # the open request's status, if any
    can_respond: bool = False  # a parent, when there is an active plan


@dataclass(frozen=True, slots=True)
class StatutoryView:
    request: StatutoryRow
    reason: str
    advice: list[AdviceView]
    profile: ProfileView
    can_decide: bool  # requested: assess or decline
    can_issue: bool  # assessing, with advice


@dataclass(frozen=True, slots=True)
class BoardApplication:
    id: uuid.UUID
    learner_name: str
    candidate_number: str
    kind: str
    extra_time_percent: int | None
    evidence: str
    status: str
    applied_at: datetime
    body_reference: str | None
    decided_on: date | None
    note: str | None


@dataclass(frozen=True, slots=True)
class SeriesArrangements:
    series_id: uuid.UUID
    series_name: str
    school: str
    centre_number: str | None
    status: str
    applications: list[BoardApplication]


@dataclass(frozen=True, slots=True)
class Summary:
    """Counts only (§13). ``None`` means between 1 and 4, suppressed."""

    learners_enrolled: int
    learners_with_profile: int | None
    identification_rate: float | None  # percent, when not suppressed
    by_stage: dict[str, int | None] = field(default_factory=dict)
    by_need: dict[str, int | None] = field(default_factory=dict)
    active_plans: int | None = 0
    reviews_overdue: int | None = 0
    adjustments_in_place: int | None = 0
    access_arrangements: int | None = 0


# --------------------------------------------------------------------------- helpers


def _text(value: str | None, what: str, low: int = 1, high: int = 500) -> str:
    v = (value or "").strip()
    if not low <= len(v) <= high:
        raise ValidationFailed(f"{what} is {low} to {high} characters")
    return v


def _optional(value: str | None, what: str, high: int = 500) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    return _text(v, what, 1, high)


def _one_of(value: str, allowed: Sequence[str], what: str) -> str:
    if value not in allowed:
        raise ValidationFailed(f"{what} is one of {', '.join(allowed)}")
    return value


def _seal(cipher: FieldCipher, table: str, column: str, row: uuid.UUID, text: str) -> bytes:
    return cipher.encrypt(
        text,
        tenant_id=current_context().tenant_id,
        table=f"send.{table}",
        column=column,
        row_id=row,
    )


def _open(cipher: FieldCipher, table: str, column: str, row: uuid.UUID, blob: bytes) -> str:
    return cipher.decrypt(
        blob,
        tenant_id=current_context().tenant_id,
        table=f"send.{table}",
        column=column,
        row_id=row,
    )


def plan_digest(p: SupportPlan) -> str:
    """SHA-256 (hex) of what the head approves."""
    return hashlib.sha256(
        canonical_json(
            {
                "profile": str(p.profile_id),
                "version": p.version,
                "kind": p.kind,
                "outcomes": list(p.outcomes),
                "provision": p.provision,
                "starts_on": p.starts_on.isoformat(),
                "review_due": p.review_due.isoformat(),
            }
        )
    ).hexdigest()


def review_digest(
    plan_id: uuid.UUID, held_on: date, progress: list[dict[str, Any]], notes: str
) -> str:
    return hashlib.sha256(
        canonical_json(
            {
                "plan": str(plan_id),
                "held_on": held_on.isoformat(),
                "progress": progress,
                "notes": notes,
            }
        )
    ).hexdigest()


async def _decision(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> Decision:
    user = current_context().user_id
    if user is None:
        return Decision(False, permission)
    return await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    return (await _decision(session, permission, scope_id)).allowed


async def _staff_grant(session: AsyncSession, d: Decision) -> bool:
    """The right comes through a staff role, not a parent's or a learner's."""
    user = current_context().user_id
    assert user is not None  # a decision that allowed has a user
    roles: dict[uuid.UUID | None, str] = {
        g.grant_id: g.role_code for g in await iam.grants_for(session, user)
    }
    return roles.get(d.via_grant, "PAR") not in FAMILY_ROLES


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    """An institution named by an enrolment, a profile or a transfer: always in the tenant."""
    return (
        await session.execute(
            select(Institution)
            .where(
                Institution.id == institution_id,
                Institution.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one()


async def _school_of(session: AsyncSession, learner_id: uuid.UUID) -> Institution:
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


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    return await iam.user_names(
        session, current_context().tenant_id, [i for i in set(ids) if i is not None]
    )


async def _classes_now(
    session: AsyncSession, learner_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, ClassGroup]:
    wanted = list(set(learner_ids))
    if not wanted:
        return {}
    d = today()
    rows = await session.execute(
        select(ClassMembership.learner_id, ClassGroup)
        .join(ClassGroup, ClassGroup.id == ClassMembership.class_group_id)
        .where(
            ClassMembership.learner_id.in_(wanted),
            ClassMembership.valid_from <= d,
            (ClassMembership.valid_to.is_(None)) | (ClassMembership.valid_to >= d),
        )
        .order_by(ClassMembership.valid_from)
        .execution_options(**BYPASS)
    )
    return {lid: cg for lid, cg in rows.all()}


async def _profile(session: AsyncSession, profile_id: uuid.UUID) -> SendProfile:
    """Read without the scope filter; every caller then checks who may see it."""
    p = (
        await session.execute(
            select(SendProfile)
            .where(
                SendProfile.id == profile_id,
                SendProfile.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("profile not found")
    return p


async def _require_manage(session: AsyncSession, p: SendProfile) -> None:
    if not await _holds(session, MANAGE, p.scope_node_id):
        raise Forbidden("only the school's SEND coordinator can do this")


def _require_open(p: SendProfile) -> None:
    if p.status != "open":
        raise Conflict("the profile is closed")


async def _log(session: AsyncSession, p: SendProfile, mode: str, purpose: str | None) -> None:
    ctx = current_context()
    assert ctx.user_id is not None
    session.add(
        ProfileAccess(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            profile_id=p.id,
            user_id=ctx.user_id,
            mode=mode,
            purpose=purpose,
            at=utcnow(),
            created_by=ctx.user_id,
        )
    )
    await session.flush()


async def _rows(session: AsyncSession, q: Any) -> list[Any]:
    return list((await session.execute(q.execution_options(**BYPASS))).scalars())


async def _plans(session: AsyncSession, profile_id: uuid.UUID) -> list[SupportPlan]:
    return await _rows(
        session,
        select(SupportPlan)
        .where(SupportPlan.profile_id == profile_id)
        .order_by(SupportPlan.version.desc()),
    )


def _live(starts: date, ends: date | None, ended_at: datetime | None) -> bool:
    d = today()
    return ended_at is None and starts <= d and (ends is None or ends >= d)


def _suppress(n: int) -> int | None:
    return n if n == 0 or n >= SUPPRESS_BELOW else None


# --------------------------------------------------------------------------- view builders


async def _review_views(
    session: AsyncSession, cipher: FieldCipher | None, plan_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ReviewView]]:
    if not plan_ids:
        return {}
    items: list[PlanReview] = await _rows(
        session,
        select(PlanReview)
        .where(PlanReview.plan_id.in_(plan_ids))
        .order_by(PlanReview.held_on.desc(), PlanReview.id.desc()),
    )
    people = await _names(session, (r.recorded_by for r in items))
    out: dict[uuid.UUID, list[ReviewView]] = {}
    for r in items:
        notes = None
        if cipher is not None and r.notes_enc is not None:
            notes = _open(cipher, "plan_review", "notes", r.id, r.notes_enc)
        out.setdefault(r.plan_id, []).append(
            ReviewView(
                r.id,
                r.held_on,
                list(r.progress),
                r.parent_views,
                r.learner_views,
                notes,
                r.next_review_due,
                people.get(r.recorded_by) if r.recorded_by else None,
            )
        )
    return out


async def _plan_views(
    session: AsyncSession,
    cipher: FieldCipher | None,
    plans: list[SupportPlan],
    *,
    manage: bool = False,
    approve: bool = False,
) -> list[PlanView]:
    reviews = await _review_views(session, cipher, [p.id for p in plans])
    said: list[PlanResponse] = (
        await _rows(
            session,
            select(PlanResponse)
            .where(PlanResponse.plan_id.in_([p.id for p in plans]))
            .order_by(PlanResponse.at.desc(), PlanResponse.id.desc()),
        )
        if plans
        else []
    )
    people = await _names(
        session,
        [p.written_by for p in plans] + [p.decided_by for p in plans] + [r.user_id for r in said],
    )
    me = current_context().user_id
    responses: dict[uuid.UUID, list[ResponseView]] = {}
    for r in said:
        responses.setdefault(r.plan_id, []).append(
            ResponseView(people.get(r.user_id, ""), r.response, r.comment, r.at, r.user_id == me)
        )
    return [
        PlanView(
            p.id,
            p.version,
            p.kind,
            list(p.outcomes),
            p.provision,
            p.starts_on,
            p.review_due,
            p.status,
            people.get(p.written_by) if p.written_by else None,
            p.submitted_at,
            people.get(p.decided_by) if p.decided_by else None,
            p.decided_at,
            p.decision_note,
            reviews.get(p.id, []),
            manage and p.status in ("draft", "returned"),
            approve and p.status == "submitted" and p.written_by != me,
            responses.get(p.id, []),
        )
        for p in plans
    ]


async def _adjustment_views(
    session: AsyncSession, items: list[Adjustment], *, staff: bool = True
) -> list[AdjustmentView]:
    people = await _names(session, (a.added_by for a in items)) if staff else {}
    return [
        AdjustmentView(
            a.id,
            a.learner_id,
            a.category,
            a.teacher_text,
            a.starts_on,
            a.ends_on,
            people.get(a.added_by) if a.added_by else None,
            not _live(a.starts_on, a.ends_on, a.ended_at),
            a.end_reason,
        )
        for a in items
    ]


def _arrangement_views(
    items: list[AccessArrangement],
    *,
    staff: bool = True,
    applications: dict[uuid.UUID, list[ApplicationView]] | None = None,
) -> list[ArrangementView]:
    apps = applications or {}
    return [
        ArrangementView(
            a.id,
            a.learner_id,
            a.kind,
            a.extra_time_percent,
            a.evidence if staff else None,
            a.starts_on,
            a.ends_on,
            not _live(a.starts_on, a.ends_on, a.ended_at),
            a.end_reason,
            apps.get(a.id, []),
        )
        for a in items
    ]


async def _series_names(
    session: AsyncSession, series_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    wanted = list(set(series_ids))
    if not wanted:
        return {}
    rows = await session.execute(
        select(ExamSeries, EducationBody.code)
        .join(EducationBody, EducationBody.id == ExamSeries.body_id)
        .where(ExamSeries.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {s.id: f"{code} {s.exam_code} {s.sitting} {s.year}" for s, code in rows.all()}


async def _application_views(
    session: AsyncSession, arrangement_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ApplicationView]]:
    if not arrangement_ids:
        return {}
    rows = (
        await session.execute(
            select(ArrangementApplication, ExamEntry.candidate_number)
            .join(ExamEntry, ExamEntry.id == ArrangementApplication.entry_id)
            .where(ArrangementApplication.arrangement_id.in_(arrangement_ids))
            .order_by(ArrangementApplication.applied_at.desc(), ArrangementApplication.id.desc())
            .execution_options(**BYPASS)
        )
    ).all()
    series = await _series_names(session, (a.series_id for a, _ in rows))
    out: dict[uuid.UUID, list[ApplicationView]] = {}
    for a, number in rows:
        out.setdefault(a.arrangement_id, []).append(
            ApplicationView(
                a.id,
                a.series_id,
                series[a.series_id],
                number,
                a.status,
                a.applied_at,
                a.body_reference,
                a.decided_on,
                a.note,
            )
        )
    return out


async def _entry_options(session: AsyncSession, p: SendProfile) -> list[EntryOption]:
    """Open series at the profile's school that the learner is entered for."""
    rows = (
        await session.execute(
            select(ExamEntry.series_id, ExamEntry.candidate_number)
            .join(ExamSeries, ExamSeries.id == ExamEntry.series_id)
            .where(
                ExamEntry.learner_id == p.learner_id,
                ExamEntry.status == "entered",
                ExamSeries.institution_id == p.institution_id,
                ExamSeries.status == "open",
            )
            .execution_options(**BYPASS)
        )
    ).all()
    names = await _series_names(session, (sid for sid, _ in rows))
    return sorted(
        (EntryOption(sid, names[sid], number) for sid, number in rows),
        key=lambda e: e.series_name,
    )


def _overdue(r: StatutoryRequest) -> bool:
    d = today()
    return (r.status == "requested" and d > r.decide_by) or (
        r.status == "assessing" and d > r.issue_by
    )


async def _statutory_rows(
    session: AsyncSession, items: list[StatutoryRequest]
) -> list[StatutoryRow]:
    if not items:
        return []
    profiles = {
        p.id: p
        for p in await _rows(
            session, select(SendProfile).where(SendProfile.id.in_([r.profile_id for r in items]))
        )
    }
    learners = await _learner_names(session, (p.learner_id for p in profiles.values()))
    schools = {
        i: n
        for i, n in (
            await session.execute(
                select(Institution.id, Institution.name)
                .where(Institution.id.in_([r.institution_id for r in items]))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    advice = dict(
        (
            await session.execute(
                select(StatutoryAdvice.request_id, func.count())
                .where(StatutoryAdvice.request_id.in_([r.id for r in items]))
                .group_by(StatutoryAdvice.request_id)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    people = await _names(session, [r.requested_by for r in items] + [r.decided_by for r in items])
    return [
        StatutoryRow(
            r.id,
            r.profile_id,
            learners.get(profiles[r.profile_id].learner_id, ""),
            schools.get(r.institution_id, ""),
            r.status,
            people.get(r.requested_by),
            r.requested_at,
            r.parent_consent_on,
            list(r.evidence),
            r.decide_by,
            r.issue_by,
            _overdue(r),
            int(advice.get(r.id, 0)),
            people.get(r.decided_by) if r.decided_by else None,
            r.decided_at,
            r.decision_note,
            r.plan_id,
        )
        for r in items
    ]


def _involvement_views(items: list[Involvement], *, staff: bool = True) -> list[InvolvementView]:
    return [
        InvolvementView(
            i.id,
            i.agency,
            i.professional if staff else None,
            i.started_on,
            i.ended_on,
            i.note if staff else None,
        )
        for i in items
    ]


async def _handover_views(
    session: AsyncSession, items: list[ProfileHandover]
) -> list[HandoverView]:
    if not items:
        return []
    profiles = {
        p.id: p
        for p in await _rows(
            session, select(SendProfile).where(SendProfile.id.in_([h.profile_id for h in items]))
        )
    }
    names = await _learner_names(session, (p.learner_id for p in profiles.values()))
    schools = {
        i: n
        for i, n in (
            await session.execute(
                select(Institution.id, Institution.name)
                .where(
                    Institution.id.in_(
                        [h.from_institution_id for h in items]
                        + [h.to_institution_id for h in items]
                    )
                )
                .execution_options(**BYPASS)
            )
        ).all()
    }
    return [
        HandoverView(
            h.id,
            h.profile_id,
            names.get(profiles[h.profile_id].learner_id, ""),
            schools.get(h.from_institution_id, ""),
            schools.get(h.to_institution_id, ""),
            h.note,
            h.sent_at,
            h.status,
        )
        for h in items
    ]


async def _view(
    session: AsyncSession, cipher: FieldCipher, p: SendProfile, access: str
) -> ProfileView:
    manage = access == "manage"
    approve = await _holds(session, APPROVE, p.scope_node_id)
    plans = await _plans(session, p.id)
    adjustments = await _rows(
        session,
        select(Adjustment)
        .where(Adjustment.profile_id == p.id)
        .order_by(Adjustment.starts_on.desc(), Adjustment.id.desc()),
    )
    arrangements = await _rows(
        session,
        select(AccessArrangement)
        .where(AccessArrangement.profile_id == p.id)
        .order_by(AccessArrangement.starts_on.desc(), AccessArrangement.id.desc()),
    )
    involvement = await _rows(
        session,
        select(Involvement)
        .where(Involvement.profile_id == p.id)
        .order_by(Involvement.started_on.desc(), Involvement.id.desc()),
    )
    applications = await _application_views(session, [a.id for a in arrangements])
    requests: list[StatutoryRequest] = await _rows(
        session,
        select(StatutoryRequest)
        .where(StatutoryRequest.profile_id == p.id)
        .order_by(StatutoryRequest.requested_at.desc(), StatutoryRequest.id.desc()),
    )
    statutory = await _statutory_rows(session, requests)
    log: list[AccessView] = []
    if manage:
        entries: list[ProfileAccess] = await _rows(
            session,
            select(ProfileAccess)
            .where(ProfileAccess.profile_id == p.id)
            .order_by(ProfileAccess.at.desc(), ProfileAccess.id.desc())
            .limit(100),
        )
        who = await _names(session, (e.user_id for e in entries))
        log = [AccessView(who.get(e.user_id, ""), e.mode, e.purpose, e.at) for e in entries]
    waiting: list[ProfileHandover] = await _rows(
        session,
        select(ProfileHandover).where(
            ProfileHandover.profile_id == p.id, ProfileHandover.status == "sent"
        ),
    )
    handover = (await _handover_views(session, waiting))[0] if waiting else None
    names = await _learner_names(session, [p.learner_id])
    cls = (await _classes_now(session, [p.learner_id])).get(p.learner_id)
    school = await _institution(session, p.institution_id)
    opener = await _names(session, [p.opened_by])
    return ProfileView(
        p.id,
        p.learner_id,
        names.get(p.learner_id, ""),
        school.name,
        cls.name if cls else None,
        p.primary_need,
        list(p.other_needs),
        p.stage,
        p.status,
        p.identified_on,
        _open(cipher, "send_profile", "background", p.id, p.background_enc)
        if p.background_enc is not None
        else None,
        opener.get(p.opened_by) if p.opened_by else None,
        p.closed_on,
        p.closed_reason,
        await _plan_views(session, cipher, plans, manage=manage, approve=approve),
        await _adjustment_views(session, adjustments),
        _arrangement_views(arrangements, applications=applications),
        _involvement_views(involvement),
        log,
        handover,
        access,
        manage
        and p.status == "open"
        and handover is None
        and await _transfer_away(session, p) is not None,
        statutory,
        await _entry_options(session, p) if manage else [],
        manage
        and p.status == "open"
        and not any(r.status in OPEN_REQUEST for r in requests)
        and not any(x.kind == "statutory" and x.status == "active" for x in plans),
    )


# --------------------------------------------------------------------------- profiles


def _needs(primary: str, others: Sequence[str]) -> tuple[str, list[str]]:
    _one_of(primary, NEEDS, "the primary need")
    seen: list[str] = []
    for n in others:
        _one_of(n, NEEDS, "each other need")
        if n != primary and n not in seen:
            seen.append(n)
    return primary, seen


async def open_profile(
    session: AsyncSession,
    cipher: FieldCipher,
    learner_id: uuid.UUID,
    *,
    primary_need: str,
    other_needs: Sequence[str] = (),
    stage: str,
    background: str | None = None,
    identified_on: date | None = None,
) -> ProfileView:
    """The SENCO adds a learner at their school to the SEND register."""
    school = await _school_of(session, learner_id)
    if not await _holds(session, MANAGE, school.scope_node_id):
        raise Forbidden("only the school's SEND coordinator can do this")
    primary, others = _needs(primary_need, other_needs)
    _one_of(stage, STAGES, "the stage")
    on = identified_on or today()
    if on > today():
        raise ValidationFailed("the date identified cannot be in the future")
    if (
        await session.execute(
            select(SendProfile.id)
            .where(SendProfile.learner_id == learner_id, SendProfile.status == "open")
            .execution_options(**BYPASS)
        )
    ).first():
        raise Conflict("this learner already has an open SEND profile")
    ctx = current_context()
    p = SendProfile(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=school.scope_node_id,
        institution_id=school.id,
        learner_id=learner_id,
        primary_need=primary,
        other_needs=others,
        stage=stage,
        status="open",
        identified_on=on,
        opened_by=ctx.user_id,
        created_by=ctx.user_id,
    )
    text = _optional(background, "the background", 4000)
    if text is not None:
        p.background_enc = _seal(cipher, "send_profile", "background", p.id, text)
    session.add(p)
    await session.flush()
    await _log(session, p, "senco", None)
    return await _view(session, cipher, p, "manage")


async def update_profile(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    primary_need: str | None = None,
    other_needs: Sequence[str] | None = None,
    stage: str | None = None,
    background: str | None = None,
) -> ProfileView:
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    primary, others = _needs(
        primary_need or p.primary_need, p.other_needs if other_needs is None else other_needs
    )
    p.primary_need, p.other_needs = primary, others
    if stage is not None:
        p.stage = _one_of(stage, STAGES, "the stage")
    if background is not None:
        text = _optional(background, "the background", 4000)
        p.background_enc = (
            _seal(cipher, "send_profile", "background", p.id, text) if text is not None else None
        )
    await session.flush()
    await _log(session, p, "senco", None)
    return await _view(session, cipher, p, "manage")


async def close_profile(
    session: AsyncSession, cipher: FieldCipher, profile_id: uuid.UUID, *, reason: str
) -> ProfileView:
    """No longer on the register. The active plan ends; adjustments and arrangements end."""
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    why = _text(reason, "the reason", 5)
    ctx = current_context()
    now = utcnow()
    p.status, p.closed_on, p.closed_by, p.closed_reason = "closed", today(), ctx.user_id, why
    for plan in await _plans(session, p.id):
        if plan.status in ("active", "draft", "submitted", "returned"):
            plan.status = "ended"
    for row in await _rows(
        session,
        select(Adjustment).where(Adjustment.profile_id == p.id, Adjustment.ended_at.is_(None)),
    ) + await _rows(
        session,
        select(AccessArrangement).where(
            AccessArrangement.profile_id == p.id, AccessArrangement.ended_at.is_(None)
        ),
    ):
        row.ended_at, row.ended_by, row.end_reason = now, ctx.user_id, "The profile was closed"
    await session.flush()
    await _log(session, p, "senco", None)
    return await _view(session, cipher, p, "manage")


async def get_profile(
    session: AsyncSession, cipher: FieldCipher, profile_id: uuid.UUID, *, purpose: str | None = None
) -> ProfileView:
    """The SENCO opens a profile at their school. The head and the DSL say why first. Every
    opening is logged."""
    p = await _profile(session, profile_id)
    if await _holds(session, MANAGE, p.scope_node_id):
        await _log(session, p, "senco", None)
        return await _view(session, cipher, p, "manage")
    d = await _decision(session, VIEW, p.scope_node_id)
    if (
        not d.allowed
        or d.cell not in (Cell.YES, Cell.PARTIAL)
        or not await _staff_grant(session, d)
    ):
        raise NotFound("profile not found")
    if not (purpose or "").strip():
        raise Forbidden("say why you need to read this profile")
    await _log(session, p, "purpose", _text(purpose, "the reason", 10))
    return await _view(session, cipher, p, "purpose")


async def register(session: AsyncSession, *, include_closed: bool = False) -> Register:
    """The SEND register at the caller's schools: the SENCO's, or the head's and the DSL's,
    who see who is on it, not their needs."""
    q = select(SendProfile)
    if not include_closed:
        q = q.where(SendProfile.status == "open")
    found: list[SendProfile] = list((await session.execute(q)).scalars())  # scope-filtered
    allowed: dict[uuid.UUID, bool] = {}
    may_open = False
    shown: list[SendProfile] = []
    for p in found:
        if p.scope_node_id not in allowed:
            manage = await _holds(session, MANAGE, p.scope_node_id)
            d = await _decision(session, VIEW, p.scope_node_id)
            allowed[p.scope_node_id] = manage or (
                d.allowed and d.cell in (Cell.YES, Cell.PARTIAL) and await _staff_grant(session, d)
            )
        if allowed[p.scope_node_id]:
            shown.append(p)
    scope = current_context().scope_node_id
    if scope is not None:
        may_open = await _holds(session, MANAGE, scope)
    names = await _learner_names(session, (p.learner_id for p in shown))
    classes = await _classes_now(session, (p.learner_id for p in shown))
    rows: list[ProfileRow] = []
    for p in shown:
        plans = await _plans(session, p.id)
        newest = plans[0] if plans else None
        active = next((x for x in plans if x.status == "active"), None)
        count = (
            await session.execute(
                select(func.count())
                .select_from(Adjustment)
                .where(Adjustment.profile_id == p.id, Adjustment.ended_at.is_(None))
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        rows.append(
            ProfileRow(
                p.id,
                p.learner_id,
                names.get(p.learner_id, ""),
                classes[p.learner_id].name if p.learner_id in classes else None,
                p.stage,
                p.status,
                newest.status if newest else None,
                active.review_due if active else None,
                bool(active and active.review_due < today()),
                int(count),
            )
        )
    rows.sort(key=lambda r: (not r.review_overdue, r.learner_name, r.id))
    return Register(rows, await incoming_handovers(session), may_open)


# --------------------------------------------------------------------------- plans


def _outcomes(values: Sequence[str]) -> list[str]:
    out = [v.strip() for v in values if v.strip()]
    if not 1 <= len(out) <= MAX_OUTCOMES:
        raise ValidationFailed(f"a plan has 1 to {MAX_OUTCOMES} outcomes")
    for o in out:
        _text(o, "each outcome", 5, 300)
    return out


def _dates(starts_on: date, review_due: date | None) -> tuple[date, date]:
    due = review_due or starts_on + REVIEW_AFTER
    if due <= starts_on:
        raise ValidationFailed("the review is due after the plan starts")
    if due > starts_on + timedelta(days=366):
        raise ValidationFailed("a plan is reviewed at least once a year")
    return starts_on, due


async def write_plan(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    kind: str,
    outcomes: Sequence[str],
    provision: str,
    starts_on: date | None = None,
    review_due: date | None = None,
) -> ProfileView:
    """A new version, as a draft. The one before stays active until this one is approved."""
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    plans = await _plans(session, p.id)
    if any(x.status in ("draft", "submitted", "returned") for x in plans):
        raise Conflict("finish the plan in progress first")
    starts, due = _dates(starts_on or today(), review_due)
    ctx = current_context()
    session.add(
        SupportPlan(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            profile_id=p.id,
            institution_id=p.institution_id,
            version=(plans[0].version + 1) if plans else 1,
            kind=_one_of(kind, PLAN_KINDS, "the kind of plan"),
            outcomes=_outcomes(outcomes),
            provision=_text(provision, "the provision", 10, 2000),
            starts_on=starts,
            review_due=due,
            status="draft",
            written_by=ctx.user_id,
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def _plan(session: AsyncSession, plan_id: uuid.UUID) -> tuple[SupportPlan, SendProfile]:
    plan = (
        await session.execute(
            select(SupportPlan)
            .where(
                SupportPlan.id == plan_id,
                SupportPlan.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if plan is None:
        raise NotFound("plan not found")
    return plan, await _profile(session, plan.profile_id)


async def edit_plan(
    session: AsyncSession,
    cipher: FieldCipher,
    plan_id: uuid.UUID,
    *,
    kind: str,
    outcomes: Sequence[str],
    provision: str,
    starts_on: date | None = None,
    review_due: date | None = None,
) -> ProfileView:
    plan, p = await _plan(session, plan_id)
    await _require_manage(session, p)
    if plan.status not in ("draft", "returned"):
        raise Conflict(f"the plan is {plan.status}")
    plan.kind = _one_of(kind, PLAN_KINDS, "the kind of plan")
    plan.outcomes = _outcomes(outcomes)
    plan.provision = _text(provision, "the provision", 10, 2000)
    plan.starts_on, plan.review_due = _dates(starts_on or plan.starts_on, review_due)
    plan.status = "draft"
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def submit_plan(
    session: AsyncSession, cipher: FieldCipher, plan_id: uuid.UUID, *, link: str | None = None
) -> ProfileView:
    """To the head. The content is hashed now; what the head approves is what was sent."""
    plan, p = await _plan(session, plan_id)
    await _require_manage(session, p)
    _require_open(p)
    if plan.status not in ("draft", "returned"):
        raise Conflict(f"the plan is {plan.status}")
    plan.status, plan.submitted_at = "submitted", utcnow()
    plan.content_sha256 = plan_digest(plan)
    plan.decision_note = None
    await session.flush()
    await notifications.notify(
        session,
        (await iam.users_with(session, APPROVE, p.scope_node_id)) - {current_context().user_id},
        category="send",
        title="A support plan to approve",
        body="The SEND coordinator has sent a support plan for your approval.",
        link=link,
        source=("send_plan", plan.id),
    )
    return await _view(session, cipher, p, "manage")


async def plans_to_approve(session: AsyncSession) -> list[ApprovalRow]:
    items: list[SupportPlan] = list(
        (
            await session.execute(
                select(SupportPlan)
                .where(SupportPlan.status == "submitted")
                .order_by(SupportPlan.submitted_at, SupportPlan.id)
            )
        ).scalars()
    )  # scope-filtered
    mine = [x for x in items if await _holds(session, APPROVE, x.scope_node_id)]
    profiles = {
        p.id: p
        for p in await _rows(
            session,
            select(SendProfile).where(
                SendProfile.id.in_([x.profile_id for x in mine] or [uuid.UUID(int=0)])
            ),
        )
    }
    names = await _learner_names(session, (p.learner_id for p in profiles.values()))
    people = await _names(session, (x.written_by for x in mine))
    return [
        ApprovalRow(
            x.id,
            x.profile_id,
            names.get(profiles[x.profile_id].learner_id, ""),
            x.version,
            x.kind,
            people.get(x.written_by) if x.written_by else None,
            x.submitted_at,
        )
        for x in mine
    ]


async def plan_for_approval(
    session: AsyncSession, cipher: FieldCipher, plan_id: uuid.UUID
) -> ProfileView:
    """The head reads the profile to decide the plan. Logged as an approval reading."""
    plan, p = await _plan(session, plan_id)
    if not await _holds(session, APPROVE, p.scope_node_id):
        raise NotFound("plan not found")
    await _log(session, p, "approval", f"Deciding support plan version {plan.version}")
    return await _view(session, cipher, p, "purpose")


async def decide_plan(
    session: AsyncSession,
    cipher: FieldCipher,
    plan_id: uuid.UUID,
    *,
    approve: bool,
    note: str | None = None,
    link: str | None = None,
    family_link: str | None = None,
) -> ProfileView:
    """Approve (it replaces the active plan; parents are told) or return with a note."""
    plan, p = await _plan(session, plan_id)
    if not await _holds(session, APPROVE, p.scope_node_id):
        raise Forbidden("only the head approves support plans")
    if plan.status != "submitted":
        raise Conflict(f"the plan is {plan.status}")
    ctx = current_context()
    if plan.written_by == ctx.user_id:
        raise Forbidden("whoever wrote a plan cannot decide it")
    if plan_digest(plan) != plan.content_sha256:  # pragma: no cover - guarded by status
        raise Conflict("the plan changed after it was sent")
    note_text = _optional(note, "the note") if approve else _text(note, "the note", 5)
    now = utcnow()
    plan.decided_by, plan.decided_at = ctx.user_id, now
    if approve:
        for other in await _plans(session, p.id):
            if other.status == "active":
                other.status = "superseded"
        plan.status = "active"
        plan.decision_note = note_text
        await session.flush()
        first = await _given_name(session, p.learner_id)
        told = await notifications.notify(
            session,
            (await notifications.guardian_users(session, {p.learner_id})).get(p.learner_id, set()),
            category="send",
            title=f"{first}'s support plan",
            body=f"The school has agreed a support plan for {first}. Read it in the portal.",
            link=family_link,
            source=("send_plan", plan.id),
        )
        if told:
            plan.parents_told_at = now
    else:
        plan.status = "returned"
        plan.decision_note = note_text
    await session.flush()
    if plan.written_by is not None:
        await notifications.notify(
            session,
            {plan.written_by},
            category="send",
            title="Support plan approved" if approve else "Support plan returned",
            body=plan.decision_note or "",
            link=link,
            source=("send_plan_decision", plan.id),
        )
    await _log(session, p, "approval", f"Decided support plan version {plan.version}")
    return await _view(session, cipher, p, "purpose")


async def record_review(
    session: AsyncSession,
    cipher: FieldCipher,
    plan_id: uuid.UUID,
    *,
    held_on: date,
    progress: Sequence[dict[str, Any]],
    next_review_due: date,
    parent_views: str | None = None,
    learner_views: str | None = None,
    notes: str | None = None,
    family_link: str | None = None,
) -> ProfileView:
    """Progress against every outcome of the active plan. Never changed afterwards."""
    plan, p = await _plan(session, plan_id)
    await _require_manage(session, p)
    _require_open(p)
    if plan.status != "active":
        raise Conflict("only the active plan is reviewed")
    if held_on > today() or held_on < plan.starts_on:
        raise ValidationFailed("the review is held between the plan's start and today")
    if next_review_due <= held_on or next_review_due > held_on + timedelta(days=366):
        raise ValidationFailed("the next review is due within a year of this one")
    if len(progress) != len(plan.outcomes):
        raise ValidationFailed("give progress for every outcome")
    rows: list[dict[str, Any]] = []
    for outcome, given in zip(plan.outcomes, progress, strict=True):
        rows.append(
            {
                "outcome": outcome,
                "progress": _one_of(str(given.get("progress")), PROGRESS, "progress"),
                "comment": _optional(given.get("comment"), "a comment", 300),
            }
        )
    text = _optional(notes, "the notes", 2000)
    ctx = current_context()
    r = PlanReview(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        plan_id=plan.id,
        held_on=held_on,
        progress=rows,
        parent_views=_optional(parent_views, "the parents' views", 1000),
        learner_views=_optional(learner_views, "the learner's views", 1000),
        next_review_due=next_review_due,
        content_sha256=review_digest(plan.id, held_on, rows, text or ""),
        recorded_by=ctx.user_id,
        created_by=ctx.user_id,
    )
    if text is not None:
        r.notes_enc = _seal(cipher, "plan_review", "notes", r.id, text)
    session.add(r)
    plan.review_due = next_review_due
    await session.flush()
    first = await _given_name(session, p.learner_id)
    await notifications.notify(
        session,
        (await notifications.guardian_users(session, {p.learner_id})).get(p.learner_id, set()),
        category="send",
        title=f"{first}'s support plan was reviewed",
        body=f"Next review by {next_review_due:%-d %b %Y}.",
        link=family_link,
        source=("send_review", r.id),
    )
    return await _view(session, cipher, p, "manage")


# --------------------------------------------------------------------------- adjustments


def _period(starts_on: date | None, ends_on: date | None) -> tuple[date, date | None]:
    starts = starts_on or today()
    if ends_on is not None and ends_on < starts:
        raise ValidationFailed("it ends on or after the day it starts")
    return starts, ends_on


async def add_adjustment(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    category: str,
    teacher_text: str,
    starts_on: date | None = None,
    ends_on: date | None = None,
    link: str | None = None,
) -> ProfileView:
    """What teachers do differently. The learner's class teacher is told."""
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    starts, ends = _period(starts_on, ends_on)
    ctx = current_context()
    a = Adjustment(
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        profile_id=p.id,
        learner_id=p.learner_id,
        category=_one_of(category, ADJUSTMENTS, "the kind of adjustment"),
        teacher_text=_text(teacher_text, "what to do", 10),
        starts_on=starts,
        ends_on=ends,
        added_by=ctx.user_id,
        created_by=ctx.user_id,
    )
    session.add(a)
    await session.flush()
    cg = await absence.class_on(session, p.learner_id, today())
    if cg is not None:
        name = (await _learner_names(session, [p.learner_id]))[p.learner_id]
        await notifications.notify(
            session,
            (await absence.staff_users(session, [cg.class_teacher_staff_id, cg.assistant_staff_id]))
            - {ctx.user_id},
            category="send",
            title=f"An adjustment for {name}",
            body=a.teacher_text,
            link=link,
            source=("send_adjustment", a.id),
        )
    return await _view(session, cipher, p, "manage")


async def _child(session: AsyncSession, model: Any, row_id: uuid.UUID) -> tuple[Any, SendProfile]:
    row = (
        await session.execute(
            select(model)
            .where(model.id == row_id, model.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("not found")
    p = await _profile(session, row.profile_id)
    await _require_manage(session, p)
    return row, p


async def end_adjustment(
    session: AsyncSession, cipher: FieldCipher, adjustment_id: uuid.UUID, *, reason: str
) -> ProfileView:
    a, p = await _child(session, Adjustment, adjustment_id)
    if a.ended_at is not None:
        raise Conflict("the adjustment has ended")
    why = _text(reason, "the reason", 5)
    a.ended_at, a.ended_by = utcnow(), current_context().user_id
    a.end_reason = why
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def add_arrangement(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    kind: str,
    evidence: str,
    extra_time_percent: int | None = None,
    starts_on: date | None = None,
    ends_on: date | None = None,
) -> ProfileView:
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    _one_of(kind, ARRANGEMENTS, "the arrangement")
    if kind == "extra_time":
        if extra_time_percent is None or not 5 <= extra_time_percent <= 100:
            raise ValidationFailed("extra time is 5% to 100%")
    else:
        extra_time_percent = None
    starts, ends = _period(starts_on, ends_on)
    ctx = current_context()
    session.add(
        AccessArrangement(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            profile_id=p.id,
            learner_id=p.learner_id,
            kind=kind,
            extra_time_percent=extra_time_percent,
            evidence=_text(evidence, "the evidence", 5),
            starts_on=starts,
            ends_on=ends,
            approved_by=ctx.user_id,
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def end_arrangement(
    session: AsyncSession, cipher: FieldCipher, arrangement_id: uuid.UUID, *, reason: str
) -> ProfileView:
    a, p = await _child(session, AccessArrangement, arrangement_id)
    if a.ended_at is not None:
        raise Conflict("the arrangement has ended")
    why = _text(reason, "the reason", 5)
    a.ended_at, a.ended_by = utcnow(), current_context().user_id
    a.end_reason = why
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def add_involvement(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    agency: str,
    professional: str,
    started_on: date | None = None,
    note: str | None = None,
) -> ProfileView:
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    ctx = current_context()
    starts = started_on or today()
    if starts > today():
        raise ValidationFailed("the involvement has started")
    session.add(
        Involvement(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            profile_id=p.id,
            agency=_one_of(agency, AGENCIES, "the agency"),
            professional=_text(professional, "the professional", 2, 200),
            started_on=starts,
            note=_optional(note, "the note"),
            recorded_by=ctx.user_id,
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def end_involvement(
    session: AsyncSession,
    cipher: FieldCipher,
    involvement_id: uuid.UUID,
    *,
    ended_on: date | None = None,
) -> ProfileView:
    i, p = await _child(session, Involvement, involvement_id)
    if i.ended_on is not None:
        raise Conflict("the involvement has ended")
    end = ended_on or today()
    if end < i.started_on or end > today():
        raise ValidationFailed("it ended between its start and today")
    i.ended_on = end
    await session.flush()
    return await _view(session, cipher, p, "manage")


# --------------------------------------------------------------------------- teachers


async def _adjusted(
    session: AsyncSession, learner_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, list[Adjustment]], dict[uuid.UUID, list[AccessArrangement]]]:
    adj: dict[uuid.UUID, list[Adjustment]] = {}
    arr: dict[uuid.UUID, list[AccessArrangement]] = {}
    if not learner_ids:
        return adj, arr
    for a in await _rows(
        session,
        select(Adjustment)
        .where(Adjustment.learner_id.in_(learner_ids), Adjustment.ended_at.is_(None))
        .order_by(Adjustment.category, Adjustment.id),
    ):
        if _live(a.starts_on, a.ends_on, a.ended_at):
            adj.setdefault(a.learner_id, []).append(a)
    for x in await _rows(
        session,
        select(AccessArrangement)
        .where(AccessArrangement.learner_id.in_(learner_ids), AccessArrangement.ended_at.is_(None))
        .order_by(AccessArrangement.kind, AccessArrangement.id),
    ):
        if _live(x.starts_on, x.ends_on, x.ended_at):
            arr.setdefault(x.learner_id, []).append(x)
    return adj, arr


async def adjustments_for_me(
    session: AsyncSession, staff_ids: list[uuid.UUID]
) -> list[ClassAdjustments]:
    """What to do differently for the learners the caller teaches; school-wide for those who
    see every learner's adjustments (pastoral staff, the DSL, the SENCO, the head)."""
    d = today()
    wanted: dict[uuid.UUID | None, set[uuid.UUID]] = {}
    for cg in await acad.classes_taught(session, staff_ids):
        if await _holds(session, ADJUST, cg.scope_node_id):
            wanted.setdefault(cg.id, set())
    # School-wide: every learner with live adjustments at a school where the right is full.
    seen_scopes: dict[uuid.UUID, bool] = {}
    for a in list(
        (await session.execute(select(Adjustment).where(Adjustment.ended_at.is_(None)))).scalars()
    ) + list(
        (
            await session.execute(
                select(AccessArrangement).where(AccessArrangement.ended_at.is_(None))
            )
        ).scalars()
    ):  # scope-filtered
        if a.scope_node_id not in seen_scopes:
            dec = await _decision(session, ADJUST, a.scope_node_id)
            seen_scopes[a.scope_node_id] = (
                dec.allowed and dec.cell == Cell.YES and await _staff_grant(session, dec)
            )
        if seen_scopes[a.scope_node_id]:
            wanted.setdefault(None, set()).add(a.learner_id)
    members: dict[uuid.UUID, set[uuid.UUID]] = {}
    class_ids = [c for c in wanted if c is not None]
    if class_ids:
        for lid, cid in (
            await session.execute(
                select(ClassMembership.learner_id, ClassMembership.class_group_id)
                .where(
                    ClassMembership.class_group_id.in_(class_ids),
                    ClassMembership.valid_from <= d,
                    (ClassMembership.valid_to.is_(None)) | (ClassMembership.valid_to >= d),
                )
                .execution_options(**BYPASS)
            )
        ).all():
            members.setdefault(cid, set()).add(lid)
    school_wide = wanted.pop(None, set())
    current = await _classes_now(session, school_wide)
    for lid in school_wide:
        now_in = current.get(lid)
        key = now_in.id if now_in else None
        if key is not None:
            members.setdefault(key, set()).add(lid)
        else:
            members.setdefault(uuid.UUID(int=0), set()).add(lid)
    everyone = [lid for s in members.values() for lid in s]
    adj, arr = await _adjusted(session, everyone)
    names = await _learner_names(session, everyone)
    class_names = {
        c.id: c.name
        for c in await _rows(
            session,
            select(ClassGroup).where(
                ClassGroup.id.in_([k for k in members if k.int != 0] or [uuid.UUID(int=0)])
            ),
        )
    }
    out: list[ClassAdjustments] = []
    for cid, lids in members.items():
        learners = [
            LearnerAdjustments(
                lid,
                names.get(lid, ""),
                await _adjustment_views(session, adj.get(lid, []), staff=False),
                _arrangement_views(arr.get(lid, []), staff=False),
            )
            for lid in sorted(lids, key=lambda i: (names.get(i, ""), i))
            if lid in adj or lid in arr
        ]
        if learners:
            out.append(
                ClassAdjustments(
                    None if cid.int == 0 else cid,
                    class_names.get(cid, "No class"),
                    learners,
                )
            )
    out.sort(key=lambda c: (c.class_id is None, c.class_name))
    return out


# --------------------------------------------------------------------------- families


async def family_send(
    session: AsyncSession, learner_ids: Iterable[uuid.UUID], *, mode: str = "parent"
) -> list[FamilyView]:
    """For a parent's children, or a learner themselves (``mode="learner"``); the caller decides
    whose. No staff notes, no access log, no professionals' names; each reading is logged."""
    out: list[FamilyView] = []
    names = await _learner_names(session, learner_ids)
    for lid in sorted(names, key=lambda i: (names[i], i)):
        p = (
            await session.execute(
                select(SendProfile)
                .where(SendProfile.learner_id == lid, SendProfile.status == "open")
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
        if p is None:
            continue
        await _log(session, p, mode, None)
        active = [x for x in await _plans(session, p.id) if x.status == "active"]
        plan = (await _plan_views(session, None, active))[0] if active else None
        waiting = (
            await session.execute(
                select(StatutoryRequest.status)
                .where(
                    StatutoryRequest.profile_id == p.id,
                    StatutoryRequest.status.in_(OPEN_REQUEST),
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
        adj, arr = await _adjusted(session, [lid])
        involvement = await _rows(
            session,
            select(Involvement)
            .where(Involvement.profile_id == p.id, Involvement.ended_on.is_(None))
            .order_by(Involvement.started_on.desc(), Involvement.id.desc()),
        )
        out.append(
            FamilyView(
                lid,
                names[lid],
                p.primary_need,
                list(p.other_needs),
                p.stage,
                plan,
                await _adjustment_views(session, adj.get(lid, []), staff=False),
                _arrangement_views(arr.get(lid, []), staff=False),
                _involvement_views(involvement, staff=False),
                waiting,
                mode == "parent" and plan is not None,
            )
        )
    return out


async def respond_to_plan(
    session: AsyncSession,
    plan_id: uuid.UUID,
    learner_ids: Iterable[uuid.UUID],
    *,
    agree: bool,
    comment: str | None = None,
    link: str | None = None,
) -> list[FamilyView]:
    """A parent agrees or disagrees with their child's active plan (the caller passes the
    children). The SENCO is told; a disagreement says why."""
    mine = set(learner_ids)
    plan, p = await _plan(session, plan_id)
    if p.learner_id not in mine:
        raise NotFound("plan not found")
    if plan.status != "active":
        raise Conflict(f"the plan is {plan.status}")
    text = _optional(comment, "the comment", 1000) if agree else _text(comment, "why", 5, 1000)
    ctx = current_context()
    assert ctx.user_id is not None
    session.add(
        PlanResponse(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            plan_id=plan.id,
            user_id=ctx.user_id,
            response="agreed" if agree else "disagreed",
            comment=text,
            at=utcnow(),
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    first = await _given_name(session, p.learner_id)
    await notifications.notify(
        session,
        await iam.users_with(session, MANAGE, p.scope_node_id),
        category="send",
        title=f"A parent {'agreed with' if agree else 'disagreed with'} {first}'s plan",
        body=text or "",
        link=link,
        source=("send_plan_response", plan.id),
    )
    return await family_send(session, sorted(mine))


# --------------------------------------------------------------------------- statutory assessment


async def _request(session: AsyncSession, request_id: uuid.UUID) -> StatutoryRequest:
    r = (
        await session.execute(
            select(StatutoryRequest)
            .where(
                StatutoryRequest.id == request_id,
                StatutoryRequest.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("request not found")
    return r


async def _for_state(
    session: AsyncSession, request_id: uuid.UUID
) -> tuple[StatutoryRequest, SendProfile]:
    r = await _request(session, request_id)
    if not await _holds(session, DECIDE, r.scope_node_id):
        raise NotFound("request not found")
    return r, await _profile(session, r.profile_id)


async def _tell_family(
    session: AsyncSession, p: SendProfile, title: str, body: str, link: str | None, source: Any
) -> None:
    first = await _given_name(session, p.learner_id)
    await notifications.notify(
        session,
        (await notifications.guardian_users(session, {p.learner_id})).get(p.learner_id, set()),
        category="send",
        title=title.format(first=first),
        body=body.format(first=first),
        link=link,
        source=source,
    )


async def request_statutory(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    reason: str,
    evidence: Sequence[str],
    parent_consent_on: date,
    link: str | None = None,
) -> ProfileView:
    """The SENCO asks the State to assess, with the parents' consent and what the school sends."""
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    why = _text(reason, "the reason", 20, 4000)
    items = [x.strip() for x in evidence if x.strip()]
    if not 1 <= len(items) <= MAX_EVIDENCE or any(len(x) > 300 for x in items):
        raise ValidationFailed(f"name 1 to {MAX_EVIDENCE} pieces of evidence, each up to 300")
    if parent_consent_on > today():
        raise ValidationFailed("the parents' consent cannot be in the future")
    open_ones = await _rows(
        session,
        select(StatutoryRequest).where(
            StatutoryRequest.profile_id == p.id, StatutoryRequest.status.in_(OPEN_REQUEST)
        ),
    )
    if open_ones:
        raise Conflict("a request for this learner is already with the State")
    if any(x.kind == "statutory" and x.status == "active" for x in await _plans(session, p.id)):
        raise Conflict("the learner already has a statutory plan")
    ctx = current_context()
    assert ctx.user_id is not None
    now = utcnow()
    r = StatutoryRequest(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        profile_id=p.id,
        institution_id=p.institution_id,
        requested_by=ctx.user_id,
        requested_at=now,
        evidence=items,
        parent_consent_on=parent_consent_on,
        decide_by=now.date() + DECIDE_WITHIN,
        issue_by=now.date() + ISSUE_WITHIN,
        created_by=ctx.user_id,
    )
    r.reason_enc = _seal(cipher, "statutory_request", "reason", r.id, why)
    session.add(r)
    await session.flush()
    await notifications.notify(
        session,
        await iam.users_with(session, DECIDE, p.scope_node_id),
        category="send",
        title="A statutory assessment request",
        body="A school has asked for a statutory assessment of a learner's needs.",
        link=link and f"{link}/{r.id}",
        source=("send_statutory", r.id),
    )
    return await _view(session, cipher, p, "manage")


async def withdraw_statutory(
    session: AsyncSession, cipher: FieldCipher, request_id: uuid.UUID, *, reason: str
) -> ProfileView:
    r = await _request(session, request_id)
    p = await _profile(session, r.profile_id)
    await _require_manage(session, p)
    if r.status not in OPEN_REQUEST:
        raise Conflict(f"the request is {r.status}")
    why = _text(reason, "the reason", 5)
    r.status, r.decision_note = "withdrawn", why
    r.decided_by, r.decided_at = current_context().user_id, utcnow()
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def statutory_queue(
    session: AsyncSession, *, include_closed: bool = False
) -> list[StatutoryRow]:
    """Requests the State SEND officer decides: overdue first, then the oldest."""
    q = select(StatutoryRequest)
    if not include_closed:
        q = q.where(StatutoryRequest.status.in_(OPEN_REQUEST))
    allowed: dict[uuid.UUID, bool] = {}
    mine: list[StatutoryRequest] = []
    q = q.where(StatutoryRequest.tenant_id == current_context().tenant_id)
    for r in await _rows(session, q):
        if r.scope_node_id not in allowed:
            allowed[r.scope_node_id] = await _holds(session, DECIDE, r.scope_node_id)
        if allowed[r.scope_node_id]:
            mine.append(r)
    rows = await _statutory_rows(session, mine)
    return sorted(rows, key=lambda x: (not x.overdue, x.status not in OPEN_REQUEST, x.requested_at))


async def _statutory_view(
    session: AsyncSession, cipher: FieldCipher, r: StatutoryRequest, p: SendProfile
) -> StatutoryView:
    advice: list[StatutoryAdvice] = await _rows(
        session,
        select(StatutoryAdvice)
        .where(StatutoryAdvice.request_id == r.id)
        .order_by(StatutoryAdvice.received_on, StatutoryAdvice.id),
    )
    people = await _names(session, (a.recorded_by for a in advice))
    return StatutoryView(
        (await _statutory_rows(session, [r]))[0],
        _open(cipher, "statutory_request", "reason", r.id, r.reason_enc),
        [
            AdviceView(
                a.id,
                a.agency,
                a.professional,
                a.received_on,
                _open(cipher, "statutory_advice", "summary", a.id, a.summary_enc),
                people.get(a.recorded_by) if a.recorded_by else None,
            )
            for a in advice
        ],
        await _view(session, cipher, p, "state"),
        r.status == "requested",
        r.status == "assessing" and bool(advice),
    )


async def get_statutory(
    session: AsyncSession, cipher: FieldCipher, request_id: uuid.UUID
) -> StatutoryView:
    """The request, the advice and the learner's profile. Logged as a State reading."""
    r, p = await _for_state(session, request_id)
    await _log(session, p, "state", "Statutory assessment")
    return await _statutory_view(session, cipher, r, p)


async def decide_statutory(
    session: AsyncSession,
    cipher: FieldCipher,
    request_id: uuid.UUID,
    *,
    assess: bool,
    note: str | None = None,
    link: str | None = None,
    family_link: str | None = None,
) -> StatutoryView:
    """Assess (the State gathers advice) or decline with the reason, by the decision date."""
    r, p = await _for_state(session, request_id)
    if r.status != "requested":
        raise Conflict(f"the request is {r.status}")
    text = _optional(note, "the note") if assess else _text(note, "the reason", 5)
    ctx = current_context()
    now = utcnow()
    r.decided_by, r.decided_at, r.decision_note = ctx.user_id, now, text
    if assess:
        r.status, r.assessing_at = "assessing", now
    else:
        r.status = "declined"
    await session.flush()
    await notifications.notify(
        session,
        {r.requested_by},
        category="send",
        title="Statutory assessment agreed" if assess else "Statutory assessment declined",
        body=text or "The State will assess the learner's needs.",
        link=link,
        source=("send_statutory_decision", r.id),
    )
    if assess:
        await _tell_family(
            session,
            p,
            "{first}'s needs will be assessed",
            "The State will assess {first}'s needs. Professionals may contact you.",
            family_link,
            ("send_statutory", r.id),
        )
    else:
        await _tell_family(
            session,
            p,
            "{first}'s statutory assessment",
            "The State has decided not to assess {first}'s needs now. The school will explain "
            "why and how {first} will be supported.",
            family_link,
            ("send_statutory", r.id),
        )
    await _log(session, p, "state", "Decided whether to assess")
    return await _statutory_view(session, cipher, r, p)


async def add_advice(
    session: AsyncSession,
    cipher: FieldCipher,
    request_id: uuid.UUID,
    *,
    agency: str,
    professional: str,
    summary: str,
    received_on: date | None = None,
) -> StatutoryView:
    r, p = await _for_state(session, request_id)
    if r.status != "assessing":
        raise Conflict(f"the request is {r.status}")
    _one_of(agency, AGENCIES, "the agency")
    who = _text(professional, "the professional", 2, 200)
    text = _text(summary, "the summary", 10, 4000)
    on = received_on or today()
    if on > today():
        raise ValidationFailed("advice cannot be received in the future")
    ctx = current_context()
    a = StatutoryAdvice(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=r.scope_node_id,
        request_id=r.id,
        agency=agency,
        professional=who,
        received_on=on,
        recorded_by=ctx.user_id,
        created_by=ctx.user_id,
    )
    a.summary_enc = _seal(cipher, "statutory_advice", "summary", a.id, text)
    session.add(a)
    await session.flush()
    return await _statutory_view(session, cipher, r, p)


async def issue_statutory_plan(
    session: AsyncSession,
    cipher: FieldCipher,
    request_id: uuid.UUID,
    *,
    outcomes: Sequence[str],
    provision: str,
    starts_on: date | None = None,
    review_due: date | None = None,
    link: str | None = None,
    family_link: str | None = None,
) -> StatutoryView:
    """The State issues the statutory plan: it replaces the active plan, the stage becomes
    statutory, and the school and the parents are told."""
    r, p = await _for_state(session, request_id)
    if r.status != "assessing":
        raise Conflict(f"the request is {r.status}")
    _require_open(p)
    has_advice = (
        await session.execute(
            select(func.count())
            .select_from(StatutoryAdvice)
            .where(StatutoryAdvice.request_id == r.id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    if not has_advice:
        raise Conflict("record the professionals' advice before issuing the plan")
    items = _outcomes(outcomes)
    what = _text(provision, "the provision", 10, 2000)
    starts, due = _dates(starts_on or today(), review_due)
    plans = await _plans(session, p.id)
    ctx = current_context()
    now = utcnow()
    for other in plans:
        if other.status == "active":
            other.status = "superseded"
    plan = SupportPlan(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        profile_id=p.id,
        institution_id=p.institution_id,
        version=(plans[0].version + 1) if plans else 1,
        kind="statutory",
        outcomes=items,
        provision=what,
        starts_on=starts,
        review_due=due,
        status="active",
        written_by=ctx.user_id,
        submitted_at=now,
        decided_by=ctx.user_id,
        decided_at=now,
        decision_note="Issued by the State after statutory assessment",
        created_by=ctx.user_id,
    )
    plan.content_sha256 = plan_digest(plan)
    session.add(plan)
    await session.flush()
    p.stage = "statutory_plan"
    r.status, r.plan_id = "issued", plan.id
    await session.flush()
    await notifications.notify(
        session,
        await iam.users_with(session, MANAGE, p.scope_node_id),
        category="send",
        title="A statutory plan has been issued",
        body="The State has issued a statutory plan. It replaces the school's plan.",
        link=link,
        source=("send_statutory_plan", plan.id),
    )
    first = await _given_name(session, p.learner_id)
    told = await notifications.notify(
        session,
        (await notifications.guardian_users(session, {p.learner_id})).get(p.learner_id, set()),
        category="send",
        title=f"{first}'s statutory plan",
        body=f"The State has issued a statutory plan for {first}. Read it in the portal and "
        "tell the school whether you agree.",
        link=family_link,
        source=("send_plan", plan.id),
    )
    if told:
        plan.parents_told_at = now
        await session.flush()
    await _log(session, p, "state", f"Issued statutory plan version {plan.version}")
    return await _statutory_view(session, cipher, r, p)


# --------------------------------------------------------------------------- exam boards


async def apply_to_board(
    session: AsyncSession, cipher: FieldCipher, arrangement_id: uuid.UUID, series_id: uuid.UUID
) -> ProfileView:
    """Apply for the arrangement in an exam series the learner is entered for."""
    a, p = await _child(session, AccessArrangement, arrangement_id)
    _require_open(p)
    if not _live(a.starts_on, a.ends_on, a.ended_at):
        raise Conflict("the arrangement is not in place")
    entry = (
        await session.execute(
            select(ExamEntry)
            .join(ExamSeries, ExamSeries.id == ExamEntry.series_id)
            .where(
                ExamEntry.series_id == series_id,
                ExamEntry.learner_id == a.learner_id,
                ExamEntry.status == "entered",
                ExamSeries.institution_id == p.institution_id,
                ExamSeries.status == "open",
                ExamSeries.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if entry is None:
        raise ValidationFailed("the learner is not entered for an open series with that id")
    taken = await _rows(
        session,
        select(ArrangementApplication).where(
            ArrangementApplication.arrangement_id == a.id,
            ArrangementApplication.series_id == series_id,
            ArrangementApplication.status != "withdrawn",
        ),
    )
    if taken:
        raise Conflict("this arrangement has already been applied for in that series")
    ctx = current_context()
    assert ctx.user_id is not None
    session.add(
        ArrangementApplication(
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            arrangement_id=a.id,
            series_id=series_id,
            entry_id=entry.id,
            learner_id=a.learner_id,
            applied_by=ctx.user_id,
            applied_at=utcnow(),
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, p, "manage")


async def _series_for(session: AsyncSession, series_id: uuid.UUID) -> ExamSeries:
    s = (
        await session.execute(
            select(ExamSeries)
            .where(
                ExamSeries.id == series_id,
                ExamSeries.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if s is None or not await _holds(session, MANAGE, s.scope_node_id):
        raise NotFound("series not found")
    return s


async def _board_view(session: AsyncSession, s: ExamSeries) -> SeriesArrangements:
    rows = (
        await session.execute(
            select(ArrangementApplication, AccessArrangement, ExamEntry.candidate_number)
            .join(AccessArrangement, AccessArrangement.id == ArrangementApplication.arrangement_id)
            .join(ExamEntry, ExamEntry.id == ArrangementApplication.entry_id)
            .where(ArrangementApplication.series_id == s.id)
            .order_by(
                ExamEntry.candidate_number,
                AccessArrangement.kind,
                ArrangementApplication.applied_at.desc(),
                ArrangementApplication.id.desc(),
            )
            .execution_options(**BYPASS)
        )
    ).all()
    names = await _learner_names(session, (x.learner_id for x, _, _ in rows))
    return SeriesArrangements(
        s.id,
        (await _series_names(session, [s.id]))[s.id],
        (await _institution(session, s.institution_id)).name,
        s.centre_number,
        s.status,
        [
            BoardApplication(
                x.id,
                names.get(x.learner_id, ""),
                number,
                a.kind,
                a.extra_time_percent,
                a.evidence,
                x.status,
                x.applied_at,
                x.body_reference,
                x.decided_on,
                x.note,
            )
            for x, a, number in rows
        ],
    )


async def board_arrangements(session: AsyncSession) -> list[SeriesArrangements]:
    """Open series, and series with applications, at the schools whose SEND register I run."""
    with_apps = select(ArrangementApplication.series_id)
    series: list[ExamSeries] = await _rows(
        session,
        select(ExamSeries)
        .where(
            ExamSeries.tenant_id == current_context().tenant_id,
            (ExamSeries.status == "open") | ExamSeries.id.in_(with_apps),
        )
        .order_by(ExamSeries.year.desc(), ExamSeries.exam_code),
    )
    out = []
    for s in series:
        if await _holds(session, MANAGE, s.scope_node_id):
            out.append(await _board_view(session, s))
    return out


async def board_series(session: AsyncSession, series_id: uuid.UUID) -> SeriesArrangements:
    return await _board_view(session, await _series_for(session, series_id))


async def arrangements_csv(session: AsyncSession, series_id: uuid.UUID) -> str:
    """The list for the board: one row per arrangement applied for, with the evidence."""
    v = await board_series(session, series_id)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(
        [
            "centre_number",
            "candidate_number",
            "candidate_name",
            "arrangement",
            "extra_time_percent",
            "evidence",
            "status",
            "body_reference",
        ]
    )
    for x in v.applications:
        if x.status == "withdrawn":
            continue
        w.writerow(
            [
                v.centre_number or "",
                x.candidate_number,
                x.learner_name,
                x.kind,
                x.extra_time_percent if x.extra_time_percent is not None else "",
                x.evidence,
                x.status,
                x.body_reference or "",
            ]
        )
    return out.getvalue()


async def _application(
    session: AsyncSession, application_id: uuid.UUID
) -> tuple[ArrangementApplication, ExamSeries]:
    x = (
        await session.execute(
            select(ArrangementApplication)
            .where(
                ArrangementApplication.id == application_id,
                ArrangementApplication.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if x is None:
        raise NotFound("application not found")
    return x, await _series_for(session, x.series_id)


async def record_board_decision(
    session: AsyncSession,
    application_id: uuid.UUID,
    *,
    approved: bool,
    decided_on: date | None = None,
    body_reference: str | None = None,
    note: str | None = None,
) -> SeriesArrangements:
    """What the board decided, with its reference. A refusal says why."""
    x, s = await _application(session, application_id)
    if x.status != "applied":
        raise Conflict(f"the application is {x.status}")
    on = decided_on or today()
    if on > today():
        raise ValidationFailed("the decision cannot be in the future")
    ref = _optional(body_reference, "the board's reference", 60)
    text = _optional(note, "the note") if approved else _text(note, "the board's reason", 5)
    x.status = "approved" if approved else "declined"
    x.decided_on, x.body_reference, x.note = on, ref, text
    x.recorded_by = current_context().user_id
    await session.flush()
    return await _board_view(session, s)


async def withdraw_application(
    session: AsyncSession, application_id: uuid.UUID, *, reason: str
) -> SeriesArrangements:
    x, s = await _application(session, application_id)
    if x.status == "withdrawn":
        raise Conflict("the application is withdrawn")
    why = _text(reason, "the reason", 5)
    x.status, x.note = "withdrawn", why
    x.recorded_by = current_context().user_id
    await session.flush()
    return await _board_view(session, s)


# --------------------------------------------------------------------------- handover


async def _transfer_away(session: AsyncSession, p: SendProfile) -> LearnerTransfer | None:
    return (
        (
            await session.execute(
                select(LearnerTransfer)
                .where(
                    LearnerTransfer.learner_id == p.learner_id,
                    LearnerTransfer.from_institution_id == p.institution_id,
                    LearnerTransfer.status == "accepted",
                )
                .order_by(LearnerTransfer.decided_at.desc())
                .limit(1)
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .first()
    )


async def _between(
    session: AsyncSession, one: uuid.UUID, other: uuid.UUID
) -> AbstractContextManager[RequestContext]:
    """A handover changes rows at both schools: once the caller's right has been checked, work
    at the office above both, for this purpose only (as a learner transfer does)."""
    shared = await governance.lowest_common_ancestor(session, one, other)
    return use_context(replace(current_context(), scope_node_id=shared, purpose="send-handover"))


async def send_handover(
    session: AsyncSession,
    cipher: FieldCipher,
    profile_id: uuid.UUID,
    *,
    note: str | None = None,
    link: str | None = None,
) -> ProfileView:
    """To the school the learner transferred to. Its SENCOs are told."""
    p = await _profile(session, profile_id)
    await _require_manage(session, p)
    _require_open(p)
    t = await _transfer_away(session, p)
    if t is None:
        raise Conflict("the learner has not transferred from this school")
    if (
        await session.execute(
            select(ProfileHandover.id)
            .where(ProfileHandover.profile_id == p.id, ProfileHandover.status == "sent")
            .execution_options(**BYPASS)
        )
    ).first():
        raise Conflict("a handover is already waiting")
    to = await _institution(session, t.to_institution_id)
    ctx = current_context()
    assert ctx.user_id is not None
    h = ProfileHandover(
        tenant_id=ctx.tenant_id,
        scope_node_id=to.scope_node_id,  # the receiving school sees it
        profile_id=p.id,
        from_institution_id=p.institution_id,
        to_institution_id=to.id,
        transfer_id=t.id,
        note=_optional(note, "the note", 1000),
        sent_by=ctx.user_id,
        sent_at=utcnow(),
        status="sent",
        created_by=ctx.user_id,
    )
    with await _between(session, p.scope_node_id, to.scope_node_id):
        session.add(h)
        await session.flush()
    await notifications.notify(
        session,
        await iam.users_with(session, MANAGE, to.scope_node_id),
        category="send",
        title="A SEND profile to accept",
        body="A learner who joined your school has a SEND profile. Accept the handover.",
        link=link,
        source=("send_handover", h.id),
    )
    return await _view(session, cipher, p, "manage")


async def incoming_handovers(session: AsyncSession) -> list[HandoverView]:
    items: list[ProfileHandover] = list(
        (
            await session.execute(
                select(ProfileHandover)
                .where(ProfileHandover.status == "sent")
                .order_by(ProfileHandover.sent_at, ProfileHandover.id)
            )
        ).scalars()
    )  # scope-filtered
    mine = [h for h in items if await _holds(session, MANAGE, h.scope_node_id)]
    return await _handover_views(session, mine)


async def _handover(session: AsyncSession, handover_id: uuid.UUID) -> ProfileHandover:
    h = (
        await session.execute(
            select(ProfileHandover)
            .where(
                ProfileHandover.id == handover_id,
                ProfileHandover.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if h is None:
        raise NotFound("handover not found")
    return h


async def accept_handover(
    session: AsyncSession, cipher: FieldCipher, handover_id: uuid.UUID
) -> ProfileView:
    """A SENCO at the receiving school takes the profile on, with its plans, adjustments,
    arrangements and involvement. The sending school loses access."""
    h = await _handover(session, handover_id)
    if h.status != "sent":
        raise Conflict(f"the handover is {h.status}")
    to = await _institution(session, h.to_institution_id)
    if not await _holds(session, MANAGE, to.scope_node_id):
        raise Forbidden("a SEND coordinator at the receiving school accepts it")
    p = await _profile(session, h.profile_id)
    ctx = current_context()
    with await _between(session, p.scope_node_id, to.scope_node_id):
        p.institution_id, p.scope_node_id = to.id, to.scope_node_id
        moving: list[Any] = []
        for model in (SupportPlan, Adjustment, AccessArrangement, Involvement):
            moving.extend(await _rows(session, select(model).where(model.profile_id == p.id)))
        for row in moving:
            row.scope_node_id = to.scope_node_id
            if isinstance(row, SupportPlan):
                row.institution_id = to.id
        h.status, h.accepted_by, h.accepted_at = "accepted", ctx.user_id, utcnow()
        await session.flush()
        await _log(session, p, "handover", None)
    return await _view(session, cipher, p, "manage")


async def withdraw_handover(
    session: AsyncSession, cipher: FieldCipher, handover_id: uuid.UUID
) -> ProfileView:
    h = await _handover(session, handover_id)
    p = await _profile(session, h.profile_id)
    await _require_manage(session, p)
    if h.status != "sent":
        raise Conflict(f"the handover is {h.status}")
    with await _between(session, p.scope_node_id, h.scope_node_id):
        h.status = "withdrawn"
        await session.flush()
    return await _view(session, cipher, p, "manage")


# --------------------------------------------------------------------------- dashboard


async def summary(session: AsyncSession, institution_ids: list[uuid.UUID]) -> Summary:
    """Counts at these schools, with any count from 1 to 4 suppressed (§13)."""
    ids = institution_ids or [uuid.UUID(int=0)]

    async def count(q: Any) -> int:
        return int((await session.execute(q.execution_options(**BYPASS))).scalar_one())

    enrolled = await count(
        select(func.count(func.distinct(Enrolment.learner_id))).where(
            Enrolment.institution_id.in_(ids), Enrolment.status == "active"
        )
    )
    open_profile = (SendProfile.institution_id.in_(ids), SendProfile.status == "open")
    with_profile = await count(select(func.count()).select_from(SendProfile).where(*open_profile))
    by_stage = {
        s: _suppress(
            await count(
                select(func.count())
                .select_from(SendProfile)
                .where(*open_profile, SendProfile.stage == s)
            )
        )
        for s in STAGES
    }
    needs: dict[str, int] = {}
    for (need,) in (
        await session.execute(
            select(SendProfile.primary_need).where(*open_profile).execution_options(**BYPASS)
        )
    ).all():
        needs[need] = needs.get(need, 0) + 1
    active = (
        SupportPlan.institution_id.in_(ids),
        SupportPlan.status == "active",
    )
    d = today()
    live_adjustments = 0
    for a in await _rows(
        session,
        select(Adjustment)
        .join(SendProfile, SendProfile.id == Adjustment.profile_id)
        .where(*open_profile, Adjustment.ended_at.is_(None)),
    ):
        live_adjustments += _live(a.starts_on, a.ends_on, a.ended_at)
    arrangements = 0
    for x in await _rows(
        session,
        select(AccessArrangement)
        .join(SendProfile, SendProfile.id == AccessArrangement.profile_id)
        .where(*open_profile, AccessArrangement.ended_at.is_(None)),
    ):
        arrangements += _live(x.starts_on, x.ends_on, x.ended_at)
    rate = (
        round(100 * with_profile / enrolled, 1)
        if enrolled and with_profile >= SUPPRESS_BELOW
        else None
    )
    return Summary(
        enrolled,
        _suppress(with_profile),
        rate,
        by_stage,
        {n: _suppress(c) for n, c in sorted(needs.items())},
        _suppress(await count(select(func.count()).select_from(SupportPlan).where(*active))),
        _suppress(
            await count(
                select(func.count())
                .select_from(SupportPlan)
                .where(*active, SupportPlan.review_due < d)
            )
        ),
        _suppress(live_adjustments),
        _suppress(arrangements),
    )
