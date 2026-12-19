"""Fees, billing and payments (ADR-033)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from datetime import date
from typing import Literal

import orjson
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import EmailStr, Field

from syntegra.assessment import api as assessment
from syntegra.billing import api as bil
from syntegra.billing import channels as ch
from syntegra.billing import domain as dom
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam import api as iam
from syntegra.platform.payments import PaymentGateway, PaystackGateway
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.ratelimit import limit
from syntegra.web.routers.common import dump, is_parent_only, may_view_learner, require_any
from syntegra.web.schemas import MAX_MINOR, Model

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["fees"])
Channel = Literal["bank_transfer", "cash", "cheque", "pos"]


# --------------------------------------------------------------------------- fee rules


@router.get("/fees/charges", summary="The charge catalogue")
async def charges() -> JSONResponse:
    return JSONResponse({"items": [{"code": k, "name": v} for k, v in dom.CHARGES.items()]})


@router.get("/fees/rules", summary="Fee rules that apply here (set here and above)")
async def rules(uow: UowDep, include_retired: bool = False) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record")
    return JSONResponse(
        {"items": dump(await bil.rules(uow.session, include_retired=include_retired))}
    )


class RuleBody(Model):
    charge_code: str = Field(max_length=20)
    name: str = Field(min_length=3, max_length=120)
    amount_minor: int = Field(ge=0, le=10**13)
    effective_from: date
    period: Literal["term", "session"] = "term"
    priority: int = Field(default=100, ge=1, le=1000)
    levels: list[str] | None = Field(default=None, max_length=20)
    years: list[str] | None = Field(default=None, max_length=40)
    institution_types: list[str] | None = Field(default=None, max_length=10)
    ownership: Literal["public", "private"] | None = None

    def to(self) -> bil.RuleIn:
        return bil.RuleIn(
            self.charge_code, self.name, self.amount_minor, self.effective_from, self.period,
            self.priority, self.levels, self.years, self.institution_types, self.ownership,
        )  # fmt: skip


@router.post("/fees/rules", summary="Draft a fee rule at the active level")
async def create_rule(body: RuleBody, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    return remember(uow, key, digest, 201, dump(await bil.create_rule(uow.session, body.to())))


@router.post("/fees/rules/{rule_id}/publish", summary="Publish a draft fee rule")
async def publish_rule(rule_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, {"publish": str(rule_id)})
    if replayed:
        return replayed
    return remember(uow, key, digest, 200, dump(await bil.publish_rule(uow.session, rule_id)))


@router.post("/fees/rules/{rule_id}/revise", summary="Draft a new version of a published rule")
async def revise_rule(
    rule_id: uuid.UUID, body: RuleBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(
        uow, request, {"revise": str(rule_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.revise_rule(uow.session, rule_id, body.to())
    return remember(uow, key, digest, 201, dump(v))


class RetireBody(Model):
    from_date: date


@router.post("/fees/rules/{rule_id}/retire", summary="Retire a rule (a draft is discarded)")
async def retire_rule(
    rule_id: uuid.UUID, body: RetireBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(
        uow, request, {"retire": str(rule_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    return remember(
        uow, key, digest, 200, dump(await bil.retire_rule(uow.session, rule_id, body.from_date))
    )


@router.get("/fees/discounts", summary="Discounts that apply here")
async def discounts(uow: UowDep) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record")
    return JSONResponse({"items": dump(await bil.discounts(uow.session))})


class DiscountBody(Model):
    kind: Literal["sibling", "staff_child"]
    name: str = Field(min_length=3, max_length=120)
    percent_bp: int = Field(ge=1, le=10000)
    charges: list[str] | None = Field(default=None, max_length=20)
    min_child: int = Field(default=2, ge=1, le=10)


@router.post("/fees/discounts", summary="Add a sibling or staff child's discount")
async def add_discount(body: DiscountBody, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    v = await bil.add_discount(
        uow.session, body.kind, body.name, body.percent_bp, body.charges, body.min_child
    )
    return remember(uow, key, digest, 201, dump(v))


@router.post("/fees/discounts/{discount_id}/end", summary="End a discount")
async def end_discount(discount_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, {"end": str(discount_id)})
    if replayed:
        return replayed
    await bil.end_discount(uow.session, discount_id)
    return remember(uow, key, digest, 200, {"ended": True})


# --------------------------------------------------------------------------- funding


@router.get("/learners/{learner_id}/funding", summary="A learner's funding awards")
async def awards(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "payment:record", "fee_rules:publish")
    return JSONResponse({"items": dump(await bil.awards(uow.session, learner_id))})


class AwardBody(Model):
    source: Literal["government", "scholarship", "sponsor", "employer"]
    funder: str = Field(min_length=2, max_length=120)
    starts_on: date
    ends_on: date | None = None
    percent_bp: int | None = Field(default=None, ge=1, le=10000)
    amount_minor: int | None = Field(default=None, ge=1, le=MAX_MINOR)
    charges: list[str] | None = Field(default=None, max_length=20)


@router.post("/learners/{learner_id}/funding", summary="Record funding for a learner")
async def add_award(
    learner_id: uuid.UUID, body: AwardBody, request: Request, uow: UowDep
) -> JSONResponse:
    await require_any(uow, "payment:record", "fee_rules:publish")
    key, digest, replayed = await replay(
        uow, request, {"learner": str(learner_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.add_award(
        uow.session,
        bil.AwardIn(
            learner_id,
            body.source,
            body.funder,
            body.starts_on,
            body.percent_bp,
            body.amount_minor,
            body.charges,
            body.ends_on,
        ),
    )
    return remember(uow, key, digest, 201, dump(v))


class EndBody(Model):
    on: date


@router.post("/funding/{award_id}/end", summary="End a funding award")
async def end_award(
    award_id: uuid.UUID, body: EndBody, request: Request, uow: UowDep
) -> JSONResponse:
    await require_any(uow, "payment:record", "fee_rules:publish")
    key, digest, replayed = await replay(
        uow, request, {"end": str(award_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    return remember(
        uow, key, digest, 200, dump(await bil.end_award(uow.session, award_id, body.on))
    )


# --------------------------------------------------------------------------- billing runs


@router.get("/institutions/{institution_id}/billing-runs", summary="An institution's billing runs")
async def runs(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "payment:record", "fee_rules:publish")
    return JSONResponse({"items": dump(await bil.runs(uow.session, institution_id))})


class RunBody(Model):
    period_id: uuid.UUID
    due_on: date


@router.post("/institutions/{institution_id}/billing-runs", summary="Prepare a billing run")
async def prepare_run(
    institution_id: uuid.UUID, body: RunBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"inst": str(institution_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.prepare_run(uow.session, institution_id, body.period_id, body.due_on)
    return remember(uow, key, digest, 201, dump(v))


@router.get("/billing-runs/{run_id}", summary="A billing run, with its preview and exceptions")
async def get_run(run_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "payment:record", "fee_rules:publish")
    return JSONResponse(dump(await bil.get_run(uow.session, run_id)))


@router.post("/billing-runs/{run_id}/{action}", summary="Approve, issue or cancel a billing run")
async def run_action(
    run_id: uuid.UUID,
    action: Literal["approve", "issue", "cancel"],
    request: Request,
    uow: UowDep,
) -> JSONResponse:
    if action == "approve":
        await require_any(uow, "fee_rules:publish", "payment:record")
    else:
        await uow.require("payment:record")
    key, digest, replayed = await replay(uow, request, {action: str(run_id)})
    if replayed:
        return replayed
    fn = {"approve": bil.approve_run, "issue": bil.issue_run, "cancel": bil.cancel_run}[action]
    return remember(uow, key, digest, 200, dump(await fn(uow.session, run_id)))


# --------------------------------------------------------------------------- invoices


@router.get("/institutions/{institution_id}/invoices", summary="An institution's invoices")
async def invoices(
    institution_id: uuid.UUID,
    uow: UowDep,
    period_id: uuid.UUID | None = None,
    outstanding: bool = False,
) -> JSONResponse:
    await require_any(uow, "payment:record", "invoice:view_pay")
    items = await bil.invoices(
        uow.session,
        institution_id=institution_id,
        period_id=period_id,
        outstanding_only=outstanding,
    )
    return JSONResponse({"items": dump(items)})


async def _invoice_ctx(uow: UowDep, invoice_id: uuid.UUID) -> RequestContext:
    """The context to read an invoice in. Staff need invoice:view_pay or payment:record at their
    scope; a parent reads their own child's invoice at the invoice's school."""
    if await is_parent_only(uow):
        owner = await bil.invoice_owner(uow.session, invoice_id)
        person = await iam.person_of_user(uow.session, uow.principal.user_id)
        if owner is None or owner[0] not in await assessment.children_of(uow.session, person):
            raise NotFound("invoice not found")
        return replace(uow.ctx, scope_node_id=owner[1])
    await require_any(uow, "payment:record", "invoice:view_pay")
    return uow.ctx


@router.get("/invoices/{invoice_id}", summary="An invoice with its lines, payments and credits")
async def get_invoice(invoice_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    with use_context(await _invoice_ctx(uow, invoice_id)):
        return JSONResponse(dump(await bil.get_invoice(uow.session, invoice_id)))


class CreditBody(Model):
    amount_minor: int = Field(ge=1, le=MAX_MINOR)
    reason: str = Field(min_length=5, max_length=200)


@router.post(
    "/invoices/{invoice_id}/credit-notes",
    status_code=202,
    summary="Ask to reduce an invoice, with a reason (a second officer approves: ADR-062)",
)
async def credit(
    invoice_id: uuid.UUID, body: CreditBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"inv": str(invoice_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.request_credit_note(uow.session, invoice_id, body.amount_minor, body.reason)
    return remember(uow, key, digest, 202, dump(v))


@router.get(
    "/institutions/{institution_id}/credit-requests", summary="Write-offs waiting (or decided)"
)
async def credit_requests(
    institution_id: uuid.UUID, uow: UowDep, waiting_only: bool = True
) -> JSONResponse:
    await require_any(uow, "payment:record", "finance:approve")
    items = await bil.credit_requests(uow.session, institution_id, waiting_only=waiting_only)
    return JSONResponse({"items": dump(items)})


class CreditDecision(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post("/credit-requests/{request_id}/decide", summary="Approve or reject a write-off")
async def decide_credit(
    request_id: uuid.UUID, body: CreditDecision, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("finance:approve")
    key, digest, replayed = await replay(
        uow, request, {"credit_request": str(request_id), **body.model_dump()}
    )
    if replayed:
        return replayed
    v = await bil.decide_credit_note(uow.session, request_id, body.approve, body.note)
    return remember(uow, key, digest, 200, dump(v))


class Instalment(Model):
    due_on: date
    amount_minor: int = Field(ge=1, le=MAX_MINOR)


class PlanBody(Model):
    instalments: list[Instalment] = Field(min_length=2, max_length=12)


@router.put("/invoices/{invoice_id}/instalments", summary="Agree an instalment plan")
async def instalments(invoice_id: uuid.UUID, body: PlanBody, uow: UowDep) -> JSONResponse:
    await uow.require("payment:record")
    v = await bil.set_instalments(
        uow.session, invoice_id, [(x.due_on, x.amount_minor) for x in body.instalments]
    )
    return JSONResponse(dump(v))


class PayBody(Model):
    amount_minor: int | None = Field(default=None, ge=1, le=MAX_MINOR)
    email: EmailStr | None = None  # the gateway sends its receipt here


async def gateway_for_invoice(
    request: Request, uow: UowDep, invoice_id: uuid.UUID
) -> PaymentGateway:
    """The school's own gateway account (ADR-055). A government school without one pays through
    the State's gateway (ADR-033); a private school's money never goes to a platform account."""
    account, private = await ch.account_for_invoice(uow.session, invoice_id)
    settings = request.app.state.settings
    if account is not None and "card" in account.channels:
        if settings.payment_gateway == "dev":
            return request.app.state.payment_gateway  # type: ignore[no-any-return]
        secret = ch.gateway_secret(request.app.state.field_crypto.cipher, account)
        assert secret is not None  # card needs a secret (set_account)
        return PaystackGateway(secret, settings.paystack_base_url)
    if private:
        raise Conflict(
            "this school takes card payments only into its own account, which is not set up",
            next_action="Pay by transfer or deposit if the school offers it, or ask the school.",
        )
    return request.app.state.payment_gateway  # type: ignore[no-any-return]


@router.post("/invoices/{invoice_id}/pay", summary="Pay an invoice online (hosted gateway page)")
async def pay(invoice_id: uuid.UUID, body: PayBody, request: Request, uow: UowDep) -> JSONResponse:
    ctx = await _invoice_ctx(uow, invoice_id)
    key, digest, replayed = await replay(
        uow, request, {"pay": str(invoice_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    gateway = await gateway_for_invoice(request, uow, invoice_id)
    with use_context(ctx):
        payment, ref = await bil.start_online_payment(
            uow.session, invoice_id, gateway.channel, body.amount_minor
        )
    settings = request.app.state.settings
    checkout = await gateway.checkout(
        reference=ref,
        amount_minor=payment.amount_minor,
        currency=payment.currency,
        email=str(body.email) if body.email else settings.email_from,
        callback_url=f"{settings.public_base_url.rstrip('/')}/app/fees?paid={ref}",
    )
    out = {"payment": dump(payment), "authorization_url": checkout.authorization_url}
    return remember(uow, key, digest, 201, out)


@router.get("/institutions/{institution_id}/billing-summary", summary="Billed, funded, collected")
async def summary(
    institution_id: uuid.UUID, uow: UowDep, period_id: uuid.UUID | None = None
) -> JSONResponse:
    await require_any(uow, "payment:record", "invoice:view_pay", "fee_rules:publish")
    return JSONResponse(dump(await bil.summary(uow.session, institution_id, period_id)))


@router.get("/institutions/{institution_id}/ledger", summary="Trial balance")
async def ledger(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("payment:record")
    return JSONResponse({"items": dump(await bil.trial_balance(uow.session, institution_id))})


# --------------------------------------------------------------------------- payments


class PaymentBody(Model):
    channel: Channel
    amount_minor: int = Field(ge=1, le=MAX_MINOR)
    gateway_ref: str | None = Field(default=None, max_length=64)
    reference: str | None = Field(default=None, max_length=40)
    learner_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    payer_name: str | None = Field(default=None, max_length=120)
    payer_contact: str | None = Field(default=None, max_length=254)
    received_on: date | None = None


@router.post("/institutions/{institution_id}/payments", summary="Record a payment and receipt it")
async def record_payment(
    institution_id: uuid.UUID, body: PaymentBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"inst": str(institution_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.record_payment(
        uow.session,
        institution_id,
        bil.PaymentIn(
            body.channel,
            body.amount_minor,
            body.gateway_ref,
            body.reference,
            body.learner_id,
            body.invoice_id,
            body.payer_name,
            body.payer_contact,
            body.received_on,
        ),
    )
    return remember(uow, key, digest, 201, dump(v))


@router.get("/institutions/{institution_id}/payments", summary="Payments received")
async def list_payments(
    institution_id: uuid.UUID, uow: UowDep, unallocated: bool = False
) -> JSONResponse:
    await uow.require("payment:record")
    items = await bil.payments(
        uow.session, institution_id=institution_id, unallocated_only=unallocated
    )
    return JSONResponse({"items": dump(items)})


@router.get("/payments/{payment_id}", summary="A payment and where it went")
async def get_payment(payment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("payment:record")
    return JSONResponse(dump(await bil.get_payment(uow.session, payment_id)))


class AllocateBody(Model):
    invoice_id: uuid.UUID


@router.post("/payments/{payment_id}/allocate", summary="Apply unallocated money to an invoice")
async def allocate(
    payment_id: uuid.UUID, body: AllocateBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"pay": str(payment_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.allocate_payment(uow.session, payment_id, body.invoice_id)
    return remember(uow, key, digest, 200, dump(v))


class RefundBody(Model):
    amount_minor: int = Field(ge=1, le=MAX_MINOR)
    reason: str = Field(min_length=5, max_length=200)


@router.post("/payments/{payment_id}/refunds", summary="Request a refund (another person approves)")
async def request_refund(
    payment_id: uuid.UUID, body: RefundBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("payment:record")
    key, digest, replayed = await replay(
        uow, request, {"pay": str(payment_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.request_refund(uow.session, payment_id, body.amount_minor, body.reason)
    return remember(uow, key, digest, 201, dump(v))


@router.get("/refunds", summary="Refunds waiting for a decision")
async def refunds(uow: UowDep) -> JSONResponse:
    await uow.require("payment:record")
    return JSONResponse({"items": dump(await bil.refunds(uow.session))})


class DecideBody(Model):
    approve: bool


@router.post("/refunds/{refund_id}/decide", summary="Approve or reject a refund")
async def decide_refund(
    refund_id: uuid.UUID, body: DecideBody, request: Request, uow: UowDep
) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "payment:record")
    key, digest, replayed = await replay(
        uow, request, {"refund": str(refund_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.decide_refund(uow.session, refund_id, body.approve)
    return remember(uow, key, digest, 200, dump(v))


# --------------------------------------------------------------------------- families


@router.get("/learners/{learner_id}/statement", summary="A learner's fees statement")
async def statement(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    if await is_parent_only(uow):
        return JSONResponse(dump(await bil.statement(uow.session, learner_id, bypass=True)))
    await require_any(uow, "payment:record", "invoice:view_pay")
    return JSONResponse(dump(await bil.statement(uow.session, learner_id)))


@router.get("/me/fees", summary="My children's fees (parents)")
async def my_fees(uow: UowDep) -> JSONResponse:
    person = await iam.person_of_user(uow.session, uow.principal.user_id)
    kids = await assessment.children_of(uow.session, person)
    items = [await bil.statement(uow.session, k, bypass=True) for k in sorted(kids)]
    return JSONResponse({"items": dump(items)})


# --------------------------------------------------------------------------- access fee (SDAF)


@router.get("/fees/access-fee", summary="Student Digital Access Fee schedule")
async def access_fees(uow: UowDep) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "monitoring:view")
    return JSONResponse({"items": dump(await bil.access_fees(uow.session))})


class AccessFeeBody(Model):
    institution_type: str = Field(max_length=24)
    ownership: Literal["public", "private"]
    amount_minor: int = Field(ge=1, le=MAX_MINOR)
    operator_share_bp: int = Field(ge=0, le=10000)
    valid_from: date


@router.post("/fees/access-fee", summary="Set the access fee for a tier")
async def set_access_fee(body: AccessFeeBody, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    v = await bil.set_access_fee(
        uow.session, body.institution_type, body.ownership, body.amount_minor,
        body.operator_share_bp, body.valid_from,
    )  # fmt: skip
    return remember(uow, key, digest, 201, dump(v))


class ReconcileBody(Model):
    session_name: str = Field(pattern=r"^\d{4}/\d{4}$")
    part: str = Field(min_length=3, max_length=40)


@router.post("/fees/access-fee/reconcile", summary="Reconcile the access fee for a term")
async def reconcile(body: ReconcileBody, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    v = await bil.reconcile_access_fee(uow.session, body.session_name, body.part)
    return remember(uow, key, digest, 200, dump(v))


@router.get("/fees/remittances", summary="Access fee remittances")
async def remittances(uow: UowDep) -> JSONResponse:
    await require_any(uow, "fee_rules:publish", "monitoring:view")
    return JSONResponse({"items": dump(await bil.remittances(uow.session))})


class RemitBody(Model):
    amount_minor: int = Field(ge=0, le=MAX_MINOR)
    reference: str = Field(min_length=4, max_length=64)


@router.post("/fees/remittances/{remittance_id}/remit", summary="Record the remittance")
async def remit(
    remittance_id: uuid.UUID, body: RemitBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("fee_rules:publish")
    key, digest, replayed = await replay(
        uow, request, {"rem": str(remittance_id), **body.model_dump(mode="json")}
    )
    if replayed:
        return replayed
    v = await bil.record_remittance(uow.session, remittance_id, body.amount_minor, body.reference)
    return remember(uow, key, digest, 200, dump(v))


# --------------------------------------------------------------------------- gateway webhooks

# Gateway notices a minute from one address: generous, so the gateway's retries always pass.
WEBHOOK_PER_MINUTE = 300
webhooks = APIRouter(prefix="/v1/payments", tags=["fees"])


async def _apply_gateway(
    request: Request, reference: str, amount: int, currency: str, ok: bool
) -> JSONResponse:
    """Always 200 once the signature is good, so the gateway does not retry for ever; a result
    that cannot be applied (a different amount) is refused and the payment stays pending."""
    try:
        async with request.app.state.sessionmaker() as session, session.begin():
            where = await bil.gateway_payment_scope(session, reference)
            if where is None or await ch.has_own_account(session, *where):
                # A school with its own account is told only through its own webhook (ADR-055).
                return JSONResponse({"status": "unknown reference"})
            tenant, scope = where
            with use_context(RequestContext(tenant, scope, None, system=True)):
                v = await bil.gateway_result(session, "paystack", reference, amount, currency, ok)
    except ValidationFailed as e:
        log.warning("paystack result refused for %s: %s", reference, e)
        return JSONResponse({"status": "refused"})
    return JSONResponse({"status": v.status if v else "unknown reference"})


@webhooks.post("/webhooks/paystack", summary="Paystack webhook (signed)", include_in_schema=False)
async def paystack_webhook(request: Request) -> JSONResponse:
    limit(request, "webhook-paystack", per_minute=WEBHOOK_PER_MINUTE)  # before any work
    body = await request.body()
    gateway = request.app.state.payment_gateway
    if not gateway.signature_ok(body, request.headers.get("x-paystack-signature")):
        raise Forbidden("the webhook signature does not match")
    event = orjson.loads(body)
    data = event.get("data") or {}
    ref = str(data.get("reference") or "")
    if event.get("event") not in ("charge.success", "charge.failed") or not ref:
        return JSONResponse({"status": "ignored"})
    try:  # signed, but still checked: a malformed amount is ignored, not a 500 (ADR-062)
        amount = int(data.get("amount") or 0)
    except TypeError, ValueError:
        return JSONResponse({"status": "ignored"})
    return await _apply_gateway(
        request, ref[:64], amount, str(data.get("currency") or "NGN"),
        event["event"] == "charge.success",
    )  # fmt: skip


@webhooks.post(
    "/dev/{reference}/complete",
    summary="Dev only: complete a test payment",
    include_in_schema=False,
)
async def dev_complete(reference: str, request: Request) -> JSONResponse:
    settings = request.app.state.settings
    if settings.env not in ("dev", "test") or settings.payment_gateway != "dev":
        raise NotFound("not found")
    async with request.app.state.sessionmaker() as session, session.begin():
        where = await bil.gateway_payment_scope(session, reference)
        if where is None:
            raise NotFound("payment not found")
        tenant, scope = where
        with use_context(RequestContext(tenant, scope, None, system=True)):
            amount, currency = await bil.pending_amount(session, reference)
            v = await bil.gateway_result(session, "paystack", reference, amount, currency, True)
    return JSONResponse(dump(v))
