"""Digitisation billing for contracted scanning (CEDA §6.3; ADR-053).

A **contract** with a scanning firm sets its rates per page and per document (in kobo). A batch
opened under the contract is billed when it passes its quality check: a **statement** is drawn up
for it (its documents, and their pages, at the contract's rates). The records officer approves
or rejects each statement; whoever scanned the batch cannot. A contract's summary adds up its
statements by status, for payment through the State's own finance process.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records import api, events
from syntegra.records.models import BillingStatement, DigitisationBatch, DigitisationContract


@dataclass(frozen=True, slots=True)
class ContractView:
    id: uuid.UUID
    contract_reference: str
    contractor_name: str
    rate_per_page: int
    rate_per_document: int
    currency: str
    starts_on: date
    ends_on: date | None
    status: str
    demo: bool
    statements: int
    approved_amount: int
    draft_amount: int


async def _contract_view(session: AsyncSession, c: DigitisationContract) -> ContractView:
    rows = dict(
        (
            await session.execute(
                select(BillingStatement.status, func.coalesce(func.sum(BillingStatement.amount), 0))
                .where(BillingStatement.contract_id == c.id)
                .group_by(BillingStatement.status)
            )
        ).all()
    )
    n = (
        await session.execute(select(func.count()).where(BillingStatement.contract_id == c.id))
    ).scalar_one()
    return ContractView(
        c.id,
        c.contract_reference,
        c.contractor_name,
        c.rate_per_page,
        c.rate_per_document,
        c.currency,
        c.starts_on,
        c.ends_on,
        c.status,
        c.demo,
        int(n),
        int(rows.get("approved", 0)),
        int(rows.get("draft", 0)),
    )


@dataclass(frozen=True, slots=True)
class ContractIn:
    contract_reference: str
    contractor_name: str
    rate_per_page: int
    rate_per_document: int
    starts_on: date
    ends_on: date | None = None
    demo: bool = False


async def create_contract(session: AsyncSession, data: ContractIn) -> ContractView:
    await api._require(session, "records:admin")
    ref = api._clean(data.contract_reference, 60, "the contract reference")
    name = api._clean(data.contractor_name, 200, "the contractor name")
    if not ref or not name:
        raise ValidationFailed("give the contract reference and the contractor's name")
    if data.rate_per_page < 0 or data.rate_per_document < 0:
        raise ValidationFailed("rates cannot be negative")
    if data.ends_on and data.ends_on < data.starts_on:
        raise ValidationFailed("the contract ends before it starts")
    ctx = current_context()
    dup = (
        await session.execute(
            select(DigitisationContract.id)
            .where(
                DigitisationContract.tenant_id == ctx.tenant_id,
                DigitisationContract.contract_reference == ref,
            )
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).first()
    if dup:
        raise Conflict(f"contract {ref} is already registered")
    c = DigitisationContract(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        contract_reference=ref,
        contractor_name=name,
        rate_per_page=data.rate_per_page,
        rate_per_document=data.rate_per_document,
        currency="NGN",
        starts_on=data.starts_on,
        ends_on=data.ends_on,
        status="active",
        demo=data.demo,
    )
    session.add(c)
    await session.flush()
    return await _contract_view(session, c)


async def contracts(session: AsyncSession) -> list[ContractView]:
    rows = (
        await session.execute(
            select(DigitisationContract)
            .where(DigitisationContract.tenant_id == current_context().tenant_id)
            .order_by(DigitisationContract.contract_reference)
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalars()
    return [await _contract_view(session, c) for c in rows]


async def close_contract(session: AsyncSession, contract_id: uuid.UUID) -> ContractView:
    await api._require(session, "records:admin")
    c = await api._contract(session, contract_id)
    if not await governance.is_within(session, current_context().scope_node_id, c.scope_node_id):
        raise Forbidden("the contract was let above your scope; whoever let it closes it")
    c.status = "closed"
    await session.flush()
    return await _contract_view(session, c)


@dataclass(frozen=True, slots=True)
class StatementView:
    id: uuid.UUID
    statement_number: str
    contract_id: uuid.UUID
    contract_reference: str
    contractor_name: str
    batch_id: uuid.UUID
    batch_number: str
    institution_id: uuid.UUID
    pages: int
    documents: int
    rate_per_page: int
    rate_per_document: int
    amount: int
    currency: str
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    demo: bool


async def _statement_view(session: AsyncSession, st: BillingStatement) -> StatementView:
    c = await api._contract(session, st.contract_id)
    b = await api._batch(session, st.batch_id)
    return StatementView(
        st.id,
        st.statement_number,
        c.id,
        c.contract_reference,
        c.contractor_name,
        b.id,
        b.batch_number,
        b.institution_id,
        st.pages,
        st.documents,
        st.rate_per_page,
        st.rate_per_document,
        st.amount,
        st.currency,
        st.status,
        st.decided_by,
        st.decided_at,
        st.decision_note,
        c.demo,
    )


async def statements(
    session: AsyncSession,
    *,
    contract_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[StatementView]:
    q = select(BillingStatement)
    if contract_id:
        q = q.where(BillingStatement.contract_id == contract_id)
    if batch_id:
        q = q.where(BillingStatement.batch_id == batch_id)
    if status:
        q = q.where(BillingStatement.status == status)
    rows = (await session.execute(q.order_by(BillingStatement.statement_number))).scalars()
    return [await _statement_view(session, st) for st in rows]


async def decide(
    session: AsyncSession, statement_id: uuid.UUID, *, approve: bool, note: str | None = None
) -> StatementView:
    """The records officer approves or rejects a statement (never the batch's own operator)."""
    await api._require(session, "records:admin")
    st = (
        await session.execute(select(BillingStatement).where(BillingStatement.id == statement_id))
    ).scalar_one_or_none()
    if st is None:
        raise NotFound("statement not found")
    if st.status != "draft":
        raise Conflict(f"statement {st.statement_number} is already {st.status}")
    b = (
        await session.execute(select(DigitisationBatch).where(DigitisationBatch.id == st.batch_id))
    ).scalar_one()
    me = api._actor()
    if me is not None and me == b.operator_user_id:
        raise Conflict("whoever scanned the batch cannot approve its statement")
    why = api._clean(note, 255, "the note")
    if not approve and not why:
        raise ValidationFailed("say why the statement is rejected")
    st.status = "approved" if approve else "rejected"
    st.decided_by, st.decided_at, st.decision_note = me, utcnow(), why
    await session.flush()
    api._emit(
        session, st, "billing_statement", events.STATEMENT_DECIDED, approved=approve,
        amount=st.amount,
    )  # fmt: skip
    return await _statement_view(session, st)
