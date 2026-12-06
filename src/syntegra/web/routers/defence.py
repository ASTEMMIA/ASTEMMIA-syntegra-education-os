"""Army education (ADR-049): the Army's education estate by body and formation, its schools'
military profiles, registering a school and opening its classes from a plan."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.defence import api as defence
from syntegra.defence import performance as army_performance
from syntegra.defence.domain import PLANS, SCHOOL_TYPES
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/defence", tags=["Army education"])


class SchoolBody(Model):
    name: str = Field(min_length=3, max_length=200)
    school_type: str = Field(max_length=8, examples=["NAPS", "CCS", "CSS"])
    formation: str | None = Field(default=None, max_length=80, examples=["2 Division"])
    lga: str = Field(min_length=2, max_length=80, examples=["Osogbo"])
    state: str = Field(min_length=2, max_length=40, examples=["Osun"])
    address_line1: str = Field(min_length=3, max_length=200)
    town: str = Field(min_length=2, max_length=100)
    postcode: str | None = Field(default=None, max_length=12)
    barracks: str | None = Field(default=None, max_length=120)
    levels: list[str] | None = Field(default=None, max_length=6)
    provider: Literal["army", "naowa", "defence"] = "army"
    boarding: Literal["day", "boarding", "day_and_boarding"] = "day"
    gender: Literal["mixed", "boys", "girls"] = "mixed"
    emphasis: Literal["general", "science", "technical", "military"] = "general"
    model_school: bool = False
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=254)
    verification: Literal["confirmed", "to_confirm"] = "confirmed"
    verification_note: str | None = Field(default=None, max_length=500)
    sources: list[str] | None = Field(default=None, max_length=10)


class ClassesBody(Model):
    session_id: uuid.UUID
    plan: str = Field(default="nursery_and_primary", max_length=40)


@router.get("/reference", summary="School types and class plans")
async def reference(uow: UowDep) -> JSONResponse:
    await uow.require("monitoring:view")
    return JSONResponse(
        {
            "school_types": [
                {
                    "code": t.code,
                    "name": t.name,
                    "body": t.body,
                    "institution_type": t.institution_type.value,
                    "levels": sorted(t.levels),
                }
                for t in SCHOOL_TYPES.values()
            ],
            "plans": {
                k: [{"year_code": c.year_code, "arms": list(c.arms)} for c in v]
                for k, v in PLANS.items()
            },
        }
    )


@router.get("/overview", summary="The Army's education estate by body and formation")
async def overview(uow: UowDep) -> JSONResponse:
    await uow.require("monitoring:view")
    return JSONResponse(dump(await defence.overview(uow.session)))


@router.get(
    "/performance", summary="Every Army school from attendance to examinations, with attention"
)
async def performance(uow: UowDep) -> JSONResponse:
    await uow.require("monitoring:view")
    return JSONResponse(dump(await army_performance.performance(uow.session)))


@router.post("/schools", status_code=201, summary="Register an Army school with its profile")
async def register_school(body: SchoolBody, uow: UowDep) -> JSONResponse:
    await uow.require("institution:edit")
    view = await defence.register_school(uow.session, defence.SchoolIn(**body.model_dump()))
    return JSONResponse(dump(view), status_code=201)


@router.get("/schools/{institution_id}", summary="An Army school's military profile")
async def school(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("monitoring:view")
    return JSONResponse(dump(await defence.school(uow.session, institution_id)))


@router.post("/schools/{institution_id}/classes", summary="Open a school's classes from a plan")
async def open_classes(institution_id: uuid.UUID, body: ClassesBody, uow: UowDep) -> JSONResponse:
    await uow.require("class:manage")
    v = await defence.open_classes(uow.session, institution_id, body.session_id, body.plan)
    return JSONResponse(dump(v))
