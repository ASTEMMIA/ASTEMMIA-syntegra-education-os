"""Infrastructure register and telemetry (CEDA §28, ADR-040)."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

import orjson
from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.infrastructure import api as infra
from syntegra.infrastructure import repairs
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump, file_response, read_video, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["infrastructure"])
telemetry = APIRouter(prefix="/v1", tags=["infrastructure"])

SIGNATURE = "x-syntegra-signature"


class SurveyBody(Model):
    surveyed_on: date
    classrooms: int = Field(ge=0, le=1000)
    usable_classrooms: int = Field(ge=0, le=1000)
    learner_devices: int = Field(ge=0, le=100_000)
    staff_devices: int = Field(ge=0, le=100_000)
    electricity: Literal["none", "grid", "generator", "solar", "grid_and_solar"]
    internet: Literal["none", "mobile", "broadband"]
    note: str | None = Field(default=None, max_length=1000)


class LinkBody(Model):
    backhaul: Literal["fibre", "microwave", "satellite", "mobile"]
    bandwidth_mbps: int = Field(ge=1, le=100_000)
    access_points: int = Field(ge=0, le=500)
    installed_on: date


class PowerBody(Model):
    pv_watts: int = Field(ge=1, le=10_000_000)
    battery_wh: int = Field(ge=0, le=100_000_000)
    inverter_va: int = Field(ge=1, le=10_000_000)
    installed_on: date


class RetireBody(Model):
    on: date


class IncidentBody(Model):
    kind: Literal["network", "power"]
    summary: str = Field(min_length=5, max_length=500)


class ResolveBody(Model):
    resolution: str = Field(min_length=3, max_length=500)


@router.get("/infrastructure/sites", summary="Sites beneath your scope, with register and status")
async def sites(uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:view")
    return JSONResponse({"items": dump(await infra.sites(uow.session))})


@router.get("/infrastructure/sites/{institution_id}", summary="One site: register, status, hours")
async def site(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:view")
    return JSONResponse(dump(await infra.site(uow.session, institution_id)))


@router.post("/infrastructure/sites/{institution_id}/surveys", status_code=201)
async def survey(institution_id: uuid.UUID, body: SurveyBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:record")
    v = await infra.record_survey(uow.session, institution_id, infra.SurveyIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/infrastructure/sites/{institution_id}/link", status_code=201)
async def link(institution_id: uuid.UUID, body: LinkBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:install")
    v = await infra.install_link(uow.session, institution_id, infra.LinkIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/infrastructure/sites/{institution_id}/power", status_code=201)
async def power(institution_id: uuid.UUID, body: PowerBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:install")
    v = await infra.install_power(uow.session, institution_id, infra.PowerIn(**body.model_dump()))
    return JSONResponse(dump(v), status_code=201)


@router.post("/infrastructure/{kind}/{asset_id}/retire", summary="Take an installation out")
async def retire(
    kind: Literal["link", "power"], asset_id: uuid.UUID, body: RetireBody, uow: UowDep
) -> JSONResponse:
    await uow.require("infrastructure:install")
    await infra.retire(uow.session, kind, asset_id, body.on)
    return JSONResponse({"retired": True})


@router.get("/infrastructure/incidents", summary="Outages beneath your scope")
async def incidents(uow: UowDep, status: Literal["open", "all"] = "open") -> JSONResponse:
    await uow.require("infrastructure:view")
    items = await infra.incidents(uow.session, open_only=status == "open")
    return JSONResponse({"items": dump(items)})


@router.post("/infrastructure/sites/{institution_id}/incidents", status_code=201)
async def report(institution_id: uuid.UUID, body: IncidentBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:record")
    v = await infra.report_incident(uow.session, institution_id, body.kind, body.summary)
    return JSONResponse(dump(v), status_code=201)


@router.post("/infrastructure/incidents/{incident_id}/resolve")
async def resolve(incident_id: uuid.UUID, body: ResolveBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:record")
    v = await infra.resolve_incident(uow.session, incident_id, body.resolution)
    return JSONResponse(dump(v))


# --------------------------------------------------------------------------- building repairs
# (ADR-056) Government schools report with video; the works department over them acts.

Category = Literal[
    "roof",
    "walls",
    "floor",
    "doors_windows",
    "toilets",
    "water",
    "electrical",
    "furniture",
    "fence",
    "other",
]
Title = Annotated[str, Form(min_length=3, max_length=200)]
When = Annotated[datetime, Form()]
Description = Annotated[str, Form(min_length=10, max_length=2000)]
Video = Annotated[UploadFile, File()]


class ScheduleBody(Model):
    assigned_to: str = Field(min_length=2, max_length=120)
    target_date: date
    note: str | None = Field(default=None, max_length=500)


class ConfirmBody(Model):
    accepted: bool
    note: str | None = Field(default=None, max_length=500)


class DeclineBody(Model):
    reason: str = Field(min_length=5, max_length=500)


@router.get("/infrastructure/repairs", summary="Building repair reports beneath your scope")
async def repair_list(
    uow: UowDep,
    status: Literal["open", "all"] = "open",
    institution_id: uuid.UUID | None = None,
) -> JSONResponse:
    await uow.require("infrastructure:view")
    items = await repairs.repairs(
        uow.session, open_only=status == "open", institution_id=institution_id
    )
    return JSONResponse({"items": dump(items)})


@router.post(
    "/infrastructure/sites/{institution_id}/repairs",
    status_code=201,
    summary="Report a building in need of repair, with a video (at most 50 MB)",
)
async def repair_report(
    institution_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    category: Annotated[Category, Form()],
    urgency: Annotated[Literal["routine", "urgent", "emergency"], Form()],
    location: Annotated[str, Form(min_length=3, max_length=200)],
    title: Title,
    occurred_at: When,
    description: Description,
    file: Video,
) -> JSONResponse:
    await uow.require("infrastructure:record")
    data = await read_video(file)
    key, digest, done = await replay(
        uow,
        request,
        {
            "institution_id": str(institution_id),
            "title": title,
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    if done:
        return done
    v = await repairs.report(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        institution_id,
        category=category,
        urgency=urgency,
        location=location,
        title=title,
        observed_at=occurred_at,
        description=description,
        data=data,
    )
    return remember(uow, key, digest, 201, dump(v))


@router.get("/infrastructure/repairs/{repair_id}", summary="One repair report, with its videos")
async def repair_detail(repair_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:view")
    return JSONResponse(dump(await repairs.get(uow.session, repair_id)))


@router.post("/infrastructure/repairs/{repair_id}/videos", status_code=201)
async def repair_video(
    repair_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    title: Title,
    occurred_at: When,
    description: Description,
    file: Video,
) -> JSONResponse:
    await require_any(uow, "infrastructure:record", "infrastructure:repair")
    v = await repairs.add_video(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        repair_id,
        title=title,
        occurred_at=occurred_at,
        description=description,
        data=await read_video(file),
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/infrastructure/repairs/{repair_id}/videos/{video_id}", summary="Download a video")
async def repair_video_download(
    repair_id: uuid.UUID, video_id: uuid.UUID, request: Request, uow: UowDep
) -> Response:
    await uow.require("infrastructure:view")
    return file_response(
        *await repairs.video_file(
            uow.session, request.app.state.document_store, repair_id, video_id
        )
    )


@router.post("/infrastructure/repairs/{repair_id}/schedule", summary="Assign and set a date")
async def repair_schedule(repair_id: uuid.UUID, body: ScheduleBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:repair")
    v = await repairs.schedule(
        uow.session,
        repair_id,
        assigned_to=body.assigned_to,
        target_date=body.target_date,
        note=body.note,
    )
    return JSONResponse(dump(v))


@router.post("/infrastructure/repairs/{repair_id}/start", summary="Work has started")
async def repair_start(repair_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:repair")
    return JSONResponse(dump(await repairs.start(uow.session, repair_id)))


@router.post(
    "/infrastructure/repairs/{repair_id}/complete",
    summary="The repair is finished: a video of the finished work",
)
async def repair_complete(
    repair_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    title: Title,
    occurred_at: When,
    description: Description,
    file: Video,
) -> JSONResponse:
    await uow.require("infrastructure:repair")
    v = await repairs.complete(
        uow.session,
        request.app.state.document_store,
        request.app.state.scanner,
        repair_id,
        title=title,
        occurred_at=occurred_at,
        description=description,
        data=await read_video(file),
    )
    return JSONResponse(dump(v))


@router.post("/infrastructure/repairs/{repair_id}/decline", summary="Decline, with a reason")
async def repair_decline(repair_id: uuid.UUID, body: DeclineBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:repair")
    return JSONResponse(dump(await repairs.decline(uow.session, repair_id, body.reason)))


@router.post("/infrastructure/repairs/{repair_id}/confirm", summary="The school confirms")
async def repair_confirm(repair_id: uuid.UUID, body: ConfirmBody, uow: UowDep) -> JSONResponse:
    await uow.require("infrastructure:record")
    v = await repairs.confirm(uow.session, repair_id, accepted=body.accepted, note=body.note)
    return JSONResponse(dump(v))


def signature_ok(secret: str, body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, signature.strip().lower())


@telemetry.post(
    "/infrastructure/telemetry",
    summary="Hourly site summaries from the operator's pipeline (signed)",
    include_in_schema=False,
)
async def ingest(request: Request) -> JSONResponse:
    """Body: ``{"tenant": "NG-AB", "hours": [{"site": "<institution code>", "hour":
    "2026-12-05T09:00:00Z", "link_up_minutes": 60, ...}]}``, signed with HMAC-SHA256 of the raw
    body in ``X-Syntegra-Signature``."""
    secret = request.app.state.settings.telemetry_secret
    if secret is None:
        raise NotFound("not found")
    body = await request.body()
    if not signature_ok(secret.get_secret_value(), body, request.headers.get(SIGNATURE)):
        raise Forbidden("the telemetry signature does not match")
    try:
        payload = orjson.loads(body)
    except orjson.JSONDecodeError as e:
        raise ValidationFailed("the body is not JSON") from e
    if not isinstance(payload, dict) or not isinstance(payload.get("tenant"), str):
        raise ValidationFailed("say which tenant the hours are for")
    async with request.app.state.sessionmaker() as session, session.begin():
        tenant = await governance.tenant_by_code(session, payload["tenant"])
        if tenant is None:
            raise NotFound("tenant not found")
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            result = await infra.ingest(session, payload.get("hours"))  # type: ignore[arg-type]
    return JSONResponse(dump(result))
