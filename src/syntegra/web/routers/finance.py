"""School expenses, the monthly bank reconciliation and the finance summary (ADR-061)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.billing import api as bil
from syntegra.billing import expenses as exp
from syntegra.core.errors import Forbidden
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump
from syntegra.web.schemas import MAX_MINOR, Model

router = APIRouter(prefix="/v1", tags=["finance"])
READ = ("expense:record", "expense:approve", "finance:reconcile")
SUMMARY = ("invoice:view_pay", "monitoring:view", *READ)


async def _scope(uow: UowDep, institution_id: uuid.UUID) -> uuid.UUID:
    return (await bil._institution(uow.session, institution_id)).scope_node_id


async def _any(uow: UowDep, permissions: tuple[str, ...], scope: uuid.UUID) -> None:
    """Allowed if the caller holds any one of the permissions at the school."""
    for perm in permissions:
        try:
            await uow.require(perm, scope)
            return
        except Forbidden:
            continue
    raise Forbidden(
        f"you need one of {', '.join(permissions)} at this school",
        next_action="Ask your administrator for a role at this school.",
    )


@router.get("/finance/categories", summary="Expense categories")
async def categories() -> JSONResponse:
    return JSONResponse({"items": [{"code": k, "name": v} for k, v in exp.CATEGORIES.items()]})


@router.get(
    "/institutions/{institution_id}/finance-summary",
    summary="Fees collected and outstanding, spending, and the months not yet reconciled",
)
async def finance_summary(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _any(uow, SUMMARY, await _scope(uow, institution_id))
    return JSONResponse(dump(await exp.summary(uow.session, institution_id)))


@router.get("/institutions/{institution_id}/expenses", summary="The school's spending")
async def list_expenses(
    institution_id: uuid.UUID,
    uow: UowDep,
    status: Literal["pending", "approved", "rejected"] | None = None,
) -> JSONResponse:
    await _any(uow, READ, await _scope(uow, institution_id))
    return JSONResponse(
        {"items": dump(await exp.expenses(uow.session, institution_id, status=status))}
    )


class ExpenseBody(Model):
    spent_on: date
    category: str = Field(min_length=2, max_length=24)
    payee: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    amount_minor: int = Field(gt=0, le=MAX_MINOR)
    method: Literal["bank_transfer", "cash", "cheque", "pos"]
    reference: str | None = Field(default=None, max_length=60)


@router.post(
    "/institutions/{institution_id}/expenses",
    status_code=201,
    summary="Record spending (a second officer approves it)",
)
async def record_expense(
    institution_id: uuid.UUID, body: ExpenseBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"i": str(institution_id)} | body.model_dump(mode="json")
    )
    if replayed:
        return replayed
    await uow.require("expense:record", await _scope(uow, institution_id))
    v = await exp.record_expense(uow.session, institution_id, exp.ExpenseIn(**body.model_dump()))
    return remember(uow, key, digest, 201, dump(v))


class DecisionBody(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post("/expenses/{expense_id}/decision", summary="Approve or reject spending")
async def decide(
    expense_id: uuid.UUID, body: DecisionBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"e": str(expense_id)} | body.model_dump())
    if replayed:
        return replayed
    await uow.require("expense:approve", await exp.expense_scope(uow.session, expense_id))
    v = await exp.decide_expense(uow.session, expense_id, approve=body.approve, note=body.note)
    return remember(uow, key, digest, 200, dump(v))


@router.get(
    "/institutions/{institution_id}/reconciliations",
    summary="Each month's bank reconciliation",
)
async def list_reconciliations(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _any(uow, READ, await _scope(uow, institution_id))
    return JSONResponse({"items": dump(await exp.reconciliations(uow.session, institution_id))})


@router.get(
    "/institutions/{institution_id}/books",
    summary="A month's money in, money out and closing balance in the books",
)
async def books(
    institution_id: uuid.UUID,
    uow: UowDep,
    month: str = Query(pattern=r"^\d{4}-\d{2}$"),
) -> JSONResponse:
    await _any(uow, READ, await _scope(uow, institution_id))
    return JSONResponse(await exp.book_month(uow.session, institution_id, month))


class ReconcileBody(Model):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    statement_minor: int = Field(ge=-MAX_MINOR, le=MAX_MINOR)
    note: str | None = Field(default=None, max_length=500)


@router.post(
    "/institutions/{institution_id}/reconciliations",
    status_code=201,
    summary="Reconcile a finished month with the bank statement",
)
async def reconcile(
    institution_id: uuid.UUID, body: ReconcileBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"i": str(institution_id)} | body.model_dump()
    )
    if replayed:
        return replayed
    await uow.require("finance:reconcile", await _scope(uow, institution_id))
    v = await exp.reconcile(
        uow.session,
        institution_id,
        month=body.month,
        statement_minor=body.statement_minor,
        note=body.note,
    )
    return remember(uow, key, digest, 201, dump(v))
