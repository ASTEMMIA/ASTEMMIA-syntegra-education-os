"""Behaviour, wellbeing checks and interventions (CEDA §8.6, ADR-042).

Staff rights are checked in the domain against the learner's school. A parent sees their own
children's behaviour; a learner sees their own and gives their daily wellbeing check.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.assessment import api as assessment
from syntegra.core.errors import Forbidden, NotFound
from syntegra.iam import api as iam
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, is_parent_only, my_learner_id
from syntegra.web.schemas import Model
from syntegra.wellbeing import api as well

router = APIRouter(prefix="/v1", tags=["behaviour and wellbeing"])

Category = Literal[
    "effort",
    "achievement",
    "kindness",
    "leadership",
    "community",
    "other",
    "lateness",
    "disruption",
    "homework",
    "uniform",
    "unkindness",
    "damage",
    "defiance",
]


class EventBody(Model):
    learner_id: uuid.UUID
    kind: Literal["positive", "negative"]
    category: Category
    points: int = Field(default=1, ge=1, le=5)
    note: str | None = Field(default=None, max_length=500)
    class_id: uuid.UUID | None = None
    occurred_at: datetime | None = None


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


class SanctionBody(Model):
    learner_id: uuid.UUID
    kind: Literal["warning", "detention", "internal_exclusion", "suspension"]
    reason: str = Field(min_length=5, max_length=500)
    on_date: date | None = None
    minutes: int | None = None
    days: int | None = None
    event_id: uuid.UUID | None = None


class CloseSanctionBody(Model):
    status: Literal["served", "missed", "cancelled"]
    note: str | None = Field(default=None, max_length=500)


class CheckBody(Model):
    learner_id: uuid.UUID | None = None  # staff name the learner; a learner checks in for self
    mood: int = Field(ge=1, le=5)
    wants_to_talk: bool = False
    note: str | None = Field(default=None, max_length=500)


class FollowUpBody(Model):
    note: str = Field(min_length=5, max_length=500)


class InterventionBody(Model):
    learner_id: uuid.UUID
    area: Literal["attendance", "behaviour", "wellbeing", "learning", "other"]
    reason: str = Field(min_length=5, max_length=500)
    plan: str = Field(min_length=10, max_length=2000)
    measure: Literal["attendance_rate", "negative_points", "wellbeing_mood", "none"]
    target: float | None = None
    owner_id: uuid.UUID | None = None


class NoteBody(Model):
    kind: Literal["session", "review", "note"]
    text: str = Field(min_length=2, max_length=2000)
    on_date: date | None = None


class CloseBody(Model):
    outcome: Literal["met", "partly_met", "not_met", "stopped"]
    note: str = Field(min_length=5, max_length=1000)


# --------------------------------------------------------------------------- behaviour


@router.post("/behaviour/events", status_code=201, summary="Record a positive or negative event")
async def record_event(body: EventBody, uow: UowDep) -> JSONResponse:
    v = await well.record_event(
        uow.session,
        learner_id=body.learner_id,
        kind=body.kind,
        category=body.category,
        points=body.points,
        note=body.note,
        class_group_id=body.class_id,
        occurred_at=body.occurred_at,
        link=f"/behaviour/learners/{body.learner_id}",
    )
    return JSONResponse(dump(v), status_code=201)


@router.post("/behaviour/events/{event_id}/withdraw", summary="Withdraw an event, with a reason")
async def withdraw_event(event_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await well.withdraw_event(uow.session, event_id, reason=body.reason)))


@router.post("/behaviour/sanctions", status_code=201, summary="Set a sanction")
async def set_sanction(body: SanctionBody, uow: UowDep) -> JSONResponse:
    v = await well.set_sanction(uow.session, **body.model_dump())
    return JSONResponse(dump(v), status_code=201)


@router.post("/behaviour/sanctions/{sanction_id}/close", summary="Served, missed or cancelled")
async def close_sanction(
    sanction_id: uuid.UUID, body: CloseSanctionBody, uow: UowDep
) -> JSONResponse:
    v = await well.close_sanction(uow.session, sanction_id, status=body.status, note=body.note)
    return JSONResponse(dump(v))


@router.get("/behaviour", summary="Recent events, sanctions to come, learners to watch")
async def school(uow: UowDep) -> JSONResponse:
    await uow.require(well.RECORD)
    return JSONResponse(dump(await well.school_behaviour(uow.session)))


@router.get("/behaviour/learners/{learner_id}", summary="A learner's behaviour record")
async def learner(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await well.learner_behaviour(uow.session, learner_id)))


@router.get("/my/behaviour", summary="My children's behaviour, or my own")
async def mine(uow: UowDep) -> JSONResponse:
    me = await my_learner_id(uow)
    if me is not None:
        ids = {me}
    elif await is_parent_only(uow):
        person = await iam.person_of_user(uow.session, uow.principal.user_id)
        ids = await assessment.children_of(uow.session, person)
    else:
        raise Forbidden("this page is for parents and learners")
    return JSONResponse({"items": dump(await well.family_behaviour(uow.session, ids))})


# --------------------------------------------------------------------------- wellbeing


@router.post("/wellbeing/checks", status_code=201, summary="A wellbeing check")
async def check_in(body: CheckBody, uow: UowDep) -> JSONResponse:
    me = await my_learner_id(uow)
    if me is not None:
        if body.learner_id not in (None, me):
            raise NotFound("learner not found")
        learner_id, by_learner = me, True
    elif body.learner_id is None:
        raise NotFound("say which learner")
    else:
        learner_id, by_learner = body.learner_id, False
    v = await well.check_in(
        uow.session,
        learner_id=learner_id,
        mood=body.mood,
        wants_to_talk=body.wants_to_talk,
        note=body.note,
        by_learner=by_learner,
        link="/wellbeing",
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/wellbeing/checks", summary="Flagged checks to follow up")
async def to_follow_up(uow: UowDep) -> JSONResponse:
    await uow.require(well.FOLLOW_UP)
    return JSONResponse({"items": dump(await well.checks_to_follow_up(uow.session))})


@router.post("/wellbeing/checks/{check_id}/follow-up", summary="Record what was done")
async def follow_up(check_id: uuid.UUID, body: FollowUpBody, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await well.follow_up(uow.session, check_id, note=body.note)))


@router.get("/my/wellbeing", summary="My own check-ins")
async def my_checks(uow: UowDep) -> JSONResponse:
    me = await my_learner_id(uow)
    if me is None:
        raise Forbidden("this page is for learners")
    return JSONResponse({"items": dump(await well.my_checks(uow.session, me))})


# --------------------------------------------------------------------------- interventions


@router.get("/interventions", summary="Interventions at your school, overdue reviews first")
async def interventions(uow: UowDep, status: Literal["open", "all"] = "open") -> JSONResponse:
    await uow.require(well.MANAGE)
    items = await well.interventions(uow.session, include_closed=status == "all")
    return JSONResponse({"items": dump(items)})


@router.post("/interventions", status_code=201, summary="Start an intervention")
async def start(body: InterventionBody, uow: UowDep) -> JSONResponse:
    v = await well.start_intervention(uow.session, **body.model_dump(), link="/wellbeing")
    return JSONResponse(dump(v), status_code=201)


@router.get("/interventions/{intervention_id}")
async def intervention(intervention_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await well.get_intervention(uow.session, intervention_id)))


@router.post("/interventions/{intervention_id}/notes", status_code=201, summary="Session, review")
async def note(intervention_id: uuid.UUID, body: NoteBody, uow: UowDep) -> JSONResponse:
    v = await well.add_note(
        uow.session, intervention_id, kind=body.kind, text=body.text, on_date=body.on_date
    )
    return JSONResponse(dump(v), status_code=201)


@router.post("/interventions/{intervention_id}/close", summary="Close with an outcome")
async def close(intervention_id: uuid.UUID, body: CloseBody, uow: UowDep) -> JSONResponse:
    v = await well.close_intervention(
        uow.session, intervention_id, outcome=body.outcome, note=body.note
    )
    return JSONResponse(dump(v))
