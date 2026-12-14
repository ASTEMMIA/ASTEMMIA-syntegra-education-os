"""Staff access and privileges (ADR-057): accounts and roles for teaching and non-teaching staff
and education administrators, managed by the administrators over their places."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.iam import access
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/access", tags=["access"])
MANAGE = "user:manage"


class AccountBody(Model):
    email: str = Field(min_length=3, max_length=254)
    role: str | None = Field(default=None, max_length=32)
    scope_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)


class RoleBody(Model):
    role: str = Field(min_length=2, max_length=32)
    scope_id: uuid.UUID
    valid_to: date | None = None
    reason: str = Field(min_length=5, max_length=500)


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


class DecideBody(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


@router.get("/roles", summary="Staff roles and what each allows")
async def roles(uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse({"items": dump(access.catalogue())})


@router.get("/grantable", summary="The roles you may give at a place")
async def grantable(uow: UowDep, scope_id: uuid.UUID) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse({"items": sorted(await access.authority(uow.session, scope_id))})


@router.get("/staff", summary="Staff in your scope, with their accounts and roles")
async def staff(
    uow: UowDep,
    category: Literal["teaching", "non_teaching"] | None = None,
    institution_id: uuid.UUID | None = None,
) -> JSONResponse:
    await uow.require(MANAGE)
    items = await access.staff_access(uow.session, category=category, institution_id=institution_id)
    return JSONResponse({"items": dump(items)})


@router.post(
    "/staff/{staff_id}/account", status_code=201, summary="Give a member of staff an account"
)
async def account(
    staff_id: uuid.UUID, body: AccountBody, request: Request, uow: UowDep
) -> JSONResponse:
    await uow.require(MANAGE)
    key, digest, done = await replay(
        uow, request, {"staff": str(staff_id), **body.model_dump(mode="json")}
    )
    if done:
        return done
    base = str(request.app.state.settings.public_base_url).rstrip("/")
    user_id, first = await access.create_account(
        uow.session,
        staff_id,
        body.email,
        sign_in_url=f"{base}/app/",
        role=body.role,
        scope_id=body.scope_id,
        reason=body.reason,
    )
    return remember(uow, key, digest, 201, {"user_id": str(user_id), "assigned": dump(first)})


@router.get("/users/{user_id}", summary="One account's roles")
async def user(user_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse({"items": dump(await access.user_access(uow.session, user_id))})


@router.post("/users/{user_id}/roles", status_code=201, summary="Give a role at a place")
async def give(user_id: uuid.UUID, body: RoleBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    out = await access.assign(
        uow.session,
        user_id,
        body.role,
        body.scope_id,
        valid_to=body.valid_to,
        reason=body.reason,
    )
    return JSONResponse(dump(out), status_code=201 if out.grant_id else 202)


@router.post("/grants/{grant_id}/revoke", summary="Withdraw a role")
async def revoke(grant_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    await access.revoke(uow.session, grant_id, body.reason)
    return JSONResponse({"revoked": True})


@router.post("/users/{user_id}/suspend", summary="Suspend an account: it stops at once")
async def suspend(user_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    status = await access.set_status(uow.session, user_id, active=False, reason=body.reason)
    return JSONResponse({"status": status})


@router.post("/users/{user_id}/reactivate", summary="Restore a suspended account")
async def reactivate(user_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    status = await access.set_status(uow.session, user_id, active=True, reason=body.reason)
    return JSONResponse({"status": status})


@router.get("/requests", summary="Administrator roles waiting for a second administrator")
async def requests(uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse({"items": dump(await access.requests(uow.session))})


@router.post("/requests/{request_id}/decide", summary="Approve or refuse (not your own request)")
async def decide(request_id: uuid.UUID, body: DecideBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    out = await access.decide(uow.session, request_id, approve=body.approve, note=body.note)
    return JSONResponse(dump(out))


@router.post("/requests/{request_id}/cancel", summary="Withdraw your own request")
async def cancel(request_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    await access.cancel(uow.session, request_id)
    return JSONResponse({"cancelled": True})
