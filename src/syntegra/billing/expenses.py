"""School expenses, the monthly bank reconciliation and the school's finance summary (ADR-061).

* The bursar **records** what the school spent: date, category, payee, description, amount,
  how it was paid and its reference. It waits for a **second officer** (the head, or the
  institution administrator) to approve or reject it; nobody decides on spending they recorded.
  An approved expense is posted to the ledger: the expense category debited, bank and cash
  credited.
* Each month the bursar **reconciles**: the bank statement's closing balance against the books'
  bank and cash balance at the month's end (fees received in, approved spending out). A
  difference is allowed only with an explanation; a later reconciliation of the same month
  supersedes the earlier one, and both are kept.
* The **summary** (on the head's dashboard): fees billed, collected and outstanding, overdue
  invoices, spending this month and this year by category, spending waiting for approval, and
  the months not yet reconciled.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.billing.api import A_BANK, _institution, _number, _post, ensure_books_open, naira
from syntegra.billing.models import BankReconciliation, Expense, Invoice, LedgerEntry
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam import api as iam
from syntegra.notifications import api as notifications

A_EXPENSE = "5000 Expenses"  # + ":" + category
CATEGORIES: dict[str, str] = {
    "salaries": "Salaries and allowances",
    "teaching_materials": "Teaching and learning materials",
    "stationery": "Stationery and printing",
    "maintenance": "Maintenance and repairs",
    "utilities": "Electricity, water and fuel",
    "ict": "ICT and internet",
    "examinations": "Examinations and assessment",
    "feeding": "Feeding",
    "transport": "Transport",
    "sports": "Sports and extra-curricular",
    "security": "Security and cleaning",
    "other": "Other",
}
METHODS = ("bank_transfer", "cash", "cheque", "pos")
MAX_EXPENSE = 1_000_000_000_00  # ₦1 billion: a typing error, not a school purchase


@dataclass(frozen=True, slots=True)
class ExpenseIn:
    spent_on: date
    category: str
    payee: str
    description: str
    amount_minor: int
    method: str
    reference: str | None = None


@dataclass(frozen=True, slots=True)
class ExpenseView:
    id: uuid.UUID
    number: str
    institution_id: uuid.UUID
    spent_on: date
    category: str
    category_name: str
    payee: str
    description: str
    amount_minor: int
    method: str
    reference: str | None
    status: str
    recorded_by: uuid.UUID | None
    recorded_by_name: str | None
    recorded_at: datetime
    decided_by: uuid.UUID | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None


async def _views(session: AsyncSession, rows: list[Expense]) -> list[ExpenseView]:
    ctx = current_context()
    ids = {u for r in rows for u in (r.recorded_by, r.decided_by) if u}
    names = await iam.user_names(session, ctx.tenant_id, list(ids))
    return [
        ExpenseView(
            r.id,
            r.number,
            r.institution_id,
            r.spent_on,
            r.category,
            CATEGORIES.get(r.category, r.category),
            r.payee,
            r.description,
            r.amount_minor,
            r.method,
            r.reference,
            r.status,
            r.recorded_by,
            names.get(r.recorded_by) if r.recorded_by else None,
            r.recorded_at,
            r.decided_by,
            names.get(r.decided_by) if r.decided_by else None,
            r.decided_at,
            r.decision_note,
        )
        for r in rows
    ]


def _text(value: str | None, what: str, most: int, *, least: int = 1) -> str:
    v = " ".join((value or "").split())
    if not least <= len(v) <= most:
        raise ValidationFailed(f"the {what} is {least} to {most} characters")
    return v


async def record_expense(
    session: AsyncSession, institution_id: uuid.UUID, data: ExpenseIn
) -> ExpenseView:
    """Record spending; it waits for a second officer's approval before it reaches the books."""
    ctx = current_context()
    inst = await _institution(session, institution_id)
    if data.category not in CATEGORIES:
        raise ValidationFailed("choose one of the expense categories")
    if data.method not in METHODS:
        raise ValidationFailed("paid by bank transfer, cash, cheque or POS")
    if not 0 < data.amount_minor <= MAX_EXPENSE:
        raise ValidationFailed("the amount must be more than ₦0 and at most ₦1 billion")
    if data.spent_on > today():
        raise ValidationFailed("the date it was spent cannot be in the future")
    if data.spent_on < today() - timedelta(days=366):
        raise ValidationFailed("spending more than a year old is recorded by the auditor")
    await ensure_books_open(session, inst.scope_node_id, data.spent_on)
    ref = " ".join((data.reference or "").split()) or None
    if data.method in ("bank_transfer", "cheque") and not ref:
        raise ValidationFailed("give the transfer or cheque reference")
    e = Expense(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        number=await _number(session, "EXP"),
        institution_id=inst.id,
        spent_on=data.spent_on,
        category=data.category,
        payee=_text(data.payee, "payee", 120, least=2),
        description=_text(data.description, "description", 500, least=5),
        amount_minor=data.amount_minor,
        method=data.method,
        reference=ref[:60] if ref else None,
        recorded_by=ctx.user_id,
    )
    session.add(e)
    await session.flush()
    approvers = await iam.users_with(session, "expense:approve", inst.scope_node_id)
    await notifications.notify(
        session, approvers - ({ctx.user_id} if ctx.user_id else set()), category="fees",
        title=f"Spending to approve: {e.number}",
        body=f"{naira(e.amount_minor)} to {e.payee} ({CATEGORIES[e.category]}).",
        link="/app/finance", source=("expense", e.id),
    )  # fmt: skip
    return (await _views(session, [e]))[0]


async def _expense(session: AsyncSession, expense_id: uuid.UUID) -> Expense:
    e = (
        await session.execute(select(Expense).where(Expense.id == expense_id).with_for_update())
    ).scalar_one_or_none()
    if e is None:
        raise NotFound("expense not found in your scope")
    return e


async def expense_scope(session: AsyncSession, expense_id: uuid.UUID) -> uuid.UUID:
    return (await _expense(session, expense_id)).scope_node_id


async def decide_expense(
    session: AsyncSession, expense_id: uuid.UUID, *, approve: bool, note: str | None = None
) -> ExpenseView:
    """A second officer approves (posting it to the books) or rejects (with a reason)."""
    ctx = current_context()
    e = await _expense(session, expense_id)
    if e.status != "pending":
        raise Conflict(f"this expense is already {e.status}")
    if ctx.user_id is not None and e.recorded_by == ctx.user_id:
        raise Forbidden("another officer approves spending you recorded")
    why = " ".join((note or "").split()) or None
    if not approve and (why is None or len(why) < 5):
        raise ValidationFailed("say why the spending is rejected")
    if approve:  # its month may have been reconciled while it waited
        await ensure_books_open(session, e.scope_node_id, e.spent_on)
    e.status = "approved" if approve else "rejected"
    e.decided_by, e.decided_at, e.decision_note = ctx.user_id, utcnow(), (why or None)
    if approve:
        e.journal_id = await _post(
            session,
            e.scope_node_id,
            f"Expense {e.number}: {e.payee}",
            [(f"{A_EXPENSE}:{e.category}", e.amount_minor, 0), (A_BANK, 0, e.amount_minor)],
            at=datetime.combine(e.spent_on, time(12)),  # naive UTC, as stored
        )
    await session.flush()
    if e.recorded_by and e.recorded_by != ctx.user_id:
        await notifications.notify(
            session, {e.recorded_by}, category="fees",
            title=f"Spending {e.status}: {e.number}",
            body=f"{naira(e.amount_minor)} to {e.payee}." + (f" {why}" if why else ""),
            link="/app/finance", source=("expense", e.id),
        )  # fmt: skip
    return (await _views(session, [e]))[0]


async def expenses(
    session: AsyncSession, institution_id: uuid.UUID, *, status: str | None = None
) -> list[ExpenseView]:
    inst = await _institution(session, institution_id)
    q = select(Expense).where(Expense.institution_id == inst.id)
    if status:
        q = q.where(Expense.status == status)
    rows = (
        await session.execute(q.order_by(Expense.spent_on.desc(), Expense.number.desc()))
    ).scalars()
    return await _views(session, list(rows))


# --------------------------------------------------------------------------- reconciliation


def month_bounds(month: str) -> tuple[date, date]:
    try:
        y, m = (int(x) for x in month.split("-"))
        first = date(y, m, 1)
    except ValueError as exc:
        raise ValidationFailed("the month is written 2026-11") from exc
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return first, nxt - timedelta(days=1)


def _month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


async def _bank(
    session: AsyncSession, scope_id: uuid.UUID, start: date | None, end: date
) -> tuple[int, int]:
    """Debits and credits to bank and cash, from the start (or the beginning) to the end day."""
    q = select(func.sum(LedgerEntry.debit_minor), func.sum(LedgerEntry.credit_minor)).where(
        LedgerEntry.tenant_id == current_context().tenant_id,
        LedgerEntry.scope_node_id == scope_id,
        LedgerEntry.account == A_BANK,
        LedgerEntry.at < datetime.combine(end + timedelta(days=1), time()),
    )
    if start is not None:
        q = q.where(LedgerEntry.at >= datetime.combine(start, time()))
    d, c = (await session.execute(q)).one()
    return int(d or 0), int(c or 0)


@dataclass(frozen=True, slots=True)
class ReconciliationView:
    id: uuid.UUID
    month: str
    statement_minor: int
    book_minor: int
    difference_minor: int
    income_minor: int
    spent_minor: int
    status: str
    note: str | None
    reconciled_by_name: str | None
    reconciled_at: datetime


async def _rviews(
    session: AsyncSession, rows: list[BankReconciliation]
) -> list[ReconciliationView]:
    ctx = current_context()
    names = await iam.user_names(
        session, ctx.tenant_id, [r.reconciled_by for r in rows if r.reconciled_by]
    )
    return [
        ReconciliationView(
            r.id,
            r.month,
            r.statement_minor,
            r.book_minor,
            r.statement_minor - r.book_minor,
            r.income_minor,
            r.spent_minor,
            r.status,
            r.note,
            names.get(r.reconciled_by) if r.reconciled_by else None,
            r.reconciled_at,
        )
        for r in rows
    ]


async def reconcile(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    month: str,
    statement_minor: int,
    note: str | None = None,
) -> ReconciliationView:
    """Compare the bank statement's closing balance for a finished month with the books."""
    ctx = current_context()
    inst = await _institution(session, institution_id)
    first, last = month_bounds(month)
    if last >= today():
        raise ValidationFailed("a month is reconciled once it has ended")
    if not -MAX_EXPENSE <= statement_minor <= MAX_EXPENSE * 10:
        raise ValidationFailed("check the statement balance")
    debit, credit = await _bank(session, inst.scope_node_id, None, last)
    inflow, outflow = await _bank(session, inst.scope_node_id, first, last)
    book = debit - credit
    why = " ".join((note or "").split()) or None
    status = "reconciled" if statement_minor == book else "difference"
    if status == "difference" and (why is None or len(why) < 10):
        raise ValidationFailed(
            f"the statement differs from the books by {naira(abs(statement_minor - book))}: "
            "explain the difference (at least 10 characters), or correct the books first"
        )
    r = BankReconciliation(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        month=_month(first),
        statement_minor=statement_minor,
        book_minor=book,
        income_minor=inflow,
        spent_minor=outflow,
        status=status,
        note=why[:500] if why else None,
        reconciled_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    return (await _rviews(session, [r]))[0]


async def reconciliations(
    session: AsyncSession, institution_id: uuid.UUID
) -> list[ReconciliationView]:
    inst = await _institution(session, institution_id)
    rows = (
        await session.execute(
            select(BankReconciliation)
            .where(BankReconciliation.institution_id == inst.id)
            .order_by(BankReconciliation.month.desc(), BankReconciliation.reconciled_at.desc())
        )
    ).scalars()
    return await _rviews(session, list(rows))


async def book_month(
    session: AsyncSession, institution_id: uuid.UUID, month: str
) -> dict[str, int]:
    """The books for a month, before reconciling: money in, money out, closing balance."""
    inst = await _institution(session, institution_id)
    first, last = month_bounds(month)
    debit, credit = await _bank(session, inst.scope_node_id, None, last)
    inflow, outflow = await _bank(session, inst.scope_node_id, first, last)
    return {"income_minor": inflow, "spent_minor": outflow, "book_minor": debit - credit}


# --------------------------------------------------------------------------- summary


@dataclass(frozen=True, slots=True)
class FinanceSummary:
    institution_id: uuid.UUID
    billed_minor: int
    collected_minor: int
    outstanding_minor: int
    collection_rate: float | None
    invoices_open: int
    overdue_invoices: int
    overdue_minor: int
    spent_month_minor: int
    spent_year_minor: int
    spent_by_category: dict[str, int]  # this year, approved
    pending_expenses: int
    pending_minor: int
    last_reconciled: str | None
    last_status: str | None
    last_difference_minor: int
    unreconciled_months: list[str] = field(default_factory=list)


async def summary(session: AsyncSession, institution_id: uuid.UUID) -> FinanceSummary:
    inst = await _institution(session, institution_id)
    now = today()
    inv = (
        (
            await session.execute(
                select(Invoice).where(Invoice.institution_id == inst.id, Invoice.status != "void")
            )
        )
        .scalars()
        .all()
    )
    billed = sum(i.liability_minor for i in inv)
    collected = sum(i.paid_minor for i in inv)
    open_ = [i for i in inv if i.status == "open"]
    outstanding = sum(i.liability_minor - i.paid_minor - i.credited_minor for i in open_)
    overdue = [i for i in open_ if i.due_on < now]
    exp = (
        (
            await session.execute(
                select(Expense).where(
                    Expense.institution_id == inst.id,
                    Expense.spent_on >= date(now.year, 1, 1),
                )
            )
        )
        .scalars()
        .all()
    )
    approved = [e for e in exp if e.status == "approved"]
    by_cat: dict[str, int] = {}
    for e in approved:
        by_cat[e.category] = by_cat.get(e.category, 0) + e.amount_minor
    pending = (
        await session.execute(
            select(func.count(), func.sum(Expense.amount_minor)).where(
                Expense.institution_id == inst.id, Expense.status == "pending"
            )
        )
    ).one()
    recs = await reconciliations(session, inst.id)
    latest: dict[str, ReconciliationView] = {}
    for r in recs:  # newest first: the first of each month stands
        latest.setdefault(r.month, r)
    first_activity = (
        await session.execute(
            select(func.min(LedgerEntry.at)).where(
                LedgerEntry.tenant_id == inst.tenant_id,
                LedgerEntry.scope_node_id == inst.scope_node_id,
                LedgerEntry.account == A_BANK,
            )
        )
    ).scalar_one_or_none()
    months: list[str] = []
    if first_activity is not None:
        m = date(first_activity.year, first_activity.month, 1)
        this_month = date(now.year, now.month, 1)
        while m < this_month:
            key = _month(m)
            if key not in latest or latest[key].status != "reconciled":
                months.append(key)
            m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    done = sorted((k for k, r in latest.items()), reverse=True)
    last = latest[done[0]] if done else None
    return FinanceSummary(
        inst.id,
        billed,
        collected,
        outstanding,
        round(collected / billed, 4) if billed else None,
        len(open_),
        len(overdue),
        sum(i.liability_minor - i.paid_minor - i.credited_minor for i in overdue),
        sum(e.amount_minor for e in approved if e.spent_on >= date(now.year, now.month, 1)),
        sum(e.amount_minor for e in approved),
        by_cat,
        int(pending[0] or 0),
        int(pending[1] or 0),
        last.month if last else None,
        last.status if last else None,
        last.difference_minor if last else 0,
        months[-12:],
    )
