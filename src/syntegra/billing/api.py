"""Fees, billing and payments (CEDA §25, ADR-033).

* **Fee rules** are set by the State, a board or a school, drafted, then published. A published
  rule is never edited: a revision is a new version that retires the old one the day before it
  starts. Rules that would conflict (same charge, scope and priority, overlapping learners) are
  refused at publish time.
* **Billing runs** price every learner enrolled at an institution for a term or semester:
  preview (with exceptions), approval by someone other than the preparer, then issue. A learner
  is never invoiced twice for the same period.
* **Payments** are recorded by a finance officer (cash, bank transfer, cheque, POS) or made
  online through a payment gateway; an online payment is confirmed only by the gateway's signed
  webhook, and the gateway reference is unique, so a webhook delivered twice is applied once. A
  receipt is issued only for a confirmed payment. Money is allocated to the invoice quoted, then
  the learner's oldest open invoices; anything left waits in the unallocated queue.
* **The ledger** is double-entry and append-only: every invoice, payment, credit note and refund
  posts a balanced journal.
* **Arrears never block schooling.** Registers, results and report cards do not look at fees.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from syntegra.academic.domain import year
from syntegra.academic.models import AcademicPeriod
from syntegra.billing import domain as dom
from syntegra.billing import events
from syntegra.billing.models import (
    AccessFeeSchedule,
    Allocation,
    BankReconciliation,
    BillingRun,
    CreditNote,
    CreditNoteRequest,
    DiscountRule,
    FeeRule,
    FundingAward,
    InstalmentPlan,
    Invoice,
    InvoiceLine,
    LedgerEntry,
    Payment,
    Refund,
    Remittance,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.events import EventEnvelope
from syntegra.core.ids import uuid7
from syntegra.governance import api as governance
from syntegra.hr.models import Staff, StaffPost
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.learners.models import Enrolment, Learner, LearnerGuardian
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications
from syntegra.platform.outbox import publish
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
# A school with nobody else able to approve: the one who asked confirms only after this long.
SOLE_OFFICER_WAIT = timedelta(hours=24)
STACKING_SETTING = "billing.discount_stacking"
OVERDUE_GRACE_DAYS = 0

# Ledger accounts (chart of accounts per institution; §25.3 "account").
A_RECEIVABLE = "1100 Fees receivable"
A_FUNDING = "1200 Funding receivable"  # + ":" + source
A_BANK = "1000 Bank and cash"
A_INCOME = "4000 Fee income"  # + ":" + charge
A_DISCOUNT = "4900 Discounts allowed"
A_CREDIT = "4910 Credit notes"
A_UNALLOCATED = "2100 Unallocated receipts"


def _emit(session: AsyncSession, row: Any, aggregate: str, event: str, **payload: Any) -> None:
    ctx = current_context()
    publish(
        session,
        EventEnvelope(
            event_type=event,
            tenant_id=row.tenant_id,
            scope_node_id=row.scope_node_id,
            aggregate_type=aggregate,
            aggregate_id=row.id,
            actor_id=ctx.user_id,
            correlation_id=ctx.correlation_id,
            payload=payload,
        ),
    )


def naira(minor: int) -> str:
    return f"₦{minor / 100:,.2f}"


async def _number(session: AsyncSession, prefix: str) -> str:
    ctx = current_context()
    y = today().year
    n = await next_value(session, ctx.tenant_id, f"{prefix}:{y}")
    return f"{prefix}-{y}-{n:06d}"


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    i = (
        await session.execute(select(Institution).where(Institution.id == institution_id))
    ).scalar_one_or_none()
    if i is None:
        raise NotFound("institution not found in your scope")
    return i


async def _period(session: AsyncSession, period_id: uuid.UUID) -> AcademicPeriod:
    p = (
        await session.execute(
            select(AcademicPeriod).where(AcademicPeriod.id == period_id).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if p is None or p.kind == "session":
        raise NotFound("term or semester not found")
    return p


async def _names(session: AsyncSession, learner_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not learner_ids:
        return {}
    rows = await session.execute(
        select(Learner.id, Person.given_name, Person.family_name)
        .join(Person, Person.id == Learner.person_id)
        .where(Learner.id.in_(learner_ids))
        .execution_options(**BYPASS)
    )
    return {i: f"{g} {f}" for i, g, f in rows}


# --------------------------------------------------------------------------- ledger


async def _post(
    session: AsyncSession,
    scope_id: uuid.UUID,
    memo: str,
    lines: list[tuple[str, int, int]],
    *,
    invoice_id: uuid.UUID | None = None,
    payment_id: uuid.UUID | None = None,
    currency: str = "NGN",
    at: datetime | None = None,
) -> uuid.UUID:
    """Post one balanced journal: (account, debit, credit) lines, zero lines dropped. ``at`` is
    the day the money moved (a payment's receipt date), so the bank reconciliation puts it in
    the right month; by default, now."""
    lines = [x for x in lines if x[1] or x[2]]
    if not dom.ledger_balanced([(d, c) for _, d, c in lines]):
        raise ValueError(f"unbalanced journal: {lines}")
    ctx = current_context()
    jid = uuid7()
    for account, d, c in lines:
        session.add(
            LedgerEntry(
                tenant_id=ctx.tenant_id,
                scope_node_id=scope_id,
                journal_id=jid,
                account=account,
                debit_minor=d,
                credit_minor=c,
                currency=currency,
                memo=memo[:120],
                invoice_id=invoice_id,
                payment_id=payment_id,
                at=at or utcnow(),
            )
        )
    return jid


@dataclass(frozen=True, slots=True)
class BalanceRow:
    account: str
    debit_minor: int
    credit_minor: int


async def trial_balance(session: AsyncSession, institution_id: uuid.UUID) -> list[BalanceRow]:
    inst = await _institution(session, institution_id)
    rows = await session.execute(
        select(
            LedgerEntry.account,
            func.sum(LedgerEntry.debit_minor),
            func.sum(LedgerEntry.credit_minor),
        )
        .where(
            LedgerEntry.tenant_id == inst.tenant_id,
            LedgerEntry.scope_node_id == inst.scope_node_id,
        )
        .group_by(LedgerEntry.account)
        .order_by(LedgerEntry.account)
    )
    return [BalanceRow(a, int(d or 0), int(c or 0)) for a, d, c in rows]


# --------------------------------------------------------------------------- fee rules


@dataclass(frozen=True, slots=True)
class RuleIn:
    charge_code: str
    name: str
    amount_minor: int
    effective_from: date
    period: str = "term"
    priority: int = 100
    levels: list[str] | None = None
    years: list[str] | None = None
    institution_types: list[str] | None = None
    ownership: str | None = None
    currency: str = "NGN"


@dataclass(frozen=True, slots=True)
class RuleView:
    id: uuid.UUID
    charge_code: str
    charge: str
    name: str
    amount_minor: int
    currency: str
    period: str
    priority: int
    levels: list[str] | None
    years: list[str] | None
    institution_types: list[str] | None
    ownership: str | None
    status: str
    version: int
    effective_from: date
    effective_to: date | None
    scope_node_id: uuid.UUID
    set_here: bool


def _rview(r: FeeRule, here: uuid.UUID) -> RuleView:
    return RuleView(
        r.id,
        r.charge_code,
        dom.CHARGES.get(r.charge_code, r.charge_code),
        r.name,
        r.amount_minor,
        r.currency,
        r.period,
        r.priority,
        r.levels,
        r.years,
        r.institution_types,
        r.ownership,
        r.status,
        r.version,
        r.effective_from,
        r.effective_to,
        r.scope_node_id,
        r.scope_node_id == here,
    )


def _check_rule(data: RuleIn) -> None:
    if data.charge_code not in dom.CHARGES:
        raise ValidationFailed(f"unknown charge {data.charge_code!r}")
    if data.period not in dom.PERIODS:
        raise ValidationFailed("a charge is per term (or semester) or once per session")
    if data.amount_minor < 0:
        raise ValidationFailed("an amount cannot be negative")
    if not 1 <= data.priority <= 1000:
        raise ValidationFailed("priority is between 1 and 1000")
    if data.ownership not in (None, "public", "private"):
        raise ValidationFailed("ownership is public or private")
    for y in data.years or []:
        try:
            year(y)
        except ValueError as e:
            raise ValidationFailed(str(e)) from None
    if len(" ".join(data.name.split())) < 3:
        raise ValidationFailed("give the fee a name")


def _clean(values: list[str] | None, case: Callable[[str], str] = str.lower) -> list[str] | None:
    """Trimmed, de-duplicated and in the case the learner's facts use (levels and types lower,
    charge codes upper); None (everyone) when nothing is left."""
    out = sorted({case(v.strip()) for v in values or [] if v.strip()})
    return out or None


async def create_rule(session: AsyncSession, data: RuleIn) -> RuleView:
    """A draft fee rule at the caller's level."""
    _check_rule(data)
    ctx = current_context()
    r = FeeRule(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        charge_code=data.charge_code,
        name=" ".join(data.name.split()),
        amount_minor=data.amount_minor,
        currency=data.currency,
        period=data.period,
        priority=data.priority,
        levels=_clean(data.levels),
        years=_clean([year(y).code for y in data.years] if data.years else None, str.upper),
        institution_types=_clean(data.institution_types),
        ownership=data.ownership,
        effective_from=data.effective_from,
    )
    session.add(r)
    await session.flush()
    return _rview(r, ctx.scope_node_id)


async def _rule(session: AsyncSession, rule_id: uuid.UUID) -> FeeRule:
    r = (await session.execute(select(FeeRule).where(FeeRule.id == rule_id))).scalar_one_or_none()
    if r is None:
        raise NotFound("fee rule not found at your level")
    return r


def _dom_rule(r: FeeRule, depth: int = 0) -> dom.Rule:
    return dom.Rule(
        id=r.id,
        charge_code=r.charge_code,
        amount_minor=r.amount_minor,
        priority=r.priority,
        scope_depth=depth,
        scope_id=r.scope_node_id,
        levels=frozenset(r.levels) if r.levels else None,
        years=frozenset(r.years) if r.years else None,
        institution_types=frozenset(r.institution_types) if r.institution_types else None,
        ownership=r.ownership,
        period=r.period,
    )


async def revise_rule(session: AsyncSession, rule_id: uuid.UUID, data: RuleIn) -> RuleView:
    """A new draft version of a published rule; publishing it retires the old one."""
    old = await _rule(session, rule_id)
    if old.status != "published":
        raise Conflict("only a published rule is revised; edit a draft by replacing it")
    if data.charge_code != old.charge_code:
        raise ValidationFailed("a revision keeps the same charge")
    if data.effective_from <= old.effective_from:
        raise ValidationFailed("a revision starts after the version it replaces")
    v = await create_rule(session, data)
    new = await _rule(session, v.id)
    new.version, new.supersedes_id = old.version + 1, old.id
    await session.flush()
    return _rview(new, current_context().scope_node_id)


async def publish_rule(session: AsyncSession, rule_id: uuid.UUID) -> RuleView:
    ctx = current_context()
    r = await _rule(session, rule_id)
    if r.scope_node_id != ctx.scope_node_id:
        raise Forbidden("a rule is published at the level that set it")
    if r.status != "draft":
        raise Conflict("this rule is already published or retired")
    others = (
        await session.execute(
            select(FeeRule).where(
                FeeRule.scope_node_id == r.scope_node_id,
                FeeRule.status == "published",
                FeeRule.charge_code == r.charge_code,
                or_(FeeRule.effective_to.is_(None), FeeRule.effective_to >= r.effective_from),
            )
        )
    ).scalars()
    live = [_dom_rule(o) for o in others if o.id != r.supersedes_id]
    try:
        dom.check_publishable(_dom_rule(r), live)
    except dom.RuleConflict as e:
        raise Conflict(str(e)) from None
    if r.supersedes_id:
        old = await _rule(session, r.supersedes_id)
        old.status, old.effective_to = "retired", r.effective_from - timedelta(days=1)
    r.status, r.published_by, r.published_at = "published", ctx.user_id, utcnow()
    await session.flush()
    _emit(session, r, "fee_rule", events.RULE_PUBLISHED, charge=r.charge_code, version=r.version)
    return _rview(r, ctx.scope_node_id)


async def retire_rule(session: AsyncSession, rule_id: uuid.UUID, from_date: date) -> RuleView:
    ctx = current_context()
    r = await _rule(session, rule_id)
    if r.scope_node_id != ctx.scope_node_id:
        raise Forbidden("a rule is retired at the level that set it")
    if r.status == "draft":
        await session.delete(r)
        await session.flush()
        return _rview(r, ctx.scope_node_id)
    if r.status != "published":
        raise Conflict("this rule is already retired")
    if from_date <= r.effective_from:
        raise ValidationFailed("retire it after the day it took effect")
    r.status, r.effective_to = "retired", from_date - timedelta(days=1)
    await session.flush()
    return _rview(r, ctx.scope_node_id)


async def _visible_scopes(session: AsyncSession, scope_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """The scope and those above it, with each one's depth (level)."""
    ids = await governance.ancestor_ids(session, scope_id) | {scope_id}
    out: dict[uuid.UUID, int] = {}
    for i in ids:
        out[i] = (await governance.get_scope_node(session, i)).level
    return out


async def rules(session: AsyncSession, *, include_retired: bool = False) -> list[RuleView]:
    """Rules that apply here: set at this level and above."""
    ctx = current_context()
    scopes = await _visible_scopes(session, ctx.scope_node_id)
    stmt = select(FeeRule).where(FeeRule.scope_node_id.in_(scopes)).execution_options(**BYPASS)
    if not include_retired:
        stmt = stmt.where(FeeRule.status != "retired")
    rows = (await session.execute(stmt)).scalars()
    out = [_rview(r, ctx.scope_node_id) for r in rows if r.tenant_id == ctx.tenant_id]
    out.sort(key=lambda v: (list(dom.CHARGES).index(v.charge_code), -v.priority, v.name))
    return out


async def _effective_rules(session: AsyncSession, scope_id: uuid.UUID, on: date) -> list[dom.Rule]:
    ctx = current_context()
    scopes = await _visible_scopes(session, scope_id)
    rows = (
        await session.execute(
            select(FeeRule)
            .where(
                FeeRule.tenant_id == ctx.tenant_id,
                FeeRule.scope_node_id.in_(scopes),
                FeeRule.status.in_(("published", "retired")),
                FeeRule.effective_from <= on,
                or_(FeeRule.effective_to.is_(None), FeeRule.effective_to >= on),
            )
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [_dom_rule(r, scopes[r.scope_node_id]) for r in rows]


# --------------------------------------------------------------------------- discounts, awards


@dataclass(frozen=True, slots=True)
class DiscountView:
    id: uuid.UUID
    kind: str
    name: str
    percent_bp: int
    charges: list[str] | None
    min_child: int
    status: str
    set_here: bool


async def add_discount(
    session: AsyncSession,
    kind: str,
    name: str,
    percent_bp: int,
    charges: list[str] | None = None,
    min_child: int = 2,
) -> DiscountView:
    ctx = current_context()
    if kind not in dom.DISCOUNT_KINDS:
        raise ValidationFailed("a discount is a sibling or a staff child's discount")
    if not 1 <= percent_bp <= dom.BP:
        raise ValidationFailed("a discount is between 0.01% and 100%")
    if charges and set(charges) - set(dom.CHARGES):
        raise ValidationFailed("unknown charge in the discount")
    if kind == "sibling" and min_child < 2:
        raise ValidationFailed("a sibling discount starts from the second child")
    d = DiscountRule(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        kind=kind,
        name=" ".join(name.split()),
        percent_bp=percent_bp,
        charges=_clean(charges, str.upper),
        min_child=min_child,
    )
    session.add(d)
    await session.flush()
    return DiscountView(d.id, kind, d.name, percent_bp, d.charges, min_child, d.status, True)


async def end_discount(session: AsyncSession, discount_id: uuid.UUID) -> None:
    ctx = current_context()
    d = (
        await session.execute(select(DiscountRule).where(DiscountRule.id == discount_id))
    ).scalar_one_or_none()
    if d is None or d.scope_node_id != ctx.scope_node_id:
        raise NotFound("discount not found at your level")
    d.status = "ended"
    await session.flush()


async def discounts(session: AsyncSession, scope_id: uuid.UUID | None = None) -> list[DiscountView]:
    ctx = current_context()
    here = scope_id or ctx.scope_node_id
    scopes = await _visible_scopes(session, here)
    rows = (
        await session.execute(
            select(DiscountRule)
            .where(
                DiscountRule.tenant_id == ctx.tenant_id,
                DiscountRule.scope_node_id.in_(scopes),
                DiscountRule.status == "active",
            )
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [
        DiscountView(
            d.id, d.kind, d.name, d.percent_bp, d.charges, d.min_child, d.status,
            d.scope_node_id == ctx.scope_node_id,
        )
        for d in rows
    ]  # fmt: skip


@dataclass(frozen=True, slots=True)
class AwardIn:
    learner_id: uuid.UUID
    source: str
    funder: str
    starts_on: date
    percent_bp: int | None = None
    amount_minor: int | None = None
    charges: list[str] | None = None
    ends_on: date | None = None


@dataclass(frozen=True, slots=True)
class AwardView:
    id: uuid.UUID
    learner_id: uuid.UUID
    source: str
    funder: str
    percent_bp: int | None
    amount_minor: int | None
    charges: list[str] | None
    starts_on: date
    ends_on: date | None
    status: str


def _aview(a: FundingAward) -> AwardView:
    return AwardView(
        a.id, a.learner_id, a.source, a.funder, a.percent_bp, a.amount_minor, a.charges,
        a.starts_on, a.ends_on, a.status,
    )  # fmt: skip


async def _learner(session: AsyncSession, learner_id: uuid.UUID) -> Learner:
    x = (
        await session.execute(select(Learner).where(Learner.id == learner_id))
    ).scalar_one_or_none()
    if x is None:
        raise NotFound("learner not found in your scope")
    return x


async def add_award(session: AsyncSession, data: AwardIn) -> AwardView:
    """Record funding for a learner (a scholarship, a sponsor, government capitation)."""
    ctx = current_context()
    learner = await _learner(session, data.learner_id)
    if data.source not in dom.FUNDING_ORDER:
        raise ValidationFailed("funding is government, scholarship, sponsor or employer")
    if (data.percent_bp is None) == (data.amount_minor is None):
        raise ValidationFailed("give a percentage or a fixed amount per period, not both")
    if data.percent_bp is not None and not 1 <= data.percent_bp <= dom.BP:
        raise ValidationFailed("a percentage is between 0.01% and 100%")
    if data.amount_minor is not None and data.amount_minor <= 0:
        raise ValidationFailed("a fixed amount must be more than zero")
    if data.ends_on and data.ends_on < data.starts_on:
        raise ValidationFailed("funding ends after it starts")
    if data.charges and set(data.charges) - set(dom.CHARGES):
        raise ValidationFailed("unknown charge in the award")
    if len(data.funder.strip()) < 2:
        raise ValidationFailed("say who provides the funding")
    a = FundingAward(
        tenant_id=ctx.tenant_id,
        scope_node_id=learner.scope_node_id,
        learner_id=learner.id,
        source=data.source,
        funder=" ".join(data.funder.split()),
        percent_bp=data.percent_bp,
        amount_minor=data.amount_minor,
        charges=_clean(data.charges, str.upper),
        starts_on=data.starts_on,
        ends_on=data.ends_on,
    )
    session.add(a)
    await session.flush()
    return _aview(a)


async def end_award(session: AsyncSession, award_id: uuid.UUID, on: date) -> AwardView:
    a = (
        await session.execute(select(FundingAward).where(FundingAward.id == award_id))
    ).scalar_one_or_none()
    if a is None:
        raise NotFound("award not found")
    if on < a.starts_on:
        raise ValidationFailed("an award ends after it starts")
    a.ends_on, a.status = on, "ended"
    await session.flush()
    return _aview(a)


async def awards(session: AsyncSession, learner_id: uuid.UUID) -> list[AwardView]:
    await _learner(session, learner_id)
    rows = (
        await session.execute(
            select(FundingAward)
            .where(FundingAward.learner_id == learner_id)
            .order_by(FundingAward.starts_on)
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [_aview(a) for a in rows]


# --------------------------------------------------------------------------- billing runs


@dataclass(frozen=True, slots=True)
class RunView:
    id: uuid.UUID
    institution_id: uuid.UUID
    period_id: uuid.UUID
    status: str
    due_on: date
    prepared_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    issued_at: datetime | None
    totals: dict[str, Any]
    exceptions: list[dict[str, Any]]
    preview: list[dict[str, Any]]


def _runview(r: BillingRun) -> RunView:
    return RunView(
        r.id, r.institution_id, r.period_id, r.status, r.due_on, r.prepared_by, r.approved_by,
        r.issued_at, r.totals, r.exceptions, r.preview,
    )  # fmt: skip


async def _stacking(session: AsyncSession, scope_id: uuid.UUID) -> str:
    v = await governance.resolve_config(session, scope_id, STACKING_SETTING)
    return v if v in dom.STACKING else "best"


async def _staff_people(
    session: AsyncSession, institution_id: uuid.UUID, on: date
) -> set[uuid.UUID]:
    rows = await session.execute(
        select(Staff.person_id)
        .join(StaffPost, StaffPost.staff_id == Staff.id)
        .where(
            StaffPost.institution_id == institution_id,
            StaffPost.start_date <= on,
            or_(StaffPost.end_date.is_(None), StaffPost.end_date >= on),
            Staff.status == "active",
        )
        .execution_options(**BYPASS)
    )
    return {r[0] for r in rows}


async def _price(
    session: AsyncSession, inst: Institution, period: AcademicPeriod
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """(per-learner preview, exceptions, totals) for an institution's term."""
    on = period.starts_on
    enrolments = list(
        (
            await session.execute(
                select(Enrolment)
                .where(
                    Enrolment.institution_id == inst.id,
                    Enrolment.session_id == period.parent_id,
                    Enrolment.status == "active",
                )
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    learner_ids = {e.learner_id for e in enrolments}
    names = await _names(session, learner_ids)
    rules_ = await _effective_rules(session, inst.scope_node_id, on)
    disc = [
        dom.Discount(d.id, d.kind, d.percent_bp, frozenset(d.charges) if d.charges else None,
                     d.min_child)
        for d in await discounts(session, inst.scope_node_id)
    ]  # fmt: skip
    stacking = await _stacking(session, inst.scope_node_id)
    award_rows = (
        await session.execute(
            select(FundingAward)
            .where(
                FundingAward.learner_id.in_(learner_ids or {uuid7()}),
                FundingAward.starts_on <= on,
                or_(FundingAward.ends_on.is_(None), FundingAward.ends_on >= on),
            )
            .execution_options(**BYPASS)
        )
    ).scalars()
    by_learner: dict[uuid.UUID, list[dom.Award]] = defaultdict(list)
    for a in award_rows:
        by_learner[a.learner_id].append(
            dom.Award(a.id, a.source, a.percent_bp, a.amount_minor,
                      frozenset(a.charges) if a.charges else None)
        )  # fmt: skip
    invoiced = {
        r[0]
        for r in await session.execute(
            select(Invoice.learner_id)
            .where(
                Invoice.institution_id == inst.id,
                Invoice.period_id == period.id,
                Invoice.status != "void",
            )
            .execution_options(**BYPASS)
        )
    }
    # Siblings: learners at this institution who share a guardian with parental responsibility.
    links = (
        await session.execute(
            select(LearnerGuardian.learner_id, LearnerGuardian.guardian_person_id)
            .where(
                LearnerGuardian.learner_id.in_(learner_ids or {uuid7()}),
                LearnerGuardian.valid_to.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).all()
    guardians: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for lid, gid in links:
        guardians[lid].add(gid)
    staff = await _staff_people(session, inst.id, on)
    first_part = period.seq == 1
    preview: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    # Children in order of first enrolment: the eldest at the school is the first child.
    order = sorted(enrolments, key=lambda e: (e.valid_from, e.learner_id.bytes))
    rank: dict[uuid.UUID, int] = {}
    seen_by_guardian: dict[uuid.UUID, int] = defaultdict(int)
    for e in order:
        gs = guardians[e.learner_id]
        n = max((seen_by_guardian[g] for g in gs), default=0) + 1
        for g in gs:
            seen_by_guardian[g] += 1
        rank[e.learner_id] = n
    for e in sorted(enrolments, key=lambda e: names.get(e.learner_id, "")):
        lid, name = e.learner_id, names.get(e.learner_id, "")
        if lid in invoiced:
            exceptions.append({"learner_id": str(lid), "name": name, "why": "already invoiced"})
            continue
        y = year(e.year_code)
        facts = dom.Facts(y.level, y.code, inst.institution_type, inst.ownership)
        chosen = dom.select_rules(rules_, facts, first_part=first_part)
        if not chosen:
            exceptions.append(
                {"learner_id": str(lid), "name": name, "why": "no fee applies to this learner"}
            )
            continue
        mine = [
            d
            for d in disc
            if (d.kind == "sibling" and rank[lid] >= d.min_child)
            or (d.kind == "staff_child" and guardians[lid] & staff)
        ]
        bill = dom.compute(chosen, mine, by_learner.get(lid, []), stacking=stacking)
        preview.append(
            {
                "learner_id": str(lid),
                "enrolment_id": str(e.id),
                "name": name,
                "year_code": e.year_code,
                "lines": [
                    {
                        "charge_code": x.charge_code,
                        "rule_id": str(x.rule_id),
                        "gross": x.gross,
                        "discount": x.discount,
                        "funding": [
                            {"source": s, "award_id": str(a), "amount": m} for s, a, m in x.funding
                        ],
                        "liability": x.liability,
                    }
                    for x in bill.lines
                ],
                "gross": bill.gross,
                "discount": bill.discount,
                "funded": bill.funded,
                "liability": bill.liability,
            }
        )
    totals = {
        "learners": len(preview),
        "gross": sum(p["gross"] for p in preview),
        "discount": sum(p["discount"] for p in preview),
        "funded": sum(p["funded"] for p in preview),
        "liability": sum(p["liability"] for p in preview),
        "stacking": stacking,
    }
    return preview, exceptions, totals


async def prepare_run(
    session: AsyncSession, institution_id: uuid.UUID, period_id: uuid.UUID, due_on: date
) -> RunView:
    ctx = current_context()
    inst = await _institution(session, institution_id)
    period = await _period(session, period_id)
    if due_on < period.starts_on - timedelta(days=60) or due_on > period.ends_on:
        raise ValidationFailed("the due date falls in (or shortly before) the term")
    if (
        await session.execute(
            select(BillingRun.id).where(
                BillingRun.institution_id == inst.id,
                BillingRun.period_id == period.id,
                BillingRun.status.in_(("preview", "approved")),
            )
        )
    ).first():
        raise Conflict("a billing run for this term is already waiting: approve or cancel it")
    preview, exceptions, totals = await _price(session, inst, period)
    r = BillingRun(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        period_id=period.id,
        due_on=due_on,
        prepared_by=ctx.user_id,
        preview=preview,
        exceptions=exceptions,
        totals=totals,
    )
    session.add(r)
    await session.flush()
    return _runview(r)


async def _run(session: AsyncSession, run_id: uuid.UUID) -> BillingRun:
    r = (
        await session.execute(select(BillingRun).where(BillingRun.id == run_id))
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("billing run not found")
    return r


async def get_run(session: AsyncSession, run_id: uuid.UUID) -> RunView:
    return _runview(await _run(session, run_id))


async def runs(session: AsyncSession, institution_id: uuid.UUID) -> list[RunView]:
    await _institution(session, institution_id)
    rows = (
        await session.execute(
            select(BillingRun)
            .where(BillingRun.institution_id == institution_id)
            .order_by(BillingRun.created_at.desc())
        )
    ).scalars()
    return [_runview(r) for r in rows]


async def approve_run(session: AsyncSession, run_id: uuid.UUID) -> RunView:
    ctx = current_context()
    r = await _run(session, run_id)
    if r.status != "preview":
        raise Conflict("only a run in preview is approved")
    if r.prepared_by is not None and r.prepared_by == ctx.user_id:
        raise Forbidden("someone other than the preparer approves a billing run")
    if not r.preview:
        raise ValidationFailed("there is nothing to bill in this run")
    r.status, r.approved_by, r.approved_at = "approved", ctx.user_id, utcnow()
    await session.flush()
    return _runview(r)


async def cancel_run(session: AsyncSession, run_id: uuid.UUID) -> RunView:
    r = await _run(session, run_id)
    if r.status not in ("preview", "approved"):
        raise Conflict("an issued run is not cancelled: raise credit notes instead")
    r.status = "cancelled"
    await session.flush()
    return _runview(r)


async def issue_run(session: AsyncSession, run_id: uuid.UUID) -> RunView:
    """Issue the invoices exactly as approved, and post each to the ledger."""
    ctx = current_context()
    r = await _run(session, run_id)
    if r.status != "approved":
        raise Conflict("a run is approved before it is issued")
    issued = 0
    told: list[Invoice] = []
    for p in r.preview:
        lid = uuid.UUID(p["learner_id"])
        if (
            await session.execute(
                select(Invoice.id)
                .where(
                    Invoice.learner_id == lid,
                    Invoice.institution_id == r.institution_id,
                    Invoice.period_id == r.period_id,
                )
                .execution_options(**BYPASS)
            )
        ).first():
            continue  # invoiced since the preview: never twice
        inv = Invoice(
            tenant_id=ctx.tenant_id,
            scope_node_id=r.scope_node_id,
            number=await _number(session, "INV"),
            learner_id=lid,
            institution_id=r.institution_id,
            period_id=r.period_id,
            run_id=r.id,
            gross_minor=p["gross"],
            discount_minor=p["discount"],
            funded_minor=p["funded"],
            liability_minor=p["liability"],
            issued_on=today(),
            due_on=r.due_on,
            status="open" if p["liability"] > 0 else "paid",
        )
        session.add(inv)
        await session.flush()
        journal: list[tuple[str, int, int]] = [(A_RECEIVABLE, p["liability"], 0)]
        for x in p["lines"]:
            session.add(
                InvoiceLine(
                    tenant_id=ctx.tenant_id,
                    scope_node_id=r.scope_node_id,
                    invoice_id=inv.id,
                    charge_code=x["charge_code"],
                    description=dom.CHARGES[x["charge_code"]],
                    rule_id=uuid.UUID(x["rule_id"]),
                    gross_minor=x["gross"],
                    discount_minor=x["discount"],
                    funding=x["funding"],
                    liability_minor=x["liability"],
                )
            )
            journal.append((f"{A_INCOME}:{x['charge_code']}", 0, x["gross"]))
            journal.append((A_DISCOUNT, x["discount"], 0))
            for f in x["funding"]:
                journal.append((f"{A_FUNDING}:{f['source']}", f["amount"], 0))
        await _post(session, r.scope_node_id, f"Invoice {inv.number}", journal, invoice_id=inv.id)
        issued += 1
        if inv.liability_minor > 0:
            told.append(inv)
    r.status, r.issued_at = "issued", utcnow()
    r.totals = {**r.totals, "issued": issued}
    await session.flush()
    _emit(session, r, "billing_run", events.RUN_ISSUED, invoices=issued)
    families = await notifications.guardian_users(session, {i.learner_id for i in told})
    for i in told:
        await notifications.notify(
            session, families.get(i.learner_id, set()), category="fees",
            title=f"School fees: invoice {i.number}",
            body=f"{naira(i.liability_minor)} to pay by {i.due_on:%d %b %Y}.",
            link="/app/fees", source=("invoice", i.id),
        )  # fmt: skip
    return _runview(r)


# --------------------------------------------------------------------------- invoices


@dataclass(frozen=True, slots=True)
class LineView:
    charge_code: str
    description: str
    gross_minor: int
    discount_minor: int
    funding: list[dict[str, Any]]
    liability_minor: int


@dataclass(frozen=True, slots=True)
class InvoiceView:
    id: uuid.UUID
    number: str
    learner_id: uuid.UUID
    learner_name: str
    institution_id: uuid.UUID
    institution_name: str
    period_id: uuid.UUID
    period_name: str
    currency: str
    gross_minor: int
    discount_minor: int
    funded_minor: int
    liability_minor: int
    paid_minor: int
    credited_minor: int
    balance_minor: int
    issued_on: date
    due_on: date
    status: str
    overdue: bool
    lines: list[LineView] = field(default_factory=list)
    payments: list[dict[str, Any]] = field(default_factory=list)
    credit_notes: list[dict[str, Any]] = field(default_factory=list)
    instalments: list[dict[str, Any]] | None = None
    credit_requests: list[dict[str, Any]] = field(default_factory=list)  # waiting (ADR-062)


def balance(i: Invoice) -> int:
    return i.liability_minor - i.paid_minor - i.credited_minor


async def _ivs(
    session: AsyncSession, rows: list[Invoice], *, detail: bool = False
) -> list[InvoiceView]:
    names = await _names(session, {i.learner_id for i in rows})
    insts = {
        x.id: x.name
        for x in (
            await session.execute(
                select(Institution)
                .where(Institution.id.in_({i.institution_id for i in rows} or {uuid7()}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    periods: dict[uuid.UUID, str] = {}
    for pid in {i.period_id for i in rows}:
        p = await _period(session, pid)
        parent = (
            await session.execute(
                select(AcademicPeriod.name)
                .where(AcademicPeriod.id == p.parent_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        periods[pid] = f"{parent} {p.name}"
    out = []
    now = today()
    for i in rows:
        v = InvoiceView(
            i.id, i.number, i.learner_id, names.get(i.learner_id, ""), i.institution_id,
            insts.get(i.institution_id, ""), i.period_id, periods[i.period_id], i.currency,
            i.gross_minor, i.discount_minor, i.funded_minor, i.liability_minor, i.paid_minor,
            i.credited_minor, balance(i), i.issued_on, i.due_on, i.status,
            i.status == "open" and i.due_on < now and balance(i) > 0,
        )  # fmt: skip
        if detail:
            lines = (
                await session.execute(
                    select(InvoiceLine)
                    .where(InvoiceLine.invoice_id == i.id)
                    .execution_options(**BYPASS)
                )
            ).scalars()
            v.lines.extend(
                LineView(x.charge_code, x.description, x.gross_minor, x.discount_minor, x.funding,
                         x.liability_minor)
                for x in sorted(lines, key=lambda x: list(dom.CHARGES).index(x.charge_code))
            )  # fmt: skip
            allocs = (
                await session.execute(
                    select(Allocation, Payment)
                    .join(Payment, Payment.id == Allocation.payment_id)
                    .where(Allocation.invoice_id == i.id)
                    .order_by(Allocation.at)
                    .execution_options(**BYPASS)
                )
            ).all()
            v.payments.extend(
                {
                    "payment_id": str(p.id),
                    "receipt_number": p.receipt_number,
                    "channel": p.channel,
                    "amount_minor": a.amount_minor,
                    "at": a.at.isoformat(),
                }
                for a, p in allocs
            )
            notes = (
                await session.execute(
                    select(CreditNote)
                    .where(CreditNote.invoice_id == i.id)
                    .execution_options(**BYPASS)
                )
            ).scalars()
            v.credit_notes.extend(
                {"number": c.number, "amount_minor": c.amount_minor, "reason": c.reason,
                 "at": c.at.isoformat()}
                for c in notes
            )  # fmt: skip
            asks = (
                await session.execute(
                    select(CreditNoteRequest).where(
                        CreditNoteRequest.invoice_id == i.id,
                        CreditNoteRequest.status == "pending",
                    )
                )
            ).scalars()
            v.credit_requests.extend(
                {"id": str(r.id), "amount_minor": r.amount_minor, "reason": r.reason,
                 "requested_by": str(r.requested_by) if r.requested_by else None,
                 "requested_at": r.requested_at.isoformat()}
                for r in asks
            )  # fmt: skip
            plan = (
                await session.execute(
                    select(InstalmentPlan)
                    .where(InstalmentPlan.invoice_id == i.id)
                    .execution_options(**BYPASS)
                )
            ).scalar_one_or_none()
            if plan:
                v = _with_plan(v, plan.instalments)
        out.append(v)
    return out


def _with_plan(v: InvoiceView, instalments: list[dict[str, Any]]) -> InvoiceView:
    from dataclasses import replace

    return replace(v, instalments=instalments)


async def _invoice(session: AsyncSession, invoice_id: uuid.UUID, *, lock: bool = False) -> Invoice:
    stmt = select(Invoice).where(Invoice.id == invoice_id)
    if lock:
        stmt = stmt.with_for_update()
    i = (await session.execute(stmt)).scalar_one_or_none()
    if i is None:
        raise NotFound("invoice not found in your scope")
    return i


async def get_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceView:
    [v] = await _ivs(session, [await _invoice(session, invoice_id)], detail=True)
    return v


async def invoice_learner(session: AsyncSession, invoice_id: uuid.UUID) -> uuid.UUID:
    return (await _invoice(session, invoice_id)).learner_id


async def invoice_owner(
    session: AsyncSession, invoice_id: uuid.UUID
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(learner, scope) of an invoice anywhere in the tenant, for a parent's access check."""
    row = (
        await session.execute(
            select(Invoice.learner_id, Invoice.scope_node_id)
            .where(Invoice.id == invoice_id, Invoice.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def invoices(
    session: AsyncSession,
    *,
    institution_id: uuid.UUID | None = None,
    period_id: uuid.UUID | None = None,
    learner_ids: set[uuid.UUID] | None = None,
    outstanding_only: bool = False,
    bypass: bool = False,
    detail: bool = False,
) -> list[InvoiceView]:
    stmt = select(Invoice).order_by(Invoice.issued_on.desc(), Invoice.number)
    if institution_id:
        stmt = stmt.where(Invoice.institution_id == institution_id)
    if period_id:
        stmt = stmt.where(Invoice.period_id == period_id)
    if learner_ids is not None:
        stmt = stmt.where(Invoice.learner_id.in_(learner_ids or {uuid7()}))
    if outstanding_only:
        stmt = stmt.where(Invoice.status == "open")
    if bypass:  # a parent's own children, already checked by the caller
        stmt = stmt.where(Invoice.tenant_id == current_context().tenant_id).execution_options(
            **BYPASS
        )
    rows = list((await session.execute(stmt.limit(500))).scalars())
    return await _ivs(session, rows, detail=detail)


async def _settle(i: Invoice) -> None:
    i.status = "paid" if balance(i) <= 0 else "open"


@dataclass(frozen=True, slots=True)
class CreditRequestView:
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    amount_minor: int
    reason: str
    status: str
    requested_by: uuid.UUID | None
    requested_at: datetime
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    credit_note_id: uuid.UUID | None


def _crview(r: CreditNoteRequest, number: str) -> CreditRequestView:
    return CreditRequestView(
        r.id, r.invoice_id, number, r.amount_minor, r.reason, r.status, r.requested_by,
        r.requested_at, r.decided_by, r.decided_at, r.decision_note, r.credit_note_id,
    )  # fmt: skip


def _check_credit(i: Invoice, amount_minor: int, reason: str, waiting: int = 0) -> str:
    why = " ".join(reason.split())
    if len(why) < 5:
        raise ValidationFailed("say why the invoice is reduced")
    if i.status == "void":
        raise Conflict("this invoice is void")
    room = balance(i) - waiting
    if not 0 < amount_minor <= room:
        raise ValidationFailed(f"a credit note is up to the balance ({naira(max(room, 0))})")
    return why


async def request_credit_note(
    session: AsyncSession, invoice_id: uuid.UUID, amount_minor: int, reason: str
) -> CreditRequestView:
    """Ask to write part of an invoice off (ADR-062). Nothing changes until an officer other
    than the one asking approves it; write-offs already waiting count against the balance."""
    ctx = current_context()
    i = await _invoice(session, invoice_id, lock=True)
    waiting = (
        await session.execute(
            select(func.coalesce(func.sum(CreditNoteRequest.amount_minor), 0)).where(
                CreditNoteRequest.invoice_id == i.id, CreditNoteRequest.status == "pending"
            )
        )
    ).scalar_one()
    why = _check_credit(i, amount_minor, reason, int(waiting))
    r = CreditNoteRequest(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=i.scope_node_id,
        invoice_id=i.id,
        amount_minor=amount_minor,
        reason=why,
        requested_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    approvers = await iam.users_with(session, "finance:approve", i.scope_node_id)
    await notifications.notify(
        session, approvers - ({ctx.user_id} if ctx.user_id else set()), category="fees",
        title=f"Write-off to approve: {i.number}",
        body=f"{naira(amount_minor)}: {why}", link="/app/fees",
        source=("credit_note_request", r.id),
    )  # fmt: skip
    return _crview(r, i.number)


async def credit_requests(
    session: AsyncSession, institution_id: uuid.UUID, *, waiting_only: bool = True
) -> list[CreditRequestView]:
    inst = await _institution(session, institution_id)
    stmt = (
        select(CreditNoteRequest, Invoice.number)
        .join(Invoice, Invoice.id == CreditNoteRequest.invoice_id)
        .where(Invoice.institution_id == inst.id)
        .order_by(CreditNoteRequest.requested_at)
    )
    if waiting_only:
        stmt = stmt.where(CreditNoteRequest.status == "pending")
    return [_crview(r, n) for r, n in (await session.execute(stmt)).all()]


async def decide_credit_note(
    session: AsyncSession, request_id: uuid.UUID, approve: bool, note: str | None = None
) -> CreditRequestView:
    """Approve (the credit note is issued) or reject a write-off. Never by the officer who asked,
    unless nobody else at the school can approve: then only after 24 hours."""
    ctx = current_context()
    r = (
        await session.execute(
            select(CreditNoteRequest).where(CreditNoteRequest.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("write-off not found")
    if r.status != "pending":
        raise Conflict("this write-off is already decided")
    if approve and r.requested_by is not None and r.requested_by == ctx.user_id:
        others = await iam.users_with(session, "finance:approve", r.scope_node_id) - {ctx.user_id}
        if others or utcnow() - r.requested_at < SOLE_OFFICER_WAIT:
            raise Forbidden(
                "someone other than the officer who asked approves a write-off",
                next_action="Ask another approver."
                if others
                else "With no other approver, confirm it yourself after 24 hours.",
            )
    why = " ".join((note or "").split()) or None
    if not approve and (why is None or len(why) < 5):
        raise ValidationFailed("say why the write-off is rejected")
    i = await _invoice(session, r.invoice_id, lock=True)
    if approve:
        _check_credit(i, r.amount_minor, r.reason)  # the balance may have fallen since
    r.decided_by, r.decided_at, r.decision_note = ctx.user_id, utcnow(), why
    if not approve:
        r.status = "rejected"
        await session.flush()
        return _crview(r, i.number)
    c = CreditNote(
        tenant_id=ctx.tenant_id,
        number=await _number(session, "CRN"),
        invoice_id=i.id,
        amount_minor=r.amount_minor,
        reason=r.reason,
        by_user=r.requested_by,
    )
    session.add(c)
    i.credited_minor += r.amount_minor
    await _settle(i)
    await _post(
        session,
        i.scope_node_id,
        f"Credit note {c.number} on {i.number}",
        [(A_CREDIT, r.amount_minor, 0), (A_RECEIVABLE, 0, r.amount_minor)],
        invoice_id=i.id,
    )
    await session.flush()
    r.status, r.credit_note_id = "approved", c.id
    await session.flush()
    return _crview(r, i.number)


async def set_instalments(
    session: AsyncSession, invoice_id: uuid.UUID, plan: list[tuple[date, int]]
) -> InvoiceView:
    """Agree to pay the balance in parts. The parts add up to the balance."""
    ctx = current_context()
    i = await _invoice(session, invoice_id)
    if i.status != "open":
        raise Conflict("only an open invoice gets an instalment plan")
    if not 2 <= len(plan) <= 12:
        raise ValidationFailed("a plan has 2 to 12 instalments")
    days = [d for d, _ in plan]
    if days != sorted(days) or len(set(days)) != len(days):
        raise ValidationFailed("instalment dates go forward, one per date")
    if any(a <= 0 for _, a in plan) or sum(a for _, a in plan) != balance(i):
        raise ValidationFailed(f"the instalments add up to the balance ({naira(balance(i))})")
    data = [{"due_on": d.isoformat(), "amount_minor": a} for d, a in plan]
    existing = (
        await session.execute(select(InstalmentPlan).where(InstalmentPlan.invoice_id == i.id))
    ).scalar_one_or_none()
    if existing:
        existing.instalments, existing.agreed_by = data, ctx.user_id
    else:
        session.add(
            InstalmentPlan(
                tenant_id=ctx.tenant_id,
                scope_node_id=i.scope_node_id,
                invoice_id=i.id,
                instalments=data,
                agreed_by=ctx.user_id,
            )
        )
    await session.flush()
    return await get_invoice(session, i.id)


async def flag_overdue(session: AsyncSession, on: date | None = None) -> int:
    """Announce invoices that passed their due date unpaid (BIL.INVOICE_OVERDUE), once each.
    Reminders only: nothing is withheld from the learner."""
    on = on or today()
    rows = (
        await session.execute(
            select(Invoice).where(
                Invoice.status == "open",
                Invoice.due_on < on - timedelta(days=OVERDUE_GRACE_DAYS),
                Invoice.overdue_flagged_at.is_(None),
            )
        )
    ).scalars()
    n = 0
    for i in rows:
        if balance(i) <= 0:
            continue
        i.overdue_flagged_at = utcnow()
        _emit(session, i, "invoice", events.INVOICE_OVERDUE, invoice=i.number)
        n += 1
    await session.flush()
    return n


# --------------------------------------------------------------------------- payments


@dataclass(frozen=True, slots=True)
class PaymentView:
    id: uuid.UUID
    channel: str
    gateway_ref: str
    reference: str | None
    learner_id: uuid.UUID | None
    amount_minor: int
    currency: str
    payer_name: str | None
    status: str
    received_at: datetime
    confirmed_at: datetime | None
    receipt_number: str | None
    unallocated_minor: int
    possible_duplicate: bool
    allocations: list[dict[str, Any]] = field(default_factory=list)


async def _pview(session: AsyncSession, p: Payment) -> PaymentView:
    allocs = (
        await session.execute(
            select(Allocation, Invoice.number)
            .join(Invoice, Invoice.id == Allocation.invoice_id)
            .where(Allocation.payment_id == p.id)
            .execution_options(**BYPASS)
        )
    ).all()
    return PaymentView(
        p.id, p.channel, p.gateway_ref, p.reference, p.learner_id, p.amount_minor, p.currency,
        p.payer_name, p.status, p.received_at, p.confirmed_at, p.receipt_number,
        p.unallocated_minor, p.possible_duplicate_of is not None,
        [{"invoice": n, "invoice_id": str(a.invoice_id), "amount_minor": a.amount_minor}
         for a, n in allocs],
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class PaymentIn:
    channel: str
    amount_minor: int
    gateway_ref: str | None = None  # bank or teller reference; generated for cash
    reference: str | None = None  # what the payer quoted (an invoice number)
    learner_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    payer_name: str | None = None
    payer_contact: str | None = None
    received_on: date | None = None


async def _open_for(session: AsyncSession, p: Payment, learner_id: uuid.UUID) -> list[Invoice]:
    """The learner's open invoices at the school the money was paid to, never another's
    (a payment at school A must not settle school B's bills: ADR-062)."""
    return list(
        (
            await session.execute(
                select(Invoice)
                .where(
                    Invoice.tenant_id == p.tenant_id,
                    Invoice.scope_node_id == p.scope_node_id,
                    Invoice.learner_id == learner_id,
                    Invoice.status == "open",
                )
                .order_by(Invoice.due_on, Invoice.number)
                .with_for_update()
                .execution_options(**BYPASS)
            )
        ).scalars()
    )


async def _apply(session: AsyncSession, p: Payment) -> None:
    """Allocate a confirmed payment: the invoice quoted, then the learner's oldest open
    invoices (virtual account, then reference, then the learner); the rest is unallocated."""
    ctx = current_context()
    target: Invoice | None = None
    if p.invoice_id:
        target = await _invoice(session, p.invoice_id, lock=True)
        if target.scope_node_id != p.scope_node_id:
            raise Conflict(
                "that invoice belongs to another school",
                next_action="Record the payment at the school that issued the invoice.",
            )
    elif p.reference:
        target = (
            await session.execute(
                select(Invoice)
                .where(
                    Invoice.tenant_id == ctx.tenant_id,
                    Invoice.scope_node_id == p.scope_node_id,  # this school's invoices only
                    Invoice.number == p.reference.strip().upper(),
                )
                .with_for_update()
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
    learner = target.learner_id if target else p.learner_id
    queue: list[Invoice] = []
    if target and target.status == "open":
        queue.append(target)
    if learner:
        p.learner_id = learner
        queue += [i for i in await _open_for(session, p, learner) if i not in queue]
    plan = dom.allocate(p.amount_minor, [(i, balance(i)) for i in queue])
    journal: list[tuple[str, int, int]] = [(A_BANK, p.amount_minor, 0)]
    used = 0
    for inv, amount in plan:
        assert isinstance(inv, Invoice)
        session.add(
            Allocation(
                tenant_id=ctx.tenant_id,
                payment_id=p.id,
                invoice_id=inv.id,
                amount_minor=amount,
                by_user=ctx.user_id,
            )
        )
        inv.paid_minor += amount
        await _settle(inv)
        used += amount
    p.unallocated_minor = p.amount_minor - used
    journal += [(A_RECEIVABLE, 0, used), (A_UNALLOCATED, 0, p.unallocated_minor)]
    await _post(
        session,
        p.scope_node_id,
        f"Receipt {p.receipt_number}",
        journal,
        payment_id=p.id,
        currency=p.currency,
        at=min(p.received_at, utcnow()),
    )
    await session.flush()
    _emit(session, p, "payment", events.PAYMENT_ALLOCATED, allocated=used, left=p.unallocated_minor)


async def _confirm(session: AsyncSession, p: Payment) -> None:
    p.status, p.confirmed_at = "confirmed", utcnow()
    p.receipt_number = await _number(session, "RCT")
    await session.flush()
    _emit(session, p, "payment", events.PAYMENT_RECEIVED, channel=p.channel, amount=p.amount_minor)
    await _apply(session, p)
    if p.learner_id:
        families = await notifications.guardian_users(session, {p.learner_id})
        await notifications.notify(
            session, families.get(p.learner_id, set()), category="fees",
            title=f"Payment received: receipt {p.receipt_number}",
            body=f"{naira(p.amount_minor)} received. Thank you.",
            link="/app/fees", source=("payment", p.id),
        )  # fmt: skip
    # The school's bursary is told at once too (ADR-055), whatever the channel.
    staff = await iam.users_with(session, "payment:record", p.scope_node_id)
    await notifications.notify(
        session, staff - ({p.recorded_by} if p.recorded_by else set()), category="fees",
        title=f"Payment confirmed: receipt {p.receipt_number}",
        body=f"{naira(p.amount_minor)} by {p.channel.replace('_', ' ')}.",
        link="/app/fees", source=("payment", p.id),
    )  # fmt: skip


async def ensure_books_open(session: AsyncSession, scope_node_id: uuid.UUID, on: date) -> None:
    """Refuse an entry dated in a month whose books are reconciled (ADR-062): a reconciliation
    is a statement that the books for that month, and every month before it, are final."""
    month = f"{on.year:04d}-{on.month:02d}"
    closed = (
        await session.execute(
            select(func.max(BankReconciliation.month)).where(
                BankReconciliation.scope_node_id == scope_node_id,
                BankReconciliation.month >= month,
            )
        )
    ).scalar_one_or_none()
    if closed:
        raise Conflict(
            f"the books are reconciled up to {closed}: nothing more is dated on or before then",
            next_action="Date it in the current month, with a note of when it really happened.",
        )


async def record_payment(
    session: AsyncSession, institution_id: uuid.UUID, data: PaymentIn
) -> PaymentView:
    """A payment received at the school or bank (cash, transfer, cheque, POS), with a receipt."""
    ctx = current_context()
    inst = await _institution(session, institution_id)
    if data.channel not in ("bank_transfer", "cash", "cheque", "pos"):
        raise ValidationFailed("online payments are confirmed by the gateway, not recorded")
    if data.amount_minor <= 0:
        raise ValidationFailed("a payment is more than zero")
    if data.channel != "cash" and not (data.gateway_ref or "").strip():
        raise ValidationFailed("give the bank, teller or cheque reference")
    if data.learner_id:
        await _learner(session, data.learner_id)
    if data.invoice_id:
        await _invoice(session, data.invoice_id)
    received = data.received_on or today()
    if received > today():
        raise ValidationFailed("the date it was received cannot be in the future")
    if received < today() - timedelta(days=366):
        raise ValidationFailed("money received more than a year ago is recorded by the auditor")
    await ensure_books_open(session, inst.scope_node_id, received)
    ref = (data.gateway_ref or f"CASH-{uuid7().hex[:16]}").strip()
    if (await session.execute(select(Payment.id).where(Payment.gateway_ref == ref))).first():
        raise Conflict("a payment with this reference is already recorded")
    when = (
        datetime.combine(data.received_on, datetime.min.time(), tzinfo=utcnow().tzinfo)
        if data.received_on
        else utcnow()
    )
    payer = (data.payer_contact or data.payer_name or "").strip().lower() or None
    recent = (
        await session.execute(
            select(Payment).where(
                Payment.amount_minor == data.amount_minor,
                Payment.received_at >= when - dom.SOFT_DUPLICATE_WINDOW,
                Payment.received_at <= when + dom.SOFT_DUPLICATE_WINDOW,
            )
        )
    ).scalars()
    dup = next(
        (
            r
            for r in recent
            if dom.soft_duplicate(
                when,
                data.amount_minor,
                payer,
                [(r.received_at, r.amount_minor, (r.payer_contact or r.payer_name or "").lower())],
            )
        ),
        None,
    )
    p = Payment(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        channel=data.channel,
        gateway_ref=ref,
        reference=(data.reference or "").strip().upper() or None,
        learner_id=data.learner_id,
        invoice_id=data.invoice_id,
        amount_minor=data.amount_minor,
        payer_name=data.payer_name,
        payer_contact=data.payer_contact,
        received_at=when,
        recorded_by=ctx.user_id,
        possible_duplicate_of=dup.id if dup else None,
    )
    session.add(p)
    await session.flush()
    await _confirm(session, p)
    return await _pview(session, p)


async def start_online_payment(
    session: AsyncSession, invoice_id: uuid.UUID, channel: str, amount_minor: int | None = None
) -> tuple[PaymentView, str]:
    """A pending payment for an invoice, with the reference the gateway will report back.
    Returns the payment and its reference; the caller sends the payer to the gateway."""
    ctx = current_context()
    i = await _invoice(session, invoice_id)
    if channel not in ("paystack", "remita", "flutterwave"):
        raise ValidationFailed("unknown payment gateway")
    if i.status != "open" or balance(i) <= 0:
        raise Conflict("this invoice has nothing to pay")
    amount = amount_minor or balance(i)
    if not 0 < amount <= balance(i):
        raise ValidationFailed(f"pay up to the balance ({naira(balance(i))})")
    ref = f"SYN-{uuid7().hex[:20].upper()}"
    p = Payment(
        tenant_id=ctx.tenant_id,
        scope_node_id=i.scope_node_id,
        channel=channel,
        gateway_ref=ref,
        reference=i.number,
        learner_id=i.learner_id,
        invoice_id=i.id,
        amount_minor=amount,
        currency=i.currency,
        status="pending",
        recorded_by=ctx.user_id,
    )
    session.add(p)
    await session.flush()
    return await _pview(session, p), ref


async def start_fee_payment(
    session: AsyncSession, scope_id: uuid.UUID, reference: str, amount_minor: int, currency: str
) -> tuple[PaymentView, str]:
    """A pending payment of a regulator's fee (ADR-055), quoting the application's reference;
    confirmed only by the regulator's own gateway webhook."""
    ctx = current_context()
    if amount_minor <= 0:
        raise ValidationFailed("there is no fee to pay")
    ref = f"SYN-{uuid7().hex[:20].upper()}"
    p = Payment(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_id,
        channel="paystack",
        gateway_ref=ref,
        reference=reference,
        amount_minor=amount_minor,
        currency=currency,
        status="pending",
        recorded_by=ctx.user_id,
    )
    session.add(p)
    await session.flush()
    return await _pview(session, p), ref


async def gateway_result(
    session: AsyncSession, channel: str, gateway_ref: str, amount_minor: int, currency: str,
    succeeded: bool,
) -> PaymentView | None:  # fmt: skip
    """Apply a verified gateway notification. Idempotent on the gateway reference: a repeat is
    ignored, and a success after a failure is applied. An amount that differs from the one
    started is refused (left as it was)."""
    p = (
        await session.execute(
            select(Payment)
            .where(Payment.gateway_ref == gateway_ref, Payment.channel == channel)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if p is None:
        return None
    # A failed attempt is not final: the payer may retry on the same reference and succeed
    # (ADR-062). Only a confirmed or refunded payment ignores what comes next.
    if p.status not in ("pending", "failed") or (p.status == "failed" and not succeeded):
        return await _pview(session, p)
    if not succeeded:
        p.status = "failed"
        await session.flush()
        return await _pview(session, p)
    if amount_minor != p.amount_minor or currency != p.currency:
        raise ValidationFailed("the gateway reports a different amount: not applied")
    await _confirm(session, p)
    return await _pview(session, p)


async def confirmed_payment(session: AsyncSession, gateway_ref: str) -> PaymentView | None:
    """A confirmed online payment by its gateway reference (ADR-058: to issue what it paid for
    and to tell the authorities its details)."""
    p = (
        await session.execute(
            select(Payment)
            .where(Payment.gateway_ref == gateway_ref, Payment.status == "confirmed")
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    return await _pview(session, p) if p else None


async def gateway_payment_scope(
    session: AsyncSession, gateway_ref: str
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(tenant, scope) of a pending online payment, for an unauthenticated webhook."""
    row = (
        await session.execute(
            select(Payment.tenant_id, Payment.scope_node_id)
            .where(Payment.gateway_ref == gateway_ref)
            .execution_options(**BYPASS)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def pending_amount(session: AsyncSession, gateway_ref: str) -> tuple[int, str]:
    """Amount and currency of an online payment (the dev gateway completes exactly that)."""
    row = (
        await session.execute(
            select(Payment.amount_minor, Payment.currency).where(Payment.gateway_ref == gateway_ref)
        )
    ).one()
    return row[0], row[1]


async def get_payment(session: AsyncSession, payment_id: uuid.UUID) -> PaymentView:
    p = (
        await session.execute(select(Payment).where(Payment.id == payment_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("payment not found")
    return await _pview(session, p)


async def payments(
    session: AsyncSession,
    *,
    institution_id: uuid.UUID | None = None,
    unallocated_only: bool = False,
    learner_ids: set[uuid.UUID] | None = None,
    bypass: bool = False,
) -> list[PaymentView]:
    stmt = select(Payment).order_by(Payment.received_at.desc())
    if institution_id:
        inst = await _institution(session, institution_id)
        stmt = stmt.where(Payment.scope_node_id == inst.scope_node_id)
    if unallocated_only:
        stmt = stmt.where(Payment.status == "confirmed", Payment.unallocated_minor > 0)
    if learner_ids is not None:
        stmt = stmt.where(Payment.learner_id.in_(learner_ids or {uuid7()}))
    if bypass:
        stmt = stmt.where(Payment.tenant_id == current_context().tenant_id).execution_options(
            **BYPASS
        )
    return [await _pview(session, p) for p in (await session.execute(stmt.limit(500))).scalars()]


async def allocate_payment(
    session: AsyncSession, payment_id: uuid.UUID, invoice_id: uuid.UUID
) -> PaymentView:
    """Apply an unallocated payment (or what is left of it) to an invoice."""
    ctx = current_context()
    p = (
        await session.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("payment not found")
    if p.status != "confirmed" or p.unallocated_minor <= 0:
        raise Conflict("nothing of this payment is waiting to be allocated")
    i = await _invoice(session, invoice_id, lock=True)
    if i.status != "open":
        raise Conflict("this invoice is not open")
    amount = min(p.unallocated_minor, balance(i))
    session.add(
        Allocation(
            tenant_id=ctx.tenant_id,
            payment_id=p.id,
            invoice_id=i.id,
            amount_minor=amount,
            by_user=ctx.user_id,
        )
    )
    i.paid_minor += amount
    p.unallocated_minor -= amount
    p.learner_id = p.learner_id or i.learner_id
    await _settle(i)
    await _post(
        session,
        p.scope_node_id,
        f"Allocate {p.receipt_number} to {i.number}",
        [(A_UNALLOCATED, amount, 0), (A_RECEIVABLE, 0, amount)],
        payment_id=p.id,
        invoice_id=i.id,
    )
    await session.flush()
    _emit(
        session, p, "payment", events.PAYMENT_ALLOCATED, allocated=amount, left=p.unallocated_minor
    )
    return await _pview(session, p)


@dataclass(frozen=True, slots=True)
class RefundView:
    id: uuid.UUID
    payment_id: uuid.UUID
    amount_minor: int
    reason: str
    status: str
    requested_by: uuid.UUID | None
    decided_by: uuid.UUID | None


def _fview(r: Refund) -> RefundView:
    return RefundView(
        r.id, r.payment_id, r.amount_minor, r.reason, r.status, r.requested_by, r.decided_by
    )


async def request_refund(
    session: AsyncSession, payment_id: uuid.UUID, amount_minor: int, reason: str
) -> RefundView:
    """Pay back money not owed (an overpayment, a payment for the wrong child)."""
    ctx = current_context()
    p = (
        await session.execute(select(Payment).where(Payment.id == payment_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("payment not found")
    why = " ".join(reason.split())
    if len(why) < 5:
        raise ValidationFailed("say why the money is paid back")
    pending = (
        await session.execute(
            select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                Refund.payment_id == p.id, Refund.status == "requested"
            )
        )
    ).scalar_one()
    if not 0 < amount_minor <= p.unallocated_minor - int(pending):
        raise ValidationFailed(
            "only unallocated money is paid back; raise a credit note to free an allocation"
        )
    r = Refund(
        tenant_id=ctx.tenant_id,
        scope_node_id=p.scope_node_id,
        payment_id=p.id,
        amount_minor=amount_minor,
        reason=why,
        requested_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    return _fview(r)


async def decide_refund(session: AsyncSession, refund_id: uuid.UUID, approve: bool) -> RefundView:
    ctx = current_context()
    # Locked, so two approvals racing see one "requested" refund, not two (ADR-062).
    r = (
        await session.execute(select(Refund).where(Refund.id == refund_id).with_for_update())
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("refund not found")
    if r.status != "requested":
        raise Conflict("this refund is already decided")
    if r.requested_by is not None and r.requested_by == ctx.user_id:
        raise Forbidden("someone other than the requester approves a refund")
    r.decided_by, r.decided_at = ctx.user_id, utcnow()
    if not approve:
        r.status = "rejected"
        await session.flush()
        return _fview(r)
    p = (
        await session.execute(select(Payment).where(Payment.id == r.payment_id).with_for_update())
    ).scalar_one()
    if r.amount_minor > p.unallocated_minor:
        raise Conflict("the money has been allocated since the request")
    p.unallocated_minor -= r.amount_minor
    r.status = "approved"
    if (
        p.unallocated_minor == 0
        and not (
            await session.execute(select(Allocation.id).where(Allocation.payment_id == p.id))
        ).first()
    ):
        p.status = "refunded"
    await _post(
        session,
        p.scope_node_id,
        f"Refund on {p.receipt_number}",
        [(A_UNALLOCATED, r.amount_minor, 0), (A_BANK, 0, r.amount_minor)],
        payment_id=p.id,
        currency=p.currency,
    )
    await session.flush()
    _emit(session, p, "payment", events.PAYMENT_REFUNDED, amount=r.amount_minor)
    return _fview(r)


async def refunds(session: AsyncSession, *, waiting_only: bool = True) -> list[RefundView]:
    stmt = select(Refund).order_by(Refund.created_at)
    if waiting_only:
        stmt = stmt.where(Refund.status == "requested")
    return [_fview(r) for r in (await session.execute(stmt)).scalars()]


# --------------------------------------------------------------------------- summaries


@dataclass(frozen=True, slots=True)
class Summary:
    invoices: int
    billed_minor: int  # family liability
    funded_minor: int
    discount_minor: int
    paid_minor: int
    credited_minor: int
    outstanding_minor: int
    overdue_invoices: int
    collection_rate: float | None
    unallocated_payments: int
    unallocated_minor: int


async def summary(
    session: AsyncSession, institution_id: uuid.UUID, period_id: uuid.UUID | None = None
) -> Summary:
    inst = await _institution(session, institution_id)
    stmt = select(Invoice).where(Invoice.institution_id == inst.id, Invoice.status != "void")
    if period_id:
        stmt = stmt.where(Invoice.period_id == period_id)
    rows = list((await session.execute(stmt)).scalars())
    billed = sum(i.liability_minor for i in rows)
    paid = sum(i.paid_minor for i in rows)
    credited = sum(i.credited_minor for i in rows)
    now = today()
    un = list(
        (
            await session.execute(
                select(Payment).where(
                    Payment.scope_node_id == inst.scope_node_id,
                    Payment.status == "confirmed",
                    Payment.unallocated_minor > 0,
                )
            )
        ).scalars()
    )
    due = billed - credited
    return Summary(
        len(rows),
        billed,
        sum(i.funded_minor for i in rows),
        sum(i.discount_minor for i in rows),
        paid,
        credited,
        sum(max(0, balance(i)) for i in rows),
        sum(1 for i in rows if i.status == "open" and i.due_on < now and balance(i) > 0),
        round(paid / due, 4) if due > 0 else None,
        len(un),
        sum(p.unallocated_minor for p in un),
    )


@dataclass(frozen=True, slots=True)
class Statement:
    learner_id: uuid.UUID
    invoiced_minor: int
    paid_minor: int
    credited_minor: int
    balance_minor: int
    invoices: list[InvoiceView]
    payments: list[PaymentView]


async def statement(
    session: AsyncSession, learner_id: uuid.UUID, *, bypass: bool = False
) -> Statement:
    """Everything billed to and paid for a learner, for a family's statement."""
    if not bypass:
        await _learner(session, learner_id)
    ivs = await invoices(session, learner_ids={learner_id}, bypass=bypass, detail=True)
    pays = await payments(session, learner_ids={learner_id}, bypass=bypass)
    live = [i for i in ivs if i.status != "void"]
    return Statement(
        learner_id,
        sum(i.liability_minor for i in live),
        sum(i.paid_minor for i in live),
        sum(i.credited_minor for i in live),
        sum(i.balance_minor for i in live),
        ivs,
        [p for p in pays if p.status in ("confirmed", "refunded")],
    )


# --------------------------------------------------------------------------- access fee (SDAF)


@dataclass(frozen=True, slots=True)
class AccessFeeView:
    id: uuid.UUID
    institution_type: str
    ownership: str
    amount_minor: int
    operator_share_bp: int
    valid_from: date
    fee_rule_id: uuid.UUID | None


def _institution_type(value: str) -> str:
    """An institution type's code, from the code or its label ("school" or "School")."""
    from syntegra.institutions.api import TYPE_LABEL

    names = {str(t.value): str(t.value) for t in TYPE_LABEL}
    names |= {label.lower(): str(t.value) for t, label in TYPE_LABEL.items()}
    code = names.get(" ".join(value.split()).lower())
    if code is None:
        raise ValidationFailed(f"unknown institution type {value!r}")
    return code


async def set_access_fee(
    session: AsyncSession,
    institution_type: str,
    ownership: str,
    amount_minor: int,
    operator_share_bp: int,
    valid_from: date,
) -> AccessFeeView:
    """Set the Student Digital Access Fee for a tier, as a published SDAF fee rule at the
    caller's level (normally the State), so every billing run charges it."""
    ctx = current_context()
    institution_type = _institution_type(institution_type)
    if ownership not in ("public", "private"):
        raise ValidationFailed("ownership is public or private")
    if amount_minor <= 0 or not 0 <= operator_share_bp <= dom.BP:
        raise ValidationFailed("give the fee and the operator's share (0-100%)")
    prior = (
        (
            await session.execute(
                select(AccessFeeSchedule)
                .where(
                    AccessFeeSchedule.scope_node_id == ctx.scope_node_id,
                    AccessFeeSchedule.institution_type == institution_type,
                    AccessFeeSchedule.ownership == ownership,
                )
                .order_by(AccessFeeSchedule.valid_from.desc())
            )
        )
        .scalars()
        .first()
    )
    data = RuleIn(
        "SDAF",
        f"Student Digital Access Fee ({institution_type.replace('_', ' ')}, {ownership})",
        amount_minor,
        valid_from,
        institution_types=[institution_type],
        ownership=ownership,
        priority=1000,
    )
    if prior and prior.fee_rule_id:
        if valid_from <= prior.valid_from:
            raise Conflict("a newer access fee already starts on or after this date")
        v = await revise_rule(session, prior.fee_rule_id, data)
    else:
        v = await create_rule(session, data)
    await publish_rule(session, v.id)
    s = AccessFeeSchedule(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        institution_type=institution_type,
        ownership=ownership,
        amount_minor=amount_minor,
        operator_share_bp=operator_share_bp,
        valid_from=valid_from,
        fee_rule_id=v.id,
    )
    session.add(s)
    await session.flush()
    return AccessFeeView(s.id, institution_type, ownership, amount_minor, operator_share_bp,
                         valid_from, v.id)  # fmt: skip


async def access_fees(session: AsyncSession) -> list[AccessFeeView]:
    ctx = current_context()
    scopes = await _visible_scopes(session, ctx.scope_node_id)
    rows = (
        await session.execute(
            select(AccessFeeSchedule)
            .where(
                AccessFeeSchedule.tenant_id == ctx.tenant_id,
                AccessFeeSchedule.scope_node_id.in_(scopes),
            )
            .order_by(AccessFeeSchedule.institution_type, AccessFeeSchedule.valid_from)
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [
        AccessFeeView(s.id, s.institution_type, s.ownership, s.amount_minor, s.operator_share_bp,
                      s.valid_from, s.fee_rule_id)
        for s in rows
    ]  # fmt: skip


@dataclass(frozen=True, slots=True)
class RemittanceView:
    id: uuid.UUID
    period_name: str
    enrolled: int
    charged_minor: int
    collected_minor: int
    due_minor: int
    remitted_minor: int
    remittance_ref: str | None
    status: str
    snapshot: list[dict[str, Any]]


def _remview(r: Remittance) -> RemittanceView:
    return RemittanceView(
        r.id, r.period_name, r.enrolled, r.charged_minor, r.collected_minor, r.due_minor,
        r.remitted_minor, r.remittance_ref, r.status, r.snapshot,
    )  # fmt: skip


async def reconcile_access_fee(
    session: AsyncSession, session_name: str, part: str
) -> RemittanceView:
    """Reconcile the access fee for a term across every institution beneath the caller:
    learners enrolled (the snapshot), charged, collected (each invoice's payments shared pro
    rata across its lines) and the operator's share. Institutions with enrolled learners who
    were not charged are listed, so the State and the operator see the same numbers."""
    ctx = current_context()
    sched = {(s.institution_type, s.ownership): s for s in await access_fees(session)}
    parent = aliased(AcademicPeriod)
    periods = (
        await session.execute(
            select(AcademicPeriod.id, AcademicPeriod.parent_id)
            .join(parent, parent.id == AcademicPeriod.parent_id)
            .where(
                AcademicPeriod.tenant_id == ctx.tenant_id,
                AcademicPeriod.name == part,
                parent.name == session_name,
            )
            .execution_options(**BYPASS)
        )
    ).all()
    if not periods:
        raise NotFound(f"no {part} in {session_name}")
    period_ids = {p[0] for p in periods}
    session_ids = {p[1] for p in periods}
    insts = list((await session.execute(select(Institution))).scalars())
    snapshot: list[dict[str, Any]] = []
    charged = collected = enrolled = due = 0
    for inst in sorted(insts, key=lambda i: i.name):
        n = (
            await session.execute(
                select(func.count())
                .select_from(Enrolment)
                .where(
                    Enrolment.institution_id == inst.id,
                    Enrolment.session_id.in_(session_ids),
                    Enrolment.status == "active",
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        rows = (
            await session.execute(
                select(InvoiceLine, Invoice)
                .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
                .where(
                    Invoice.institution_id == inst.id,
                    Invoice.period_id.in_(period_ids),
                    Invoice.status != "void",
                    InvoiceLine.charge_code == "SDAF",
                )
                .execution_options(**BYPASS)
            )
        ).all()
        if not n and not rows:
            continue
        c = sum(line.gross_minor - line.discount_minor for line, _ in rows)
        got = 0
        for line, inv in rows:
            funded = sum(f["amount"] for f in line.funding)
            share = (
                line.liability_minor
                * min(inv.paid_minor, inv.liability_minor)
                // inv.liability_minor
                if inv.liability_minor
                else 0
            )
            got += funded + share
        s = sched.get((inst.institution_type, inst.ownership))
        d = dom.pct(got, s.operator_share_bp) if s else 0
        snapshot.append(
            {
                "institution_id": str(inst.id),
                "institution": inst.name,
                "enrolled": int(n),
                "charged_learners": len(rows),
                "charged_minor": c,
                "collected_minor": got,
                "due_minor": d,
                "not_charged": max(0, int(n) - len(rows)),
            }
        )
        enrolled += int(n)
        charged += c
        collected += got
        due += d
    name = f"{session_name} {part}"
    r = (
        await session.execute(
            select(Remittance).where(
                Remittance.scope_node_id == ctx.scope_node_id, Remittance.period_name == name
            )
        )
    ).scalar_one_or_none()
    if r is not None and r.status == "remitted":
        raise Conflict("this term's access fee is already remitted")
    if r is None:
        r = Remittance(
            tenant_id=ctx.tenant_id,
            scope_node_id=ctx.scope_node_id,
            period_name=name,
            snapshot=snapshot,
            enrolled=enrolled,
            charged_minor=charged,
            collected_minor=collected,
            due_minor=due,
        )
        session.add(r)
    else:
        r.snapshot, r.enrolled = snapshot, enrolled
        r.charged_minor, r.collected_minor, r.due_minor = charged, collected, due
    await session.flush()
    return _remview(r)


async def record_remittance(
    session: AsyncSession, remittance_id: uuid.UUID, amount_minor: int, reference: str
) -> RemittanceView:
    r = (
        await session.execute(select(Remittance).where(Remittance.id == remittance_id))
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("remittance not found")
    if r.status == "remitted":
        raise Conflict("already remitted")
    if amount_minor != r.due_minor:
        raise ValidationFailed(f"the remittance is the reconciled amount ({naira(r.due_minor)})")
    if len(reference.strip()) < 4:
        raise ValidationFailed("give the transfer reference")
    r.remitted_minor, r.remittance_ref, r.status = amount_minor, reference.strip(), "remitted"
    await session.flush()
    return _remview(r)


async def remittances(session: AsyncSession) -> list[RemittanceView]:
    rows = (
        await session.execute(select(Remittance).order_by(Remittance.created_at.desc()))
    ).scalars()
    return [_remview(r) for r in rows]
