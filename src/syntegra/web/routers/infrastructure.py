"""Infrastructure register and telemetry (CEDA §28, ADR-040)."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import date
from typing import Literal

import orjson
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.infrastructure import api as infra
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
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
