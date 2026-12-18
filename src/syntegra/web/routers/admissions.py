"""The admissions pipeline over HTTP (ADR-061): enquiries, sources, events and visits,
interviews, places, the waiting list, letters, reports and the website enquiry form.

Registrars (``learner:register``) run the day-to-day work; heads (``admission:decide``) set
places, criteria, sources and templates and offer from the waiting list. Every object is found
through the caller's tenant and scope, so one school's families are never reachable from another.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.learners import pipeline as pl
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.ratelimit import limit
from syntegra.web.routers.common import dump, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["admissions"])
public = APIRouter(prefix="/v1/public", tags=["public forms"])

STAFF = ("learner:register", "admission:decide")
Sex = Literal["F", "M"]
Channel = Literal["phone", "walk_in", "email", "website", "event", "referral", "other"]


def _utc(d: datetime) -> datetime:
    return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d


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


# --------------------------------------------------------------------------- sources


class SourceBody(Model):
    name: str = Field(min_length=2, max_length=80)
    kind: Literal["advert", "referral", "website", "social", "event", "agent", "press", "other"]
    cost_minor: int = Field(default=0, ge=0, le=10**13)


class SourcePatch(Model):
    cost_minor: int | None = Field(default=None, ge=0, le=10**13)
    active: bool | None = None


@router.get("/institutions/{institution_id}/admission-sources", summary="Marketing sources")
async def list_sources(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": dump(await pl.sources(uow.session, institution_id))})


@router.post(
    "/institutions/{institution_id}/admission-sources",
    status_code=201,
    summary="Add a marketing source (heads)",
)
async def add_source(
    institution_id: uuid.UUID, body: SourceBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(),
        "admission:decide",
        lambda: pl.add_source(uow.session, institution_id, body.name, body.kind, body.cost_minor),
        201,
    )


@router.patch("/admission-sources/{source_id}", summary="Change a source's cost or retire it")
async def patch_source(source_id: uuid.UUID, body: SourcePatch, uow: UowDep) -> JSONResponse:
    await uow.require("admission:decide")
    return JSONResponse(
        dump(
            await pl.update_source(
                uow.session, source_id, cost_minor=body.cost_minor, active=body.active
            )
        )
    )


# --------------------------------------------------------------------------- enquiries


class EnquiryBody(Model):
    year_code: str = Field(min_length=2, max_length=8)
    child_given_name: str = Field(min_length=1, max_length=100)
    child_family_name: str = Field(min_length=1, max_length=100)
    guardian_name: str = Field(min_length=3, max_length=200)
    guardian_phone: str = Field(min_length=7, max_length=20)
    channel: Channel = "phone"
    session_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    child_date_of_birth: date | None = None
    child_sex: Sex | None = None
    guardian_email: str | None = Field(default=None, max_length=254)
    notes: str | None = Field(default=None, max_length=1000)
    prospectus_requested: bool = False


class EnquiryMove(Model):
    note: str | None = Field(default=None, max_length=500)
    follow_up_on: date | None = None
    assigned_to: uuid.UUID | None = None


class ProspectusBody(Model):
    method: Literal["email", "post", "in_person"]


class ConvertBody(Model):
    session_id: uuid.UUID
    date_of_birth: date
    sex: Sex
    guardian_relationship: str = Field(min_length=3, max_length=14)
    other_names: str | None = Field(default=None, max_length=150)
    previous_school: str | None = Field(default=None, max_length=200)


@router.get("/institutions/{institution_id}/enquiries", summary="Enquiries (status=open)")
async def list_enquiries(
    institution_id: uuid.UUID, uow: UowDep, status: str | None = "open", q: str | None = None
) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.enquiries(uow.session, institution_id, status=status or None, text=q)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/institutions/{institution_id}/enquiries", status_code=201, summary="Record an enquiry"
)
async def add_enquiry(
    institution_id: uuid.UUID, body: EnquiryBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.record_enquiry(uow.session, institution_id, pl.EnquiryIn(**body.model_dump())),
        201,
    )


@router.get("/enquiries/{enquiry_id}", summary="One enquiry, its visits and letters")
async def get_enquiry(enquiry_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    e = await pl.get_enquiry(uow.session, enquiry_id)
    return JSONResponse(
        dump(e)
        | {
            "visits": dump(await pl.visits(uow.session, enquiry_id=enquiry_id)),
            "letters": dump(await pl.letters(uow.session, enquiry_id=enquiry_id)),
        }
    )


@router.post("/enquiries/{enquiry_id}/prospectus", summary="Record the prospectus as sent")
async def prospectus(
    enquiry_id: uuid.UUID, body: ProspectusBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"e": str(enquiry_id)} | body.model_dump(),
        "learner:register",
        lambda: pl.record_prospectus(uow.session, enquiry_id, body.method),
    )


@router.post(
    "/enquiries/{enquiry_id}/application",
    status_code=201,
    summary="Turn an enquiry into an application",
)
async def convert(
    enquiry_id: uuid.UUID, body: ConvertBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"e": str(enquiry_id)} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.convert_to_application(
            uow.session, enquiry_id, pl.ConvertIn(**body.model_dump())
        ),
        201,
    )


@router.post(
    "/enquiries/{enquiry_id}/{action}",
    summary="contacted, follow_up, assign, note, close or reopen",
)
async def move_enquiry(
    enquiry_id: uuid.UUID,
    action: Literal["contacted", "follow_up", "assign", "note", "close", "reopen"],
    body: EnquiryMove,
    request: Request,
    uow: UowDep,
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"e": str(enquiry_id), "a": action} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.update_enquiry(
            uow.session,
            enquiry_id,
            action=action,
            note=body.note,
            follow_up_on=body.follow_up_on,
            assigned_to=body.assigned_to,
        ),
    )


# --------------------------------------------------------------------------- events and visits


class EventBody(Model):
    kind: Literal["open_day", "tour", "taster_day", "information_evening", "meeting"]
    title: str = Field(min_length=3, max_length=150)
    starts_at: datetime
    ends_at: datetime
    location: str = Field(min_length=2, max_length=200)
    capacity: int = Field(ge=1, le=5000)
    notes: str | None = Field(default=None, max_length=1000)


class EventMove(Model):
    note: str | None = Field(default=None, max_length=255)


class VisitBody(Model):
    enquiry_id: uuid.UUID
    kind: Literal["event", "tour", "meeting"] = "event"
    event_id: uuid.UUID | None = None
    scheduled_at: datetime | None = None
    party_size: int = Field(default=1, ge=1, le=10)
    host_user_id: uuid.UUID | None = None


class VisitMark(Model):
    status: Literal["attended", "no_show", "cancelled"]
    outcome: str | None = Field(default=None, max_length=500)


@router.get("/institutions/{institution_id}/admission-events", summary="Open days and tours")
async def list_events(institution_id: uuid.UUID, uow: UowDep, past: bool = False) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.events(uow.session, institution_id, upcoming=not past)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/institutions/{institution_id}/admission-events",
    status_code=201,
    summary="Plan an open day, tour, taster day or meeting",
)
async def add_event(
    institution_id: uuid.UUID, body: EventBody, request: Request, uow: UowDep
) -> JSONResponse:
    data = pl.EventIn(
        body.kind,
        body.title,
        _utc(body.starts_at),
        _utc(body.ends_at),
        body.location,
        body.capacity,
        body.notes,
    )
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.create_event(uow.session, institution_id, data),
        201,
    )


@router.post("/admission-events/{event_id}/{action}", summary="Mark an event held or cancel it")
async def move_event(
    event_id: uuid.UUID,
    action: Literal["held", "cancel"],
    body: EventMove,
    request: Request,
    uow: UowDep,
) -> JSONResponse:
    status = "held" if action == "held" else "cancelled"
    return await _post(
        uow,
        request,
        {"ev": str(event_id), "a": action} | body.model_dump(),
        "learner:register",
        lambda: pl.set_event_status(uow.session, event_id, status, body.note),
    )


@router.get("/admission-events/{event_id}/visits", summary="Who is booked on an event")
async def event_visits(event_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": dump(await pl.visits(uow.session, event_id=event_id))})


@router.get(
    "/institutions/{institution_id}/admission-visits",
    summary="Private tours and meetings from yesterday on",
)
async def school_visits(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.visits(uow.session, institution_id=institution_id)
    return JSONResponse({"items": dump(rows)})


@router.post("/admission-visits", status_code=201, summary="Book a family on an event or tour")
async def book(body: VisitBody, request: Request, uow: UowDep) -> JSONResponse:
    data = pl.VisitIn(
        body.enquiry_id,
        body.event_id,
        body.kind,
        _utc(body.scheduled_at) if body.scheduled_at else None,
        body.party_size,
        body.host_user_id,
    )
    return await _post(
        uow,
        request,
        body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.book_visit(uow.session, data),
        201,
    )


@router.post("/admission-visits/{visit_id}/mark", summary="Attended, no show or cancelled")
async def mark(visit_id: uuid.UUID, body: VisitMark, request: Request, uow: UowDep) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"v": str(visit_id)} | body.model_dump(),
        "learner:register",
        lambda: pl.mark_visit(uow.session, visit_id, body.status, body.outcome),
    )


# --------------------------------------------------------------------------- interviews


class InterviewBody(Model):
    kind: Literal["interview", "assessment"] = "interview"
    scheduled_at: datetime
    location: str = Field(min_length=2, max_length=200)
    interviewer_user_id: uuid.UUID | None = None


class InterviewOutcome(Model):
    status: Literal["completed", "no_show", "cancelled"]
    score: float | None = Field(default=None, ge=0, le=100)
    outcome: str | None = Field(default=None, max_length=500)


@router.get("/applications/{application_id}/interviews", summary="An applicant's interviews")
async def app_interviews(application_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.interviews(uow.session, application_id=application_id)
    return JSONResponse({"items": dump(rows)})


@router.get("/institutions/{institution_id}/interviews", summary="Interviews from yesterday on")
async def school_interviews(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.interviews(uow.session, institution_id=institution_id)
    return JSONResponse({"items": dump(rows)})


@router.post(
    "/applications/{application_id}/interviews",
    status_code=201,
    summary="Schedule an interview or assessment",
)
async def schedule(
    application_id: uuid.UUID, body: InterviewBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"a": str(application_id)} | body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.schedule_interview(
            uow.session,
            application_id,
            kind=body.kind,
            scheduled_at=_utc(body.scheduled_at),
            location=body.location,
            interviewer_user_id=body.interviewer_user_id,
        ),
        201,
    )


@router.post("/interviews/{interview_id}/outcome", summary="Record an interview's outcome")
async def outcome(
    interview_id: uuid.UUID, body: InterviewOutcome, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(interview_id)} | body.model_dump(),
        "learner:register",
        lambda: pl.record_interview(
            uow.session, interview_id, status=body.status, score=body.score, outcome=body.outcome
        ),
    )


# --------------------------------------------------------------------------- places, waiting list


class PlacesBody(Model):
    session_id: uuid.UUID
    year_code: str = Field(min_length=2, max_length=8)
    places: int = Field(ge=0, le=5000)


class CriterionBody(Model):
    code: str = Field(min_length=2, max_length=20)
    label: str = Field(min_length=3, max_length=120)
    points: int = Field(ge=0, le=100)


class MeetBody(Model):
    criterion_id: uuid.UUID
    met: bool = True
    evidence: str | None = Field(default=None, max_length=255)


class OfferNextBody(Model):
    session_id: uuid.UUID
    year_code: str = Field(min_length=2, max_length=8)
    offer_days: int = Field(default=14, ge=1, le=60)


def _csv(rows: list[dict[str, Any]], name: str) -> PlainTextResponse:
    out = io.StringIO()
    if rows:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            # A spreadsheet must not read a cell as a formula (CSV injection).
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


@router.put("/institutions/{institution_id}/admission-places", summary="Set a year's places")
async def put_places(institution_id: uuid.UUID, body: PlacesBody, uow: UowDep) -> JSONResponse:
    await uow.require("admission:decide")
    await pl.set_places(uow.session, institution_id, body.session_id, body.year_code, body.places)
    return JSONResponse(
        {"items": dump(await pl.planning(uow.session, institution_id, body.session_id))}
    )


@router.get(
    "/institutions/{institution_id}/admission-planning",
    summary="Pupil planning list: places against offers and enrolments (format=csv)",
    response_model=None,
)
async def get_planning(
    institution_id: uuid.UUID, session_id: uuid.UUID, uow: UowDep, format: str = "json"
) -> JSONResponse | PlainTextResponse:
    await require_any(uow, *STAFF)
    rows = dump(await pl.planning(uow.session, institution_id, session_id))
    if format == "csv":
        return _csv(rows, "pupil-planning")
    return JSONResponse({"items": rows})


@router.get("/institutions/{institution_id}/admission-criteria", summary="Waiting-list criteria")
async def list_criteria(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": dump(await pl.criteria(uow.session, institution_id))})


@router.post(
    "/institutions/{institution_id}/admission-criteria",
    summary="Publish or change a waiting-list criterion (heads)",
)
async def put_criterion(
    institution_id: uuid.UUID, body: CriterionBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(),
        "admission:decide",
        lambda: pl.set_criterion(uow.session, institution_id, body.code, body.label, body.points),
    )


@router.post("/admission-criteria/{criterion_id}/retire", summary="Retire a criterion")
async def retire(criterion_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    async def work() -> dict[str, bool]:
        await pl.retire_criterion(uow.session, criterion_id)
        return {"retired": True}

    return await _post(uow, request, {"c": str(criterion_id)}, "admission:decide", work)


@router.post(
    "/applications/{application_id}/criteria",
    summary="Record that an applicant meets (or no longer meets) a criterion",
)
async def meet(
    application_id: uuid.UUID, body: MeetBody, request: Request, uow: UowDep
) -> JSONResponse:
    async def work() -> dict[str, bool]:
        await pl.meet_criterion(
            uow.session, application_id, body.criterion_id, body.evidence, met=body.met
        )
        return {"met": body.met}

    return await _post(
        uow,
        request,
        {"a": str(application_id)} | body.model_dump(mode="json"),
        "learner:register",
        work,
    )


@router.get("/institutions/{institution_id}/waiting-list", summary="The ranked waiting list")
async def get_waiting_list(
    institution_id: uuid.UUID, session_id: uuid.UUID, uow: UowDep, year_code: str | None = None
) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.waiting_list(uow.session, institution_id, session_id, year_code)
    free = (
        await pl.free_places(uow.session, institution_id, session_id, rows[0].year_code)
        if year_code and rows
        else None
    )
    return JSONResponse({"items": dump(rows), "free_places": free})


@router.post(
    "/institutions/{institution_id}/waiting-list/offer-next",
    summary="Offer the free place to the top of the waiting list (heads)",
)
async def offer_next(
    institution_id: uuid.UUID, body: OfferNextBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(mode="json"),
        "admission:decide",
        lambda: pl.offer_next(
            uow.session,
            institution_id,
            body.session_id,
            body.year_code,
            offer_days=body.offer_days,
        ),
    )


# --------------------------------------------------------------------------- letters


class TemplateBody(Model):
    kind: Literal[
        "acknowledgement",
        "prospectus",
        "invitation",
        "interview",
        "offer",
        "waitlist",
        "regret",
        "custom",
    ]
    name: str = Field(min_length=2, max_length=80)
    subject: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2, max_length=8000)
    active: bool = True


class LetterBody(Model):
    template_id: uuid.UUID
    channel: Literal["email", "print"]
    enquiry_id: uuid.UUID | None = None
    application_id: uuid.UUID | None = None


@router.get("/admission-merge-fields", summary="The merge fields a template may use")
async def merge_fields(uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": [{"name": k, "means": v} for k, v in pl.MERGE_FIELDS.items()]})


@router.get("/institutions/{institution_id}/admission-templates", summary="Letter templates")
async def list_templates(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    return JSONResponse({"items": dump(await pl.templates(uow.session, institution_id))})


@router.post(
    "/institutions/{institution_id}/admission-templates",
    status_code=201,
    summary="Add a letter template (heads)",
)
async def add_template(
    institution_id: uuid.UUID, body: TemplateBody, request: Request, uow: UowDep
) -> JSONResponse:
    return await _post(
        uow,
        request,
        {"i": str(institution_id)} | body.model_dump(),
        "admission:decide",
        lambda: pl.save_template(uow.session, institution_id, **body.model_dump()),
        201,
    )


@router.put(
    "/institutions/{institution_id}/admission-templates/{template_id}",
    summary="Change or retire a template (heads)",
)
async def put_template(
    institution_id: uuid.UUID, template_id: uuid.UUID, body: TemplateBody, uow: UowDep
) -> JSONResponse:
    await uow.require("admission:decide")
    v = await pl.save_template(
        uow.session, institution_id, template_id=template_id, **body.model_dump()
    )
    return JSONResponse(dump(v))


@router.post("/admission-letters", status_code=201, summary="Email or print a letter")
async def send(body: LetterBody, request: Request, uow: UowDep) -> JSONResponse:
    return await _post(
        uow,
        request,
        body.model_dump(mode="json"),
        "learner:register",
        lambda: pl.send_letter(
            uow.session,
            body.template_id,
            channel=body.channel,
            enquiry_id=body.enquiry_id,
            application_id=body.application_id,
        ),
        201,
    )


@router.get("/applications/{application_id}/letters", summary="Letters sent about an applicant")
async def app_letters(application_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, *STAFF)
    rows = await pl.letters(uow.session, application_id=application_id)
    return JSONResponse({"items": dump(rows)})


# --------------------------------------------------------------------------- reports


@router.get("/institutions/{institution_id}/admission-dashboard", summary="Admissions dashboard")
async def get_dashboard(
    institution_id: uuid.UUID,
    uow: UowDep,
    session_id: uuid.UUID | None = None,
    start: date | None = None,
    end: date | None = None,
) -> JSONResponse:
    await require_any(uow, *STAFF)
    d = await pl.dashboard(uow.session, institution_id, session_id=session_id, start=start, end=end)
    return JSONResponse(dump(d))


@router.get(
    "/institutions/{institution_id}/admission-funnel", summary="Conversion funnel for a period"
)
async def get_funnel(
    institution_id: uuid.UUID,
    uow: UowDep,
    start: date | None = None,
    end: date | None = None,
    year_code: str | None = None,
) -> JSONResponse:
    await require_any(uow, *STAFF)
    f = await pl.funnel(uow.session, institution_id, start, end, year_code=year_code)
    return JSONResponse(dump(f))


@router.get(
    "/institutions/{institution_id}/admission-marketing",
    summary="Enquiries, enrolments and cost per enrolment by source (format=csv)",
    response_model=None,
)
async def get_marketing(
    institution_id: uuid.UUID,
    uow: UowDep,
    start: date | None = None,
    end: date | None = None,
    format: str = "json",
) -> JSONResponse | PlainTextResponse:
    await require_any(uow, *STAFF)
    rows = dump(await pl.marketing(uow.session, institution_id, start, end))
    if format == "csv":
        return _csv(rows, "admissions-marketing")
    return JSONResponse({"items": rows})


# --------------------------------------------------------------------------- website form


class PublicEnquiryBody(Model):
    year_code: str = Field(min_length=2, max_length=8)
    child_given_name: str = Field(min_length=1, max_length=100)
    child_family_name: str = Field(min_length=1, max_length=100)
    child_date_of_birth: date | None = None
    guardian_name: str = Field(min_length=3, max_length=200)
    guardian_phone: str = Field(min_length=7, max_length=20)
    guardian_email: str | None = Field(default=None, max_length=254)
    heard_about_us: str | None = Field(default=None, max_length=80)
    message: str | None = Field(default=None, max_length=1000)
    prospectus_requested: bool = False
    captcha_token: str | None = Field(default=None, max_length=4096)


async def _public_school(
    request: Request, session: Any, jurisdiction: str, institution_id: uuid.UUID
) -> tuple[Any, Any]:
    from syntegra.academic import api as acad

    ip = request.client.host if request.client else None
    tenant = await governance.tenant_by_code(session, jurisdiction.upper()[:16])
    if tenant is None:
        raise NotFound("this state or country is not on the system")
    with use_context(
        RequestContext(
            tenant.id, tenant.root_scope_node_id, None, system=True, purpose="enquiry", ip=ip
        )
    ):
        try:
            school = await acad.institution(session, institution_id)
        except NotFound:
            school = None
    if school is None or school.status != "active":
        raise NotFound("this school is not taking enquiries")
    return tenant, school


@public.get(
    "/{jurisdiction}/institutions/{institution_id}/enquiry-form",
    summary="What the school's website enquiry form shows",
)
async def enquiry_form(
    jurisdiction: str, institution_id: uuid.UUID, request: Request
) -> JSONResponse:
    limit(request, "admission-enquiry-form", per_minute=30)
    async with request.app.state.sessionmaker() as session, session.begin():
        tenant, school = await _public_school(request, session, jurisdiction, institution_id)
        with use_context(
            RequestContext(tenant.id, school.scope_node_id, None, system=True, purpose="enquiry")
        ):
            form = await pl.public_form(session, school.id)
    settings = request.app.state.settings
    return JSONResponse(
        dump(form)
        | {
            "captcha": {
                "captcha_provider": settings.captcha_provider,
                "captcha_site_key": settings.captcha_site_key,
                "captcha_script_url": settings.captcha_script_url,
            }
        }
    )


@public.post(
    "/{jurisdiction}/institutions/{institution_id}/enquiries",
    status_code=201,
    summary="Enquire about a place from the school's website (CAPTCHA required)",
)
async def enquire_online(
    jurisdiction: str, institution_id: uuid.UUID, body: PublicEnquiryBody, request: Request
) -> JSONResponse:
    limit(request, "admission-enquiry", per_minute=6, email=body.guardian_email)
    ip = request.client.host if request.client else None
    if not await request.app.state.captcha.verify(body.captcha_token, ip):
        raise ValidationFailed(
            "the human check (CAPTCHA) was not completed",
            next_action="Complete the check and submit again.",
        )
    async with request.app.state.sessionmaker() as session, session.begin():
        tenant, school = await _public_school(request, session, jurisdiction, institution_id)
        with use_context(
            RequestContext(
                tenant.id, school.scope_node_id, None, system=True, purpose="enquiry", ip=ip
            )
        ):
            source_id = await pl.source_by_name(session, school.id, body.heard_about_us)
            v = await pl.record_enquiry(
                session,
                school.id,
                pl.EnquiryIn(
                    year_code=body.year_code,
                    child_given_name=body.child_given_name,
                    child_family_name=body.child_family_name,
                    guardian_name=body.guardian_name,
                    guardian_phone=body.guardian_phone,
                    channel="website",
                    source_id=source_id,
                    child_date_of_birth=body.child_date_of_birth,
                    guardian_email=body.guardian_email,
                    notes=body.message,
                    prospectus_requested=body.prospectus_requested,
                ),
            )
    return JSONResponse(
        {
            "reference": v.reference,
            "next_action": "Keep this reference. The school will contact you within two "
            "working days.",
        },
        status_code=201,
    )
