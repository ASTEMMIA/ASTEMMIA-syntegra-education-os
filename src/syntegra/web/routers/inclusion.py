"""SEND and inclusion (CEDA §23.2, ADR-043 and ADR-044).

Rights are checked in the domain against the profile's school. Teachers see the adjustments of
the learners they teach; a parent sees their own child's profile without staff notes, and a
learner sees their own. The State SEND officer decides statutory assessments.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from syntegra.assessment import api as assessment
from syntegra.core.errors import Forbidden
from syntegra.iam import api as iam
from syntegra.inclusion import api as send
from syntegra.platform.crypto import FieldCipher
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import (
    dump,
    is_parent_only,
    is_student_only,
    my_learner_id,
    my_staff_ids,
)
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["SEND and inclusion"])
FAMILY = "/my-send"
STATE = "/send/statutory"


def _key(request: Request) -> FieldCipher:
    return request.app.state.send_cipher  # type: ignore[no-any-return]


class ProfileBody(Model):
    learner_id: uuid.UUID
    primary_need: str = Field(max_length=18)
    other_needs: list[str] = Field(default_factory=list, max_length=10)
    stage: str = Field(max_length=14)
    background: str | None = Field(default=None, max_length=4000)
    identified_on: date | None = None


class ProfileUpdateBody(Model):
    primary_need: str | None = Field(default=None, max_length=18)
    other_needs: list[str] | None = Field(default=None, max_length=10)
    stage: str | None = Field(default=None, max_length=14)
    background: str | None = Field(default=None, max_length=4000)


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


class PlanBody(Model):
    kind: str = Field(max_length=9)
    outcomes: list[str] = Field(min_length=1, max_length=8)
    provision: str = Field(min_length=10, max_length=2000)
    starts_on: date | None = None
    review_due: date | None = None


class DecisionBody(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ProgressItem(Model):
    progress: str = Field(max_length=12)
    comment: str | None = Field(default=None, max_length=300)


class ReviewBody(Model):
    held_on: date
    progress: list[ProgressItem] = Field(min_length=1, max_length=8)
    next_review_due: date
    parent_views: str | None = Field(default=None, max_length=1000)
    learner_views: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)


class AdjustmentBody(Model):
    category: str = Field(max_length=13)
    teacher_text: str = Field(min_length=10, max_length=500)
    starts_on: date | None = None
    ends_on: date | None = None


class ArrangementBody(Model):
    kind: str = Field(max_length=16)
    evidence: str = Field(min_length=5, max_length=500)
    extra_time_percent: int | None = None
    starts_on: date | None = None
    ends_on: date | None = None


class InvolvementBody(Model):
    agency: str = Field(max_length=24)
    professional: str = Field(min_length=2, max_length=200)
    started_on: date | None = None
    note: str | None = Field(default=None, max_length=500)


class EndInvolvementBody(Model):
    ended_on: date | None = None


class HandoverBody(Model):
    note: str | None = Field(default=None, max_length=1000)


class StatutoryBody(Model):
    reason: str = Field(min_length=20, max_length=4000)
    evidence: list[str] = Field(min_length=1, max_length=10)
    parent_consent_on: date


class AssessBody(Model):
    assess: bool
    note: str | None = Field(default=None, max_length=500)


class AdviceBody(Model):
    agency: str = Field(max_length=24)
    professional: str = Field(min_length=2, max_length=200)
    summary: str = Field(min_length=10, max_length=4000)
    received_on: date | None = None


class IssueBody(Model):
    outcomes: list[str] = Field(min_length=1, max_length=8)
    provision: str = Field(min_length=10, max_length=2000)
    starts_on: date | None = None
    review_due: date | None = None


class ApplyBody(Model):
    series_id: uuid.UUID


class BoardDecisionBody(Model):
    approved: bool
    decided_on: date | None = None
    body_reference: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=500)


class ResponseBody(Model):
    agree: bool
    comment: str | None = Field(default=None, max_length=1000)


def _ok(v: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(v), status_code=status)


# --------------------------------------------------------------------------- register, profiles


@router.get("/send", summary="The SEND register at my schools, and handovers waiting")
async def register(uow: UowDep, include_closed: bool = False) -> JSONResponse:
    return _ok(await send.register(uow.session, include_closed=include_closed))


@router.post("/send/profiles", status_code=201, summary="Add a learner to the SEND register")
async def open_profile(body: ProfileBody, request: Request, uow: UowDep) -> JSONResponse:
    v = await send.open_profile(
        uow.session,
        _key(request),
        body.learner_id,
        primary_need=body.primary_need,
        other_needs=body.other_needs,
        stage=body.stage,
        background=body.background,
        identified_on=body.identified_on,
    )
    return _ok(v, 201)


@router.get("/send/profiles/{profile_id}", summary="A SEND profile (the head and DSL say why)")
async def get_profile(
    profile_id: uuid.UUID, request: Request, uow: UowDep, purpose: str | None = None
) -> JSONResponse:
    return _ok(await send.get_profile(uow.session, _key(request), profile_id, purpose=purpose))


@router.patch("/send/profiles/{profile_id}", summary="Change the needs, stage or background")
async def update_profile(
    profile_id: uuid.UUID, body: ProfileUpdateBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.update_profile(
        uow.session,
        _key(request),
        profile_id,
        primary_need=body.primary_need,
        other_needs=body.other_needs,
        stage=body.stage,
        background=body.background,
    )
    return _ok(v)


@router.post("/send/profiles/{profile_id}/close", summary="Take a learner off the register")
async def close_profile(
    profile_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    return _ok(await send.close_profile(uow.session, _key(request), profile_id, reason=body.reason))


# --------------------------------------------------------------------------- plans


@router.post("/send/profiles/{profile_id}/plans", status_code=201, summary="Write a plan")
async def write_plan(
    profile_id: uuid.UUID, body: PlanBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.write_plan(uow.session, _key(request), profile_id, **body.model_dump())
    return _ok(v, 201)


@router.put("/send/plans/{plan_id}", summary="Change a draft or returned plan")
async def edit_plan(
    plan_id: uuid.UUID, body: PlanBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.edit_plan(uow.session, _key(request), plan_id, **body.model_dump())
    return _ok(v)


@router.post("/send/plans/{plan_id}/submit", summary="Send a plan to the head")
async def submit_plan(plan_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    v = await send.submit_plan(
        uow.session, _key(request), plan_id, link=f"/send/approvals/{plan_id}"
    )
    return _ok(v)


@router.get("/send/approvals", summary="Plans waiting for my approval")
async def approvals(uow: UowDep) -> JSONResponse:
    return JSONResponse({"items": dump(await send.plans_to_approve(uow.session))})


@router.get("/send/plans/{plan_id}/approval", summary="A plan and its profile, to decide")
async def for_approval(plan_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return _ok(await send.plan_for_approval(uow.session, _key(request), plan_id))


@router.post("/send/plans/{plan_id}/decide", summary="Approve a plan, or return it with a note")
async def decide(
    plan_id: uuid.UUID, body: DecisionBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.decide_plan(
        uow.session,
        _key(request),
        plan_id,
        approve=body.approve,
        note=body.note,
        link="/send",
        family_link=FAMILY,
    )
    return _ok(v)


@router.post("/send/plans/{plan_id}/reviews", status_code=201, summary="Record a review")
async def review(
    plan_id: uuid.UUID, body: ReviewBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.record_review(
        uow.session,
        _key(request),
        plan_id,
        held_on=body.held_on,
        progress=[p.model_dump() for p in body.progress],
        next_review_due=body.next_review_due,
        parent_views=body.parent_views,
        learner_views=body.learner_views,
        notes=body.notes,
        family_link=FAMILY,
    )
    return _ok(v, 201)


# --------------------------------------------------------------------------- adjustments


@router.post("/send/profiles/{profile_id}/adjustments", status_code=201, summary="An adjustment")
async def add_adjustment(
    profile_id: uuid.UUID, body: AdjustmentBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.add_adjustment(
        uow.session, _key(request), profile_id, **body.model_dump(), link="/adjustments"
    )
    return _ok(v, 201)


@router.post("/send/adjustments/{adjustment_id}/end", summary="End an adjustment, with a reason")
async def end_adjustment(
    adjustment_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.end_adjustment(uow.session, _key(request), adjustment_id, reason=body.reason)
    return _ok(v)


@router.post(
    "/send/profiles/{profile_id}/arrangements", status_code=201, summary="An access arrangement"
)
async def add_arrangement(
    profile_id: uuid.UUID, body: ArrangementBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.add_arrangement(uow.session, _key(request), profile_id, **body.model_dump())
    return _ok(v, 201)


@router.post("/send/arrangements/{arrangement_id}/end", summary="End an access arrangement")
async def end_arrangement(
    arrangement_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.end_arrangement(uow.session, _key(request), arrangement_id, reason=body.reason)
    return _ok(v)


@router.post(
    "/send/profiles/{profile_id}/involvement", status_code=201, summary="A specialist's involvement"
)
async def add_involvement(
    profile_id: uuid.UUID, body: InvolvementBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.add_involvement(uow.session, _key(request), profile_id, **body.model_dump())
    return _ok(v, 201)


@router.post("/send/involvement/{involvement_id}/end", summary="A specialist's involvement ended")
async def end_involvement(
    involvement_id: uuid.UUID, body: EndInvolvementBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.end_involvement(
        uow.session, _key(request), involvement_id, ended_on=body.ended_on
    )
    return _ok(v)


@router.get("/send/adjustments", summary="Adjustments for the learners I teach")
async def my_adjustments(uow: UowDep) -> JSONResponse:
    if await is_parent_only(uow) or await is_student_only(uow):
        raise Forbidden("this page is for staff")
    items = await send.adjustments_for_me(uow.session, await my_staff_ids(uow))
    return JSONResponse({"items": dump(items)})


# --------------------------------------------------------------------------- statutory assessment


@router.post(
    "/send/profiles/{profile_id}/statutory",
    status_code=201,
    summary="Ask the State for a statutory assessment",
)
async def request_statutory(
    profile_id: uuid.UUID, body: StatutoryBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.request_statutory(
        uow.session,
        _key(request),
        profile_id,
        reason=body.reason,
        evidence=body.evidence,
        parent_consent_on=body.parent_consent_on,
        link=STATE,
    )
    return _ok(v, 201)


@router.post("/send/statutory/{request_id}/withdraw", summary="Withdraw a statutory request")
async def withdraw_statutory(
    request_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.withdraw_statutory(uow.session, _key(request), request_id, reason=body.reason)
    return _ok(v)


@router.get("/send/statutory", summary="Statutory assessment requests I decide (the State)")
async def statutory_queue(uow: UowDep, include_closed: bool = False) -> JSONResponse:
    items = await send.statutory_queue(uow.session, include_closed=include_closed)
    return JSONResponse({"items": dump(items)})


@router.get("/send/statutory/{request_id}", summary="A statutory request, its advice and profile")
async def get_statutory(request_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return _ok(await send.get_statutory(uow.session, _key(request), request_id))


@router.post("/send/statutory/{request_id}/decide", summary="Assess, or decline with a reason")
async def decide_statutory(
    request_id: uuid.UUID, body: AssessBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.decide_statutory(
        uow.session,
        _key(request),
        request_id,
        assess=body.assess,
        note=body.note,
        link="/send",
        family_link=FAMILY,
    )
    return _ok(v)


@router.post(
    "/send/statutory/{request_id}/advice", status_code=201, summary="A professional's advice"
)
async def add_advice(
    request_id: uuid.UUID, body: AdviceBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.add_advice(uow.session, _key(request), request_id, **body.model_dump())
    return _ok(v, 201)


@router.post("/send/statutory/{request_id}/issue", summary="Issue the statutory plan")
async def issue_plan(
    request_id: uuid.UUID, body: IssueBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.issue_statutory_plan(
        uow.session,
        _key(request),
        request_id,
        **body.model_dump(),
        link="/send",
        family_link=FAMILY,
    )
    return _ok(v)


# --------------------------------------------------------------------------- exam boards


@router.post(
    "/send/arrangements/{arrangement_id}/applications",
    status_code=201,
    summary="Apply to the exam board for an arrangement in a series",
)
async def apply_to_board(
    arrangement_id: uuid.UUID, body: ApplyBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.apply_to_board(uow.session, _key(request), arrangement_id, body.series_id)
    return _ok(v, 201)


@router.get("/send/exam-arrangements", summary="Access arrangements by exam series")
async def board_arrangements(uow: UowDep) -> JSONResponse:
    return JSONResponse({"items": dump(await send.board_arrangements(uow.session))})


@router.get("/send/exam-arrangements/{series_id}", summary="One series' arrangements")
async def board_series(series_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await send.board_series(uow.session, series_id))


@router.get(
    "/send/exam-arrangements/{series_id}/arrangements.csv",
    summary="The access arrangements list for the exam board",
    response_class=PlainTextResponse,
)
async def arrangements_csv(series_id: uuid.UUID, uow: UowDep) -> PlainTextResponse:
    return PlainTextResponse(
        await send.arrangements_csv(uow.session, series_id),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="access-arrangements.csv"'},
    )


@router.post("/send/applications/{application_id}/decision", summary="The board's decision")
async def board_decision(
    application_id: uuid.UUID, body: BoardDecisionBody, uow: UowDep
) -> JSONResponse:
    v = await send.record_board_decision(uow.session, application_id, **body.model_dump())
    return _ok(v)


@router.post("/send/applications/{application_id}/withdraw", summary="Withdraw an application")
async def withdraw_application(
    application_id: uuid.UUID, body: ReasonBody, uow: UowDep
) -> JSONResponse:
    v = await send.withdraw_application(uow.session, application_id, reason=body.reason)
    return _ok(v)


# --------------------------------------------------------------------------- handover


@router.post("/send/profiles/{profile_id}/handover", summary="Send the profile to the new school")
async def send_handover(
    profile_id: uuid.UUID, body: HandoverBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await send.send_handover(
        uow.session, _key(request), profile_id, note=body.note, link="/send"
    )
    return _ok(v)


@router.post("/send/handovers/{handover_id}/accept", summary="Accept a SEND profile")
async def accept_handover(handover_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return _ok(await send.accept_handover(uow.session, _key(request), handover_id))


@router.post("/send/handovers/{handover_id}/withdraw", summary="Withdraw a handover")
async def withdraw_handover(handover_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return _ok(await send.withdraw_handover(uow.session, _key(request), handover_id))


# --------------------------------------------------------------------------- families


async def _children(uow: UowDep) -> list[uuid.UUID]:
    if not await is_parent_only(uow):
        raise Forbidden("this is for parents")
    person = await iam.person_of_user(uow.session, uow.principal.user_id)
    return list(await assessment.children_of(uow.session, person))


@router.get("/my/send", summary="My children's SEND support, or my own")
async def mine(uow: UowDep) -> JSONResponse:
    if await is_student_only(uow):
        me = await my_learner_id(uow)
        items = await send.family_send(uow.session, [me] if me else [], mode="learner")
        return JSONResponse({"items": dump(items), "learner": True})
    ids = await _children(uow)
    return JSONResponse({"items": dump(await send.family_send(uow.session, ids))})


@router.post("/my/send/plans/{plan_id}/response", summary="Agree or disagree with a plan")
async def respond(plan_id: uuid.UUID, body: ResponseBody, uow: UowDep) -> JSONResponse:
    items = await send.respond_to_plan(
        uow.session,
        plan_id,
        await _children(uow),
        agree=body.agree,
        comment=body.comment,
        link="/send",
    )
    return JSONResponse({"items": dump(items)})
