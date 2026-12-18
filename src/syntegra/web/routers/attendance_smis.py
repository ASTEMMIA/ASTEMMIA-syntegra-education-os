"""Attendance, complete, over HTTP (ADR-062): the school day, codes, early leavers, follow-up,
persistent absence and interventions, missing registers, the fire roll, analytics, the State's
return, off-site registers and the family's view.

Teachers (``attendance:mark``) see the day, the codes, the fire roll and missing registers,
sign learners out and take off-site registers. The office (``attendance:amend``) sets the day,
the codes and the thresholds, chases absences and runs interventions. Officers above schools
(``monitoring:view``) read the analytics and the return. Every object goes back through its
school under the caller's tenant and scope.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from syntegra.attendance import api as att
from syntegra.attendance import smis
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump, may_view_learner, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["attendance"])
MARK = ("attendance:mark", "attendance:amend")
READ = ("attendance:amend", "monitoring:view")


async def _post(
    uow: UowDep,
    request: Request,
    payload: dict[str, Any],
    permission: str,
    work: Callable[[], Awaitable[Any]],
    status: int = 200,
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, payload)
    if replayed:
        return replayed
    await uow.require(permission)
    return remember(uow, key, digest, status, dump(await work()))


def _csv(rows: list[dict[str, Any]], name: str) -> PlainTextResponse:
    out = io.StringIO()
    if rows:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: (f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" else v)
                    for k, v in r.items()
                }
            )
    return PlainTextResponse(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    e = end or att.local_now().date()
    return (start or e - timedelta(days=90)), e


# --------------------------------------------------------------------------- the day and codes


class PeriodBody(Model):
    kind: Literal["session", "lesson", "break", "registration"]
    code: str = Field(min_length=1, max_length=8)
    label: str = Field(min_length=1, max_length=60)
    starts_at: time
    ends_at: time
    register_closes_at: time | None = None


class PlanBody(Model):
    periods: list[PeriodBody] = Field(min_length=2, max_length=40)


class CodeBody(Model):
    code: str = Field(min_length=1, max_length=2)
    label: str = Field(min_length=1, max_length=60)
    meaning: Literal["present", "off_site", "late", "authorised", "unauthorised"]
    active: bool = True


class PolicyBody(Model):
    threshold: int = Field(ge=50, le=100)
    min_sessions: int = Field(ge=1, le=400)


@router.get("/institutions/{institution_id}/school-day", summary="The school day and periods")
async def get_day(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *MARK)
    return JSONResponse(dump(await smis.day_plan(uow.session, institution_id)))


@router.put("/institutions/{institution_id}/school-day", summary="Set the school day (office)")
async def put_day(institution_id: uuid.UUID, body: PlanBody, uow: UowDep) -> JSONResponse:
    await uow.require("attendance:amend")
    periods = [smis.PeriodView(**p.model_dump()) for p in body.periods]
    return JSONResponse(dump(await smis.set_day_plan(uow.session, institution_id, periods)))


@router.get("/institutions/{institution_id}/attendance-codes", summary="The school's codes")
async def get_codes(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *MARK)
    return JSONResponse({"items": dump(await smis.codes(uow.session, institution_id))})


@router.put("/institutions/{institution_id}/attendance-codes", summary="Add or change a code")
async def put_code(institution_id: uuid.UUID, body: CodeBody, uow: UowDep) -> JSONResponse:
    await uow.require("attendance:amend")
    v = await smis.set_code(
        uow.session, institution_id, body.code, body.label, body.meaning, active=body.active
    )
    return JSONResponse(dump(v))


@router.get(
    "/institutions/{institution_id}/attendance-policy",
    summary="Persistent-absence threshold and minimum registers",
)
async def get_policy(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *MARK, "monitoring:view")
    return JSONResponse(dump(await smis.policy(uow.session, institution_id)))


@router.put("/institutions/{institution_id}/attendance-policy", summary="Set the threshold")
async def put_policy(institution_id: uuid.UUID, body: PolicyBody, uow: UowDep) -> JSONResponse:
    await uow.require("attendance:amend")
    v = await smis.set_policy(uow.session, institution_id, body.threshold, body.min_sessions)
    return JSONResponse(dump(v))


# --------------------------------------------------------------------------- early leavers


class LeaveBody(Model):
    learner_id: uuid.UUID
    left_at: time
    reason: str = Field(min_length=3, max_length=200)
    collected_by: str | None = Field(default=None, max_length=200)


class BackBody(Model):
    at: time


@router.get("/institutions/{institution_id}/early-leavers", summary="Learners signed out today")
async def leavers(institution_id: uuid.UUID, uow: UowDep, on: date | None = None) -> JSONResponse:
    await require_any(uow, *MARK)
    day = on or att.local_now().date()
    return JSONResponse({"items": dump(await smis.early_leavers(uow.session, institution_id, day))})


@router.post("/early-leavers", status_code=201, summary="Sign a learner out during the day")
async def sign_out(body: LeaveBody, request: Request, uow: UowDep) -> JSONResponse:
    return await _post(
        uow,
        request,
        body.model_dump(mode="json"),
        "attendance:mark",
        lambda: smis.sign_out(
            uow.session,
            body.learner_id,
            left_at=body.left_at,
            reason=body.reason,
            collected_by=body.collected_by,
        ),
        201,
    )


@router.post("/early-leavers/{leave_id}/back", summary="Sign a learner back in")
async def sign_back(
    leave_id: uuid.UUID, body: BackBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"l": str(leave_id)} | body.model_dump(mode="json"),
        "attendance:mark",
        lambda: smis.sign_back(uow.session, leave_id, body.at),
    )


# --------------------------------------------------------------------------- follow-up


class ContactBody(Model):
    note: str = Field(min_length=3, max_length=500)


class ResolveBody(Model):
    code: str = Field(default="O", min_length=1, max_length=2)
    note: str | None = Field(default=None, max_length=200)
    close: bool = False


@router.get("/institutions/{institution_id}/absence-followups", summary="Absences being chased")
async def list_followups(
    institution_id: uuid.UUID, uow: UowDep, status: str | None = "live"
) -> JSONResponse:
    await require_any(uow, *MARK)
    rows = await smis.followups(uow.session, institution_id, status=status or None)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/institutions/{institution_id}/absence-followups/chase",
    summary="Open follow-ups for absences with no reason (the last five school days)",
)
async def chase(institution_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    async def work() -> dict[str, int]:
        return {"opened": await smis.chase(uow.session, institution_id)}

    return await _post(uow, request, {"i": str(institution_id)}, "attendance:amend", work)


@router.post("/absence-followups/{followup_id}/contact", summary="Record a contact with the family")
async def contact(
    followup_id: uuid.UUID, body: ContactBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"f": str(followup_id)} | body.model_dump(),
        "attendance:amend",
        lambda: smis.contact(uow.session, followup_id, body.note),
    )


@router.post(
    "/absence-followups/{followup_id}/resolve",
    summary="Record the reason with a code, or close it as unauthorised",
)
async def resolve(
    followup_id: uuid.UUID, body: ResolveBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"f": str(followup_id)} | body.model_dump(),
        "attendance:amend",
        lambda: smis.resolve(
            uow.session, followup_id, code=body.code, note=body.note, close=body.close
        ),
    )


# --------------------------------------------------------------------------- persistent absence


class InterventionBody(Model):
    learner_id: uuid.UUID
    kind: Literal["letter", "meeting", "attendance_plan", "home_visit", "referral", "other"]
    plan: str = Field(min_length=10, max_length=1000)
    review_on: date


class ReviewBody(Model):
    outcome: str = Field(min_length=5, max_length=1000)
    close: bool = False
    next_review_on: date | None = None


@router.get(
    "/institutions/{institution_id}/persistent-absence",
    summary="Learners below the school's threshold (default: the current term)",
)
async def persistent(
    institution_id: uuid.UUID, uow: UowDep, start: date | None = None, end: date | None = None
) -> JSONResponse:
    await require_any(uow, *MARK, "monitoring:view")
    if start is None or end is None:
        s, e = await smis.term_bounds(uow.session, institution_id)
        start, end = start or s, end or e
    rows = await smis.persistent_absentees(uow.session, institution_id, start, end)
    pol = await smis.policy(uow.session, institution_id)
    return JSONResponse(
        {"items": dump(rows), "policy": dump(pol), "start": str(start), "end": str(end)}
    )


@router.get("/institutions/{institution_id}/attendance-interventions", summary="Interventions")
async def list_interventions(
    institution_id: uuid.UUID, uow: UowDep, status: str | None = "open"
) -> JSONResponse:
    await require_any(uow, *MARK)
    rows = await smis.interventions(uow.session, institution_id, status=status or None)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/attendance-interventions", status_code=201, summary="Open an attendance intervention"
)
async def open_intervention(body: InterventionBody, request: Request, uow: UowDep) -> JSONResponse:
    return await _post(
        uow,
        request,
        body.model_dump(mode="json"),
        "attendance:amend",
        lambda: smis.open_intervention(
            uow.session, body.learner_id, kind=body.kind, plan=body.plan, review_on=body.review_on
        ),
        201,
    )


@router.post("/attendance-interventions/{intervention_id}/review", summary="Review it")
async def review(
    intervention_id: uuid.UUID, body: ReviewBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(intervention_id)} | body.model_dump(mode="json"),
        "attendance:amend",
        lambda: smis.review_intervention(
            uow.session,
            intervention_id,
            outcome=body.outcome,
            close=body.close,
            next_review_on=body.next_review_on,
        ),
    )


# --------------------------------------------------------------------------- the day's checks


@router.get(
    "/institutions/{institution_id}/missing-registers",
    summary="Classes with no register once it has closed",
)
async def missing(institution_id: uuid.UUID, uow: UowDep, on: date | None = None) -> JSONResponse:
    await require_any(uow, *MARK)
    day = on or att.local_now().date()
    rows = await smis.missing_registers(uow.session, institution_id, day)
    return JSONResponse({"items": dump(rows), "on": str(day)})


@router.post(
    "/institutions/{institution_id}/missing-registers/remind",
    summary="Remind the class teachers of today's missing registers",
)
async def remind(institution_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    async def work() -> dict[str, int]:
        day = att.local_now().date()
        return {"reminded": await smis.remind_missing(uow.session, institution_id, day)}

    return await _post(uow, request, {"i": str(institution_id)}, "attendance:amend", work)


@router.get("/institutions/{institution_id}/fire-roll", summary="Who is on site now")
async def fire_roll(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *MARK)
    return JSONResponse(dump(await smis.fire_roll(uow.session, institution_id)))


# --------------------------------------------------------------------------- reports


@router.get(
    "/institutions/{institution_id}/attendance-analytics",
    summary="Rates by class, weekday, week and code (format=csv for the classes)",
    response_model=None,
)
async def analytics(
    institution_id: uuid.UUID,
    uow: UowDep,
    start: date | None = None,
    end: date | None = None,
    format: str = "json",
) -> JSONResponse | PlainTextResponse:
    await require_any(uow, *READ, "attendance:mark")
    s, e = _period(start, end)
    a = dump(await smis.analytics(uow.session, institution_id, s, e))
    if format == "csv":
        return _csv(a["by_class"], "attendance-by-class")
    return JSONResponse(a)


@router.get(
    "/attendance-return",
    summary="The attendance return for every school beneath the active office (format=csv)",
    response_model=None,
)
async def attendance_return(
    uow: UowDep, start: date | None = None, end: date | None = None, format: str = "json"
) -> JSONResponse | PlainTextResponse:
    await require_any(uow, *READ)
    s, e = _period(start, end)
    rows = dump(await smis.attendance_return(uow.session, s, e))
    if format == "csv":
        return _csv(rows, f"attendance-return-{s}-{e}")
    return JSONResponse({"items": rows, "start": str(s), "end": str(e)})


# --------------------------------------------------------------------------- off-site


class OffsiteBody(Model):
    kind: Literal["trip", "sport", "event", "other"]
    title: str = Field(min_length=3, max_length=150)
    on: date
    location: str = Field(min_length=2, max_length=200)
    learner_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class OffsiteTake(Model):
    present: list[uuid.UUID] = Field(max_length=500)


@router.get("/institutions/{institution_id}/offsite-registers", summary="Trips and fixtures")
async def list_offsite(
    institution_id: uuid.UUID, uow: UowDep, start: date | None = None, end: date | None = None
) -> JSONResponse:
    await require_any(uow, *MARK)
    e = end or att.local_now().date() + timedelta(days=60)
    s = start or att.local_now().date() - timedelta(days=30)
    rows = await smis.offsite_registers(uow.session, institution_id, s, e)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/institutions/{institution_id}/offsite-registers",
    status_code=201,
    summary="Plan an off-site register: who is going",
)
async def add_offsite(
    institution_id: uuid.UUID, body: OffsiteBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(mode="json"),
        "attendance:mark",
        lambda: smis.create_offsite(
            uow.session,
            institution_id,
            kind=body.kind,
            title=body.title,
            on=body.on,
            location=body.location,
            learner_ids=body.learner_ids,
        ),
        201,
    )


@router.post("/offsite-registers/{register_id}/take", summary="Take the off-site register")
async def take_offsite(
    register_id: uuid.UUID, body: OffsiteTake, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"r": str(register_id)} | body.model_dump(mode="json"),
        "attendance:mark",
        lambda: smis.take_offsite(uow.session, register_id, set(body.present)),
    )


# --------------------------------------------------------------------------- family view


@router.get(
    "/learners/{learner_id}/attendance-overview",
    summary="A learner's attendance: rate, marks, weekly trend, latest absences (families too)",
)
async def overview(
    learner_id: uuid.UUID, uow: UowDep, start: date | None = None, end: date | None = None
) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    from syntegra.learners import api as lrn

    await lrn.get_learner(uow.session, learner_id)  # within the caller's reach
    s, e = _period(start, end)
    return JSONResponse(dump(await smis.learner_overview(uow.session, learner_id, s, e)))
