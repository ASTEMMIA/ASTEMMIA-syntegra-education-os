"""Certificate 360 (CEDA §9.3, ADR-047).

The certificate authority keeps qualifications and approves award lists; schools prepare the
lists; families and learners download their certificates. Verification (``/v1/verify``) needs
no account: it answers with the status, the holder's initials, the award and the date, and is
logged and limited per client.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.certificates import api as cert
from syntegra.core.context import use_context
from syntegra.core.errors import TooManyRequests
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/certificates", tags=["Certificates"])
public = APIRouter(prefix="/v1/verify", tags=["Certificates: public verification"])
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class QualificationBody(Model):
    code: str = Field(min_length=2, max_length=16)
    name: str = Field(min_length=3, max_length=160)
    kind: str = Field(max_length=16)
    year_code: str | None = Field(default=None, max_length=8)
    description: str = Field(min_length=10, max_length=1000)
    rules: dict[str, Any] | None = None


class QualificationPatch(Model):
    rules: dict[str, Any] | None = None
    description: str | None = Field(default=None, max_length=1000)
    status: str | None = Field(default=None, max_length=8)


class RoundBody(Model):
    qualification_id: uuid.UUID
    institution_id: uuid.UUID
    session_id: uuid.UUID


class NominateBody(Model):
    learner_id: uuid.UUID
    reason: str = Field(max_length=500)


class DecideBody(Model):
    decision: str = Field(max_length=8)
    reason: str | None = Field(default=None, max_length=500)


class ReasonBody(Model):
    reason: str = Field(max_length=500)


class ChangeBody(Model):
    kind: str = Field(max_length=8)
    reason: str = Field(max_length=500)
    evidence: str = Field(max_length=4000)


class RequestDecision(Model):
    approve: bool
    note: str = Field(max_length=500)


class VerifyBody(Model):
    number: str = Field(min_length=5, max_length=40)
    code: str = Field(min_length=4, max_length=20)
    signature: str | None = Field(default=None, max_length=100)  # from the QR code (ADR-058)


def _ok(v: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(v), status_code=status)


# --------------------------------------------------------------------------- qualifications


@router.get("/qualifications", summary="Qualifications and their award rules")
async def qualifications(uow: UowDep) -> JSONResponse:
    return _ok({"items": await cert.qualifications(uow.session)})


@router.post("/qualifications", summary="Add a qualification (certificate authority)")
async def create_qualification(body: QualificationBody, uow: UowDep) -> JSONResponse:
    data = cert.QualificationIn(**body.model_dump())
    return _ok(await cert.create_qualification(uow.session, data), 201)


@router.patch("/qualifications/{qualification_id}", summary="Change rules, description or status")
async def update_qualification(
    qualification_id: uuid.UUID, body: QualificationPatch, uow: UowDep
) -> JSONResponse:
    return _ok(
        await cert.update_qualification(
            uow.session,
            qualification_id,
            rules=body.rules,
            description=body.description,
            status=body.status,
        )
    )


# --------------------------------------------------------------------------- award lists


@router.get("/lists", summary="Award lists: every school's for the authority, a school's own")
async def lists(uow: UowDep, institution_id: uuid.UUID | None = None) -> JSONResponse:
    return _ok({"items": await cert.rounds(uow.session, institution_id)})


@router.post("/lists", summary="Open an award list and check eligibility")
async def open_list(body: RoundBody, uow: UowDep) -> JSONResponse:
    v = await cert.open_round(
        uow.session, body.qualification_id, body.institution_id, body.session_id
    )
    return _ok(v, 201)


@router.get("/lists/{round_id}", summary="An award list with every candidate and their checks")
async def get_list(round_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await cert.round_view(uow.session, round_id))


@router.post("/lists/{round_id}/check", summary="Check eligibility again")
async def check_list(round_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await cert.check_round(uow.session, round_id))


@router.post("/lists/{round_id}/nominate", summary="Nominate a learner (micro-credential)")
async def nominate(round_id: uuid.UUID, body: NominateBody, uow: UowDep) -> JSONResponse:
    return _ok(await cert.nominate(uow.session, round_id, body.learner_id, body.reason))


@router.put("/lists/{round_id}/candidates/{learner_id}", summary="Award or withhold")
async def decide(
    round_id: uuid.UUID, learner_id: uuid.UUID, body: DecideBody, uow: UowDep
) -> JSONResponse:
    return _ok(await cert.decide(uow.session, round_id, learner_id, body.decision, body.reason))


@router.post("/lists/{round_id}/submit", summary="Submit the list to the certificate authority")
async def submit(round_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await cert.submit(uow.session, round_id))


@router.post("/lists/{round_id}/return", summary="Return the list to the school, with a reason")
async def return_list(round_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    return _ok(await cert.return_round(uow.session, round_id, body.reason))


@router.post("/lists/{round_id}/approve", summary="Approve the list and issue the certificates")
async def approve(round_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await cert.approve(uow.session, round_id))


# --------------------------------------------------------------------------- certificates


@router.get("/mine", summary="My children's certificates, or my own")
async def mine(uow: UowDep) -> JSONResponse:
    return _ok({"items": await cert.my_certificates(uow.session)})


@router.get("/school/{institution_id}", summary="Certificates a school's learners hold")
async def school(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await cert.school_certificates(uow.session, institution_id)})


@router.get("/requests", summary="Reissue and revocation requests (certificate authority)")
async def requests(uow: UowDep, status: str | None = "pending") -> JSONResponse:
    return _ok({"items": await cert.requests(uow.session, status or None)})


@router.post("/requests/{request_id}/decide", summary="Approve or reject a request")
async def decide_request(request_id: uuid.UUID, body: RequestDecision, uow: UowDep) -> JSONResponse:
    return _ok(await cert.decide_request(uow.session, request_id, body.approve, body.note))


@router.get("/{certificate_id}", summary="A certificate, with its history for staff")
async def get_certificate(certificate_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await cert.get_certificate(uow.session, certificate_id))


@router.get("/{certificate_id}/pdf", summary="The printable certificate")
async def certificate_pdf(certificate_id: uuid.UUID, uow: UowDep) -> Response:
    name, data = await cert.certificate_pdf(uow.session, certificate_id)
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"', **NO_STORE},
    )


@router.get("/{certificate_id}/credential", summary="The signed Open Badge 3.0 credential")
async def certificate_credential(certificate_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    vc = await cert.certificate_credential(uow.session, certificate_id)
    return JSONResponse(
        vc,
        media_type="application/vc+ld+json",
        headers={
            "Content-Disposition": f'attachment; filename="{vc["id"].rsplit(":", 1)[1]}.json"'
        },
    )


@router.post("/{certificate_id}/requests", summary="Ask for a reissue or a revocation")
async def request_change(certificate_id: uuid.UUID, body: ChangeBody, uow: UowDep) -> JSONResponse:
    v = await cert.request_change(
        uow.session, certificate_id, body.kind, body.reason, body.evidence
    )
    return _ok(v, 201)


# --------------------------------------------------------------------------- public verification


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _answer(v: cert.VerifyResult | TooManyRequests) -> JSONResponse:
    if isinstance(v, TooManyRequests):
        raise v
    return JSONResponse(dump(v), headers=NO_STORE)


@public.get("/issuer", summary="The certificate authority's public key, for offline checks")
async def issuer() -> JSONResponse:
    return JSONResponse(cert.issuer())


@public.post("", summary="Check a certificate by its number and code")
async def verify(body: VerifyBody, request: Request) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        ctx = await cert.public_context(session, body.number)
        if ctx is None:
            return _answer(cert.VerifyResult("not_found", body.number.strip().upper()))
        with use_context(ctx):
            v = await cert.verify(
                session, body.number, body.code, client=_client(request), signature=body.signature
            )
    return _answer(v)


@public.post("/credential", summary="Check a certificate's signed credential")
async def verify_credential(vc: dict[str, Any], request: Request) -> JSONResponse:
    number = cert.number_of_credential(vc)
    async with request.app.state.sessionmaker() as session, session.begin():
        ctx = await cert.public_context(session, number)
        if ctx is None:
            return _answer(cert.VerifyResult("not_found", number))
        with use_context(ctx):
            v = await cert.verify_credential(session, vc, client=_client(request))
    return _answer(v)
