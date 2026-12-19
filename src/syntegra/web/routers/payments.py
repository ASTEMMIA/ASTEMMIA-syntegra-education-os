"""Payment channels, school payment accounts and authorised deposits (ADR-055).

* ``/v1/payment-account``: where the active scope's money goes (a school, or a regulator for its
  fees). The gateway secret is accepted, never returned.
* ``/v1/invoices/{id}/payment-options``, ``…/deposits``: how a family pays, and telling the school
  about a transfer or teller deposit (pending until authorised).
* ``/v1/institutions/{id}/deposits``, ``/v1/deposits/{id}/decide``: the bursary's queue; whoever
  recorded a deposit cannot authorise it.
* ``/v1/institutions/{id}/reconciliation``: the day by channel, with what is pending or unmatched.
* ``/v1/payments/webhooks/paystack/{key}``: one webhook per payment account, checked with that
  account's own secret, reaching only that account's payments.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date
from typing import Annotated, Any, Literal

import orjson
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.billing import api as bil
from syntegra.billing import channels as ch
from syntegra.billing.domain import paystack_signature_ok
from syntegra.core.clock import today
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.ratelimit import limit
from syntegra.web.routers.billing import _invoice_ctx
from syntegra.web.routers.common import dump, require_any
from syntegra.web.schemas import Model

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["fees"])
# Gateway notices a minute from one address: generous, so the gateway's retries always pass.
WEBHOOK_PER_MINUTE = 300
webhooks = APIRouter(prefix="/v1/payments", tags=["fees"])
NO_STORE = {"Cache-Control": "no-store"}


class AccountBody(Model):
    channels: list[Literal["card", "bank_transfer", "cash_deposit"]] = Field(min_length=1)
    secret_key: str | None = Field(default=None, max_length=120)
    bank_name: str | None = Field(default=None, max_length=80)
    account_name: str | None = Field(default=None, max_length=120)
    account_number: str | None = Field(default=None, pattern=r"^\d{10}$")
    instructions: str | None = Field(default=None, max_length=500)


@router.get("/payment-account", summary="Where the active scope's money goes")
async def get_account(uow: UowDep) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record")
    a = await ch.account(uow.session, uow.ctx.scope_node_id)
    return JSONResponse({"account": dump(a) if a else None}, headers=NO_STORE)


@router.put("/payment-account", summary="Set the gateway secret, bank account and channels")
async def put_account(body: AccountBody, request: Request, uow: UowDep) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record")
    v = await ch.propose_account(
        uow.session,
        request.app.state.field_crypto.cipher,
        uow.ctx.scope_node_id,
        ch.AccountIn(
            list(body.channels), body.secret_key, body.bank_name, body.account_name,
            body.account_number, body.instructions,
        ),
    )  # fmt: skip
    if isinstance(v, ch.ChangeView):  # it moves money: waiting for a second officer (ADR-062)
        return JSONResponse({"change": dump(v)}, status_code=202, headers=NO_STORE)
    return JSONResponse({"account": dump(v)}, headers=NO_STORE)


@router.get("/payment-account/changes", summary="Changes to the payment account (waiting first)")
async def account_changes(uow: UowDep, waiting_only: bool = True) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record", "finance:approve")
    items = await ch.account_changes(uow.session, uow.ctx.scope_node_id, waiting_only=waiting_only)
    return JSONResponse({"items": dump(items)}, headers=NO_STORE)


class ChangeDecision(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post(
    "/payment-account/changes/{change_id}/decide",
    summary="Approve or reject a payment-account change (four eyes)",
)
async def decide_account_change(
    change_id: uuid.UUID, body: ChangeDecision, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("finance:approve")
    key, digest, replayed = await replay(
        uow, request, {"account_change": str(change_id), **body.model_dump()}
    )
    if replayed:
        return replayed
    v = await ch.decide_account_change(
        uow.session, request.app.state.field_crypto.cipher, change_id, body.approve, body.note
    )
    return remember(uow, key, digest, 200, dump(v))


@router.get("/invoices/{invoice_id}/payment-options", summary="How this invoice can be paid")
async def options(invoice_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    with use_context(await _invoice_ctx(uow, invoice_id)):
        items = await ch.options(uow.session, invoice_id, platform_card=True)
        claims = await ch.claims_for_invoice(uow.session, invoice_id)
    return JSONResponse({"items": dump(items), "deposits": dump(claims)}, headers=NO_STORE)


@router.post(
    "/invoices/{invoice_id}/deposits",
    status_code=201,
    summary="Tell the school about a transfer or teller deposit (pending until authorised)",
)
async def record_deposit(
    invoice_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    channel: Annotated[Literal["bank_transfer", "cash_deposit"], Form()],
    amount_minor: Annotated[int, Form(ge=1, le=10**13)],
    reference: Annotated[str, Form(min_length=4, max_length=64)],
    paid_on: Annotated[date, Form()],
    payer_name: Annotated[str | None, Form(max_length=120)] = None,
    proof: Annotated[UploadFile | None, File()] = None,
) -> JSONResponse:
    data = await proof.read(ch.MAX_PROOF_BYTES + 1) if proof is not None else None
    key, digest, replayed = await replay(
        uow, request,
        {"deposit": str(invoice_id), "channel": channel, "amount": amount_minor,
         "reference": reference, "paid_on": paid_on.isoformat()},
    )  # fmt: skip
    if replayed:
        return replayed
    with use_context(await _invoice_ctx(uow, invoice_id)):
        v = await ch.record_claim(
            uow.session,
            request.app.state.document_store,
            request.app.state.scanner,
            invoice_id,
            ch.ClaimIn(channel, amount_minor, reference, paid_on, payer_name),
            data,
        )
    return remember(uow, key, digest, 201, dump(v))


@router.get("/institutions/{institution_id}/deposits", summary="Deposits waiting (or decided)")
async def deposits(
    institution_id: uuid.UUID,
    uow: UowDep,
    status: Literal["pending", "authorised", "rejected"] | None = "pending",
) -> JSONResponse:
    await uow.require("payment:record")
    await bil._institution(uow.session, institution_id)  # within the caller's scope
    items = await ch.claims(uow.session, institution_id, status)
    return JSONResponse({"items": dump(items)}, headers=NO_STORE)


class Decision(Model):
    approve: bool
    reason: str | None = Field(default=None, max_length=300)


@router.post("/deposits/{claim_id}/decide", summary="Authorise or reject a deposit (four eyes)")
async def decide(
    claim_id: uuid.UUID, body: Decision, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"claim": str(claim_id), **body.model_dump()}
    )
    if replayed:
        return replayed
    v = await ch.decide_claim(uow.session, claim_id, approve=body.approve, reason=body.reason)
    return remember(uow, key, digest, 200, dump(v))


@router.get("/deposits/{claim_id}/proof", summary="The deposit's proof, once scanned clean")
async def proof(claim_id: uuid.UUID, request: Request, uow: UowDep) -> Response:
    await uow.require("payment:record")
    mime, data = await ch.proof(uow.session, request.app.state.document_store, claim_id)
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": "attachment; filename=proof",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            **NO_STORE,
        },
    )


@router.get("/institutions/{institution_id}/reconciliation", summary="The day by channel")
async def reconciliation(
    institution_id: uuid.UUID, uow: UowDep, on: date | None = None
) -> JSONResponse:
    await uow.require("payment:record")
    return JSONResponse(dump(await ch.reconciliation(uow.session, institution_id, on or today())))


# --------------------------------------------------------------------------- webhooks


@webhooks.post(
    "/webhooks/paystack/{key}",
    summary="A payment account's own Paystack webhook (signed with its secret)",
    include_in_schema=False,
)
async def account_webhook(key: str, request: Request) -> JSONResponse:
    limit(request, "webhook-account", per_minute=WEBHOOK_PER_MINUTE)  # before any work
    body = await request.body()
    async with request.app.state.sessionmaker() as session, session.begin():
        account = await ch.by_webhook_key(session, key[:64])
        if account is None:
            raise NotFound("not found")
        secret = ch.gateway_secret(request.app.state.field_crypto.cipher, account)
        if secret is None or not paystack_signature_ok(
            secret, body, request.headers.get("x-paystack-signature")
        ):
            raise Forbidden("the webhook signature does not match")
        event: dict[str, Any] = orjson.loads(body)
        data = event.get("data") or {}
        ref = str(data.get("reference") or "")[:64]
        if event.get("event") not in ("charge.success", "charge.failed") or not ref:
            return JSONResponse({"status": "ignored"})
        try:  # signed, but still checked: a malformed amount is ignored, not a 500 (ADR-062)
            amount = int(data.get("amount") or 0)
        except TypeError, ValueError:
            return JSONResponse({"status": "ignored"})
        currency = str(data.get("currency") or "NGN")
        ok = event["event"] == "charge.success"
        raw_meta = data.get("metadata")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        ctx = RequestContext(account.tenant_id, account.scope_node_id, None, system=True)
        try:
            with use_context(ctx):
                where = await bil.gateway_payment_scope(session, ref)
                if where is not None:
                    if where != (account.tenant_id, account.scope_node_id):
                        # Signed for this account, naming another's payment: nothing is credited.
                        log.warning("webhook for one account named another's payment")
                        return JSONResponse({"status": "unknown reference"})
                    v = await bil.gateway_result(session, "paystack", ref, amount, currency, ok)
                    # A transfer matched earlier is a bank payment: the same notice again only
                    # reports it.
                    status = v.status if v else await ch.payment_status(session, ref)
                    return JSONResponse({"status": status})
                number = str(meta.get("invoice_number") or "")
                if ok and data.get("channel") == "dedicated_nuban" and number and amount > 0:
                    payer = (data.get("customer") or {}).get("email")
                    auto = await ch.automatic_transfer(
                        session, account, ref, number, amount, currency,
                        str(payer)[:120] if payer else None,
                    )  # fmt: skip
                    return JSONResponse({"status": auto.status if auto else "unknown reference"})
        except ValidationFailed as e:
            log.warning("payment notification refused: %s", e.detail)
            return JSONResponse({"status": "refused"})
    return JSONResponse({"status": "unknown reference"})
