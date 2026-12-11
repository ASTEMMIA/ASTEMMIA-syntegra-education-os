"""Curriculum compliance and the learner learning profile (CEDA §24.3, ADR-052)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from syntegra.attendance import api as att
from syntegra.compliance import api as compliance
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump, is_parent_only, is_student_only, may_view_learner
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["curriculum compliance"])


def _on(on: date | None) -> date:
    return on or att.local_now().date()


@router.get(
    "/compliance/classes/{class_id}",
    summary="A class measured against its curriculum now: subjects, topics, gaps",
)
async def class_compliance(
    class_id: uuid.UUID, uow: UowDep, on: date | None = None
) -> JSONResponse:
    await uow.require("compliance:view")
    return JSONResponse(dump(await compliance.class_compliance(uow.session, class_id, _on(on))))


@router.get(
    "/compliance/institutions/{institution_id}",
    summary="Every class of a school measured now, with the school's trend",
)
async def school(institution_id: uuid.UUID, uow: UowDep, on: date | None = None) -> JSONResponse:
    await uow.require("compliance:view")
    return JSONResponse(dump(await compliance.school(uow.session, institution_id, _on(on))))


@router.get(
    "/compliance/rollup",
    summary="The latest snapshot of an office (yours by default) and of what is beneath it",
)
async def rollup(uow: UowDep, node_id: uuid.UUID | None = None) -> JSONResponse:
    await uow.require("compliance:view")
    return JSONResponse(dump(await compliance.rollup(uow.session, node_id)))


@router.get("/compliance/runs", summary="Snapshots taken at or beneath your scope")
async def runs(uow: UowDep) -> JSONResponse:
    await uow.require("compliance:view")
    return JSONResponse({"items": dump(await compliance.runs(uow.session))})


@router.get("/compliance/runs/{run_id}/classes", summary="The classes and gaps of a snapshot")
async def run_classes(run_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("compliance:view")
    return JSONResponse({"items": dump(await compliance.run_classes(uow.session, run_id))})


class RunBody(Model):
    on: date | None = None


@router.post(
    "/compliance/runs",
    status_code=201,
    summary="Measure every class beneath your scope now and keep the snapshot",
)
async def take_run(body: RunBody, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    await uow.require("compliance:run")
    view = await compliance.run(uow.session, _on(body.on))
    return remember(uow, key, digest, 201, dump(view))


@router.get(
    "/learners/{learner_id}/learning-profile",
    summary="The learner learning profile: coverage, results, coursework, attendance, flags",
)
async def learning_profile(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    if await is_parent_only(uow):
        viewer = "parent"
    elif await is_student_only(uow):
        viewer = "learner"
    else:
        viewer = "staff"
    return JSONResponse(
        dump(
            await compliance.learner_profile(
                uow.session, learner_id, viewer, att.local_now().date()
            )
        )
    )
