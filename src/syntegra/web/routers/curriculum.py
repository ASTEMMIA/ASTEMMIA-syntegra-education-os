"""Curriculum delivery: schemes of work, lesson plans and the head's oversight (ADR-037)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.academic import scheme
from syntegra.core.clock import today
from syntegra.core.errors import Forbidden
from syntegra.curriculum import api as cur
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, my_staff_ids, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["curriculum"])
VIEW = ("scheme:manage", "lesson_plan:write", "lesson_plan:approve", "curriculum:oversee")


# --------------------------------------------------------------------------- schemes of work


@router.get(
    "/curricula/{version_id}/years/{year_code}/scheme",
    summary="A year's subjects in a curriculum, and how many topics each term has",
)
async def year_scheme(version_id: uuid.UUID, year_code: str, uow: UowDep) -> JSONResponse:
    await require_any(uow, *VIEW)
    items = await scheme.entries(uow.session, version_id, year_code.upper())
    return JSONResponse({"items": dump(items)})


@router.get("/curriculum-entries/{entry_id}/topics", summary="A subject's scheme of work")
async def entry_topics(
    entry_id: uuid.UUID, uow: UowDep, term: int | None = Query(default=None, ge=1, le=3)
) -> JSONResponse:
    await require_any(uow, *VIEW)
    await scheme.entry_scope(uow.session, entry_id)
    return JSONResponse({"items": dump(await scheme.topics(uow.session, entry_id, term))})


class TopicBody(Model):
    term: int = Field(ge=1, le=3)
    week: int = Field(ge=1, le=16)
    title: str = Field(min_length=3, max_length=200)
    outcomes: str | None = Field(default=None, max_length=1000)


class TopicEdit(Model):
    week: int = Field(ge=1, le=16)
    title: str = Field(min_length=3, max_length=200)
    outcomes: str | None = Field(default=None, max_length=1000)


async def _may_write_scheme(uow: UowDep, entry_id: uuid.UUID) -> None:
    """Schemes are written where the curriculum is owned (the State's at the State)."""
    await uow.require("scheme:manage", await scheme.entry_scope(uow.session, entry_id))


@router.post(
    "/curriculum-entries/{entry_id}/topics",
    summary="Add a topic to a scheme of work",
    status_code=201,
)
async def add_topic(entry_id: uuid.UUID, body: TopicBody, uow: UowDep) -> JSONResponse:
    await _may_write_scheme(uow, entry_id)
    t = await scheme.add_topic(
        uow.session, entry_id, body.term, body.week, body.title, body.outcomes
    )
    return JSONResponse(dump(t), status_code=201)


@router.put("/scheme-topics/{topic_id}", summary="Retitle or move a topic")
async def edit_topic(topic_id: uuid.UUID, body: TopicEdit, uow: UowDep) -> JSONResponse:
    t = await scheme.get_topic(uow.session, topic_id)
    await _may_write_scheme(uow, t.entry_id)
    v = await scheme.edit_topic(
        uow.session, topic_id, week=body.week, title=body.title, outcomes=body.outcomes
    )
    return JSONResponse(dump(v))


@router.delete("/scheme-topics/{topic_id}", summary="Remove a topic nobody has planned or taught")
async def remove_topic(topic_id: uuid.UUID, uow: UowDep) -> Response:
    t = await scheme.get_topic(uow.session, topic_id)
    await _may_write_scheme(uow, t.entry_id)
    await scheme.remove_topic(uow.session, topic_id)
    return Response(status_code=204)


# --------------------------------------------------------------------------- lesson plans


@router.get("/me/lesson-plans", summary="My subjects this term, topic by topic")
async def my_plans(uow: UowDep, on: date | None = None) -> JSONResponse:
    await uow.require("lesson_plan:write")
    items = await cur.my_subjects(uow.session, await my_staff_ids(uow), on or today())
    return JSONResponse({"items": dump(items)})


@router.get("/lesson-plans", summary="Lesson plans waiting for a decision")
async def waiting(uow: UowDep) -> JSONResponse:
    await uow.require("lesson_plan:approve")
    return JSONResponse({"items": dump(await cur.to_approve(uow.session))})


@router.get("/lesson-plans/{plan_id}", summary="A lesson plan and its history")
async def get_plan(plan_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *VIEW)
    return JSONResponse(dump(await cur.get_plan(uow.session, plan_id)))


@router.get("/offerings/{offering_id}/topics/{topic_id}/plan", summary="A class's plan for a topic")
async def plan_for(offering_id: uuid.UUID, topic_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *VIEW)
    return JSONResponse(dump(await cur.plan_for(uow.session, offering_id, topic_id)))


class PlanBody(Model):
    objectives: str = Field(min_length=10, max_length=2000)
    activities: str = Field(min_length=10, max_length=4000)
    resources: str | None = Field(default=None, max_length=1000)
    assessment: str | None = Field(default=None, max_length=1000)


@router.put(
    "/offerings/{offering_id}/topics/{topic_id}/plan", summary="Write or rewrite a lesson plan"
)
async def save_plan(
    offering_id: uuid.UUID, topic_id: uuid.UUID, body: PlanBody, uow: UowDep
) -> JSONResponse:
    await uow.require("lesson_plan:write")
    v = await cur.save_plan(
        uow.session,
        await my_staff_ids(uow),
        offering_id,
        topic_id,
        cur.PlanIn(body.objectives, body.activities, body.resources, body.assessment),
    )
    return JSONResponse(dump(v))


@router.post("/lesson-plans/{plan_id}/submit", summary="Send a plan to the head")
async def submit(plan_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("lesson_plan:write")
    v = await cur.submit_plan(uow.session, await my_staff_ids(uow), plan_id)
    return JSONResponse(dump(v))


class DecisionBody(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


@router.post("/lesson-plans/{plan_id}/decision", summary="Approve a plan, or return it")
async def decide(plan_id: uuid.UUID, body: DecisionBody, uow: UowDep) -> JSONResponse:
    await uow.require("lesson_plan:approve")
    v = await cur.decide_plan(uow.session, plan_id, approve=body.approve, note=body.note)
    return JSONResponse(dump(v))


class ReopenBody(Model):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/lesson-plans/{plan_id}/reopen", summary="Reopen an approved plan for changes")
async def reopen(plan_id: uuid.UUID, body: ReopenBody, uow: UowDep) -> JSONResponse:
    await require_any(uow, "lesson_plan:write", "lesson_plan:approve")
    try:
        await uow.require("lesson_plan:approve")
        approver = True
    except Forbidden:
        approver = False
    v = await cur.reopen_plan(
        uow.session, await my_staff_ids(uow), plan_id, body.reason, may_approve=approver
    )
    return JSONResponse(dump(v))


# --------------------------------------------------------------------------- oversight


@router.get(
    "/institutions/{institution_id}/curriculum-oversight",
    summary="Every subject in a term against its scheme of work, with the findings",
)
async def oversight(institution_id: uuid.UUID, term_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("curriculum:oversee")
    return JSONResponse(dump(await cur.oversight(uow.session, institution_id, term_id)))


class ReviewBody(Model):
    term_id: uuid.UUID
    statement: str = Field(min_length=10, max_length=1000)


@router.post(
    "/institutions/{institution_id}/term-reviews",
    summary="Sign off a term's teaching",
    status_code=201,
)
async def sign_off(institution_id: uuid.UUID, body: ReviewBody, uow: UowDep) -> JSONResponse:
    await uow.require("curriculum:oversee")
    await uow.require("lesson_plan:approve")
    v = await cur.sign_off(uow.session, institution_id, body.term_id, body.statement)
    return JSONResponse(dump(v), status_code=201)
