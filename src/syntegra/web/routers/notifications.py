"""Notifications (CEDA §26.1, ADR-034): my notifications, my preferences (channels per category,
quiet hours, daily digest) and my browsers' push subscriptions. Everyone signed in has these;
each person sees only their own."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.notifications import api as ntf
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])


@router.get("", summary="My notifications, newest first")
async def mine(uow: UowDep, unread: bool = False, limit: int = 50) -> JSONResponse:
    return JSONResponse(
        dump(await ntf.my_notifications(uow.session, unread_only=unread, limit=limit))
    )


class ReadIn(Model):
    ids: list[uuid.UUID] | None = Field(default=None, max_length=500)  # None: all of them


@router.post("/read", summary="Mark read (pending push, SMS and email for them are dropped)")
async def read(body: ReadIn, uow: UowDep) -> JSONResponse:
    return JSONResponse({"marked": await ntf.mark_read(uow.session, body.ids)})


@router.get("/preferences", summary="My channels per category, quiet hours and digest")
async def preferences(uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await ntf.preferences(uow.session)))


class PrefsIn(Model):
    quiet_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    quiet_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    email_digest: bool = False
    channels: dict[str, list[str]] = Field(default_factory=dict)


@router.put("/preferences", summary="Change my preferences")
async def set_preferences(body: PrefsIn, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await ntf.set_preferences(uow.session, **body.model_dump())))


@router.get("/push/key", summary="The key browsers subscribe with (null when push is off)")
async def push_key(request: Request) -> JSONResponse:
    sender = request.app.state.push_sender
    return JSONResponse({"public_key": getattr(sender, "public_key", None)})


class PushIn(Model):
    endpoint: str = Field(min_length=12, max_length=1000)
    p256dh: str = Field(min_length=80, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    auth: str = Field(min_length=16, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    label: str | None = Field(default=None, max_length=80)


@router.post("/push", summary="This browser accepts push for me", status_code=201)
async def subscribe(body: PushIn, uow: UowDep) -> JSONResponse:
    sid = await ntf.subscribe_push(uow.session, **body.model_dump())
    return JSONResponse({"id": str(sid)}, status_code=201)


class UnsubscribeIn(Model):
    endpoint: str = Field(min_length=12, max_length=1000)


@router.post("/push/unsubscribe", summary="Stop push to this browser", status_code=204)
async def unsubscribe(body: UnsubscribeIn, uow: UowDep) -> Response:
    await ntf.unsubscribe_push(uow.session, body.endpoint)
    return Response(status_code=204)
