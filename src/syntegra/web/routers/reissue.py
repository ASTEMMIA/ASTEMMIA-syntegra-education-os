"""Certificate reissue for past students (ADR-058): the public pages and the certificate
authority's review."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.certificates import reissue
from syntegra.core.context import use_context
from syntegra.core.errors import Conflict
from syntegra.platform.payments import PaystackGateway
from syntegra.web.deps import UowDep
from syntegra.web.problems import problem
from syntegra.web.ratelimit import limit
from syntegra.web.routers.auth import NO_STORE
from syntegra.web.routers.common import dump, file_response
from syntegra.web.routers.private_schools import _human
from syntegra.web.schemas import Model

public = APIRouter(prefix="/v1/public/certificate-reissue", tags=["certificate reissue: public"])
staff = APIRouter(prefix="/v1/certificate-reissues", tags=["certificate reissue"])
PER_MINUTE = 6
PAGE = "/app/certificates/reissue"


def _no_store(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


class Key(Model):
    authority: str = Field(min_length=2, max_length=16)
    reference: str = Field(pattern=r"^RI-\d{4}-\d{6}$")
    token: str = Field(min_length=16, max_length=64)


class CodeBody(Key):
    code: str = Field(pattern=r"^\d{6}$")


class ChooseBody(Key):
    certificate_id: uuid.UUID


class DecideBody(Model):
    approve: bool
    note: str = Field(min_length=5, max_length=500)


@public.get("/authorities", summary="Organisations that reissue certificates online, and the fee")
async def authorities(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    async with request.app.state.sessionmaker() as session:
        items = await reissue.authorities(session)
    return JSONResponse(
        {
            "items": dump(items),
            "captcha": {
                "captcha_provider": settings.captcha_provider,
                "captcha_site_key": settings.captcha_site_key,
                "captcha_script_url": settings.captcha_script_url,
            },
            "bvn_from_age": reissue.BVN_FROM_AGE,
        }
    )


@public.post("", status_code=201, summary="Apply to reissue a lost or misplaced certificate")
async def apply(
    request: Request,
    authority: Annotated[str, Form(min_length=2, max_length=16)],
    full_name: Annotated[str, Form(min_length=5, max_length=200)],
    date_of_birth: Annotated[date, Form()],
    nin: Annotated[str, Form(min_length=11, max_length=14)],
    email: Annotated[str, Form(min_length=3, max_length=254)],
    phone: Annotated[str, Form(min_length=7, max_length=20)],
    reason: Annotated[Literal["lost", "misplaced"], Form()],
    circumstances: Annotated[str, Form(min_length=20, max_length=1000)],
    declaration: Annotated[bool, Form()],
    affidavit: Annotated[UploadFile, File()],
    police_report: Annotated[UploadFile, File()],
    bvn: Annotated[str | None, Form(max_length=14)] = None,
    certificate_no: Annotated[str | None, Form(max_length=24)] = None,
    captcha_token: Annotated[str | None, Form(max_length=4096)] = None,
) -> JSONResponse:
    limit(request, "reissue-apply", per_minute=PER_MINUTE, email=email)
    await _human(request, captcha_token)
    docs = [
        reissue.Document(kind, f.filename or kind, await f.read(reissue.MAX_DOC_BYTES + 1))
        for kind, f in (("affidavit", affidavit), ("police_report", police_report))
    ]
    data = reissue.ApplyIn(
        authority, full_name, date_of_birth, nin, bvn or None, email, phone, reason,
        circumstances, certificate_no or None, declaration,
    )  # fmt: skip
    async with request.app.state.sessionmaker() as session, session.begin():
        out = await reissue.apply(
            session,
            request.app.state.field_crypto,
            request.app.state.document_store,
            request.app.state.scanner,
            data,
            docs,
            client_address=request.client.host if request.client else "unknown",
        )
    return _no_store(
        {
            "reference": out.reference,
            "token": out.token,
            "next_action": "Enter the code we sent to your email. Keep your reference and key: "
            "you need both to come back to the application.",
        },
        201,
    )


@public.post("/confirm", summary="Confirm the email address with the code; runs the checks")
async def confirm(body: CodeBody, request: Request) -> JSONResponse:
    limit(request, "reissue-confirm", per_minute=PER_MINUTE)
    async with request.app.state.sessionmaker() as session, session.begin():
        out = await reissue.confirm(
            session,
            request.app.state.field_crypto,
            request.app.state.identity,
            authority=body.authority,
            reference=body.reference,
            token=body.token,
            code=body.code,
        )
    if out is None:  # the wrong try is counted (committed) before saying so
        return problem(
            422, "validation-failed", "Some details need correcting", "the code is not right",
            request.url.path, next_action="Check the latest email; you have five tries.",
        )  # fmt: skip
    return _no_store(dump(out))


@public.post("/code", status_code=202, summary="Send a new code to the email address")
async def new_code(body: Key, request: Request) -> JSONResponse:
    limit(request, "reissue-code", per_minute=3)
    async with request.app.state.sessionmaker() as session, session.begin():
        await reissue.new_code(
            session, authority=body.authority, reference=body.reference, token=body.token
        )
    return _no_store({"detail": "A new code is on its way."}, 202)


@public.post("/status", summary="Where the application stands (reference and key)")
async def status(body: Key, request: Request) -> JSONResponse:
    limit(request, "reissue-status", per_minute=20)
    async with request.app.state.sessionmaker() as session, session.begin():
        out = await reissue.status(
            session, authority=body.authority, reference=body.reference, token=body.token
        )
    return _no_store(dump(out))


@public.post("/choose", summary="Which certificate was lost, when there are several")
async def choose(body: ChooseBody, request: Request) -> JSONResponse:
    limit(request, "reissue-choose", per_minute=PER_MINUTE)
    async with request.app.state.sessionmaker() as session, session.begin():
        out = await reissue.choose(
            session,
            authority=body.authority,
            reference=body.reference,
            token=body.token,
            certificate_id=body.certificate_id,
        )
    return _no_store(dump(out))


@public.post("/pay", status_code=201, summary="Pay the fee online (the gateway's hosted page)")
async def pay(body: Key, request: Request) -> JSONResponse:
    from syntegra.billing import channels as ch

    limit(request, "reissue-pay", per_minute=PER_MINUTE)
    settings = request.app.state.settings
    async with request.app.state.sessionmaker() as session, session.begin():
        a, t, ref = await reissue.start_payment(
            session, authority=body.authority, reference=body.reference, token=body.token
        )
        if settings.payment_gateway == "dev":
            gateway = request.app.state.payment_gateway
        else:
            with use_context(reissue._system(t.id, t.root_scope_node_id)):
                row = await ch._account_at(session, t.root_scope_node_id)
            secret = ch.gateway_secret(request.app.state.field_crypto.cipher, row) if row else None
            if row is None or secret is None or "card" not in row.channels:
                raise Conflict(
                    "the certificate authority has not set up its payment account yet",
                    next_action="Try again later, or contact the authority's office.",
                )
            gateway = PaystackGateway(secret, settings.paystack_base_url)
        checkout = await gateway.checkout(
            reference=ref,
            amount_minor=int(a.fee_minor or 0),
            currency="NGN",
            email=a.email,
            callback_url=f"{str(settings.public_base_url).rstrip('/')}{PAGE}",
        )
    return _no_store(
        {"payment_reference": ref, "authorization_url": checkout.authorization_url}, 201
    )


# --------------------------------------------------------------------------- the authority


@staff.get("", summary="Reissue applications (the certificate authority)")
async def applications(uow: UowDep, status: str | None = "review") -> JSONResponse:
    items = await reissue.applications(uow.session, status or None)
    return JSONResponse({"items": dump(items)}, headers=NO_STORE)


@staff.get("/{application_id}", summary="One application, with its checks")
async def application(application_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await reissue.application(uow.session, application_id)),
                        headers=NO_STORE)  # fmt: skip


@staff.get("/{application_id}/documents/{kind}", summary="The affidavit or police report")
async def document(
    application_id: uuid.UUID,
    kind: Literal["affidavit", "police_report"],
    request: Request,
    uow: UowDep,
) -> Response:
    return file_response(
        *await reissue.document(uow.session, request.app.state.document_store, application_id, kind)
    )


@staff.post("/{application_id}/decide", summary="After review: on to payment, or refuse")
async def decide(application_id: uuid.UUID, body: DecideBody, uow: UowDep) -> JSONResponse:
    out = await reissue.decide(uow.session, application_id, approve=body.approve, note=body.note)
    return JSONResponse(dump(out))
