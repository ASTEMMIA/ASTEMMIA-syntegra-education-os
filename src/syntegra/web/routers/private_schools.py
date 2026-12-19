"""Private provider registration (ADR-014, ADR-015).

* Public, no account: proprietors apply, confirm their email, and check status.
* Regulator: a review queue that moves applications through the §22 workflow.

The public endpoints accept no Idempotency-Key (no caller identity to scope it to); duplicate
applications are refused by school name and LGA instead. Submitting and re-sending need a passed
CAPTCHA, and review starts only once the proprietor's email is verified (ADR-015). WAF rate limits
still sit in front in production.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.institutions import api as register
from syntegra.institutions import providers, registration
from syntegra.web.deps import UowDep
from syntegra.web.ratelimit import limit
from syntegra.web.schemas import Model

public = APIRouter(prefix="/v1/public", tags=["private schools: public"])
router = APIRouter(prefix="/v1/private-school-applications", tags=["private schools: regulator"])
provider_register = APIRouter(prefix="/v1/private-providers", tags=["private schools: regulator"])
PUBLIC_PER_MINUTE = 30


class ApplicationForm(Model):
    # The school, exactly as it will appear in the register
    name: str = Field(min_length=3, max_length=200, examples=["Bright Future Academy"])
    type: str | None = Field(default=None, max_length=48)
    lga: str = Field(min_length=2, max_length=64, examples=["Aba North"])
    levels: str = Field(min_length=2, max_length=64, examples=["Nursery; Primary"])
    address_line1: str = Field(min_length=3, max_length=255, examples=["14 Faulks Road"])
    address_line2: str | None = Field(default=None, max_length=255)
    town: str = Field(min_length=2, max_length=100, examples=["Aba"])
    postcode: str = Field(min_length=3, max_length=16, examples=["450001"])
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    latitude: float | None = None
    longitude: float | None = None
    # The proprietor
    proprietor_name: str = Field(min_length=3, max_length=200)
    proprietor_email: str = Field(min_length=5, max_length=254)
    proprietor_phone: str = Field(min_length=7, max_length=32)
    cac_number: str | None = Field(default=None, max_length=20, examples=["RC 1234567"])
    # The human-check token from the CAPTCHA widget on the form (ADR-015)
    captcha_token: str | None = Field(default=None, max_length=4096)


class VerifyEmail(Model):
    code: str = Field(min_length=10, max_length=128)


class Resend(Model):
    email: str = Field(min_length=5, max_length=254)
    captcha_token: str | None = Field(default=None, max_length=4096)


class InformationRequest(Model):
    message: str = Field(min_length=10, max_length=1000)


class Transition(Model):
    to: Literal["under_review", "site_inspection", "approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


async def _public_context(request: Request, session: Any, jurisdiction: str) -> RequestContext:
    tenant = await governance.tenant_by_code(session, jurisdiction.upper())
    if tenant is None:
        raise NotFound("this state or country is not on the system")
    return RequestContext(
        tenant.id,
        tenant.root_scope_node_id,
        None,
        system=True,
        purpose="private-school-application",
        ip=request.client.host if request.client else None,
    )


async def _human(request: Request, token: str | None) -> None:
    """The CAPTCHA must pass before any database work."""
    ip = request.client.host if request.client else None
    if not await request.app.state.captcha.verify(token, ip):
        raise ValidationFailed(
            "the human check (CAPTCHA) was not completed",
            next_action="Complete the check on the form and submit again.",
        )


def _base_url(request: Request) -> str:
    return str(request.app.state.settings.public_base_url)


def _view(v: registration.ApplicationView) -> dict[str, Any]:
    return {
        "reference": v.reference,
        "status": v.status,
        "regulator": v.regulator_code,
        "email_verified": v.email_verified,
        "email_delivery": v.email_delivery,
        "school": {
            "name": v.school_name,
            "type": v.institution_type,
            "lga": v.lga,
            "levels": v.levels,
            "full_address": v.full_address,
        },
        "proprietor": {
            "name": v.proprietor_name,
            "email": v.proprietor_email,
            "phone": v.proprietor_phone,
            "cac_number": v.cac_number,
        },
        "history": v.history,
        "decision_note": v.decision_note,
        "institution_id": str(v.institution_id) if v.institution_id else None,
        "allowed_next": v.allowed_next,
        "provider_id": str(v.provider_id) if v.provider_id else None,
        "stage_due_at": v.stage_due_at.isoformat() if v.stage_due_at else None,
        "information_request": (
            {"message": v.info_request, "asked_at": v.info_requested_at.isoformat()}
            if v.info_requested_at
            else None
        ),
        "documents": v.documents or [],
        "fee": {"amount_minor": v.fee_minor, "paid": v.fee_paid} if v.fee_minor else None,
    }


@public.get(
    "/{jurisdiction}/private-school-applications/form", summary="What the application form needs"
)
async def form_config(jurisdiction: str, request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    async with request.app.state.sessionmaker() as session:
        with use_context(await _public_context(request, session, jurisdiction)):
            rules = await register.address_rules(session)
    return {
        "captcha_provider": settings.captcha_provider,
        "captcha_site_key": settings.captcha_site_key,
        "captcha_script_url": settings.captcha_script_url,
        "required_address_fields": sorted(rules.required),
        "postcode": {"label": rules.postcode_label, "example": rules.postcode_example},
    }


@public.post(
    "/{jurisdiction}/private-school-applications",
    status_code=201,
    summary="Apply to register a private school (no account needed)",
)
async def apply(jurisdiction: str, body: ApplicationForm, request: Request) -> JSONResponse:
    limit(request, "psr-apply", per_minute=PUBLIC_PER_MINUTE)
    await _human(request, body.captcha_token)
    form = {
        k: "" if v is None else str(v)
        for k, v in body.model_dump(exclude={"captcha_token"}).items()
    }
    async with request.app.state.sessionmaker() as session, session.begin():
        with use_context(await _public_context(request, session, jurisdiction)):
            reference = await registration.submit_application(
                session, form, public_base_url=_base_url(request)
            )
    return JSONResponse(
        {
            "reference": reference,
            "status": "awaiting_email_verification",
            "next_action": "We have emailed you a link. Open it within 48 hours to send your "
            "application for review. Keep your reference to check progress.",
        },
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )


@public.post(
    "/{jurisdiction}/private-school-applications/{reference}/verify-email",
    summary="Confirm the proprietor's email with the emailed code",
)
async def verify_email(
    jurisdiction: str, reference: str, body: VerifyEmail, request: Request
) -> JSONResponse:
    limit(request, "psr-verify", per_minute=PUBLIC_PER_MINUTE)
    async with request.app.state.sessionmaker() as session, session.begin():
        with use_context(await _public_context(request, session, jurisdiction)):
            out = await registration.verify_email(session, reference, body.code)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@public.post(
    "/{jurisdiction}/private-school-applications/{reference}/resend-verification",
    status_code=202,
    summary="Send a new verification email",
)
async def resend(jurisdiction: str, reference: str, body: Resend, request: Request) -> JSONResponse:
    limit(request, "psr-resend", per_minute=PUBLIC_PER_MINUTE)
    await _human(request, body.captcha_token)
    async with request.app.state.sessionmaker() as session, session.begin():
        with use_context(await _public_context(request, session, jurisdiction)):
            await registration.resend_verification(
                session, reference, body.email, public_base_url=_base_url(request)
            )
    return JSONResponse(
        {"sent": True, "next_action": "Check your inbox and spam folder."}, status_code=202
    )


class StatusBody(Model):
    email: str = Field(min_length=5, max_length=254)


@public.post(
    "/{jurisdiction}/private-school-applications/{reference}/status",
    summary="Check an application's status (reference and proprietor email)",
)
async def status(
    jurisdiction: str, reference: str, body: StatusBody, request: Request
) -> JSONResponse:
    # A POST body, not a query string: the address never lands in proxy or access logs
    # (ADR-062). Limited per caller, and per caller and address.
    limit(request, "psr-status", per_minute=PUBLIC_PER_MINUTE, email=body.email)
    async with request.app.state.sessionmaker() as session:
        with use_context(await _public_context(request, session, jurisdiction)):
            out = await registration.application_status(session, reference, body.email)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("", summary="Applications in your review queue (verified emails only, by default)")
async def queue(
    uow: UowDep,
    status: Literal["submitted", "under_review", "site_inspection", "approved", "rejected"]
    | None = None,
    include_unverified: bool = False,
) -> dict[str, Any]:
    await uow.require("institution:edit")
    items = await registration.list_applications(
        uow.session, status=status, include_unverified=include_unverified
    )
    return {"items": [_view(v) for v in items]}


@router.get("/{reference}", summary="One application, with its history")
async def get_one(reference: str, uow: UowDep) -> dict[str, Any]:
    await uow.require("institution:edit")
    return _view(await registration.get_application(uow.session, reference))


@router.post("/{reference}/transition", summary="Move an application on (reject needs a reason)")
async def transition(reference: str, body: Transition, uow: UowDep) -> dict[str, Any]:
    await uow.require("institution:edit")
    return _view(await registration.advance(uow.session, reference, body.to, body.note))


@router.post(
    "/{reference}/information-request",
    summary="Ask the proprietor for more information (stops the stage's clock)",
)
async def information_request(
    reference: str, body: InformationRequest, request: Request, uow: UowDep
) -> dict[str, Any]:
    await uow.require("institution:edit")
    return _view(
        await registration.request_information(
            uow.session, reference, body.message, public_base_url=_base_url(request)
        )
    )


@router.get("/{reference}/documents/{document_id}", summary="Download a supporting document")
async def document(
    reference: str, document_id: uuid.UUID, request: Request, uow: UowDep
) -> Response:
    await uow.require("institution:edit")
    app = await registration._get(uow.session, reference)  # only within the caller's scope
    name, mime, data = await providers.document_file(
        uow.session, request.app.state.document_store, app, document_id
    )
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "no-store",
        },
    )


def _entry(e: providers.RegisterEntry) -> dict[str, Any]:
    p = e.provider
    return {
        "id": str(p.id),
        "reference": p.reference,
        "kind": p.kind,
        "name": p.name,
        "cac_number": p.cac_number,
        "contact_name": p.contact_name,
        "email": p.email,
        "phone": p.phone,
        "status": p.status,
        "schools": sum(1 for a in e.applications if a["status"] == "approved"),
        "applications": e.applications,
    }


@provider_register.get("", summary="Register of providers with applications in your scope")
async def providers_register(uow: UowDep) -> dict[str, Any]:
    await uow.require("institution:edit")
    return {"items": [_entry(e) for e in await providers.register(uow.session)]}


@provider_register.get("/{provider_id}", summary="One provider, its schools and applications")
async def provider_entry(provider_id: uuid.UUID, uow: UowDep) -> dict[str, Any]:
    await uow.require("institution:edit")
    return _entry((await providers.register(uow.session, provider_id))[0])
