"""The online application portal over HTTP (ADR-064).

* ``/v1/public/{jurisdiction}/...``: the family's side. Open intakes are public; everything else
  needs the applicant token (``X-Applicant-Token``) from signing in with an emailed code. The code
  request is behind the CAPTCHA, and every public call is rate limited per address and per email.
* ``/v1/...``: the school's side (intakes, slots, the online form behind an application, its
  documents) and the photo routes (upload for an application keyed in at the office, approve or
  reject by someone other than the uploader, a short-lived signed URL to view).
* ``/v1/photo-files/{id}``: the photo file itself, only with an unexpired signature.

Responses that carry a token or personal data are never cached.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Header, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.learners import portal_apply as pa
from syntegra.platform import photos
from syntegra.platform.payments import PaystackGateway
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.ratelimit import limit
from syntegra.web.routers.admissions import _public_school
from syntegra.web.routers.auth import NO_STORE
from syntegra.web.routers.common import dump, file_response, require_any
from syntegra.web.routers.private_schools import _human
from syntegra.web.schemas import Model

public = APIRouter(prefix="/v1/public", tags=["online applications: families"])
staff = APIRouter(prefix="/v1", tags=["online applications: school"])
files = APIRouter(prefix="/v1/photo-files", tags=["photos"])

STAFF = ("learner:register", "admission:decide")
PAGE = "/app/apply"
PER_MINUTE = 10
Token = Annotated[str | None, Header(alias="X-Applicant-Token", max_length=128)]


def _ok(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(body), status_code=status, headers=NO_STORE)


def _naive(d: datetime) -> datetime:
    return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d


async def _tenant(session: Any, jurisdiction: str) -> Any:
    from syntegra.governance import api as governance

    t = await governance.tenant_by_code(session, jurisdiction.upper()[:16])
    if t is None:
        raise NotFound("this state or country is not on the system")
    return t


# --------------------------------------------------------------------------- the family's side


class CodeRequest(Model):
    email: str = Field(min_length=3, max_length=254)
    captcha_token: str | None = Field(default=None, max_length=4096)


class CodeVerify(Model):
    email: str = Field(min_length=3, max_length=254)
    code: str = Field(pattern=r"^\d{6}$")


class DraftBody(Model):
    draft: dict[str, Any]


class SlotBody(Model):
    slot_id: uuid.UUID


class RespondBody(Model):
    accept: bool


@public.get(
    "/{jurisdiction}/institutions/{institution_id}/intakes",
    summary="The school's intakes open for online applications",
)
async def open_intakes(
    jurisdiction: str, institution_id: uuid.UUID, request: Request
) -> JSONResponse:
    limit(request, "apply-intakes", per_minute=30)
    async with request.app.state.sessionmaker() as session, session.begin():
        tenant, school = await _public_school(request, session, jurisdiction, institution_id)
        with use_context(
            RequestContext(tenant.id, school.scope_node_id, None, system=True, purpose="apply")
        ):
            items = await pa.open_intakes(session, school.id)
    s = request.app.state.settings
    return JSONResponse(
        {
            "school_name": school.name,
            "items": dump(items),
            "captcha": {
                "captcha_provider": s.captcha_provider,
                "captcha_site_key": s.captcha_site_key,
                "captcha_script_url": s.captcha_script_url,
            },
        }
    )


@public.post(
    "/{jurisdiction}/applicants/code",
    status_code=202,
    summary="Email a sign-in code (CAPTCHA required; the same answer for any address)",
)
async def request_code(jurisdiction: str, body: CodeRequest, request: Request) -> JSONResponse:
    limit(request, "apply-code", per_minute=5, email=body.email)
    await _human(request, body.captcha_token)
    async with request.app.state.sessionmaker() as session, session.begin():
        t = await _tenant(session, jurisdiction)
        await pa.request_code(session, t.id, t.root_scope_node_id, body.email)
    return _ok(
        {"next_action": "If the address is right, a six-digit code is on its way. "
         "It works for ten minutes."},
        202,
    )  # fmt: skip


@public.post("/{jurisdiction}/applicants/session", summary="Sign in with the emailed code")
async def sign_in(jurisdiction: str, body: CodeVerify, request: Request) -> JSONResponse:
    limit(request, "apply-verify", per_minute=PER_MINUTE, email=body.email)
    async with request.app.state.sessionmaker() as session, session.begin():
        t = await _tenant(session, jurisdiction)
        token = await pa.verify_code(session, t.id, t.root_scope_node_id, body.email, body.code)
    return _ok({"token": token, "expires_in": pa.SESSION_HOURS * 3600})


@public.delete("/{jurisdiction}/applicants/session", status_code=204, summary="Sign out")
async def sign_out(jurisdiction: str, request: Request, token: Token = None) -> Response:
    async with request.app.state.sessionmaker() as session, session.begin():
        t = await _tenant(session, jurisdiction)
        if token:
            await pa.sign_out(session, t.id, t.root_scope_node_id, token)
    return Response(status_code=204, headers=NO_STORE)


async def _acct(request: Request, session: Any, jurisdiction: str, token: str | None) -> Any:
    limit(request, "apply-account", per_minute=60)
    t = await _tenant(session, jurisdiction)
    return await pa.account(session, t.id, t.root_scope_node_id, token)


@public.get("/{jurisdiction}/applicants/applications", summary="My applications")
async def my_applications(jurisdiction: str, request: Request, token: Token = None) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok({"email": acct.email, "items": await pa.mine(session, acct)})


@public.post(
    "/{jurisdiction}/applicants/applications",
    status_code=201,
    summary="Start an application to an open intake (or resume the draft already started)",
)
async def start(
    jurisdiction: str, request: Request, intake_id: uuid.UUID, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.start(session, acct, intake_id), 201)


@public.get("/{jurisdiction}/applicants/applications/{oa_id}", summary="One of my applications")
async def get_mine(
    jurisdiction: str, oa_id: uuid.UUID, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.get_mine(session, acct, oa_id))


@public.put("/{jurisdiction}/applicants/applications/{oa_id}", summary="Save the draft")
async def save(
    jurisdiction: str, oa_id: uuid.UUID, body: DraftBody, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.save(session, acct, oa_id, body.draft))


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/documents",
    status_code=201,
    summary="Upload a document (PDF, JPEG or PNG; 10 MB; scanned)",
)
async def upload_document(
    jurisdiction: str,
    oa_id: uuid.UUID,
    request: Request,
    kind: Annotated[Literal["birth_certificate", "report", "other"], Form()],
    file: Annotated[UploadFile, File()],
    token: Token = None,
) -> JSONResponse:
    limit(request, "apply-upload", per_minute=PER_MINUTE)
    data = await file.read(pa.MAX_DOC_BYTES + 1)
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        v = await pa.upload_document(
            session,
            acct,
            request.app.state.document_store,
            request.app.state.scanner,
            oa_id,
            kind=kind,
            filename=file.filename or kind,
            data=data,
        )
    return _ok(v, 201)


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/photo",
    status_code=201,
    summary="Upload the child's passport photograph (JPEG or PNG, at least 600 x 600, portrait)",
)
async def upload_photo(
    jurisdiction: str,
    oa_id: uuid.UUID,
    request: Request,
    file: Annotated[UploadFile, File()],
    taken_on: Annotated[date | None, Form()] = None,
    token: Token = None,
) -> JSONResponse:
    limit(request, "apply-upload", per_minute=PER_MINUTE)
    data = await file.read(photos.MAX_BYTES + 1)
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        v = await pa.upload_photo(
            session,
            acct,
            request.app.state.document_store,
            request.app.state.scanner,
            oa_id,
            data,
            taken_on,
        )
    return _ok(v, 201)


@public.get(
    "/{jurisdiction}/applicants/applications/{oa_id}/photo-url",
    summary="A five-minute link to see the photo uploaded",
)
async def my_photo_url(
    jurisdiction: str, oa_id: uuid.UUID, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        v = await pa.get_mine(session, acct, oa_id)
        if v.photo is None:
            raise NotFound("no photo yet")
        oa, _i = await pa._owned(session, acct, oa_id)
        with use_context(pa._system(oa.tenant_id, oa.scope_node_id)):
            url = await photos.issue_url(
                session, request.app.state.field_crypto.index, v.photo.id, "applicant"
            )
    return _ok({"url": url})


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/pay",
    status_code=201,
    summary="Pay the application fee (the school's payment page: card or transfer)",
)
async def pay(
    jurisdiction: str, oa_id: uuid.UUID, request: Request, token: Token = None
) -> JSONResponse:
    from syntegra.billing import channels as ch

    limit(request, "apply-pay", per_minute=PER_MINUTE)
    settings = request.app.state.settings
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        oa, ref = await pa.start_payment(session, acct, oa_id)
        if settings.payment_gateway == "dev":
            gateway = request.app.state.payment_gateway
        else:
            with use_context(pa._system(oa.tenant_id, oa.scope_node_id)):
                row = await ch._account_at(session, oa.scope_node_id)
            secret = ch.gateway_secret(request.app.state.field_crypto.cipher, row) if row else None
            if row is None or secret is None or "card" not in row.channels:
                raise Conflict(
                    "the school has not set up online payment yet",
                    next_action="Pay at the school's office (cash or transfer); the school "
                    "records it and you can then submit.",
                )
            gateway = PaystackGateway(secret, settings.paystack_base_url)
        checkout = await gateway.checkout(
            reference=ref,
            amount_minor=int(oa.fee_minor),
            currency="NGN",
            email=acct.email,
            callback_url=f"{str(settings.public_base_url).rstrip('/')}{PAGE}",
        )
    return _ok({"payment_reference": ref, "authorization_url": checkout.authorization_url}, 201)


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/submit",
    summary="Submit the application: a reference number, acknowledged by email and text",
)
async def submit(
    jurisdiction: str, oa_id: uuid.UUID, request: Request, token: Token = None
) -> JSONResponse:
    limit(request, "admission-application", per_minute=6)
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.submit(session, acct, oa_id))


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/slot",
    summary="Book an interview or assessment slot",
)
async def book_slot(
    jurisdiction: str, oa_id: uuid.UUID, body: SlotBody, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.book_slot(session, acct, oa_id, body.slot_id))


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/respond",
    summary="Accept or decline the offer of a place",
)
async def respond(
    jurisdiction: str, oa_id: uuid.UUID, body: RespondBody, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.respond(session, acct, oa_id, body.accept))


@public.post(
    "/{jurisdiction}/applicants/applications/{oa_id}/withdraw",
    summary="Withdraw (the photo and documents are deleted)",
)
async def withdraw(
    jurisdiction: str, oa_id: uuid.UUID, request: Request, token: Token = None
) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        acct = await _acct(request, session, jurisdiction, token)
        return _ok(await pa.withdraw(session, acct, oa_id))


# --------------------------------------------------------------------------- the school's side


class IntakeBody(Model):
    session_id: uuid.UUID
    title: str = Field(min_length=3, max_length=120)
    year_codes: list[str] = Field(min_length=1, max_length=20)
    opens_on: date
    closes_on: date
    fee_minor: int = Field(default=0, ge=0, le=100_000_000)
    sections: dict[str, bool] = Field(default_factory=dict)
    documents: list[str] = Field(default_factory=list, max_length=3)
    questions: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    welcome: str | None = Field(default=None, max_length=1000)


class IntakeStatusBody(Model):
    status: Literal["draft", "open", "closed"]


class SlotIn(Model):
    kind: Literal["interview", "assessment"]
    starts_at: datetime
    location: str = Field(min_length=2, max_length=120)
    capacity: int = Field(ge=1, le=500)


class PhotoDecision(Model):
    approve: bool
    reason: str | None = Field(default=None, max_length=255)


async def _post(
    uow: UowDep, request: Request, payload: dict[str, Any], permission: str, work: Any, st: int
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, payload)
    if replayed:
        return replayed
    await uow.require(permission)
    return remember(uow, key, digest, st, dump(await work()))


@staff.get("/institutions/{institution_id}/intakes", summary="The school's online intakes")
async def list_intakes(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": dump(await pa.intakes(uow.session, institution_id))})


@staff.post(
    "/institutions/{institution_id}/intakes", status_code=201, summary="Set up an intake (heads)"
)
async def create_intake(
    institution_id: uuid.UUID, body: IntakeBody, request: Request, uow: UowDep
) -> JSONResponse:
    data = pa.IntakeIn(**body.model_dump())
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(mode="json"),
        "admission:decide",
        lambda: pa.create_intake(uow.session, institution_id, data),
        201,
    )


@staff.post("/intakes/{intake_id}/status", summary="Open, close or return an intake to draft")
async def intake_status(
    intake_id: uuid.UUID, body: IntakeStatusBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(intake_id), "s": body.status},
        "admission:decide",
        lambda: pa.set_intake_status(uow.session, intake_id, body.status),
        200,
    )


@staff.post("/intakes/{intake_id}/slots", status_code=201, summary="Add an interview or test slot")
async def add_slot(
    intake_id: uuid.UUID, body: SlotIn, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(intake_id)} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pa.add_slot(
            uow.session,
            intake_id,
            kind=body.kind,
            starts_at=_naive(body.starts_at),
            location=body.location,
            capacity=body.capacity,
        ),
        201,
    )


@staff.get("/applications/{application_id}/online", summary="The online form behind an application")
async def online_detail(application_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    d = await pa.for_application(uow.session, application_id)
    return JSONResponse({"online": dump(d) if d else None}, headers=NO_STORE)


class OfficeFee(Model):
    channel: Literal["cash", "bank_transfer", "pos"]
    bank_ref: str | None = Field(default=None, max_length=64)


@staff.get(
    "/institutions/{institution_id}/online-applications/awaiting-fee",
    summary="Online drafts with the application fee still to pay",
)
async def awaiting_fee(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    items = await pa.drafts_awaiting_fee(uow.session, institution_id)
    return JSONResponse({"items": dump(items)}, headers=NO_STORE)


@staff.post(
    "/online-applications/{oa_id}/office-payment",
    summary="Record the application fee paid at the office (cash, transfer or POS)",
)
async def office_payment(
    oa_id: uuid.UUID, body: OfficeFee, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"o": str(oa_id)} | body.model_dump(),
        "learner:register",
        lambda: pa.record_office_fee(
            uow.session, oa_id, channel=body.channel, bank_ref=body.bank_ref
        ),
        200,
    )


@staff.get(
    "/applicant-documents/{document_id}", summary="A document the family uploaded (download)"
)
async def applicant_document(document_id: uuid.UUID, request: Request, uow: UowDep) -> Response:
    await require_any(uow, *STAFF)
    d, data = await pa.document_file(uow.session, request.app.state.document_store, document_id)
    return file_response(d.filename, d.mime, data)


@staff.get(
    "/applications/{application_id}/photos",
    summary="The application's photo now and its history",
)
async def application_photos(application_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    a = await lrn.get_application_row(uow.session, application_id)
    return JSONResponse(
        {
            "current": dump(await photos.current(uow.session, "application", a.id)),
            "history": dump(await photos.history(uow.session, "application", a.id)),
        },
        headers=NO_STORE,
    )


@staff.post(
    "/applications/{application_id}/photo",
    status_code=201,
    summary="Add the passport photo to an application keyed in at the office",
)
async def application_photo(
    application_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    file: Annotated[UploadFile, File()],
    taken_on: Annotated[date | None, Form()] = None,
) -> JSONResponse:
    await uow.require("learner:register")
    limit(request, "photo-upload", per_minute=30)
    data = await file.read(photos.MAX_BYTES + 1)
    a = await lrn.get_application_row(uow.session, application_id)
    if a.status in ("rejected", "withdrawn", "enrolled", "declined"):
        raise Conflict(f"this application is {a.status}")
    inst_scope = await lrn.application_scope(uow.session, a)
    v = await photos.store(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        subject_type="application",
        subject_id=a.id,
        scope_node_id=inst_scope,
        data=data,
        taken_on=taken_on,
    )
    return JSONResponse(dump(v), status_code=201)


# Who may act on a photo depends on whose it is (ADR-065): the admissions office for an
# applicant or learner, the people who manage staff for a member of staff.
DECIDE = {"application": ("learner:register",), "learner": ("learner:register",),
          "staff": ("staff:edit",)}  # fmt: skip
VIEW = {
    "application": (*STAFF, "learner:view"),
    "learner": ("learner:register", "learner:view", "admission:decide"),
    "staff": ("staff:edit", "staff:view"),
}


@staff.post("/photos/{photo_id}/decision", summary="Approve or reject a photo (not the uploader)")
async def decide_photo(
    photo_id: uuid.UUID, body: PhotoDecision, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"p": str(photo_id)} | body.model_dump())
    if replayed:
        return replayed
    row = await photos.get(uow.session, photo_id)
    await require_any(uow, *DECIDE[row.subject_type])
    v = await photos.decide(uow.session, photo_id, approve=body.approve, reason=body.reason)
    return remember(uow, key, digest, 200, dump(v))


@staff.get("/photos/{photo_id}/url", summary="A five-minute link to view a photo (logged)")
async def photo_url(
    photo_id: uuid.UUID, request: Request, uow: UowDep, purpose: str = "profile"
) -> JSONResponse:
    row = await photos.get(uow.session, photo_id)
    await require_any(uow, *VIEW[row.subject_type])
    url = await photos.issue_url(
        uow.session, request.app.state.field_crypto.index, photo_id, purpose
    )
    return JSONResponse({"url": url}, headers=NO_STORE)


async def _subject_scope(uow: UowDep, kind: str, subject_id: uuid.UUID) -> uuid.UUID:
    """The subject, found through the caller's own scope (another school's gives 404), and the
    scope its photo is kept at."""
    if kind == "learner":
        from syntegra.learners import api as learners

        return await learners.learner_scope(uow.session, subject_id)
    from syntegra.hr import api as hr

    return await hr.staff_scope(uow.session, subject_id)


async def _subject_photos(t: str, subject_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *VIEW[t])
    await _subject_scope(uow, t, subject_id)
    return JSONResponse(
        {
            "current": dump(await photos.current(uow.session, t, subject_id)),
            "pending": dump(await photos.pending(uow.session, t, subject_id)),
            "history": dump(await photos.history(uow.session, t, subject_id)),
        },
        headers=NO_STORE,
    )


async def _subject_photo(
    t: str, subject_id: uuid.UUID, request: Request, uow: UowDep, file: UploadFile,
    taken_on: date | None,
) -> JSONResponse:  # fmt: skip
    await require_any(uow, *DECIDE[t])
    limit(request, "photo-upload", per_minute=30)
    data = await file.read(photos.MAX_BYTES + 1)
    scope = await _subject_scope(uow, t, subject_id)
    v = await photos.store(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        subject_type=t,
        subject_id=subject_id,
        scope_node_id=scope,
        data=data,
        taken_on=taken_on,
    )
    return JSONResponse(dump(v), status_code=201)


@staff.get("/learners/{learner_id}/photos", summary="A learner's photo now, and its history")
async def learner_photos(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return await _subject_photos("learner", learner_id, uow)


@staff.get("/staff/{staff_id}/photos", summary="A staff member's photo now, and its history")
async def staff_photos(staff_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return await _subject_photos("staff", staff_id, uow)


@staff.post(
    "/learners/{learner_id}/photo",
    status_code=201,
    summary="Renew a learner's passport photo (approved by someone else)",
)
async def learner_photo(
    learner_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    file: Annotated[UploadFile, File()],
    taken_on: Annotated[date | None, Form()] = None,
) -> JSONResponse:
    return await _subject_photo("learner", learner_id, request, uow, file, taken_on)


@staff.post(
    "/staff/{staff_id}/photo",
    status_code=201,
    summary="Add or renew a staff member's passport photo (approved by someone else)",
)
async def staff_photo(
    staff_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    file: Annotated[UploadFile, File()],
    taken_on: Annotated[date | None, Form()] = None,
) -> JSONResponse:
    return await _subject_photo("staff", staff_id, request, uow, file, taken_on)


@staff.get(
    "/institutions/{institution_id}/photo-status",
    summary="Passport photos at the school: missing, waiting, due for renewal, expired",
)
async def photo_status(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    from syntegra.core.errors import Forbidden
    from syntegra.platform import photo_care

    async def holds(*perms: str) -> bool:
        try:
            await require_any(uow, *perms)
            return True
        except Forbidden:
            return False

    see_learners = await holds(*VIEW["learner"])
    see_staff = await holds(*VIEW["staff"])
    if not (see_learners or see_staff):
        await require_any(uow, *VIEW["learner"], *VIEW["staff"])
    st = await photo_care.institution_status(uow.session, institution_id)
    return JSONResponse(
        {
            "institution_id": str(st.institution_id),
            "learners": st.learners if see_learners else None,
            "staff": st.staff if see_staff else None,
            "rows": dump(
                [
                    r for r in st.rows
                    if (r.subject_type == "learner" and see_learners)
                    or (r.subject_type == "staff" and see_staff)
                ]
            ),
        },
        headers=NO_STORE,
    )  # fmt: skip


@files.get("/{photo_id}", summary="The photo file (only with an unexpired signature)")
async def photo_file(photo_id: uuid.UUID, exp: int, sig: str, request: Request) -> Response:
    if not photos.verify(request.app.state.field_crypto.index, photo_id, exp, sig[:128]):
        raise ValidationFailed("this link has expired", next_action="Open the page again.")
    async with request.app.state.sessionmaker() as session, session.begin():
        data = await photos.file_bytes(session, request.app.state.document_store, photo_id)
    return Response(
        data,
        media_type="image/jpeg",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
        },
    )
