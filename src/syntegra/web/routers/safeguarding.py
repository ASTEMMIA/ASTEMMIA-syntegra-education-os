"""Safeguarding: concerns, cases and handover (CEDA §8.5, ADR-041).

Who may do what is decided in the domain, against the school the concern or case belongs to:
raising a concern needs ``safeguarding_concern:record`` at the learner's school; triage and every
decision on a case need ``safeguarding_case:manage`` there; reading a case needs to be on its team
or a live break-glass.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.platform.crypto import FieldCipher
from syntegra.safeguarding import api as sg
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/safeguarding", tags=["safeguarding"])

Category = Literal[
    "physical",
    "emotional",
    "sexual",
    "neglect",
    "online",
    "bullying",
    "self_harm",
    "exploitation",
    "other",
]


def _key(request: Request) -> FieldCipher:
    return request.app.state.safeguarding_cipher  # type: ignore[no-any-return]


class ConcernBody(Model):
    learner_id: uuid.UUID
    category: Category
    what: str = Field(min_length=10, max_length=4000)
    immediate_danger: bool = False
    class_id: uuid.UUID | None = None
    offering_id: uuid.UUID | None = None


class TriageBody(Model):
    decision: Literal["open", "add", "no_further_action"]
    risk: Literal["low", "medium", "high", "critical"] | None = None
    case_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)


class EntryBody(Model):
    kind: Literal["note", "action", "meeting", "contact", "decision"]
    text: str = Field(min_length=1, max_length=4000)
    occurred_at: datetime | None = None
    corrects_id: uuid.UUID | None = None


class UpdateBody(Model):
    status: Literal["open", "referred", "monitoring"] | None = None
    risk: Literal["low", "medium", "high", "critical"] | None = None
    note: str = Field(min_length=5, max_length=500)


class MemberBody(Model):
    user_id: uuid.UUID


class ReferralBody(Model):
    agency: Literal["police", "social_welfare", "health", "naptip", "court", "ngo", "other"]
    agency_name: str = Field(min_length=2, max_length=200)
    sent_on: date
    their_reference: str | None = Field(default=None, max_length=64)


class OutcomeBody(Model):
    outcome: str = Field(min_length=2, max_length=500)
    outcome_on: date


class DisclosureBody(Model):
    recipient_kind: Literal["parent", "agency", "court", "other"]
    recipient: str = Field(min_length=2, max_length=200)
    decision: Literal["release", "withhold"]
    what: str = Field(min_length=2, max_length=500)
    reason: str = Field(min_length=5, max_length=500)


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


class HoldBody(Model):
    hold: bool
    reason: str = Field(min_length=5, max_length=500)


class NoteBody(Model):
    note: str = Field(min_length=5, max_length=500)


@router.post("/concerns", status_code=201, summary="Raise a concern about a learner")
async def raise_concern(body: ConcernBody, request: Request, uow: UowDep) -> JSONResponse:
    receipt = await sg.raise_concern(
        uow.session,
        _key(request),
        learner_id=body.learner_id,
        category=body.category,
        what=body.what,
        immediate_danger=body.immediate_danger,
        context={"class_id": body.class_id, "offering_id": body.offering_id},
        link="/safeguarding",
    )
    return JSONResponse(dump(receipt), status_code=201)


@router.get("/concerns", summary="Concerns to triage at your school")
async def concerns(
    request: Request, uow: UowDep, status: Literal["new", "all"] = "new"
) -> JSONResponse:
    await uow.require(sg.MANAGE)
    items = await sg.concerns(uow.session, _key(request), waiting_only=status == "new")
    return JSONResponse({"items": dump(items)})


@router.post("/concerns/{concern_id}/triage")
async def triage(
    concern_id: uuid.UUID, body: TriageBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.triage(
        uow.session,
        _key(request),
        concern_id,
        decision=body.decision,
        risk=body.risk,
        case_id=body.case_id,
        reason=body.reason,
    )
    return JSONResponse(dump(v))


@router.get("/cases", summary="Cases you may reach, or know of")
async def cases(uow: UowDep, status: Literal["open", "all"] = "open") -> JSONResponse:
    await require_any(uow, sg.MANAGE, sg.VIEW)
    items = await sg.cases(uow.session, include_closed=status == "all")
    return JSONResponse({"items": dump(items)})


@router.get("/cases/{case_id}", summary="Open a case (logged)")
async def case(case_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await sg.get_case(uow.session, _key(request), case_id)))


@router.post("/cases/{case_id}/entries", status_code=201, summary="Add to the chronology")
async def entry(case_id: uuid.UUID, body: EntryBody, request: Request, uow: UowDep) -> JSONResponse:
    v = await sg.add_entry(
        uow.session,
        _key(request),
        case_id,
        kind=body.kind,
        text=body.text,
        occurred_at=body.occurred_at,
        corrects_id=body.corrects_id,
    )
    return JSONResponse(dump(v), status_code=201)


@router.post("/cases/{case_id}/update", summary="Change the status or risk")
async def update(
    case_id: uuid.UUID, body: UpdateBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.update_case(
        uow.session, _key(request), case_id, status=body.status, risk=body.risk, note=body.note
    )
    return JSONResponse(dump(v))


@router.post("/cases/{case_id}/members", summary="Add a deputy to the team")
async def add_member(
    case_id: uuid.UUID, body: MemberBody, request: Request, uow: UowDep
) -> JSONResponse:
    return JSONResponse(
        dump(await sg.add_member(uow.session, _key(request), case_id, body.user_id))
    )


@router.delete("/cases/{case_id}/members/{user_id}", summary="Take a deputy off the team")
async def remove_member(
    case_id: uuid.UUID, user_id: uuid.UUID, request: Request, uow: UowDep
) -> JSONResponse:
    return JSONResponse(dump(await sg.remove_member(uow.session, _key(request), case_id, user_id)))


@router.post("/cases/{case_id}/referrals", status_code=201, summary="Record a referral")
async def refer(
    case_id: uuid.UUID, body: ReferralBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.refer(
        uow.session,
        _key(request),
        case_id,
        agency=body.agency,
        agency_name=body.agency_name,
        sent_on=body.sent_on,
        their_reference=body.their_reference,
    )
    return JSONResponse(dump(v), status_code=201)


@router.post("/referrals/{referral_id}/outcome", summary="What came of a referral")
async def outcome(
    referral_id: uuid.UUID, body: OutcomeBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.record_outcome(
        uow.session, _key(request), referral_id, outcome=body.outcome, outcome_on=body.outcome_on
    )
    return JSONResponse(dump(v))


@router.post("/cases/{case_id}/disclosures", status_code=201, summary="Release or withhold")
async def disclose(
    case_id: uuid.UUID, body: DisclosureBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.disclose(uow.session, _key(request), case_id, **body.model_dump())
    return JSONResponse(dump(v), status_code=201)


@router.post("/cases/{case_id}/close")
async def close(
    case_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    return JSONResponse(
        dump(await sg.close(uow.session, _key(request), case_id, reason=body.reason))
    )


@router.post("/cases/{case_id}/legal-hold")
async def legal_hold(
    case_id: uuid.UUID, body: HoldBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.set_legal_hold(
        uow.session, _key(request), case_id, hold=body.hold, reason=body.reason
    )
    return JSONResponse(dump(v))


@router.post("/cases/{case_id}/break-glass", summary="Open a case outside its team, with a reason")
async def break_glass(
    case_id: uuid.UUID, body: ReasonBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.break_glass(
        uow.session,
        _key(request),
        case_id,
        reason=body.reason,
        link=f"/safeguarding/cases/{case_id}",
    )
    return JSONResponse(dump(v))


@router.post("/break-glass/{break_glass_id}/review")
async def review(
    break_glass_id: uuid.UUID, body: NoteBody, request: Request, uow: UowDep
) -> JSONResponse:
    v = await sg.review_break_glass(uow.session, _key(request), break_glass_id, note=body.note)
    return JSONResponse(dump(v))


@router.post("/cases/{case_id}/handover", summary="Send the case to the child's new school")
async def send_handover(case_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    v = await sg.send_handover(uow.session, _key(request), case_id, link="/safeguarding")
    return JSONResponse(dump(v))


@router.get("/handovers", summary="Handovers waiting at your school")
async def handovers(uow: UowDep) -> JSONResponse:
    await uow.require(sg.MANAGE)
    return JSONResponse({"items": dump(await sg.incoming_handovers(uow.session))})


@router.post("/handovers/{handover_id}/accept")
async def accept(handover_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await sg.accept_handover(uow.session, _key(request), handover_id)))


@router.post("/handovers/{handover_id}/withdraw")
async def withdraw(handover_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await sg.withdraw_handover(uow.session, _key(request), handover_id)))
