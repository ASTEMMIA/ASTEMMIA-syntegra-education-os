"""Entrance examinations, Primary to JSS 1 (CEDA §24.4, ADR-045).

Organisers set the examination and its items; registrars register candidates; examiners mark
theory; the head or the State approves the places. The CBT kiosk (``/v1/cbt``) has no signed-in
user: a candidate signs in with the examination number and the PIN on the slip, and every later
call carries the token in the ``X-CBT-Token`` header and the tenant code in ``X-Tenant``.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from syntegra.assessment import api as assessment
from syntegra.core.errors import Forbidden
from syntegra.entrance import api as ent
from syntegra.iam import api as iam
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, is_parent_only
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["Entrance examinations"])
kiosk = APIRouter(prefix="/v1/cbt", tags=["Entrance examinations: CBT kiosk"])
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class ExamBody(Model):
    kind: str = Field(max_length=16)
    name: str = Field(min_length=5, max_length=160)
    year: int
    session_id: uuid.UUID
    registration_opens: date
    registration_closes: date
    exam_on: date
    age_on: date
    venue: str | None = Field(default=None, max_length=200)
    min_age: int = 10
    allow_primary5: bool = False
    cut_off: int = 50
    interview: bool = False
    shares: tuple[int, int, int] | None = None
    institution_id: uuid.UUID | None = None


class SectionBody(Model):
    minutes: int | None = None
    weight: int | None = None
    items: list[uuid.UUID] | None = Field(default=None, max_length=100)
    remove: bool = False


class PlacesBody(Model):
    institution_id: uuid.UUID
    places: int


class ActionBody(Model):
    action: str = Field(max_length=8)


class ItemBody(Model):
    area: str = Field(max_length=16)
    topic: str = Field(max_length=40)
    level: str = Field(max_length=2)
    stem: str = Field(min_length=5, max_length=1000)
    options: list[str] = Field(default_factory=list, max_length=5)
    answer_key: int | None = None
    max_marks: int = 1


class CandidateBody(Model):
    given_name: str = Field(max_length=100)
    family_name: str = Field(max_length=100)
    other_names: str | None = Field(default=None, max_length=100)
    date_of_birth: date
    sex: str = Field(max_length=1)
    year_code: str = Field(max_length=2)
    primary_school: str = Field(max_length=200)
    state_of_origin: str = Field(max_length=32)
    lga: str = Field(max_length=64)
    guardian_name: str = Field(max_length=200)
    guardian_phone: str = Field(max_length=20)
    guardian_email: str | None = Field(default=None, max_length=254)
    guardian_relationship: str = Field(max_length=16)
    documents: list[str] = Field(default_factory=list, max_length=4)
    choices: list[uuid.UUID] = Field(default_factory=list, max_length=3)
    learner_id: uuid.UUID | None = None


class OmrBody(Model):
    csv: str = Field(min_length=1, max_length=2_000_000)


class MarkBody(Model):
    marks: int


class StartBody(Model):
    tenant_code: str = Field(min_length=2, max_length=32, examples=["NG-AB"])
    number: str = Field(min_length=4, max_length=16)
    pin: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class AnswerBody(Model):
    choice: int | None = None
    text: str | None = Field(default=None, max_length=4000)
    flagged: bool = False


def _ok(v: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(v), status_code=status)


# --------------------------------------------------------------------------- organisers


@router.get("/entrance/exams", summary="Entrance examinations I can see")
async def list_exams(uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.exams(uow.session), "areas": ent.AREA_NAMES})


@router.post("/entrance/exams", status_code=201, summary="Set up an entrance examination")
async def create_exam(body: ExamBody, uow: UowDep) -> JSONResponse:
    data = body.model_dump()
    institution = data.pop("institution_id")
    v = await ent.create_exam(uow.session, ent.ExamIn(**data), institution_id=institution)
    return _ok(v, 201)


@router.get("/entrance/exams/{exam_id}", summary="One entrance examination")
async def get_exam(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await ent.get_exam(uow.session, exam_id))


@router.put("/entrance/exams/{exam_id}/sections/{area}", summary="Set a section")
async def section(exam_id: uuid.UUID, area: str, body: SectionBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.update_section(uow.session, exam_id, area, **body.model_dump()))


@router.put("/entrance/exams/{exam_id}/places", summary="A receiving school's JSS 1 places")
async def places(exam_id: uuid.UUID, body: PlacesBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.set_places(uow.session, exam_id, body.institution_id, body.places))


@router.post("/entrance/exams/{exam_id}/advance", summary="Open, start, end or publish")
async def advance(exam_id: uuid.UUID, body: ActionBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.advance(uow.session, exam_id, body.action))


@router.get("/entrance/items", summary="The item bank")
async def bank(uow: UowDep, area: str | None = None) -> JSONResponse:
    return _ok({"items": await ent.items(uow.session, area=area), "syllabus": ent.SYLLABUS})


@router.post("/entrance/items", status_code=201, summary="Write an item")
async def add_item(body: ItemBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.add_item(uow.session, ent.ItemIn(**body.model_dump())), 201)


@router.put("/entrance/items/{item_id}", summary="Change an unused item")
async def update_item(item_id: uuid.UUID, body: ItemBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.update_item(uow.session, item_id, ent.ItemIn(**body.model_dump())))


@router.post("/entrance/items/{item_id}/retire", summary="Retire an item")
async def retire_item(item_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await ent.retire_item(uow.session, item_id))


# --------------------------------------------------------------------------- registrars


@router.get("/entrance/exams/{exam_id}/candidates", summary="Candidates")
async def candidates(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.candidates(uow.session, exam_id), "states": ent.STATES})


@router.post(
    "/entrance/exams/{exam_id}/candidates", status_code=201, summary="Register a candidate"
)
async def register(exam_id: uuid.UUID, body: CandidateBody, uow: UowDep) -> JSONResponse:
    v = await ent.register(uow.session, exam_id, ent.CandidateIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201, headers=NO_STORE)


@router.post("/entrance/candidates/{candidate_id}/pin", summary="Reissue the PIN (a new slip)")
async def reissue(candidate_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    v = await ent.reissue_pin(uow.session, candidate_id)
    return JSONResponse(dump(v), headers=NO_STORE)


@router.post("/entrance/candidates/{candidate_id}/withdraw", summary="Withdraw a candidate")
async def withdraw(candidate_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await ent.withdraw(uow.session, candidate_id))


# --------------------------------------------------------------------------- marking, results


@router.post("/entrance/exams/{exam_id}/omr", summary="Import OMR answer sheets (CSV)")
async def omr(exam_id: uuid.UUID, body: OmrBody, uow: UowDep) -> JSONResponse:
    return _ok(await ent.import_omr(uow.session, exam_id, body.csv))


@router.get("/entrance/exams/{exam_id}/marking", summary="Theory answers to mark (blind)")
async def marking(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.to_mark(uow.session, exam_id)})


@router.put("/entrance/exams/{exam_id}/marking/{response_id}", summary="Mark a theory answer")
async def mark(
    exam_id: uuid.UUID, response_id: uuid.UUID, body: MarkBody, uow: UowDep
) -> JSONResponse:
    return _ok({"items": await ent.mark(uow.session, exam_id, response_id, body.marks)})


@router.get("/entrance/exams/{exam_id}/results", summary="Ranked results")
async def results(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.results(uow.session, exam_id)})


@router.get(
    "/entrance/exams/{exam_id}/results.csv",
    summary="Ranked results as CSV",
    response_class=PlainTextResponse,
)
async def results_csv(exam_id: uuid.UUID, uow: UowDep) -> PlainTextResponse:
    return PlainTextResponse(
        await ent.results_csv(uow.session, exam_id),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="entrance-results.csv"'},
    )


@router.get("/entrance/exams/{exam_id}/analysis", summary="Item analysis")
async def analysis(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.item_analysis(uow.session, exam_id)})


@router.post("/entrance/exams/{exam_id}/proposal", summary="Propose the allocation of places")
async def propose(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await ent.propose(uow.session, exam_id)})


@router.post("/entrance/exams/{exam_id}/approval", summary="Approve the allocation")
async def approve(exam_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await ent.approve(uow.session, exam_id))


@router.get("/my/entrance", summary="My children's entrance examinations")
async def mine(uow: UowDep) -> JSONResponse:
    if not await is_parent_only(uow):
        raise Forbidden("this is for parents")
    person = await iam.person_of_user(uow.session, uow.principal.user_id)
    ids = list(await assessment.children_of(uow.session, person))
    return _ok({"items": await ent.family_entrance(uow.session, ids)})


# --------------------------------------------------------------------------- the kiosk

Token = Annotated[str, Header(alias="X-CBT-Token", min_length=20, max_length=100)]
Tenant = Annotated[str, Header(alias="X-Tenant", min_length=2, max_length=32)]


@kiosk.post("/start", summary="Sign in with the examination number and PIN")
async def start(body: StartBody, request: Request) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        v = await ent.kiosk_start(
            session, tenant_code=body.tenant_code, number=body.number, pin=body.pin
        )
        # Committed first, so a wrong PIN counts towards the limit.
    if isinstance(v, Forbidden):
        raise v
    return JSONResponse(dump(v), headers=NO_STORE)


@kiosk.post("/result", summary="Check a published result with the slip")
async def result(body: StartBody, request: Request) -> JSONResponse:
    async with request.app.state.sessionmaker() as session, session.begin():
        v = await ent.kiosk_result(
            session, tenant_code=body.tenant_code, number=body.number, pin=body.pin
        )
    if isinstance(v, Forbidden):
        raise v
    return JSONResponse(dump(v), headers=NO_STORE)


@kiosk.get("/sections/{section_id}", summary="Start or return to a section")
async def paper(section_id: uuid.UUID, token: Token, tenant: Tenant, request: Request) -> Any:
    async with (
        request.app.state.sessionmaker() as session,
        session.begin(),
        ent.Kiosk(session, tenant),
    ):
        v = await ent.open_section(session, token, section_id)
    return JSONResponse(dump(v), headers=NO_STORE)


@kiosk.put("/sections/{section_id}/answers/{item_id}", summary="Save an answer")
async def answer(
    section_id: uuid.UUID,
    item_id: uuid.UUID,
    body: AnswerBody,
    token: Token,
    tenant: Tenant,
    request: Request,
) -> JSONResponse:
    async with (
        request.app.state.sessionmaker() as session,
        session.begin(),
        ent.Kiosk(session, tenant),
    ):
        v = await ent.save_answer(session, token, section_id, item_id, **body.model_dump())
    return JSONResponse(dump(v), headers=NO_STORE)


@kiosk.post("/sections/{section_id}/submit", summary="Hand the section in")
async def submit(section_id: uuid.UUID, token: Token, tenant: Tenant, request: Request) -> Any:
    async with (
        request.app.state.sessionmaker() as session,
        session.begin(),
        ent.Kiosk(session, tenant),
    ):
        v = await ent.hand_in(session, token, section_id)
    return JSONResponse(dump(v), headers=NO_STORE)
