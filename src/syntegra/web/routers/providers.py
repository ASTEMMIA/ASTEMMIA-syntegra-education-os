"""The private education providers portal (ADR-054).

* ``/v1/public/{jurisdiction}/providers``: open an account (CAPTCHA, email verification). The
  answer is the same whether or not the address is known.
* ``/v1/auth/provider/email-code``: sign in with an emailed code, then the authenticator app
  through the usual ``/v1/auth/mfa/*`` endpoints.
* ``/v1/provider/*``: the signed-in provider's own applications, documents, answers to the
  regulator and schools. Every call needs a session that passed MFA and the ``provider:manage``
  permission, and every object is looked up by the provider's own id.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Path, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import EmailStr, Field

from syntegra.core.context import use_context
from syntegra.core.errors import Unauthenticated
from syntegra.iam import auth as iam_auth
from syntegra.iam import sso as iam_sso
from syntegra.institutions import providers
from syntegra.institutions.models import PrivateProvider
from syntegra.web.deps import Uow, UowDep, remember, replay
from syntegra.web.problems import problem
from syntegra.web.ratelimit import limit
from syntegra.web.routers.auth import NO_STORE, PolicyDep, _challenge_response
from syntegra.web.routers.common import dump
from syntegra.web.routers.private_schools import (
    _base_url,
    _human,
    _public_context,
    _view,
)
from syntegra.web.schemas import Model

public = APIRouter(prefix="/v1/public", tags=["providers portal: public"])
sign_in = APIRouter(prefix="/v1/auth/provider", tags=["providers portal: sign-in"])
portal = APIRouter(prefix="/v1/provider", tags=["providers portal"])

SIGNED_UP = (
    "If the address can be used, we have emailed it a link. Open it within 48 hours to finish "
    "opening your account."
)
PER_MINUTE = 10


class SignUp(Model):
    kind: Literal["proprietor", "organisation", "individual"]
    name: str = Field(min_length=3, max_length=200, examples=["Bright Future Schools Ltd"])
    cac_number: str | None = Field(default=None, max_length=20, examples=["RC 1234567"])
    contact_name: str = Field(min_length=3, max_length=200)
    email: EmailStr = Field(max_length=254)
    phone: str = Field(min_length=7, max_length=32)
    captcha_token: str | None = Field(default=None, max_length=4096)


class VerifyCode(Model):
    code: str = Field(min_length=10, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class CodeRequest(Model):
    tenant_code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    email: EmailStr = Field(max_length=254)


class CodeVerify(CodeRequest):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class SchoolForm(Model):
    name: str = Field(min_length=3, max_length=200)
    type: str | None = Field(default=None, max_length=48)
    lga: str = Field(min_length=2, max_length=64)
    levels: str = Field(min_length=2, max_length=64)
    address_line1: str = Field(min_length=3, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    town: str = Field(min_length=2, max_length=100)
    postcode: str = Field(min_length=3, max_length=16)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = Field(default=None, max_length=254)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class Answer(Model):
    answer: str = Field(min_length=2, max_length=2000)


Reference = Annotated[str, Path(pattern=r"^PSR-\d{4}-\d{6}$")]


def _no_store(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


# --------------------------------------------------------------------------- public


@public.post(
    "/{jurisdiction}/providers", status_code=202, summary="Open a providers portal account"
)
async def sign_up(jurisdiction: str, body: SignUp, request: Request) -> JSONResponse:
    limit(request, "provider-sign-up", per_minute=PER_MINUTE, email=str(body.email))
    await _human(request, body.captcha_token)
    form = {
        k: "" if v is None else str(v)
        for k, v in body.model_dump(exclude={"captcha_token"}).items()
    }
    async with request.app.state.sessionmaker() as session, session.begin():
        with use_context(await _public_context(request, session, jurisdiction)):
            await providers.sign_up(session, form, public_base_url=_base_url(request))
    return _no_store({"detail": SIGNED_UP, "next_action": "Check your inbox and spam folder."}, 202)


@public.post("/{jurisdiction}/providers/verify", summary="Confirm the email; opens the account")
async def verify(jurisdiction: str, body: VerifyCode, request: Request) -> JSONResponse:
    limit(request, "provider-verify", per_minute=PER_MINUTE)
    async with request.app.state.sessionmaker() as session, session.begin():
        with use_context(await _public_context(request, session, jurisdiction)):
            out = await providers.verify(session, body.code)
    return _no_store(out)


# --------------------------------------------------------------------------- sign-in


@sign_in.post("/email-code", status_code=202, summary="Providers: email me a sign-in code")
async def email_code(body: CodeRequest, request: Request) -> JSONResponse:
    limit(request, "provider-code", per_minute=PER_MINUTE, email=str(body.email))
    ip = request.client.host if request.client else None
    async with request.app.state.sessionmaker() as session, session.begin():
        await iam_auth.request_provider_code(
            session, tenant_code=body.tenant_code, email=str(body.email), ip=ip
        )
    return _no_store({"detail": iam_auth.PROVIDER_CODE_SENT}, 202)


@sign_in.post(
    "/email-code/verify",
    summary="Providers: the emailed code, then the authenticator app (MFA challenge)",
)
async def email_code_verify(body: CodeVerify, request: Request, policy: PolicyDep) -> JSONResponse:
    limit(request, "provider-code-verify", per_minute=PER_MINUTE, email=str(body.email))
    async with request.app.state.sessionmaker() as session, session.begin():
        user = await iam_auth.check_provider_code(
            session, tenant_code=body.tenant_code, email=str(body.email), code=body.code
        )
        challenge = (
            None
            if isinstance(user, iam_auth.CodeRejected)
            else await iam_sso.provider_challenge(session, policy, user)
        )
        # Committed first, so a wrong code counts towards the limit.
    if challenge is None:
        assert isinstance(user, iam_auth.CodeRejected)
        raise Unauthenticated(user.reason, next_action="Ask for a new code and try again.")
    return _challenge_response(challenge)


# --------------------------------------------------------------------------- the portal


@dataclass
class Portal:
    uow: Uow
    provider: PrivateProvider


async def portal_dep(uow: UowDep) -> Portal:
    await uow.require("provider:manage")
    if "mfa" not in uow.principal.claims.amr:
        raise Unauthenticated(
            "the providers portal needs a sign-in with your authenticator app",
            next_action="Sign in again.",
        )
    return Portal(uow, await providers.of_user(uow.session, uow.principal.user_id))


PortalDep = Annotated[Portal, Depends(portal_dep)]


def _provider(p: PrivateProvider) -> dict[str, Any]:
    v = providers.view(p)
    return {
        "id": str(v.id),
        "reference": v.reference,
        "kind": v.kind,
        "name": v.name,
        "cac_number": v.cac_number,
        "contact_name": v.contact_name,
        "email": v.email,
        "phone": v.phone,
        "status": v.status,
    }


def _application(v: Any) -> dict[str, Any]:
    out = _view(v)
    # The provider sees its own details, the regulator's requests and reasons; not who acted.
    out["history"] = [
        {k: h[k] for k in ("status", "event", "at", "note") if k in h} for h in v.history
    ]
    return out


@portal.get("/me", summary="The signed-in provider, its applications and schools")
async def me(p: PortalDep) -> JSONResponse:
    apps = await providers.own_applications(p.uow.session, p.provider)
    schools = await providers.schools(p.uow.session, p.provider)
    return _no_store(
        {
            "provider": _provider(p.provider),
            "counts": {
                "applications": len(apps),
                "open": sum(1 for a in apps if a.status in providers.OPEN_STATES),
                "information_requested": sum(1 for a in apps if a.info_requested_at),
                "schools": len(schools),
            },
        }
    )


@portal.get("/applications", summary="Your applications")
async def applications(p: PortalDep) -> JSONResponse:
    apps = await providers.own_applications(p.uow.session, p.provider)
    return _no_store({"items": [_application(a) for a in apps]})


@portal.get("/applications/{reference}", summary="One of your applications")
async def application(reference: Reference, p: PortalDep) -> JSONResponse:
    app = await providers.own_application(p.uow.session, p.provider, reference)
    return _no_store(_application(await providers.application_view(p.uow.session, app)))


@portal.post("/applications", status_code=201, summary="Apply to register another school")
async def add_school(body: SchoolForm, request: Request, p: PortalDep) -> JSONResponse:
    limit(request, "provider-apply", per_minute=PER_MINUTE)
    payload = body.model_dump(mode="json")
    key, digest, done = await replay(p.uow, request, payload)
    if done:
        return done
    form = {k: "" if v is None else str(v) for k, v in payload.items()}
    ref = await providers.add_school(
        p.uow.session, p.provider, form, public_base_url=_base_url(request)
    )
    return remember(
        p.uow,
        key,
        digest,
        201,
        {
            "reference": ref,
            "status": "submitted",
            "next_action": "Add your supporting documents: CAC certificate, premises and safety.",
        },
    )


@portal.post(
    "/applications/{reference}/documents",
    status_code=201,
    summary="Upload a supporting document (PDF, JPEG or PNG; at most 10 MB)",
)
async def upload(
    reference: Reference,
    request: Request,
    p: PortalDep,
    kind: Annotated[Literal["cac_certificate", "premises", "safety", "other"], Form()],
    file: Annotated[UploadFile, File()],
) -> JSONResponse:
    limit(request, "provider-upload", per_minute=PER_MINUTE * 2)
    data = await file.read(providers.MAX_DOC_BYTES + 1)
    key, digest, done = await replay(
        p.uow,
        request,
        {"reference": reference, "kind": kind, "sha256": hashlib.sha256(data).hexdigest()},
    )
    if done:
        return done
    app = await providers.own_application(p.uow.session, p.provider, reference)
    out = await providers.add_document(
        p.uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        app,
        kind=kind,
        filename=file.filename or "document",
        data=data,
    )
    if out.status == "infected":
        # Answered, not raised, so the refusal's audit event commits; nothing was stored.
        return problem(
            422,
            "validation-failed",
            "Some details need correcting",
            "the file contains malware and was refused",
            request.url.path,
            next_action="Scan your computer, then upload a clean copy.",
        )
    return remember(
        p.uow,
        key,
        digest,
        201,
        {
            "document_id": str(out.document_id),
            "scan_status": out.status,
            "next_action": None
            if out.status == "clean"
            else "The file is held until our malware check has run; it then opens.",
        },
    )


def _file(name: str, mime: str, data: bytes) -> Response:
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            **NO_STORE,
        },
    )


@portal.get("/applications/{reference}/documents/{document_id}", summary="Download a document")
async def download(
    reference: Reference, document_id: uuid.UUID, request: Request, p: PortalDep
) -> Response:
    app = await providers.own_application(p.uow.session, p.provider, reference)
    return _file(
        *await providers.document_file(
            p.uow.session, request.app.state.document_store, app, document_id
        )
    )


@portal.post(
    "/applications/{reference}/answer",
    summary="Answer the regulator's request for information (restarts the clock)",
)
async def answer(
    reference: Reference, body: Answer, request: Request, p: PortalDep
) -> JSONResponse:
    limit(request, "provider-answer", per_minute=PER_MINUTE)
    key, digest, done = await replay(p.uow, request, {"reference": reference, **body.model_dump()})
    if done:
        return done
    app = await providers.own_application(p.uow.session, p.provider, reference)
    await providers.answer(p.uow.session, app, body.answer)
    view = await providers.application_view(p.uow.session, app)
    return remember(p.uow, key, digest, 200, _application(view))


@portal.get("/administrators", summary="Your provider's administrators")
async def list_administrators(p: PortalDep) -> JSONResponse:
    rows = await providers.administrators(p.uow.session, p.provider)
    return _no_store({"items": dump(rows)})


class AdministratorInvite(Model):
    name: str = Field(min_length=3, max_length=200)
    email: EmailStr


@portal.post(
    "/administrators",
    status_code=201,
    summary="Invite another administrator (they confirm by email, then sign in with MFA)",
)
async def invite_administrator(
    body: AdministratorInvite, request: Request, p: PortalDep
) -> JSONResponse:
    limit(request, "provider-admin-invite", per_minute=PER_MINUTE)
    key, digest, done = await replay(p.uow, request, body.model_dump(mode="json"))
    if done:
        return done
    v = await providers.invite_administrator(
        p.uow.session,
        p.provider,
        name=body.name,
        email=str(body.email),
        public_base_url=_base_url(request),
    )
    return remember(p.uow, key, digest, 201, dump(v))


class AdministratorRemoval(Model):
    reason: str = Field(min_length=5, max_length=300)


@portal.post(
    "/administrators/{administrator_id}/remove",
    summary="Remove an administrator or withdraw an invitation (never yourself)",
)
async def remove_administrator(
    administrator_id: uuid.UUID, body: AdministratorRemoval, request: Request, p: PortalDep
) -> JSONResponse:
    key, digest, done = await replay(
        p.uow, request, {"a": str(administrator_id)} | body.model_dump()
    )
    if done:
        return done
    v = await providers.remove_administrator(
        p.uow.session, p.provider, administrator_id, body.reason
    )
    return remember(p.uow, key, digest, 200, dump(v))


@portal.get("/schools", summary="Your approved schools")
async def schools(p: PortalDep) -> JSONResponse:
    rows = await providers.schools(p.uow.session, p.provider)
    return _no_store(
        {
            "items": [
                {
                    "institution_id": str(s.institution_id),
                    "reference": s.reference,
                    "name": s.name,
                    "institution_code": s.code,
                    "lga": s.lga,
                    "status": s.status,
                }
                for s in rows
            ]
        }
    )


@portal.post(
    "/schools/{institution_id}/workspace",
    summary="Open one of your schools' own workspace (a session in the school's tenant)",
)
async def workspace(
    institution_id: uuid.UUID, request: Request, policy: PolicyDep, p: PortalDep
) -> JSONResponse:
    from syntegra.web.routers.auth import _token_body

    limit(request, "provider-workspace", per_minute=PER_MINUTE)

    user_id = await providers.workspace_account(p.uow.session, p.provider, institution_id)
    ip, ua = (request.client.host if request.client else None, request.headers.get("User-Agent"))
    pair = await iam_auth.open_linked_session(
        p.uow.session,
        policy,
        user_id=user_id,
        amr=list(p.uow.principal.claims.amr),
        parent_session_id=p.uow.principal.session_id,
        ip=ip,
        user_agent=ua,
    )
    return _no_store(_token_body(pair))


@portal.get("/billing", summary="Fees, collections and arrears across your schools")
async def billing(p: PortalDep) -> JSONResponse:
    from syntegra.billing import channels as ch

    ops = await providers.operational_ids(p.uow.session, p.provider)
    figures = await ch.totals(p.uow.session, list(ops.values()))
    rows: list[dict[str, Any]] = []
    for s in await providers.schools(p.uow.session, p.provider):
        t = figures.get(ops[s.institution_id], ch.Totals())
        rows.append(
            {
                "institution_id": str(s.institution_id),
                "name": s.name,
                "invoices": t.invoices,
                "invoiced_minor": t.invoiced_minor,
                "collected_minor": t.collected_minor,
                "outstanding_minor": t.outstanding_minor,
                "overdue_minor": t.overdue_minor,
            }
        )
    keys = ("invoiced_minor", "collected_minor", "outstanding_minor", "overdue_minor")
    total = {k: sum(int(r[k]) for r in rows) for k in keys}
    return _no_store({"items": rows, "total": total})


@portal.post(
    "/applications/{reference}/fee",
    status_code=201,
    summary="Pay the regulator's registration fee online (into the regulator's account)",
)
async def pay_fee(reference: Reference, request: Request, p: PortalDep) -> JSONResponse:
    from syntegra.billing import api as bil
    from syntegra.billing import channels as ch
    from syntegra.core.errors import Conflict

    limit(request, "provider-fee", per_minute=PER_MINUTE)
    from syntegra.institutions import registration
    from syntegra.platform.payments import PaystackGateway

    app = await providers.own_application(p.uow.session, p.provider, reference)
    if not app.fee_minor:
        raise Conflict("the regulator charges no registration fee")
    if await registration.fee_paid(p.uow.session, app):
        raise Conflict("the registration fee is already paid")
    settings = request.app.state.settings
    account = await ch.account(p.uow.session, app.scope_node_id)
    if settings.payment_gateway == "dev":
        gateway = request.app.state.payment_gateway
    else:
        row = await ch._account_at(p.uow.session, app.scope_node_id)
        secret = ch.gateway_secret(request.app.state.field_crypto.cipher, row) if row else None
        if account is None or secret is None or "card" not in account.channels:
            raise Conflict(
                "the regulator has not set up its payment account yet",
                next_action="Try again later, or contact the regulator's office.",
            )
        gateway = PaystackGateway(secret, settings.paystack_base_url)
    payment, ref = await bil.start_fee_payment(
        p.uow.session, app.scope_node_id, app.reference, app.fee_minor, "NGN"
    )
    checkout = await gateway.checkout(
        reference=ref,
        amount_minor=payment.amount_minor,
        currency="NGN",
        email=p.provider.email,
        callback_url=f"{settings.public_base_url.rstrip('/')}/app/providers/portal/applications/"
        f"{app.reference}",
    )
    return _no_store(
        {"payment_reference": ref, "authorization_url": checkout.authorization_url}, 201
    )
