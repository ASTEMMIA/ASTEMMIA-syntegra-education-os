"""Demonstration finances for one school (ADR-061), run through the real workflows so every
four-eyes rule holds: the bursar prepares the term's billing run and the head approves it; the
bursar records fee payments (by transfer, cash and POS) over the term; the bursar records the
term's spending and the head approves it (two items are left waiting); and the bursar reconciles
each finished month with the bank, leaving the latest month for the bursar to do.

Payees are named EXAMPLE, like the demonstration schools. Nothing is written twice: a school
whose term is already billed, or that already has spending, is left alone for that part.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.models import AcademicPeriod, ClassGroup
from syntegra.billing import api as bil
from syntegra.billing import expenses as exp
from syntegra.billing.models import BankReconciliation, Expense, FeeRule, Invoice
from syntegra.core.clock import today
from syntegra.core.context import RequestContext, use_context
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS = {PLATFORM_BYPASS: True}

# Term levies for a government school where the State charges no tuition (naira).
GOVERNMENT_LEVIES = (
    ("PTA", "PTA levy", 3000),
    ("DEVELOPMENT_LEVY", "Development levy", 2000),
    ("EXAMINATION", "Termly examination fee", 1500),
)
# The term's spending: (category, payee, description, naira, days into the term, method).
SPENDING = (
    (
        "teaching_materials",
        "EXAMPLE Educational Supplies",
        "Chalk, markers, charts and exercise books for the term",
        85000,
        3,
        "bank_transfer",
    ),
    (
        "stationery",
        "EXAMPLE Print Shop",
        "Printing of the term's timetables, report forms and letters to parents",
        42000,
        8,
        "cash",
    ),
    (
        "utilities",
        "EXAMPLE Fuel Station",
        "Diesel for the generator, first half of the term",
        120000,
        15,
        "pos",
    ),
    (
        "security",
        "EXAMPLE Security Services",
        "Night guards and cleaning, month one",
        90000,
        30,
        "bank_transfer",
    ),
    (
        "maintenance",
        "EXAMPLE Building Works",
        "Repair of the leaking roof over two classrooms",
        180000,
        38,
        "bank_transfer",
    ),
    (
        "ict",
        "EXAMPLE Internet Provider",
        "Internet data bundle for the school office",
        25000,
        45,
        "pos",
    ),
    (
        "sports",
        "EXAMPLE Sports Store",
        "Footballs, netballs and inter-house sports day prizes",
        48000,
        52,
        "cash",
    ),
    (
        "security",
        "EXAMPLE Security Services",
        "Night guards and cleaning, month two",
        90000,
        60,
        "bank_transfer",
    ),
    (
        "utilities",
        "EXAMPLE Fuel Station",
        "Diesel for the generator, second half of the term",
        110000,
        66,
        "pos",
    ),
    (
        "examinations",
        "EXAMPLE Print Shop",
        "Printing of end-of-term examination papers",
        65000,
        75,
        "cash",
    ),
    (
        "maintenance",
        "EXAMPLE Plumbing Services",
        "Repair of the borehole pump",
        70000,
        80,
        "bank_transfer",
    ),
    (
        "teaching_materials",
        "EXAMPLE Educational Supplies",
        "Science practical materials",
        38000,
        84,
        "bank_transfer",
    ),
)
LEFT_PENDING = 2  # the last items wait for the head's approval


@dataclass
class DemoFinance:
    rules: int = 0
    invoices: int = 0
    payments: int = 0
    collected_minor: int = 0
    expenses: int = 0
    approved: int = 0
    reconciled_months: int = 0


def _ctx(tenant: uuid.UUID, scope: uuid.UUID, user: uuid.UUID | None) -> RequestContext:
    return RequestContext(tenant, scope, user, purpose="demo-finance")


async def _term(session: AsyncSession, institution_id: uuid.UUID) -> AcademicPeriod | None:
    """The term the school's classes are in today (or the last one that has started)."""
    sessions = (
        (
            await session.execute(
                select(ClassGroup.session_id)
                .where(ClassGroup.institution_id == institution_id, ClassGroup.status == "active")
                .distinct()
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .all()
    )
    if not sessions:
        return None
    return (
        await session.execute(
            select(AcademicPeriod)
            .where(AcademicPeriod.parent_id.in_(sessions), AcademicPeriod.starts_on <= today())
            .order_by(AcademicPeriod.starts_on.desc())
            .limit(1)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def load_school_finance(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    institution_id: uuid.UUID,
    institution_scope: uuid.UUID,
    bursar: uuid.UUID,
    head: uuid.UUID,
    government_levies: bool = False,
    seed: int = 61,
) -> DemoFinance:
    out = DemoFinance()
    r = random.Random(seed)  # noqa: S311 - demonstration data, not security
    term = await _term(session, institution_id)
    if term is None:
        return out
    as_bursar = _ctx(tenant_id, institution_scope, bursar)
    as_head = _ctx(tenant_id, institution_scope, head)

    # 1. The term's levies, set by the school, where the State charges no tuition.
    if government_levies:
        with use_context(as_head):
            have = set(
                (
                    await session.execute(
                        select(FeeRule.charge_code).where(
                            FeeRule.scope_node_id == institution_scope,
                            FeeRule.status == "published",
                        )
                    )
                ).scalars()
            )
            for code, name, naira in GOVERNMENT_LEVIES:
                if code in have:
                    continue
                rule = await bil.create_rule(
                    session,
                    bil.RuleIn(code, name, naira * 100, effective_from=term.starts_on),
                )
                await bil.publish_rule(session, rule.id)
                out.rules += 1

    # 2. The term's billing run: prepared by the bursar, approved by the head, issued.
    with use_context(as_bursar):
        billed = (
            await session.execute(
                select(func.count()).where(
                    Invoice.institution_id == institution_id, Invoice.period_id == term.id
                )
            )
        ).scalar_one()
    if not billed:
        due = min(term.starts_on + timedelta(days=21), term.ends_on)
        with use_context(as_bursar):
            run = await bil.prepare_run(session, institution_id, term.id, due)
        if run.preview:
            with use_context(as_head):
                await bil.approve_run(session, run.id)
            with use_context(as_bursar):
                await bil.issue_run(session, run.id)
                invoices = (
                    (
                        await session.execute(
                            select(Invoice)
                            .where(
                                Invoice.institution_id == institution_id,
                                Invoice.period_id == term.id,
                            )
                            .order_by(Invoice.number)
                        )
                    )
                    .scalars()
                    .all()
                )
                out.invoices = len(invoices)
                last_day = max(term.starts_on, today() - timedelta(days=1))
                span = max((last_day - term.starts_on).days, 0)
                for n, inv in enumerate(invoices):
                    roll = r.random()
                    if roll < 0.2 or inv.liability_minor < 2:
                        continue  # not paid yet, or nothing owed (fully funded)
                    amount = inv.liability_minor if roll < 0.8 else inv.liability_minor // 2
                    channel = r.choice(("bank_transfer", "bank_transfer", "cash", "pos"))
                    # Most families pay in the first five weeks of term; the rest later.
                    early = min(span, 35)
                    when = term.starts_on + timedelta(
                        days=r.randint(0, early if r.random() < 0.8 else span)
                    )
                    await bil.record_payment(
                        session,
                        institution_id,
                        bil.PaymentIn(
                            channel=channel,
                            amount_minor=amount,
                            gateway_ref=None if channel == "cash" else f"DEMO-{inv.number}-{n}",
                            reference=inv.number,
                            invoice_id=inv.id,
                            payer_name="Parent (demonstration)",
                            received_on=when,
                        ),
                    )
                    out.payments += 1
                    out.collected_minor += amount

    # 3. The term's spending: recorded by the bursar, approved by the head (two left waiting).
    with use_context(as_bursar):
        spent = (
            await session.execute(
                select(func.count()).where(Expense.institution_id == institution_id)
            )
        ).scalar_one()
        received = sum(
            i.paid_minor
            for i in (
                await session.execute(
                    select(Invoice).where(Invoice.institution_id == institution_id)
                )
            ).scalars()
        )
    if not spent:
        total = sum(x[3] for x in SPENDING) * 100
        scale = min(1.0, 0.7 * received / total) if received else 0.25
        items = [x for x in SPENDING if term.starts_on + timedelta(days=x[4]) < today()]
        for k, (cat, payee, what, naira, day, method) in enumerate(items):
            amount = max(100_00, round(naira * 100 * scale / 100_00) * 100_00)
            with use_context(as_bursar):
                e = await exp.record_expense(
                    session,
                    institution_id,
                    exp.ExpenseIn(
                        spent_on=term.starts_on + timedelta(days=day),
                        category=cat,
                        payee=payee,
                        description=what,
                        amount_minor=amount,
                        method=method,
                        reference=f"DEMO-EXP-{k + 1:03d}" if method != "cash" else None,
                    ),
                )
            out.expenses += 1
            if k < len(items) - LEFT_PENDING:
                with use_context(as_head):
                    await exp.decide_expense(session, e.id, approve=True)
                out.approved += 1

    # 4. Each finished month reconciled with the bank, except the latest, left for the bursar.
    with use_context(as_bursar):
        done = set(
            (
                await session.execute(
                    select(BankReconciliation.month).where(
                        BankReconciliation.institution_id == institution_id
                    )
                )
            ).scalars()
        )
        months: list[str] = []
        m = date(term.starts_on.year, term.starts_on.month, 1)
        this_month = date(today().year, today().month, 1)
        while m < this_month:
            months.append(f"{m.year:04d}-{m.month:02d}")
            m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        for month in months[:-1]:
            if month in done:
                continue
            book = await exp.book_month(session, institution_id, month)
            await exp.reconcile(
                session, institution_id, month=month, statement_minor=book["book_minor"]
            )
            out.reconciled_months += 1
    return out
