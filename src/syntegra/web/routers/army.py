"""Army education for the Army's own people (ADR-051): wards of personnel with their sponsors'
service details, fee concessions, transfers driven by a posting, the Education Corps' courses
with personnel course records, and the programmes of the Army College of Education."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.errors import NotFound
from syntegra.defence import courses
from syntegra.defence import personnel as army
from syntegra.defence import rules as dom
from syntegra.iam import api as iam
from syntegra.learners import api as lrn
from syntegra.platform.crypto import FieldCrypto
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, is_parent_only, require_any
from syntegra.web.routers.learners import Relationship, Sex
from syntegra.web.schemas import MAX_MINOR, Model

router = APIRouter(prefix="/v1/defence", tags=["Army personnel and courses"])

Status = Literal["serving", "retired", "deceased", "discharged"]
Verification = Literal["confirmed", "to_confirm"]


class Note(Model):
    note: str | None = Field(default=None, max_length=500)


class Decision(Note):
    approve: bool


class Verify(Note):
    accept: bool


class PersonBody(Model):
    army_number: str = Field(min_length=3, max_length=24, examples=["N/12345"])
    rank_code: str = Field(min_length=2, max_length=12, examples=["MAJ", "SGT"])
    name: str = Field(min_length=3, max_length=160)
    unit: str = Field(min_length=2, max_length=120)
    formation: str = Field(min_length=2, max_length=80, examples=["2 Division"])
    service_status: Status = "serving"
    killed_in_service: bool = False
    person_id: uuid.UUID | None = None


class StatusBody(Note):
    service_status: Status
    killed_in_service: bool = False


class WardBody(Note):
    learner_id: uuid.UUID
    sponsor_id: uuid.UUID
    relationship: Literal["child", "ward", "dependant"] = "child"


class RuleBody(Model):
    name: str = Field(min_length=3, max_length=120)
    basis: Literal["serving", "retired", "deceased", "discharged", "killed_in_service"]
    percent_bp: int | None = Field(default=None, ge=1, le=10_000)
    amount_minor: int | None = Field(default=None, gt=0, le=MAX_MINOR)
    charges: list[str] | None = Field(default=None, max_length=20)
    verification: Verification = "confirmed"


class ConcessionBody(Note):
    rule_id: uuid.UUID
    starts_on: date | None = None


class EndBody(Model):
    note: str = Field(min_length=3, max_length=500)
    on: date | None = None


class PostingBody(Model):
    sponsor_id: uuid.UUID
    order_ref: str = Field(min_length=2, max_length=60)
    to_formation: str = Field(min_length=2, max_length=80)
    to_unit: str = Field(min_length=2, max_length=120)
    to_state: str | None = Field(default=None, max_length=40)
    effective_on: date
    reason: str = Field(min_length=3, max_length=255)


class Choice(Model):
    ward_id: uuid.UUID
    institution_id: uuid.UUID


class TransfersBody(Model):
    choices: list[Choice] = Field(min_length=1, max_length=20)


class CourseBody(Model):
    code: str = Field(min_length=2, max_length=20)
    title: str = Field(min_length=3, max_length=160)
    category: str = Field(max_length=12)
    course_for: Literal["officers", "soldiers", "all"]
    weeks: int = Field(ge=1, le=156)
    pass_mark: int = Field(default=50, ge=0, le=100)
    verification: Verification = "to_confirm"
    note: str | None = Field(default=None, max_length=500)


class SittingBody(Model):
    course_id: uuid.UUID
    institution_id: uuid.UUID
    name: str = Field(min_length=1, max_length=40, examples=["2027/1"])
    starts_on: date
    ends_on: date
    capacity: int = Field(ge=1, le=500)


class EnrolBody(Model):
    person_id: uuid.UUID


class ResultBody(Model):
    score: int | None = Field(default=None, ge=0, le=100)
    withdrawn: bool = False
    remarks: str | None = Field(default=None, max_length=255)


class ProgrammeBody(Model):
    institution_id: uuid.UUID
    code: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=3, max_length=160)
    award: str = Field(min_length=2, max_length=20, examples=["NCE", "B.Sc. (Ed.)"])
    level: Literal["nce", "degree"]
    years: int = Field(ge=1, le=6)
    affiliate: str | None = Field(default=None, max_length=160)
    verification: Verification = "to_confirm"


class IntakeBody(Model):
    session_id: uuid.UUID
    quota: int = Field(ge=1, le=2000)


class StudentBody(Model):
    given_name: str = Field(min_length=1, max_length=100)
    family_name: str = Field(min_length=1, max_length=100)
    other_names: str | None = Field(default=None, max_length=150)
    date_of_birth: date
    sex: Sex
    guardian_name: str = Field(min_length=3, max_length=200, description="next of kin")
    guardian_phone: str = Field(min_length=7, max_length=20)
    guardian_relationship: Relationship
    guardian_email: str | None = Field(default=None, max_length=254)
    service_person_id: uuid.UUID | None = None
    mode: Literal["full_time", "part_time", "distance"] = "full_time"


class StudentStatusBody(Model):
    status: Literal["withdrawn", "graduated"]
    reason: str = Field(min_length=3, max_length=255)


def _crypto(request: Request) -> FieldCrypto:
    crypto: FieldCrypto = request.app.state.field_crypto
    return crypto


# --------------------------------------------------------------------------- reference


@router.get("/army/reference", summary="Ranks, service statuses, concession bases, courses")
async def reference(uow: UowDep) -> JSONResponse:
    await require_any(
        uow, "army_ward:view", "army_ward:record", "naec_course:view", "monitoring:view"
    )
    ref = dom.reference()
    return JSONResponse(
        army.reference()
        | {
            "course_categories": ref["course_categories"],
            "nacoe_note": ref["nacoe"]["note"],
        }
    )


@router.get("/army/welfare", summary="Wards, concessions and posting transfers: counts only")
async def welfare(uow: UowDep) -> JSONResponse:
    await require_any(uow, "monitoring:view", "army_ward:view")
    return JSONResponse(dump(await army.dashboard(uow.session)))


# --------------------------------------------------------------------------- personnel


@router.get("/personnel", summary="Members of the Army recorded here, or one by Army number")
async def personnel(uow: UowDep, army_number: str | None = None) -> JSONResponse:
    await require_any(uow, "army_ward:record", "army_ward:view", "naec_course:view")
    if army_number:
        return JSONResponse(dump([await army.find_person(uow.session, army_number)]))
    return JSONResponse(dump(await army.people(uow.session)))


@router.post("/personnel", status_code=201, summary="Record a member of the Army")
async def record_person(body: PersonBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_ward:record")
    v = await army.record_person(uow.session, army.PersonIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/personnel/{person_id}/status", summary="Retired, discharged, or deceased")
async def set_status(person_id: uuid.UUID, body: StatusBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_ward:record")
    v = await army.set_status(
        uow.session,
        person_id,
        body.service_status,
        killed_in_service=body.killed_in_service,
        note=body.note,
    )
    return JSONResponse(dump(v))


@router.get("/personnel/{person_id}/courses", summary="A member's NAEC course record")
async def course_record(person_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:view")
    return JSONResponse(dump(await courses.course_record(uow.session, person_id)))


# --------------------------------------------------------------------------- wards


async def _parent_person(uow: UowDep) -> uuid.UUID | None:
    return await iam.person_of_user(uow.session, uow.principal.user_id)


@router.get("/wards", summary="Wards of personnel: yours as a parent, or those you may see")
async def wards(
    uow: UowDep, status: str | None = None, institution_id: uuid.UUID | None = None
) -> JSONResponse:
    if await is_parent_only(uow):
        return JSONResponse(
            dump(await army.wards_of_parent(uow.session, await _parent_person(uow)))
        )
    await uow.require("army_ward:view")
    return JSONResponse(
        dump(await army.wards(uow.session, status=status, institution_id=institution_id))
    )


@router.post("/wards", status_code=201, summary="Record a learner as the ward of a member")
async def record_ward(body: WardBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_ward:record")
    v = await army.record_ward(
        uow.session, body.learner_id, body.sponsor_id, body.relationship, body.note
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/wards/{ward_id}", summary="A ward with the sponsor, concessions and trail")
async def ward(ward_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    if await is_parent_only(uow):
        mine = await army.wards_of_parent(uow.session, await _parent_person(uow))
        if ward_id not in {w.id for w in mine}:
            raise NotFound("ward not found")
        return JSONResponse(dump(next(w for w in mine if w.id == ward_id)))
    await uow.require("army_ward:view")
    return JSONResponse(dump(await army.ward(uow.session, ward_id)))


@router.post("/wards/{ward_id}/verify", summary="Verify a ward (Education Corps officer)")
async def verify_ward(ward_id: uuid.UUID, body: Verify, uow: UowDep) -> JSONResponse:
    await uow.require("army_ward:verify")
    v = await army.verify_ward(uow.session, ward_id, accept=body.accept, note=body.note)
    return JSONResponse(dump(v))


@router.post("/wards/{ward_id}/end", summary="The learner is no longer the member's ward")
async def end_ward(ward_id: uuid.UUID, body: EndBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_ward:record")
    return JSONResponse(dump(await army.end_ward(uow.session, ward_id, body.note)))


@router.get("/wards/{ward_id}/rules", summary="Concession rules the ward qualifies for")
async def eligible_rules(ward_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:set")
    return JSONResponse(dump(await army.eligible_rules(uow.session, ward_id)))


@router.post("/wards/{ward_id}/concessions", status_code=201, summary="Propose a concession")
async def propose_concession(ward_id: uuid.UUID, body: ConcessionBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:set")
    v = await army.propose_concession(
        uow.session, ward_id, body.rule_id, starts_on=body.starts_on, note=body.note
    )
    return JSONResponse(dump(v), status_code=201)


# --------------------------------------------------------------------------- concessions


@router.get("/concession-rules", summary="The Directorate's fee concession rules")
async def concession_rules(uow: UowDep) -> JSONResponse:
    await require_any(uow, "army_concession:set", "army_ward:view")
    return JSONResponse(dump(await army.concession_rules(uow.session)))


@router.post("/concession-rules", status_code=201, summary="Propose a concession rule")
async def propose_rule(body: RuleBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:set")
    v = await army.propose_rule(uow.session, army.RuleIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/concession-rules/{rule_id}/decide", summary="Approve a rule (second officer)")
async def decide_rule(rule_id: uuid.UUID, body: Decision, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:approve")
    v = await army.decide_rule(uow.session, rule_id, approve=body.approve, note=body.note)
    return JSONResponse(dump(v))


@router.post("/concession-rules/{rule_id}/retire", summary="No new concessions under a rule")
async def retire_rule(rule_id: uuid.UUID, body: EndBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:set")
    return JSONResponse(dump(await army.retire_rule(uow.session, rule_id, body.note)))


@router.post("/concessions/{concession_id}/decide", summary="Approve a ward's concession")
async def decide_concession(concession_id: uuid.UUID, body: Decision, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:approve")
    v = await army.decide_concession(
        uow.session, concession_id, approve=body.approve, note=body.note
    )
    return JSONResponse(dump(v))


@router.post("/concessions/{concession_id}/end", summary="End a concession and its award")
async def end_concession(concession_id: uuid.UUID, body: EndBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_concession:set")
    v = await army.end_concession(uow.session, concession_id, on=body.on, note=body.note)
    return JSONResponse(dump(v))


@router.get("/concessions/{concession_id}/trail", summary="A concession's audit trail")
async def concession_trail(concession_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "army_ward:view", "army_concession:set")
    return JSONResponse(dump(await army.concession_trail(uow.session, concession_id)))


# --------------------------------------------------------------------------- postings


@router.get("/postings", summary="Posting orders recorded here")
async def postings(uow: UowDep) -> JSONResponse:
    await uow.require("army_posting:manage")
    return JSONResponse(dump(await army.postings(uow.session)))


@router.post("/postings", status_code=201, summary="Record a posting order")
async def record_posting(body: PostingBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_posting:manage")
    v = await army.record_posting(uow.session, army.PostingIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.get("/postings/{posting_id}", summary="A posting with its wards and nearby schools")
async def posting(posting_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("army_posting:manage")
    return JSONResponse(dump(await army.posting(uow.session, posting_id)))


@router.post("/postings/{posting_id}/transfers", summary="Start the wards' transfers")
async def start_transfers(posting_id: uuid.UUID, body: TransfersBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_posting:manage")
    choices = {c.ward_id: c.institution_id for c in body.choices}
    return JSONResponse(dump(await army.start_transfers(uow.session, posting_id, choices)))


@router.post("/postings/{posting_id}/cancel", summary="Withdraw a posting order")
async def cancel_posting(posting_id: uuid.UUID, body: EndBody, uow: UowDep) -> JSONResponse:
    await uow.require("army_posting:manage")
    return JSONResponse(dump(await army.cancel_posting(uow.session, posting_id, body.note)))


@router.get(
    "/schools/{institution_id}/posting-transfers",
    summary="Transfers into the school from a posting order, with the posting's reason",
)
async def incoming(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "learner:register", "army_ward:view")
    return JSONResponse(dump(await army.incoming(uow.session, institution_id)))


# --------------------------------------------------------------------------- NAEC courses


@router.get("/naec/courses", summary="The Education Corps' course catalogue")
async def course_list(uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:view")
    return JSONResponse(dump(await courses.courses(uow.session)))


@router.post("/naec/courses", status_code=201, summary="Add a course to the catalogue")
async def add_course(body: CourseBody, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:manage")
    v = await courses.add_course(uow.session, courses.CourseIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.get("/naec/sittings", summary="Course sittings")
async def sitting_list(uow: UowDep, course_id: uuid.UUID | None = None) -> JSONResponse:
    await uow.require("naec_course:view")
    return JSONResponse(dump(await courses.sittings(uow.session, course_id)))


@router.post("/naec/sittings", status_code=201, summary="Run a course at an Army school")
async def open_sitting(body: SittingBody, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:manage")
    v = await courses.open_sitting(uow.session, courses.SittingIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.get("/naec/sittings/{sitting_id}", summary="A sitting with its students and results")
async def sitting(sitting_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:view")
    return JSONResponse(dump(await courses.sitting(uow.session, sitting_id)))


@router.post("/naec/sittings/{sitting_id}/enrol", summary="Put a member on a sitting")
async def enrol(sitting_id: uuid.UUID, body: EnrolBody, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:manage")
    return JSONResponse(dump(await courses.enrol(uow.session, sitting_id, body.person_id)))


@router.post("/naec/enrolments/{enrolment_id}/result", summary="Record a member's result")
async def record_result(enrolment_id: uuid.UUID, body: ResultBody, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:manage")
    v = await courses.record_result(
        uow.session,
        enrolment_id,
        score=body.score,
        withdrawn=body.withdrawn,
        remarks=body.remarks,
    )
    return JSONResponse(dump(v))


@router.post("/naec/sittings/{sitting_id}/close", summary="Close a sitting: results final")
async def close_sitting(sitting_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("naec_course:manage")
    return JSONResponse(dump(await courses.close_sitting(uow.session, sitting_id)))


# --------------------------------------------------------------------------- NACOE


@router.get("/nacoe/{institution_id}/programmes", summary="The College's programmes")
async def programmes(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "nacoe:manage", "monitoring:view")
    return JSONResponse(dump(await courses.programmes(uow.session, institution_id)))


@router.post("/nacoe/programmes", status_code=201, summary="Add a programme")
async def add_programme(body: ProgrammeBody, uow: UowDep) -> JSONResponse:
    await uow.require("nacoe:manage")
    v = await courses.add_programme(uow.session, courses.ProgrammeIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/nacoe/programmes/{programme_id}/intakes", status_code=201, summary="An intake")
async def open_intake(programme_id: uuid.UUID, body: IntakeBody, uow: UowDep) -> JSONResponse:
    await uow.require("nacoe:manage")
    v = await courses.open_intake(uow.session, programme_id, body.session_id, body.quota)
    return JSONResponse(dump(v), status_code=201)


@router.post("/nacoe/intakes/{intake_id}/close", summary="Close an intake")
async def close_intake(intake_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("nacoe:manage")
    return JSONResponse(dump(await courses.close_intake(uow.session, intake_id)))


@router.post("/nacoe/intakes/{intake_id}/students", status_code=201, summary="Admit a student")
async def admit(
    intake_id: uuid.UUID, body: StudentBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require("nacoe:manage")
    await uow.require("learner:register")
    fields = body.model_dump(exclude={"service_person_id", "mode"})
    v = await courses.admit(
        uow.session,
        _crypto(request),
        intake_id,
        lrn.PupilIn(**fields),
        service_person_id=body.service_person_id,
        mode=body.mode,
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/nacoe/students", summary="The College's student records")
async def students(uow: UowDep, programme_id: uuid.UUID | None = None) -> JSONResponse:
    await uow.require("nacoe:manage")
    return JSONResponse(dump(await courses.students(uow.session, programme_id)))


@router.post("/nacoe/students/{student_id}/status", summary="A student withdraws or graduates")
async def student_status(
    student_id: uuid.UUID, body: StudentStatusBody, uow: UowDep
) -> JSONResponse:
    await uow.require("nacoe:manage")
    v = await courses.set_student_status(uow.session, student_id, body.status, body.reason)
    return JSONResponse(dump(v))
