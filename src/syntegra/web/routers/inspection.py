"""Inspection and quality assurance (CEDA §29.2, ADR-040)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.errors import Forbidden
from syntegra.inspection import api as insp
from syntegra.web.deps import Uow, UowDep
from syntegra.web.routers.common import dump, file_response, read_video, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["inspection"])


class Pair(Model):
    code: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=120)


class FrameworkBody(Model):
    code: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=3, max_length=200)
    authority: str = Field(min_length=3, max_length=200)
    areas: list[Pair] = Field(min_length=1, max_length=20)
    grades: list[Pair] = Field(min_length=2, max_length=8)


class PlanBody(Model):
    institution_id: uuid.UUID
    framework_id: uuid.UUID
    kind: Literal["full", "focused", "follow_up"]
    planned_start: date
    planned_end: date
    follows_id: uuid.UUID | None = None


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


class EvidenceBody(Model):
    area_code: str = Field(min_length=1, max_length=16)
    note: str = Field(min_length=3, max_length=2000)
    captured_at: datetime
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class FindingBody(Model):
    area_code: str = Field(min_length=1, max_length=16)
    judgement: str = Field(min_length=1, max_length=16)
    note: str = Field(min_length=10, max_length=2000)
    severity: Literal["none", "minor", "major", "critical"] = "none"
    required_action: str | None = Field(default=None, max_length=1000)
    due_on: date | None = None


class SubmitBody(Model):
    overall_grade: str = Field(min_length=1, max_length=16)
    summary: str = Field(min_length=20, max_length=4000)


class RespondBody(Model):
    owner: str | None = Field(default=None, max_length=120)
    response: str | None = Field(default=None, max_length=2000)
    done: bool = False


class VerifyBody(Model):
    accepted: bool
    note: str | None = Field(default=None, max_length=1000)


async def _published_only(uow: Uow) -> bool:
    """Inspectors see inspections at every stage; everyone else sees published reports."""
    try:
        await uow.require("inspection:conduct")
    except Forbidden:
        return True
    return False


@router.get("/inspection/frameworks", summary="The State's inspection frameworks")
async def frameworks(uow: UowDep) -> JSONResponse:
    await require_any(uow, "inspection:view", "inspection:configure")
    return JSONResponse({"items": dump(await insp.frameworks(uow.session))})


@router.post("/inspection/frameworks", status_code=201, summary="Draft a framework or version")
async def create_framework(body: FrameworkBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:configure")
    d = insp.FrameworkIn(
        body.code,
        body.name,
        body.authority,
        [(a.code, a.name) for a in body.areas],
        [(g.code, g.name) for g in body.grades],
    )
    return JSONResponse(dump(await insp.create_framework(uow.session, d)), status_code=201)


@router.post("/inspection/frameworks/{framework_id}/publish")
async def publish_framework(framework_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:configure")
    return JSONResponse(dump(await insp.publish_framework(uow.session, framework_id)))


@router.get("/inspections", summary="Inspections beneath your scope")
async def inspections(uow: UowDep, institution_id: uuid.UUID | None = None) -> JSONResponse:
    await uow.require("inspection:view")
    rows = await insp.inspections(
        uow.session, published_only=await _published_only(uow), institution_id=institution_id
    )
    return JSONResponse({"items": dump(rows)})


@router.post("/inspections", status_code=201, summary="Plan an inspection, led by you")
async def plan(body: PlanBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    row = await insp.plan(
        uow.session,
        body.institution_id,
        body.framework_id,
        body.kind,
        body.planned_start,
        body.planned_end,
        body.follows_id,
    )
    return JSONResponse(dump(row), status_code=201)


@router.get("/inspections/{inspection_id}", summary="One inspection: findings and actions")
async def inspection(inspection_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:view")
    v = await insp.get(uow.session, inspection_id, published_only=await _published_only(uow))
    return JSONResponse(dump(v))


@router.post("/inspections/{inspection_id}/start")
async def start(inspection_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    return JSONResponse(dump(await insp.start(uow.session, inspection_id)))


@router.post("/inspections/{inspection_id}/cancel")
async def cancel(inspection_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    return JSONResponse(dump(await insp.cancel(uow.session, inspection_id, body.reason)))


@router.post("/inspections/{inspection_id}/evidence", status_code=201)
async def evidence(inspection_id: uuid.UUID, body: EvidenceBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    v = await insp.add_evidence(
        uow.session,
        inspection_id,
        body.area_code,
        body.note,
        body.captured_at,
        body.latitude,
        body.longitude,
    )
    return JSONResponse(dump(v), status_code=201)


@router.post(
    "/inspections/{inspection_id}/videos",
    status_code=201,
    summary="Add video evidence: the event's name, time and description (at most 50 MB)",
)
async def video(
    inspection_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    area_code: Annotated[str, Form(min_length=1, max_length=16)],
    title: Annotated[str, Form(min_length=3, max_length=200)],
    occurred_at: Annotated[datetime, Form()],
    description: Annotated[str, Form(min_length=10, max_length=2000)],
    file: Annotated[UploadFile, File()],
) -> JSONResponse:
    await uow.require("inspection:conduct")
    v = await insp.add_video(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        inspection_id,
        area_code=area_code,
        title=title,
        occurred_at=occurred_at,
        description=description,
        data=await read_video(file),
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/inspections/{inspection_id}/videos/{video_id}", summary="Download a video")
async def video_download(
    inspection_id: uuid.UUID, video_id: uuid.UUID, request: Request, uow: UowDep
) -> Response:
    await uow.require("inspection:conduct")
    return file_response(
        *await insp.video_file(
            uow.session, request.app.state.document_store, inspection_id, video_id
        )
    )


@router.post("/inspections/{inspection_id}/findings", summary="Judge one area")
async def finding(inspection_id: uuid.UUID, body: FindingBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection_finding:record")
    v = await insp.record_finding(uow.session, inspection_id, insp.FindingIn(**body.model_dump()))
    return JSONResponse(dump(v))


@router.post("/inspections/{inspection_id}/submit")
async def submit(inspection_id: uuid.UUID, body: SubmitBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    v = await insp.submit(uow.session, inspection_id, body.overall_grade, body.summary)
    return JSONResponse(dump(v))


@router.post("/inspections/{inspection_id}/publish", summary="Publish the report to the school")
async def publish(inspection_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    v = await insp.publish(uow.session, inspection_id, link=f"/inspections/{inspection_id}")
    return JSONResponse(dump(v))


@router.get("/inspection/actions", summary="Improvement actions beneath your scope")
async def actions(uow: UowDep, status: Literal["open", "all"] = "open") -> JSONResponse:
    await uow.require("inspection:view")
    items = await insp.actions(uow.session, open_only=status == "open")
    return JSONResponse({"items": dump(items)})


@router.post("/inspection/actions/{action_id}/respond", summary="The school's answer")
async def respond(action_id: uuid.UUID, body: RespondBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:respond")
    v = await insp.respond(
        uow.session, action_id, owner=body.owner, response=body.response, done=body.done
    )
    return JSONResponse(dump(v))


@router.post("/inspection/actions/{action_id}/verify", summary="Accept or send back")
async def verify(action_id: uuid.UUID, body: VerifyBody, uow: UowDep) -> JSONResponse:
    await uow.require("inspection:conduct")
    v = await insp.verify(uow.session, action_id, accepted=body.accepted, note=body.note)
    return JSONResponse(dump(v))
