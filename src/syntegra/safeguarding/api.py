"""Safeguarding: concerns, cases, chronology, referrals, disclosures and handover (CEDA §8.5,
ADR-041).

* **Concerns.** Any member of staff raises a concern about a learner at their school in two taps:
  the learner, what kind, what they saw, and whether the child is in immediate danger. The school,
  the time and where it happened are filled in. The reporter gets a receipt and never sees the
  concern again. The school's DSLs are told at once, without any detail.
* **Triage.** A DSL (``safeguarding_case:manage``) opens a case, adds the concern to the child's
  open case, or records no further action with a reason. Nothing is ever deleted.
* **Who sees a case.** The school's DSLs, and the deputies the case's lead names. Anyone else who
  holds ``safeguarding_case:view`` there (the head, the State) can see that a case exists, and can
  open it only by break-glass: a reason, four hours' access, the DSLs told, a review within a day.
  Every opening is logged.
* **The chronology** is encrypted with the safeguarding key and hashed when written; each read
  checks the hash. A correction is a new entry naming the one it corrects.
* **Referrals, disclosures, closure, legal hold.** Parents see nothing unless a DSL records a
  decision to release. Closing sets the date the record may be disposed of (the child's 25th
  birthday, or 25 years from closure when the birth date is not known); a legal hold stops that.
* **Handover.** When the child has transferred, the lead sends the case to the receiving school;
  a DSL there accepts it and the case moves, with its chronology. The sending school's team loses
  access.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.canonical import canonical_json
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import safeguarding_case_reference, uuid7
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.learners.models import Enrolment, Learner, LearnerTransfer
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications
from syntegra.platform.crypto import FieldCipher
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.safeguarding.models import (
    AGENCIES,
    CATEGORIES,
    ENTRY_KINDS,
    RECIPIENTS,
    RISKS,
    BreakGlass,
    CaseAccess,
    CaseEntry,
    CaseMember,
    Concern,
    Disclosure,
    Handover,
    Referral,
    SafeguardingCase,
)

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
MANAGE = "safeguarding_case:manage"
VIEW = "safeguarding_case:view"
BREAK_GLASS_HOURS = 4
REVIEW_WITHIN = timedelta(hours=24)
RETAIN_YEARS = 25
MAX_TEXT = 4000
OPEN_STATUSES = ("open", "referred", "monitoring")


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class Receipt:
    """All the reporter keeps."""

    id: uuid.UUID
    raised_at: datetime
    institution_name: str


@dataclass(frozen=True, slots=True)
class ConcernView:
    id: uuid.UUID
    institution_id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    reporter_name: str
    raised_at: datetime
    category: str
    immediate_danger: bool
    text: str
    context: dict[str, Any] | None
    status: str
    case_reference: str | None
    triage_reason: str | None


@dataclass(frozen=True, slots=True)
class CaseRow:
    id: uuid.UUID
    reference: str
    institution_id: uuid.UUID
    institution_name: str
    status: str
    opened_at: datetime
    closed_at: datetime | None
    # Shown only to those who may open the case.
    learner_id: uuid.UUID | None
    learner_name: str | None
    risk: str | None
    access: str  # "team", "break_glass" or "exists"


@dataclass(frozen=True, slots=True)
class EntryView:
    id: uuid.UUID
    kind: str
    occurred_at: datetime
    text: str
    recorded_by_name: str | None
    recorded_at: datetime
    corrects_id: uuid.UUID | None
    intact: bool


@dataclass(frozen=True, slots=True)
class MemberView:
    user_id: uuid.UUID
    name: str
    role: str
    added_at: datetime


@dataclass(frozen=True, slots=True)
class ReferralView:
    id: uuid.UUID
    agency: str
    agency_name: str
    sent_on: date
    their_reference: str | None
    outcome: str | None
    outcome_on: date | None


@dataclass(frozen=True, slots=True)
class DisclosureView:
    id: uuid.UUID
    recipient_kind: str
    recipient: str
    decision: str
    what: str
    reason: str
    decided_by_name: str | None
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class AccessView:
    user_name: str | None
    action: str
    at: datetime


@dataclass(frozen=True, slots=True)
class BreakGlassView:
    id: uuid.UUID
    user_name: str | None
    reason: str
    opened_at: datetime
    expires_at: datetime
    reviewed_at: datetime | None
    review_note: str | None
    overdue: bool


@dataclass(frozen=True, slots=True)
class HandoverView:
    id: uuid.UUID
    case_id: uuid.UUID
    case_reference: str
    learner_name: str
    from_institution_name: str
    to_institution_name: str
    sent_at: datetime
    status: str
    accepted_at: datetime | None


@dataclass(frozen=True, slots=True)
class CaseView:
    case: CaseRow
    date_of_birth: date | None
    closure_reason: str | None
    legal_hold: bool
    legal_hold_reason: str | None
    retain_until: date | None
    can_manage: bool
    team: list[MemberView]
    entries: list[EntryView]
    referrals: list[ReferralView]
    disclosures: list[DisclosureView]
    handovers: list[HandoverView]
    # The lead's view only: who opened the case, and break-glass openings to review.
    access_log: list[AccessView] | None
    break_glass: list[BreakGlassView] | None
    # Where the child went, when they have transferred and the case has not followed yet.
    transferred_to: str | None


@dataclass(frozen=True, slots=True)
class Summary:
    """Counts only (§13): no child, reporter or content."""

    open_cases: int
    new_concerns: int
    concerns_30_days: int
    open_referrals: int
    handovers_waiting: int
    break_glass_to_review: int


# --------------------------------------------------------------------------- helpers


def _text(value: str, what: str, low: int = 1, high: int = MAX_TEXT) -> str:
    v = value.strip()
    if not low <= len(v) <= high:
        raise ValidationFailed(f"{what} is {low} to {high} characters")
    return v


def _seal(cipher: FieldCipher, tenant: uuid.UUID, table: str, row: uuid.UUID, text: str) -> bytes:
    return cipher.encrypt(text, tenant_id=tenant, table=f"sg.{table}", column="body", row_id=row)


def _open(cipher: FieldCipher, tenant: uuid.UUID, table: str, row: uuid.UUID, blob: bytes) -> str:
    return cipher.decrypt(blob, tenant_id=tenant, table=f"sg.{table}", column="body", row_id=row)


def entry_digest(
    case_id: uuid.UUID, kind: str, occurred_at: datetime, text: str, by: uuid.UUID | None
) -> str:
    """SHA-256 (hex) of an entry's canonical form, taken when it is written."""
    return hashlib.sha256(
        canonical_json(
            {
                "case": str(case_id),
                "kind": kind,
                "at": occurred_at.replace(tzinfo=None).isoformat(timespec="seconds"),
                "text": text,
                "by": str(by) if by else None,
            }
        )
    ).hexdigest()


async def _learner_brief(
    session: AsyncSession, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, date | None]]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Learner.id, Person.given_name, Person.family_name, Person.date_of_birth)
        .join(Person, Person.id == Learner.person_id)
        .where(Learner.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {i: (f"{g} {f}", dob) for i, g, f, dob in rows.all()}


async def _institutions(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Institution.id, Institution.name)
        .where(Institution.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {i: n for i, n in rows.all()}


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    inst = (
        await session.execute(
            select(Institution)
            .where(
                Institution.id == institution_id,
                Institution.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFound("institution not found")
    return inst


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    return await iam.user_names(
        session, current_context().tenant_id, [i for i in set(ids) if i is not None]
    )


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    user = current_context().user_id
    if user is None:
        return False
    d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)
    return d.allowed


async def _case(session: AsyncSession, case_id: uuid.UUID) -> SafeguardingCase:
    """Read without the scope filter; every caller then checks who may see it."""
    c = (
        await session.execute(
            select(SafeguardingCase)
            .where(
                SafeguardingCase.id == case_id,
                SafeguardingCase.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("case not found")
    return c


async def _member(session: AsyncSession, c: SafeguardingCase, user: uuid.UUID | None) -> bool:
    if user is None:
        return False
    row = (
        await session.execute(
            select(CaseMember.id)
            .where(
                CaseMember.case_id == c.id,
                CaseMember.user_id == user,
                CaseMember.removed_at.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).first()
    return row is not None


async def _live_glass(session: AsyncSession, c: SafeguardingCase, user: uuid.UUID | None) -> bool:
    if user is None:
        return False
    row = (
        await session.execute(
            select(BreakGlass.id)
            .where(
                BreakGlass.case_id == c.id,
                BreakGlass.user_id == user,
                BreakGlass.expires_at > utcnow(),
            )
            .execution_options(**BYPASS)
        )
    ).first()
    return row is not None


async def _access(session: AsyncSession, c: SafeguardingCase) -> str:
    """How the caller may reach this case: "manage" (a DSL here), "team", "break_glass",
    "exists" (may know of it) or "none"."""
    user = current_context().user_id
    if await _holds(session, MANAGE, c.scope_node_id):
        return "manage"
    if await _member(session, c, user):
        return "team"
    if await _live_glass(session, c, user):
        return "break_glass"
    if await _holds(session, VIEW, c.scope_node_id):
        return "exists"
    return "none"


async def _require_manage(session: AsyncSession, c: SafeguardingCase) -> None:
    if not await _holds(session, MANAGE, c.scope_node_id):
        raise Forbidden("only the school's designated safeguarding leads can do this")


async def _require_team(session: AsyncSession, c: SafeguardingCase) -> str:
    access = await _access(session, c)
    if access not in ("manage", "team"):
        raise Forbidden("only the case's team can do this")
    return access


def _require_open(c: SafeguardingCase) -> None:
    if c.status == "closed":
        raise Conflict("the case is closed")


async def _add_entry(
    session: AsyncSession,
    cipher: FieldCipher,
    c: SafeguardingCase,
    kind: str,
    text: str,
    occurred_at: datetime | None = None,
    corrects_id: uuid.UUID | None = None,
) -> CaseEntry:
    ctx = current_context()
    now = utcnow()
    at = (occurred_at or now).replace(tzinfo=None, microsecond=0)
    e = CaseEntry(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=c.scope_node_id,
        case_id=c.id,
        kind=kind,
        occurred_at=at,
        recorded_by=ctx.user_id,
        recorded_at=now,
        corrects_id=corrects_id,
        created_by=ctx.user_id,
    )
    e.body_enc = _seal(cipher, ctx.tenant_id, "case_entry", e.id, text)
    e.content_sha256 = entry_digest(c.id, kind, at, text, ctx.user_id)
    session.add(e)
    return e


async def _dsls(session: AsyncSession, scope_id: uuid.UUID) -> set[uuid.UUID]:
    return await iam.users_with(session, MANAGE, scope_id)


async def _next_reference(session: AsyncSession) -> str:
    year = today().year
    prefix = f"SG-{year}-"
    last = (
        await session.execute(
            select(func.max(SafeguardingCase.reference))
            .where(
                SafeguardingCase.tenant_id == current_context().tenant_id,
                SafeguardingCase.reference.like(f"{prefix}%"),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    return safeguarding_case_reference(year, int(last[len(prefix) :]) + 1 if last else 1)


# --------------------------------------------------------------------------- concerns


async def raise_concern(
    session: AsyncSession,
    cipher: FieldCipher,
    *,
    learner_id: uuid.UUID,
    category: str,
    what: str,
    immediate_danger: bool = False,
    context: dict[str, Any] | None = None,
    link: str | None = None,
) -> Receipt:
    """Against the learner's school today. The caller's right is checked at that school."""
    if category not in CATEGORIES:
        raise ValidationFailed(f"the kind of concern is one of {', '.join(CATEGORIES)}")
    text = _text(what, "what you saw or were told", 10)
    ctx = current_context()
    enrolment = (
        await session.execute(
            select(Enrolment)
            .where(
                Enrolment.learner_id == learner_id,
                Enrolment.tenant_id == ctx.tenant_id,
                Enrolment.status == "active",
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if enrolment is None:
        raise NotFound("this learner is not enrolled at a school")
    inst = await _institution(session, enrolment.institution_id)
    if not await _holds(session, "safeguarding_concern:record", inst.scope_node_id):
        raise Forbidden("you can raise a concern about learners at your own school")
    now = utcnow()
    cn = Concern(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        learner_id=learner_id,
        reporter_id=ctx.user_id,
        raised_at=now,
        category=category,
        immediate_danger=immediate_danger,
        context={k: str(v) for k, v in (context or {}).items() if v is not None} or None,
        status="new",
        created_by=ctx.user_id,
    )
    cn.body_enc = _seal(cipher, ctx.tenant_id, "concern", cn.id, text)
    session.add(cn)
    await session.flush()
    await notifications.notify(
        session,
        await _dsls(session, inst.scope_node_id),
        category="emergency" if immediate_danger else "system",
        title=(
            "Safeguarding concern: a child may be in immediate danger"
            if immediate_danger
            else "New safeguarding concern to triage"
        ),
        body=f"Raised at {inst.name}. Open Safeguarding to read it.",
        link=link,
        source=("sg_concern", cn.id),
    )
    return Receipt(cn.id, now, inst.name)


async def _concern_views(
    session: AsyncSession, cipher: FieldCipher, items: list[Concern]
) -> list[ConcernView]:
    learners = await _learner_brief(session, (c.learner_id for c in items))
    people = await _names(session, (c.reporter_id for c in items))
    refs = dict(
        (
            await session.execute(
                select(SafeguardingCase.id, SafeguardingCase.reference)
                .where(SafeguardingCase.id.in_([c.case_id for c in items if c.case_id]))
                .execution_options(**BYPASS)
            )
        ).all()
    )
    return [
        ConcernView(
            c.id,
            c.institution_id,
            c.learner_id,
            learners.get(c.learner_id, ("", None))[0],
            people.get(c.reporter_id, "A member of staff"),
            c.raised_at,
            c.category,
            c.immediate_danger,
            _open(cipher, c.tenant_id, "concern", c.id, c.body_enc),
            c.context,
            c.status,
            refs.get(c.case_id) if c.case_id else None,
            c.triage_reason,
        )
        for c in items
    ]


async def concerns(
    session: AsyncSession, cipher: FieldCipher, *, waiting_only: bool = True
) -> list[ConcernView]:
    """Concerns raised in the caller's scope, newest first (the router checks the right)."""
    q = select(Concern).order_by(Concern.immediate_danger.desc(), Concern.raised_at.desc())
    if waiting_only:
        q = q.where(Concern.status == "new")
    return await _concern_views(
        session, cipher, list((await session.execute(q.limit(200))).scalars())
    )


async def _concern(session: AsyncSession, concern_id: uuid.UUID) -> Concern:
    c = (
        await session.execute(select(Concern).where(Concern.id == concern_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("concern not found")
    return c


async def triage(
    session: AsyncSession,
    cipher: FieldCipher,
    concern_id: uuid.UUID,
    *,
    decision: str,
    risk: str | None = None,
    case_id: uuid.UUID | None = None,
    reason: str | None = None,
) -> ConcernView:
    """``open`` a case (with a risk), add the concern to the child's open case (``add``), or
    record ``no_further_action`` with a reason."""
    cn = await _concern(session, concern_id)
    if not await _holds(session, MANAGE, cn.scope_node_id):
        raise Forbidden("only the school's designated safeguarding leads triage concerns")
    if cn.status != "new":
        raise Conflict("this concern has been triaged")
    ctx = current_context()
    now = utcnow()
    text = _open(cipher, cn.tenant_id, "concern", cn.id, cn.body_enc)
    if decision == "no_further_action":
        cn.triage_reason = _text(reason or "", "the reason", 5, 500)
        cn.status = "no_further_action"
    elif decision in ("open", "add"):
        if decision == "open":
            if risk not in RISKS:
                raise ValidationFailed(f"the risk is one of {', '.join(RISKS)}")
            c = SafeguardingCase(
                tenant_id=ctx.tenant_id,
                scope_node_id=cn.scope_node_id,
                reference=await _next_reference(session),
                institution_id=cn.institution_id,
                learner_id=cn.learner_id,
                status="open",
                risk=risk,
                opened_at=now,
                created_by=ctx.user_id,
            )
            session.add(c)
            await session.flush()
            session.add(
                CaseMember(
                    tenant_id=ctx.tenant_id,
                    scope_node_id=c.scope_node_id,
                    case_id=c.id,
                    user_id=ctx.user_id,
                    role="lead",
                    added_by=ctx.user_id,
                    added_at=now,
                    created_by=ctx.user_id,
                )
            )
        else:
            if case_id is None:
                raise ValidationFailed("name the case to add the concern to")
            c = await _case(session, case_id)
            if c.learner_id != cn.learner_id or c.institution_id != cn.institution_id:
                raise ValidationFailed("add a concern to the same child's case at this school")
            _require_open(c)
        cn.case_id = c.id
        cn.status = "linked"
        cn.triage_reason = reason.strip() if reason and reason.strip() else None
        await _add_entry(
            session,
            cipher,
            c,
            "concern",
            f"Concern ({cn.category.replace('_', ' ')}"
            f"{', immediate danger' if cn.immediate_danger else ''}): {text}",
            occurred_at=cn.raised_at,
        )
    else:
        raise ValidationFailed("the decision is open, add or no_further_action")
    cn.triaged_by = ctx.user_id
    cn.triaged_at = now
    await session.flush()
    return (await _concern_views(session, cipher, [cn]))[0]


# --------------------------------------------------------------------------- cases


async def _case_rows(session: AsyncSession, items: list[SafeguardingCase]) -> list[CaseRow]:
    learners = await _learner_brief(session, (c.learner_id for c in items))
    insts = await _institutions(session, (c.institution_id for c in items))
    out = []
    for c in items:
        access = await _access(session, c)
        if access == "none":
            continue
        shown = access in ("manage", "team", "break_glass")
        out.append(
            CaseRow(
                c.id,
                c.reference,
                c.institution_id,
                insts.get(c.institution_id, ""),
                c.status,
                c.opened_at,
                c.closed_at,
                c.learner_id if shown else None,
                learners.get(c.learner_id, ("", None))[0] if shown else None,
                c.risk if shown else None,
                "team" if access in ("manage", "team") else access,
            )
        )
    return out


async def cases(session: AsyncSession, *, include_closed: bool = False) -> list[CaseRow]:
    """Cases at the caller's schools that they may reach, and those they are on the team of."""
    user = current_context().user_id
    in_scope = select(SafeguardingCase)
    if not include_closed:
        in_scope = in_scope.where(SafeguardingCase.status != "closed")
    found = {c.id: c for c in (await session.execute(in_scope.limit(500))).scalars()}
    mine = (
        select(SafeguardingCase)
        .join(CaseMember, CaseMember.case_id == SafeguardingCase.id)
        .where(CaseMember.user_id == user, CaseMember.removed_at.is_(None))
        .execution_options(**BYPASS)
    )
    for c in (await session.execute(mine)).scalars():
        if include_closed or c.status != "closed":
            found.setdefault(c.id, c)
    items = sorted(found.values(), key=lambda c: c.opened_at, reverse=True)
    return await _case_rows(session, items)


async def get_case(session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID) -> CaseView:
    """Opens the case: allowed to its team and live break-glass holders, and logged."""
    c = await _case(session, case_id)
    access = await _access(session, c)
    if access not in ("manage", "team", "break_glass"):
        raise Forbidden(
            "only the school's safeguarding team can open this case",
            next_action="If you must see it, use break-glass and give your reason.",
        )
    ctx = current_context()
    assert ctx.user_id is not None
    session.add(
        CaseAccess(
            tenant_id=ctx.tenant_id,
            scope_node_id=c.scope_node_id,
            case_id=c.id,
            user_id=ctx.user_id,
            action="view",
            at=utcnow(),
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, c, access)


async def _view(
    session: AsyncSession, cipher: FieldCipher, c: SafeguardingCase, access: str
) -> CaseView:
    row = (await _case_rows(session, [c]))[0]
    brief = await _learner_brief(session, [c.learner_id])
    members = list(
        (
            await session.execute(
                select(CaseMember)
                .where(CaseMember.case_id == c.id, CaseMember.removed_at.is_(None))
                .order_by(CaseMember.added_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    entries = list(
        (
            await session.execute(
                select(CaseEntry)
                .where(CaseEntry.case_id == c.id)
                .order_by(CaseEntry.occurred_at, CaseEntry.recorded_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    referrals = list(
        (
            await session.execute(
                select(Referral)
                .where(Referral.case_id == c.id)
                .order_by(Referral.sent_on)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    disclosures = list(
        (
            await session.execute(
                select(Disclosure)
                .where(Disclosure.case_id == c.id)
                .order_by(Disclosure.decided_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    handovers = list(
        (
            await session.execute(
                select(Handover)
                .where(Handover.case_id == c.id)
                .order_by(Handover.sent_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    manage = access == "manage"
    log: list[CaseAccess] = []
    glass: list[BreakGlass] = []
    if manage:
        log = list(
            (
                await session.execute(
                    select(CaseAccess)
                    .where(CaseAccess.case_id == c.id)
                    .order_by(CaseAccess.at.desc())
                    .limit(100)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        glass = list(
            (
                await session.execute(
                    select(BreakGlass)
                    .where(BreakGlass.case_id == c.id)
                    .order_by(BreakGlass.opened_at.desc())
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
    names = await _names(
        session,
        [m.user_id for m in members]
        + [e.recorded_by for e in entries]
        + [d.decided_by for d in disclosures]
        + [a.user_id for a in log]
        + [g.user_id for g in glass],
    )
    texts = []
    for e in entries:
        t = _open(cipher, e.tenant_id, "case_entry", e.id, e.body_enc)
        intact = entry_digest(c.id, e.kind, e.occurred_at, t, e.recorded_by) == e.content_sha256
        texts.append(
            EntryView(
                e.id,
                e.kind,
                e.occurred_at,
                t,
                names.get(e.recorded_by) if e.recorded_by else None,
                e.recorded_at,
                e.corrects_id,
                intact,
            )
        )
    now = utcnow()
    transferred_to = None
    if c.status != "closed" and not any(h.status == "sent" for h in handovers):
        away = await _transfer_away(session, c)
        if away is not None:
            transferred_to = (await _institutions(session, [away.to_institution_id])).get(
                away.to_institution_id
            )
    return CaseView(
        row,
        brief.get(c.learner_id, ("", None))[1],
        c.closure_reason,
        c.legal_hold,
        c.legal_hold_reason,
        c.retain_until,
        manage,
        [MemberView(m.user_id, names.get(m.user_id, ""), m.role, m.added_at) for m in members],
        texts,
        [
            ReferralView(
                r.id, r.agency, r.agency_name, r.sent_on, r.their_reference, r.outcome, r.outcome_on
            )
            for r in referrals
        ],
        [
            DisclosureView(
                d.id,
                d.recipient_kind,
                d.recipient,
                d.decision,
                d.what,
                d.reason,
                names.get(d.decided_by),
                d.decided_at,
            )
            for d in disclosures
        ],
        await _handover_views(session, handovers),
        [AccessView(names.get(a.user_id), a.action, a.at) for a in log] if manage else None,
        [
            BreakGlassView(
                g.id,
                names.get(g.user_id),
                g.reason,
                g.opened_at,
                g.expires_at,
                g.reviewed_at,
                g.review_note,
                g.reviewed_at is None and now - g.opened_at > REVIEW_WITHIN,
            )
            for g in glass
        ]
        if manage
        else None,
        transferred_to,
    )


async def add_entry(
    session: AsyncSession,
    cipher: FieldCipher,
    case_id: uuid.UUID,
    *,
    kind: str,
    text: str,
    occurred_at: datetime | None = None,
    corrects_id: uuid.UUID | None = None,
) -> CaseView:
    c = await _case(session, case_id)
    access = await _require_team(session, c)
    _require_open(c)
    if kind not in ENTRY_KINDS:
        raise ValidationFailed(f"the kind of entry is one of {', '.join(ENTRY_KINDS)}")
    body = _text(text, "the entry")
    if occurred_at is not None:
        if occurred_at.tzinfo is not None:  # stored as naive UTC
            occurred_at = occurred_at.astimezone(UTC).replace(tzinfo=None)
        if occurred_at > utcnow().replace(tzinfo=None) + timedelta(minutes=5):
            raise ValidationFailed("an entry records something that has happened")
    if corrects_id is not None:
        old = (
            await session.execute(
                select(CaseEntry.case_id)
                .where(CaseEntry.id == corrects_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
        if old != c.id:
            raise ValidationFailed("a correction names an entry of the same case")
    await _add_entry(session, cipher, c, kind, body, occurred_at, corrects_id)
    await session.flush()
    return await _view(session, cipher, c, access)


async def update_case(
    session: AsyncSession,
    cipher: FieldCipher,
    case_id: uuid.UUID,
    *,
    status: str | None = None,
    risk: str | None = None,
    note: str,
) -> CaseView:
    """Change the status (open, referred, monitoring) or the risk, saying why."""
    c = await _case(session, case_id)
    await _require_manage(session, c)
    _require_open(c)
    why = _text(note, "the reason", 5, 500)
    if status is not None and status not in OPEN_STATUSES:
        raise ValidationFailed("the status is open, referred or monitoring; close it instead")
    if risk is not None and risk not in RISKS:
        raise ValidationFailed(f"the risk is one of {', '.join(RISKS)}")
    changes = []
    if status is not None and status != c.status:
        changes.append(f"status {c.status} → {status}")
        c.status = status
    if risk is not None and risk != c.risk:
        changes.append(f"risk {c.risk} → {risk}")
        c.risk = risk
    if not changes:
        raise ValidationFailed("nothing changed")
    await _add_entry(session, cipher, c, "status", f"{'; '.join(changes).capitalize()}: {why}")
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def add_member(
    session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID, user_id: uuid.UUID
) -> CaseView:
    """A deputy must hold ``safeguarding_case:view`` at the school."""
    c = await _case(session, case_id)
    await _require_manage(session, c)
    _require_open(c)
    d = await iam.check(session, user_id=user_id, permission=VIEW, target_scope_id=c.scope_node_id)
    if not d.allowed:
        raise ValidationFailed("a deputy must hold the right to view safeguarding cases here")
    if await _member(session, c, user_id):
        raise Conflict("already on the team")
    ctx = current_context()
    session.add(
        CaseMember(
            tenant_id=ctx.tenant_id,
            scope_node_id=c.scope_node_id,
            case_id=c.id,
            user_id=user_id,
            role="deputy",
            added_by=ctx.user_id,
            added_at=utcnow(),
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def remove_member(
    session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID, user_id: uuid.UUID
) -> CaseView:
    c = await _case(session, case_id)
    await _require_manage(session, c)
    m = (
        await session.execute(
            select(CaseMember)
            .where(
                CaseMember.case_id == c.id,
                CaseMember.user_id == user_id,
                CaseMember.removed_at.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if m is None:
        raise NotFound("not on the team")
    if m.role == "lead":
        raise Conflict("the lead stays on the team")
    m.removed_at = utcnow()
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def refer(
    session: AsyncSession,
    cipher: FieldCipher,
    case_id: uuid.UUID,
    *,
    agency: str,
    agency_name: str,
    sent_on: date,
    their_reference: str | None = None,
) -> CaseView:
    c = await _case(session, case_id)
    await _require_manage(session, c)
    _require_open(c)
    if agency not in AGENCIES:
        raise ValidationFailed(f"the agency is one of {', '.join(AGENCIES)}")
    if sent_on > today():
        raise ValidationFailed("record a referral once it is made")
    ctx = current_context()
    name = _text(agency_name, "the agency's name", 2, 200)
    session.add(
        Referral(
            tenant_id=ctx.tenant_id,
            scope_node_id=c.scope_node_id,
            case_id=c.id,
            agency=agency,
            agency_name=name,
            sent_on=sent_on,
            their_reference=(their_reference or "").strip()[:64] or None,
            referred_by=ctx.user_id,
            created_by=ctx.user_id,
        )
    )
    c.status = "referred"
    await _add_entry(
        session, cipher, c, "referral", f"Referred to {name} ({agency.replace('_', ' ')})"
    )
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def record_outcome(
    session: AsyncSession,
    cipher: FieldCipher,
    referral_id: uuid.UUID,
    *,
    outcome: str,
    outcome_on: date,
) -> CaseView:
    r = (
        await session.execute(
            select(Referral).where(Referral.id == referral_id).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None or r.tenant_id != current_context().tenant_id:
        raise NotFound("referral not found")
    c = await _case(session, r.case_id)
    await _require_manage(session, c)
    if outcome_on < r.sent_on or outcome_on > today():
        raise ValidationFailed("the outcome comes after the referral, and not in the future")
    r.outcome = _text(outcome, "the outcome", 2, 500)
    r.outcome_on = outcome_on
    await _add_entry(session, cipher, c, "referral", f"Outcome from {r.agency_name}: {r.outcome}")
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def disclose(
    session: AsyncSession,
    cipher: FieldCipher,
    case_id: uuid.UUID,
    *,
    recipient_kind: str,
    recipient: str,
    decision: str,
    what: str,
    reason: str,
) -> CaseView:
    """Record a decision to release, or withhold, part of the case to someone outside it."""
    c = await _case(session, case_id)
    await _require_manage(session, c)
    if recipient_kind not in RECIPIENTS:
        raise ValidationFailed(f"the recipient is one of {', '.join(RECIPIENTS)}")
    if decision not in ("release", "withhold"):
        raise ValidationFailed("the decision is release or withhold")
    ctx = current_context()
    assert ctx.user_id is not None
    who = _text(recipient, "who it is for", 2, 200)
    d = Disclosure(
        tenant_id=ctx.tenant_id,
        scope_node_id=c.scope_node_id,
        case_id=c.id,
        recipient_kind=recipient_kind,
        recipient=who,
        decision=decision,
        what=_text(what, "what is released or asked for", 2, 500),
        reason=_text(reason, "the reason", 5, 500),
        decided_by=ctx.user_id,
        decided_at=utcnow(),
        created_by=ctx.user_id,
    )
    session.add(d)
    await _add_entry(
        session,
        cipher,
        c,
        "disclosure",
        f"{'Released' if decision == 'release' else 'Withheld'} to {who}: {d.what}. {d.reason}",
    )
    await session.flush()
    return await _view(session, cipher, c, "manage")


def retention_date(closed: date, date_of_birth: date | None) -> date:
    """The child's 25th birthday, or 25 years from closure when it is not known (the
    safeguarding retention class, §16.4), never before the closure."""
    base = closed if date_of_birth is None else date_of_birth
    try:
        until = base.replace(year=base.year + RETAIN_YEARS)
    except ValueError:  # 29 February
        until = base.replace(year=base.year + RETAIN_YEARS, day=28)
    return max(until, closed)


async def close(
    session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID, *, reason: str
) -> CaseView:
    c = await _case(session, case_id)
    await _require_manage(session, c)
    _require_open(c)
    why = _text(reason, "the reason for closing", 10, 500)
    if any(
        h.status == "sent"
        for h in (
            await session.execute(
                select(Handover).where(Handover.case_id == c.id).execution_options(**BYPASS)
            )
        ).scalars()
    ):
        raise Conflict("a handover is waiting; withdraw it first")
    now = utcnow()
    dob = (await _learner_brief(session, [c.learner_id])).get(c.learner_id, ("", None))[1]
    c.status = "closed"
    c.closed_at = now
    c.closure_reason = why
    c.retain_until = retention_date(now.date(), dob)
    await _add_entry(session, cipher, c, "status", f"Closed: {why}")
    await session.flush()
    return await _view(session, cipher, c, "manage")


async def set_legal_hold(
    session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID, *, hold: bool, reason: str
) -> CaseView:
    c = await _case(session, case_id)
    await _require_manage(session, c)
    why = _text(reason, "the reason", 5, 500)
    if c.legal_hold == hold:
        raise Conflict("the case is already " + ("under" if hold else "free of") + " a legal hold")
    c.legal_hold = hold
    c.legal_hold_reason = why if hold else None
    await _add_entry(
        session, cipher, c, "status", f"Legal hold {'placed' if hold else 'lifted'}: {why}"
    )
    await session.flush()
    return await _view(session, cipher, c, "manage")


# --------------------------------------------------------------------------- break-glass


async def break_glass(
    session: AsyncSession,
    cipher: FieldCipher,
    case_id: uuid.UUID,
    *,
    reason: str,
    link: str | None = None,
) -> CaseView:
    """For someone who may know of the case but is not on its team."""
    c = await _case(session, case_id)
    access = await _access(session, c)
    if access in ("manage", "team", "break_glass"):
        raise Conflict("you can already open this case")
    if access != "exists":
        raise Forbidden("you cannot open safeguarding cases here")
    ctx = current_context()
    assert ctx.user_id is not None
    why = _text(reason, "the reason", 20, 500)
    now = utcnow()
    session.add(
        BreakGlass(
            tenant_id=ctx.tenant_id,
            scope_node_id=c.scope_node_id,
            case_id=c.id,
            user_id=ctx.user_id,
            reason=why,
            opened_at=now,
            expires_at=now + timedelta(hours=BREAK_GLASS_HOURS),
            created_by=ctx.user_id,
        )
    )
    session.add(
        CaseAccess(
            tenant_id=ctx.tenant_id,
            scope_node_id=c.scope_node_id,
            case_id=c.id,
            user_id=ctx.user_id,
            action="break_glass",
            at=now,
            created_by=ctx.user_id,
        )
    )
    await session.flush()
    who = (await _names(session, [ctx.user_id])).get(ctx.user_id, "Someone")
    await notifications.notify(
        session,
        await _dsls(session, c.scope_node_id),
        category="system",
        title=f"Break-glass access to case {c.reference}",
        body=f"{who} opened the case. Review it within 24 hours.",
        link=link,
        source=("sg_case", c.id),
    )
    return await _view(session, cipher, c, "break_glass")


async def review_break_glass(
    session: AsyncSession, cipher: FieldCipher, break_glass_id: uuid.UUID, *, note: str
) -> CaseView:
    g = (
        await session.execute(
            select(BreakGlass).where(BreakGlass.id == break_glass_id).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if g is None or g.tenant_id != current_context().tenant_id:
        raise NotFound("break-glass access not found")
    c = await _case(session, g.case_id)
    await _require_manage(session, c)
    if g.reviewed_at is not None:
        raise Conflict("already reviewed")
    if g.user_id == current_context().user_id:
        raise Forbidden("someone else reviews your own break-glass access")
    review = _text(note, "the review", 5, 500)
    g.reviewed_by = current_context().user_id
    g.reviewed_at = utcnow()
    g.review_note = review
    await session.flush()
    return await _view(session, cipher, c, "manage")


# --------------------------------------------------------------------------- handover


async def _transfer_away(session: AsyncSession, c: SafeguardingCase) -> LearnerTransfer | None:
    """The accepted transfer that took the child from the case's school, if any."""
    return (
        (
            await session.execute(
                select(LearnerTransfer)
                .where(
                    LearnerTransfer.learner_id == c.learner_id,
                    LearnerTransfer.from_institution_id == c.institution_id,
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
    return use_context(
        replace(current_context(), scope_node_id=shared, purpose="safeguarding-handover")
    )


async def _handover_views(session: AsyncSession, items: list[Handover]) -> list[HandoverView]:
    if not items:
        return []
    cs = {
        c.id: c
        for c in (
            await session.execute(
                select(SafeguardingCase)
                .where(SafeguardingCase.id.in_([h.case_id for h in items]))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    learners = await _learner_brief(session, (c.learner_id for c in cs.values()))
    insts = await _institutions(
        session, [h.from_institution_id for h in items] + [h.to_institution_id for h in items]
    )
    return [
        HandoverView(
            h.id,
            h.case_id,
            cs[h.case_id].reference,
            learners.get(cs[h.case_id].learner_id, ("", None))[0],
            insts.get(h.from_institution_id, ""),
            insts.get(h.to_institution_id, ""),
            h.sent_at,
            h.status,
            h.accepted_at,
        )
        for h in items
    ]


async def send_handover(
    session: AsyncSession, cipher: FieldCipher, case_id: uuid.UUID, *, link: str | None = None
) -> CaseView:
    """To the school the child transferred to. Its DSLs are told."""
    c = await _case(session, case_id)
    await _require_manage(session, c)
    t = await _transfer_away(session, c)
    if t is None:
        raise Conflict("the child has not transferred from this school")
    if (
        await session.execute(
            select(Handover.id)
            .where(Handover.case_id == c.id, Handover.status == "sent")
            .execution_options(**BYPASS)
        )
    ).first():
        raise Conflict("a handover is already waiting")
    to = await _institution(session, t.to_institution_id)
    ctx = current_context()
    assert ctx.user_id is not None
    h = Handover(
        tenant_id=ctx.tenant_id,
        scope_node_id=to.scope_node_id,  # the receiving school sees it
        case_id=c.id,
        from_institution_id=c.institution_id,
        to_institution_id=to.id,
        transfer_id=t.id,
        sent_by=ctx.user_id,
        sent_at=utcnow(),
        status="sent",
        created_by=ctx.user_id,
    )
    with await _between(session, c.scope_node_id, to.scope_node_id):
        session.add(h)
        await _add_entry(session, cipher, c, "handover", f"Handover sent to {to.name}")
        await session.flush()
    await notifications.notify(
        session,
        await _dsls(session, to.scope_node_id),
        category="system",
        title=f"Safeguarding handover: case {c.reference}",
        body="A child who joined your school has a safeguarding case. Accept the handover.",
        link=link,
        source=("sg_handover", h.id),
    )
    return await _view(session, cipher, c, "manage")


async def _handover(session: AsyncSession, handover_id: uuid.UUID) -> Handover:
    h = (
        await session.execute(
            select(Handover).where(Handover.id == handover_id).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if h is None or h.tenant_id != current_context().tenant_id:
        raise NotFound("handover not found")
    return h


async def incoming_handovers(session: AsyncSession) -> list[HandoverView]:
    """Handovers waiting at the caller's schools (scope-filtered)."""
    items = list(
        (
            await session.execute(
                select(Handover).where(Handover.status == "sent").order_by(Handover.sent_at)
            )
        ).scalars()
    )
    return await _handover_views(session, items)


async def accept_handover(
    session: AsyncSession, cipher: FieldCipher, handover_id: uuid.UUID
) -> CaseView:
    """A DSL at the receiving school takes the case on; the sending team loses access."""
    h = await _handover(session, handover_id)
    if h.status != "sent":
        raise Conflict(f"the handover is {h.status}")
    to = await _institution(session, h.to_institution_id)
    if not await _holds(session, MANAGE, to.scope_node_id):
        raise Forbidden("a designated safeguarding lead at the receiving school accepts it")
    c = await _case(session, h.case_id)
    ctx = current_context()
    now = utcnow()
    with await _between(session, c.scope_node_id, to.scope_node_id):
        for m in (
            await session.execute(
                select(CaseMember)
                .where(CaseMember.case_id == c.id, CaseMember.removed_at.is_(None))
                .execution_options(**BYPASS)
            )
        ).scalars():
            m.removed_at = now
        from_name = (await _institutions(session, [c.institution_id])).get(c.institution_id, "")
        c.institution_id = to.id
        c.scope_node_id = to.scope_node_id
        # Rows that may change follow the case to its new school. Entries, disclosures and the
        # access log are never edited; they are always read through the case.
        moving: list[Referral | BreakGlass | Concern] = []
        for q in (
            select(Referral).where(Referral.case_id == c.id),
            select(BreakGlass).where(BreakGlass.case_id == c.id),
            select(Concern).where(Concern.case_id == c.id),
        ):
            moving.extend((await session.execute(q.execution_options(**BYPASS))).scalars())
        for row in moving:
            row.scope_node_id = to.scope_node_id
        session.add(
            CaseMember(
                tenant_id=ctx.tenant_id,
                scope_node_id=to.scope_node_id,
                case_id=c.id,
                user_id=ctx.user_id,
                role="lead",
                added_by=ctx.user_id,
                added_at=now,
                created_by=ctx.user_id,
            )
        )
        h.status = "accepted"
        h.accepted_by = ctx.user_id
        h.accepted_at = now
        await _add_entry(session, cipher, c, "handover", f"Handover from {from_name} accepted")
        await session.flush()
    return await _view(session, cipher, c, "manage")


async def withdraw_handover(
    session: AsyncSession, cipher: FieldCipher, handover_id: uuid.UUID
) -> CaseView:
    h = await _handover(session, handover_id)
    c = await _case(session, h.case_id)
    await _require_manage(session, c)
    if h.status != "sent":
        raise Conflict(f"the handover is {h.status}")
    with await _between(session, c.scope_node_id, h.scope_node_id):
        h.status = "withdrawn"
        await _add_entry(session, cipher, c, "handover", "Handover withdrawn")
        await session.flush()
    return await _view(session, cipher, c, "manage")


# --------------------------------------------------------------------------- dashboard


async def summary(
    session: AsyncSession,
    institution_ids: list[uuid.UUID],
    tenants: set[uuid.UUID] | None = None,
) -> Summary:
    """Counts beneath the caller's scope for the monitoring dashboard: the caller's tenant and
    the private schools' own tenants under it (``tenants``), for these institutions only."""
    if not institution_ids:
        return Summary(0, 0, 0, 0, 0, 0)
    within = tenants or {current_context().tenant_id}
    since = utcnow() - timedelta(days=30)

    async def count(q: Any) -> int:
        return int((await session.execute(q.execution_options(**BYPASS))).scalar_one())

    cases_here = select(SafeguardingCase.id).where(
        SafeguardingCase.tenant_id.in_(within),
        SafeguardingCase.institution_id.in_(institution_ids),
    )
    return Summary(
        open_cases=await count(
            select(func.count())
            .select_from(SafeguardingCase)
            .where(
                SafeguardingCase.tenant_id.in_(within),
                SafeguardingCase.institution_id.in_(institution_ids),
                SafeguardingCase.status != "closed",
            )
        ),
        new_concerns=await count(
            select(func.count())
            .select_from(Concern)
            .where(
                Concern.tenant_id.in_(within),
                Concern.institution_id.in_(institution_ids),
                Concern.status == "new",
            )
        ),
        concerns_30_days=await count(
            select(func.count())
            .select_from(Concern)
            .where(
                Concern.tenant_id.in_(within),
                Concern.institution_id.in_(institution_ids),
                Concern.raised_at >= since,
            )
        ),
        open_referrals=await count(
            select(func.count())
            .select_from(Referral)
            .where(Referral.case_id.in_(cases_here), Referral.outcome.is_(None))
        ),
        handovers_waiting=await count(
            select(func.count())
            .select_from(Handover)
            .where(
                Handover.tenant_id.in_(within),
                Handover.to_institution_id.in_(institution_ids),
                Handover.status == "sent",
            )
        ),
        break_glass_to_review=await count(
            select(func.count())
            .select_from(BreakGlass)
            .where(BreakGlass.case_id.in_(cases_here), BreakGlass.reviewed_at.is_(None))
        ),
    )
