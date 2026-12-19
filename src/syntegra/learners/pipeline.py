"""The admissions pipeline before and around the application (ADR-062, SMIS-ADM).

* **Enquiries** from every channel (phone, walk-in, email, the school's website form, an event,
  a referral), with the marketing **source** that brought the family, a follow-up date, the
  prospectus asked for and sent, and a history. An enquiry becomes an application without
  retyping; it never creates a person or learner, so enquiries that go nowhere leave no master
  records behind (as applications, ADR-029).
* **Events** (open days, tours, taster days, information evenings, meetings) with a capacity,
  and **visits**: a family's place at an event, or a private tour or meeting, marked attended or
  not.
* **Interviews and assessments** of applicants, scheduled with an interviewer and an outcome.
* **Places** per year group and session. An offer is refused once every place is committed
  (offered, accepted or enrolled); the family goes on the waiting list instead.
* **The waiting list** is ranked by points: each published criterion the applicant meets (with
  the evidence seen) plus a tenth of the assessment score (0-10), ties broken by who applied
  first. When places are free, the head offers to the top of the list in one step.
* **Letters and emails** from templates with merge fields from a published list, checked when the
  template is saved; plain text, never evaluated, so a template cannot run code or reach data it
  was not given. Each letter is kept as sent; emails go through the outbox (ADR-015).
* **Reports:** the conversion funnel, the marketing return per source, the planning list per
  year group, and the dashboard.

Who: registrars and anyone with ``learner:register`` run enquiries, events, visits, interviews
and letters; heads (``admission:decide``) set places, criteria and templates and make offers.
Every row sits at the school's scope node.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import year
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.learners.models import (
    ENQUIRY_CHANNELS,
    EVENT_KINDS,
    INTERVIEW_KINDS,
    SOURCE_KINDS,
    TEMPLATE_KINDS,
    AdmissionApplication,
    AdmissionApplicationCriterion,
    AdmissionCriterion,
    AdmissionEnquiry,
    AdmissionEvent,
    AdmissionInterview,
    AdmissionLetter,
    AdmissionPlace,
    AdmissionSource,
    AdmissionTemplate,
    AdmissionVisit,
)
from syntegra.mdm.api import DEMO_SOURCE, is_demo
from syntegra.platform.sequence import next_value

FOLLOW_UP_DAYS = 2  # a new enquiry is chased within two working days
COMMITTED = ("offered", "accepted", "enrolled")
EVER_OFFERED = ("offered", "accepted", "declined", "enrolled", "expired")
LIVE_VISIT = ("booked", "attended")
WAITLIST_SCORE_WEIGHT = Decimal("0.1")  # assessment 0-100 → 0-10 points


def _text(value: str | None, limit: int) -> str | None:
    t = " ".join((value or "").split())
    return t[:limit] or None


def _email(value: str | None) -> str | None:
    v = (value or "").strip().lower()
    if not v:
        return None
    if len(v) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValidationFailed("the email address is not valid")
    return v


def _year_rank(code: str) -> int:
    from syntegra.academic.domain import YEARS

    return list(YEARS).index(_year_for(code).code)


def _year_for(code: str) -> Any:
    try:
        return year(code)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc


async def _school(session: AsyncSession, institution_id: uuid.UUID) -> Any:
    """The school, found only within the caller's tenant and scope (no reach across schools)."""
    return await academic.institution(session, institution_id)


def _history(row: AdmissionEnquiry, status: str, note: str | None = None) -> None:
    ctx = current_context()
    row.history = [
        *(row.history or []),
        {
            "at": utcnow().isoformat(timespec="seconds"),
            "status": status,
            "by": str(ctx.user_id) if ctx.user_id else None,
            "note": note,
        },
    ]


# --------------------------------------------------------------------------- sources


@dataclass(frozen=True, slots=True)
class SourceView:
    id: uuid.UUID
    name: str
    kind: str
    cost_minor: int
    active: bool
    demo: bool


def _sview(s: AdmissionSource) -> SourceView:
    return SourceView(s.id, s.name, s.kind, s.cost_minor, s.active, is_demo(s.source_system))


async def add_source(
    session: AsyncSession,
    institution_id: uuid.UUID,
    name: str,
    kind: str,
    cost_minor: int = 0,
    *,
    demo: bool = False,
) -> SourceView:
    inst = await _school(session, institution_id)
    n = _text(name, 80)
    if not n or len(n) < 2:
        raise ValidationFailed("give the source a name")
    if kind not in SOURCE_KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(SOURCE_KINDS)}")
    if cost_minor < 0:
        raise ValidationFailed("the cost is not negative")
    taken = await session.scalar(
        select(AdmissionSource.id).where(
            AdmissionSource.institution_id == inst.id, AdmissionSource.name == n
        )
    )
    if taken:
        raise Conflict(f"there is already a source called {n}")
    s = AdmissionSource(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        name=n,
        kind=kind,
        cost_minor=cost_minor,
        active=True,
        source_system=DEMO_SOURCE if demo else None,
    )
    session.add(s)
    await session.flush()
    return _sview(s)


async def update_source(
    session: AsyncSession, source_id: uuid.UUID, *, cost_minor: int | None, active: bool | None
) -> SourceView:
    s = await session.get(AdmissionSource, source_id)
    if s is None:
        raise NotFound("source not found")
    await _school(session, s.institution_id)
    if cost_minor is not None:
        if cost_minor < 0:
            raise ValidationFailed("the cost is not negative")
        s.cost_minor = cost_minor
    if active is not None:
        s.active = active
    await session.flush()
    return _sview(s)


async def sources(
    session: AsyncSession, institution_id: uuid.UUID, *, active_only: bool = False
) -> list[SourceView]:
    inst = await _school(session, institution_id)
    q = select(AdmissionSource).where(AdmissionSource.institution_id == inst.id)
    if active_only:
        q = q.where(AdmissionSource.active.is_(True))
    return [_sview(s) for s in (await session.execute(q.order_by(AdmissionSource.name))).scalars()]


# --------------------------------------------------------------------------- enquiries


@dataclass(frozen=True, slots=True)
class EnquiryIn:
    year_code: str
    child_given_name: str
    child_family_name: str
    guardian_name: str
    guardian_phone: str
    channel: str = "phone"
    session_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    child_date_of_birth: date | None = None
    child_sex: str | None = None
    guardian_email: str | None = None
    notes: str | None = None
    prospectus_requested: bool = False


@dataclass(frozen=True, slots=True)
class EnquiryView:
    id: uuid.UUID
    reference: str
    institution_id: uuid.UUID
    session_id: uuid.UUID | None
    year_code: str
    year_name: str
    channel: str
    source_id: uuid.UUID | None
    source_name: str | None
    status: str
    child_name: str
    child_given_name: str
    child_family_name: str
    child_date_of_birth: date | None
    child_sex: str | None
    guardian_name: str
    guardian_phone: str
    guardian_email: str | None
    notes: str | None
    follow_up_on: date | None
    follow_up_due: bool
    assigned_to: uuid.UUID | None
    prospectus_requested: bool
    prospectus_sent_on: date | None
    prospectus_method: str | None
    application_id: uuid.UUID | None
    closed_reason: str | None
    created_at: datetime
    demo: bool
    history: list[dict[str, Any]] = field(default_factory=list)


async def _eview(session: AsyncSession, e: AdmissionEnquiry) -> EnquiryView:
    src = await session.get(AdmissionSource, e.source_id) if e.source_id else None
    open_ = e.status not in ("applied", "closed")
    return EnquiryView(
        e.id,
        e.reference,
        e.institution_id,
        e.session_id,
        e.year_code,
        _year_for(e.year_code).name,
        e.channel,
        e.source_id,
        src.name if src else None,
        e.status,
        f"{e.child_given_name} {e.child_family_name}",
        e.child_given_name,
        e.child_family_name,
        e.child_date_of_birth,
        e.child_sex,
        e.guardian_name,
        e.guardian_phone,
        e.guardian_email,
        e.notes,
        e.follow_up_on,
        open_ and e.follow_up_on is not None and e.follow_up_on <= today(),
        e.assigned_to,
        e.prospectus_requested,
        e.prospectus_sent_on,
        e.prospectus_method,
        e.application_id,
        e.closed_reason,
        e.created_at,
        is_demo(e.source_system),
        list(e.history or []),
    )


async def _source_at(
    session: AsyncSession, inst: Any, source_id: uuid.UUID | None
) -> AdmissionSource | None:
    if source_id is None:
        return None
    s = await session.get(AdmissionSource, source_id)
    if s is None or s.institution_id != inst.id:
        raise ValidationFailed("that source is not one of this school's")
    return s


async def record_enquiry(
    session: AsyncSession,
    institution_id: uuid.UUID,
    data: EnquiryIn,
    *,
    demo: bool = False,
) -> EnquiryView:
    inst = await _school(session, institution_id)
    y = _year_for(data.year_code)
    if y.level not in await academic.institution_levels(session, inst.id):
        raise ValidationFailed(f"{inst.name} does not admit into {y.name}")
    if data.channel not in ENQUIRY_CHANNELS:
        raise ValidationFailed(f"the channel is one of {', '.join(ENQUIRY_CHANNELS)}")
    if data.session_id is not None:
        await academic.get_session(session, data.session_id)
    src = await _source_at(session, inst, data.source_id)
    given, family = lrn._names(data.child_given_name, data.child_family_name)
    guardian = " ".join(data.guardian_name.split())
    if len(guardian.split(" ")) < 2:
        raise ValidationFailed("give the parent or guardian's first name and surname")
    if data.child_date_of_birth and data.child_date_of_birth >= today():
        raise ValidationFailed("the date of birth is not in the past")
    sex = lrn._sex(data.child_sex).value if data.child_sex else None
    ctx = current_context()
    seq = await next_value(session, ctx.tenant_id, f"enq.{today().year}")
    e = AdmissionEnquiry(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        reference=f"ENQ-{today().year}-{seq:06d}",
        institution_id=inst.id,
        session_id=data.session_id,
        year_code=y.code,
        channel=data.channel,
        source_id=src.id if src else None,
        status="new",
        child_given_name=given,
        child_family_name=family,
        child_date_of_birth=data.child_date_of_birth,
        child_sex=sex,
        guardian_name=guardian[:200],
        guardian_phone=lrn._phone(data.guardian_phone),
        guardian_email=_email(data.guardian_email),
        notes=_text(data.notes, 1000),
        follow_up_on=lrn.add_working_days(today(), FOLLOW_UP_DAYS),
        prospectus_requested=data.prospectus_requested,
        history=[],
        source_system=DEMO_SOURCE if demo else None,
    )
    _history(e, "new", f"by {data.channel.replace('_', ' ')}")
    session.add(e)
    await session.flush()
    if data.channel == "website":
        await _auto_acknowledge(session, e)
    return await _eview(session, e)


async def _enquiry(session: AsyncSession, enquiry_id: uuid.UUID) -> AdmissionEnquiry:
    e = await session.get(AdmissionEnquiry, enquiry_id)
    if e is None:
        raise NotFound("enquiry not found")
    await _school(session, e.institution_id)
    return e


async def get_enquiry(session: AsyncSession, enquiry_id: uuid.UUID) -> EnquiryView:
    return await _eview(session, await _enquiry(session, enquiry_id))


async def enquiries(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    status: str | None = "open",
    text: str | None = None,
    limit: int = 200,
) -> list[EnquiryView]:
    inst = await _school(session, institution_id)
    q = select(AdmissionEnquiry).where(AdmissionEnquiry.institution_id == inst.id)
    if status == "open":
        q = q.where(AdmissionEnquiry.status.not_in(("applied", "closed")))
    elif status:
        q = q.where(AdmissionEnquiry.status == status)
    t = (text or "").strip()
    if t:
        like = f"%{t[:60]}%"
        q = q.where(
            or_(
                AdmissionEnquiry.reference.like(like),
                AdmissionEnquiry.child_family_name.like(like),
                AdmissionEnquiry.child_given_name.like(like),
                AdmissionEnquiry.guardian_name.like(like),
            )
        )
    q = q.order_by(AdmissionEnquiry.created_at.desc()).limit(max(1, min(limit, 500)))
    return [await _eview(session, e) for e in (await session.execute(q)).scalars()]


async def update_enquiry(
    session: AsyncSession,
    enquiry_id: uuid.UUID,
    *,
    action: str,
    note: str | None = None,
    follow_up_on: date | None = None,
    assigned_to: uuid.UUID | None = None,
) -> EnquiryView:
    """``contacted`` (with the next follow-up), ``follow_up`` (reschedule), ``assign``,
    ``note``, ``close`` (with the reason the family went elsewhere) or ``reopen``."""
    e = await _enquiry(session, enquiry_id)
    text = _text(note, 500)
    if action != "reopen" and e.status in ("applied", "closed"):
        raise Conflict(f"this enquiry is {e.status}")
    if follow_up_on is not None and follow_up_on < today():
        raise ValidationFailed("the follow-up date is not in the past")
    if action == "contacted":
        if e.status == "new":
            e.status = "contacted"
        e.follow_up_on = follow_up_on
        _history(e, "contacted", text)
    elif action == "follow_up":
        if follow_up_on is None:
            raise ValidationFailed("give the follow-up date")
        e.follow_up_on = follow_up_on
        _history(e, e.status, f"follow up on {follow_up_on.isoformat()}")
    elif action == "assign":
        e.assigned_to = assigned_to
        _history(e, e.status, "assigned" if assigned_to else "unassigned")
    elif action == "note":
        if not text:
            raise ValidationFailed("write the note")
        e.notes = _text(f"{e.notes or ''}\n{text}", 1000)
        _history(e, e.status, text)
    elif action == "close":
        if not text:
            raise ValidationFailed("give the reason (chose another school, moved away, …)")
        e.status, e.closed_reason, e.follow_up_on = "closed", text[:255], None
        _history(e, "closed", text)
    elif action == "reopen":
        if e.status != "closed":
            raise Conflict("only a closed enquiry is reopened")
        e.status, e.closed_reason = "contacted", None
        e.follow_up_on = follow_up_on or lrn.add_working_days(today(), FOLLOW_UP_DAYS)
        _history(e, "contacted", text or "reopened")
    else:
        raise ValidationFailed("unknown action")
    await session.flush()
    return await _eview(session, e)


async def record_prospectus(
    session: AsyncSession, enquiry_id: uuid.UUID, method: str
) -> EnquiryView:
    """The prospectus went to the family (by email, by post or handed over)."""
    e = await _enquiry(session, enquiry_id)
    if method not in ("email", "post", "in_person"):
        raise ValidationFailed("the prospectus goes by email, post or in person")
    if method == "email" and not e.guardian_email:
        raise ValidationFailed("the family gave no email address")
    e.prospectus_requested = True
    e.prospectus_sent_on, e.prospectus_method = today(), method
    _history(e, e.status, f"prospectus sent ({method.replace('_', ' ')})")
    await session.flush()
    return await _eview(session, e)


@dataclass(frozen=True, slots=True)
class ConvertIn:
    session_id: uuid.UUID
    date_of_birth: date
    sex: str
    guardian_relationship: str
    other_names: str | None = None
    previous_school: str | None = None


async def convert_to_application(
    session: AsyncSession, enquiry_id: uuid.UUID, data: ConvertIn
) -> lrn.ApplicationView:
    """The family applies: the enquiry's details carry into the application (ADR-029)."""
    e = await _enquiry(session, enquiry_id)
    if e.status in ("applied", "closed"):
        raise Conflict(f"this enquiry is {e.status}")
    app = await lrn.submit_application(
        session,
        e.institution_id,
        lrn.ApplicationIn(
            session_id=data.session_id,
            year_code=e.year_code,
            given_name=e.child_given_name,
            family_name=e.child_family_name,
            date_of_birth=data.date_of_birth,
            sex=data.sex,
            guardian_name=e.guardian_name,
            guardian_phone=e.guardian_phone,
            guardian_relationship=data.guardian_relationship,
            other_names=data.other_names,
            guardian_email=e.guardian_email,
            previous_school=data.previous_school,
        ),
        channel="online" if e.channel == "website" else "school",
    )
    e.status, e.application_id, e.follow_up_on = "applied", app.id, None
    e.session_id = data.session_id
    _history(e, "applied", app.reference)
    await session.flush()
    return app


# --------------------------------------------------------------------------- events and visits


@dataclass(frozen=True, slots=True)
class EventIn:
    kind: str
    title: str
    starts_at: datetime  # naive UTC
    ends_at: datetime
    location: str
    capacity: int
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class EventView:
    id: uuid.UUID
    institution_id: uuid.UUID
    kind: str
    title: str
    starts_at: datetime
    ends_at: datetime
    location: str
    capacity: int
    booked: int  # people (party sizes) with a live booking
    attended: int
    status: str
    notes: str | None
    demo: bool


async def _evview(session: AsyncSession, ev: AdmissionEvent) -> EventView:
    rows = (
        await session.execute(
            select(AdmissionVisit.status, func.coalesce(func.sum(AdmissionVisit.party_size), 0))
            .where(AdmissionVisit.event_id == ev.id)
            .group_by(AdmissionVisit.status)
        )
    ).all()
    by = {s: int(n) for s, n in rows}
    return EventView(
        ev.id,
        ev.institution_id,
        ev.kind,
        ev.title,
        ev.starts_at,
        ev.ends_at,
        ev.location,
        ev.capacity,
        sum(by.get(s, 0) for s in LIVE_VISIT),
        by.get("attended", 0),
        ev.status,
        ev.notes,
        is_demo(ev.source_system),
    )


async def create_event(
    session: AsyncSession, institution_id: uuid.UUID, data: EventIn, *, demo: bool = False
) -> EventView:
    inst = await _school(session, institution_id)
    if data.kind not in EVENT_KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(EVENT_KINDS)}")
    title, loc = _text(data.title, 150), _text(data.location, 200)
    if not title or not loc:
        raise ValidationFailed("give the event a title and a place")
    if data.ends_at <= data.starts_at:
        raise ValidationFailed("the event ends after it starts")
    if data.ends_at - data.starts_at > timedelta(hours=12):
        raise ValidationFailed("an event lasts at most 12 hours")
    if not demo and data.starts_at < utcnow() - timedelta(minutes=5):
        raise ValidationFailed("the event starts in the future")
    if not 1 <= data.capacity <= 5000:
        raise ValidationFailed("capacity is 1-5000")
    ev = AdmissionEvent(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        kind=data.kind,
        title=title,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        location=loc,
        capacity=data.capacity,
        status="scheduled",
        notes=_text(data.notes, 1000),
        source_system=DEMO_SOURCE if demo else None,
    )
    session.add(ev)
    await session.flush()
    return await _evview(session, ev)


async def _event(session: AsyncSession, event_id: uuid.UUID) -> AdmissionEvent:
    ev = await session.get(AdmissionEvent, event_id)
    if ev is None:
        raise NotFound("event not found")
    await _school(session, ev.institution_id)
    return ev


async def events(
    session: AsyncSession, institution_id: uuid.UUID, *, upcoming: bool = True
) -> list[EventView]:
    inst = await _school(session, institution_id)
    q = select(AdmissionEvent).where(AdmissionEvent.institution_id == inst.id)
    if upcoming:
        q = q.where(AdmissionEvent.ends_at >= utcnow()).order_by(AdmissionEvent.starts_at)
    else:
        q = q.order_by(AdmissionEvent.starts_at.desc()).limit(200)
    return [await _evview(session, ev) for ev in (await session.execute(q)).scalars()]


async def set_event_status(
    session: AsyncSession, event_id: uuid.UUID, status: str, note: str | None = None
) -> EventView:
    ev = await _event(session, event_id)
    if status not in ("held", "cancelled"):
        raise ValidationFailed("an event is marked held or cancelled")
    if ev.status != "scheduled":
        raise Conflict(f"this event is already {ev.status}")
    if status == "cancelled":
        if not _text(note, 255):
            raise ValidationFailed("give the reason; families booked on are told by the school")
        for v in (
            await session.execute(
                select(AdmissionVisit).where(
                    AdmissionVisit.event_id == ev.id, AdmissionVisit.status == "booked"
                )
            )
        ).scalars():
            v.status, v.outcome = "cancelled", "event cancelled"
    ev.status = status
    if note:
        ev.notes = _text(f"{ev.notes or ''}\n{note}", 1000)
    await session.flush()
    return await _evview(session, ev)


@dataclass(frozen=True, slots=True)
class VisitIn:
    enquiry_id: uuid.UUID
    event_id: uuid.UUID | None = None
    kind: str = "event"  # event, tour or meeting
    scheduled_at: datetime | None = None  # for a tour or meeting (naive UTC)
    party_size: int = 1
    host_user_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class VisitView:
    id: uuid.UUID
    enquiry_id: uuid.UUID
    enquiry_reference: str
    family: str
    child_name: str
    event_id: uuid.UUID | None
    event_title: str | None
    kind: str
    scheduled_at: datetime
    party_size: int
    host_user_id: uuid.UUID | None
    status: str
    outcome: str | None
    demo: bool


async def _vview(session: AsyncSession, v: AdmissionVisit) -> VisitView:
    e = await session.get(AdmissionEnquiry, v.enquiry_id)
    ev = await session.get(AdmissionEvent, v.event_id) if v.event_id else None
    assert e is not None
    return VisitView(
        v.id,
        e.id,
        e.reference,
        e.guardian_name,
        f"{e.child_given_name} {e.child_family_name}",
        v.event_id,
        ev.title if ev else None,
        v.kind,
        v.scheduled_at,
        v.party_size,
        v.host_user_id,
        v.status,
        v.outcome,
        is_demo(v.source_system),
    )


async def book_visit(session: AsyncSession, data: VisitIn, *, demo: bool = False) -> VisitView:
    e = await _enquiry(session, data.enquiry_id)
    if e.status == "closed":
        raise Conflict("this enquiry is closed; reopen it first")
    if not 1 <= data.party_size <= 10:
        raise ValidationFailed("a party is 1-10 people")
    ev: AdmissionEvent | None = None
    if data.kind == "event":
        if data.event_id is None:
            raise ValidationFailed("choose the event")
        ev = await _event(session, data.event_id)
        if ev.institution_id != e.institution_id:
            raise ValidationFailed("that event is at another school")
        if ev.status != "scheduled":
            raise Conflict(f"this event is {ev.status}")
        if not demo and ev.ends_at < utcnow():
            raise Conflict("this event is over")
        again = await session.scalar(
            select(AdmissionVisit.id).where(
                AdmissionVisit.event_id == ev.id,
                AdmissionVisit.enquiry_id == e.id,
                AdmissionVisit.status.in_(LIVE_VISIT),
            )
        )
        if again:
            raise Conflict("this family is already booked on the event")
        view = await _evview(session, ev)
        if view.booked + data.party_size > ev.capacity:
            raise Conflict(
                f"the event is full ({view.booked} of {ev.capacity} booked)",
                next_action="Choose another date, or offer a private tour.",
            )
        when = ev.starts_at
    elif data.kind in ("tour", "meeting"):
        if data.scheduled_at is None:
            raise ValidationFailed("give the date and time of the visit")
        if not demo and data.scheduled_at < utcnow() - timedelta(minutes=5):
            raise ValidationFailed("the visit is in the future")
        when = data.scheduled_at
    else:
        raise ValidationFailed("a visit is an event booking, a tour or a meeting")
    v = AdmissionVisit(
        tenant_id=e.tenant_id,
        scope_node_id=e.scope_node_id,
        institution_id=e.institution_id,
        enquiry_id=e.id,
        event_id=ev.id if ev else None,
        kind=data.kind,
        scheduled_at=when,
        party_size=data.party_size,
        host_user_id=data.host_user_id,
        status="booked",
        source_system=DEMO_SOURCE if demo else None,
    )
    session.add(v)
    if e.status in ("new", "contacted"):
        e.status = "visit_booked"
    _history(e, e.status, f"{ev.title if ev else data.kind} on {when:%d %b %Y %H:%M} UTC")
    await session.flush()
    return await _vview(session, v)


async def mark_visit(
    session: AsyncSession, visit_id: uuid.UUID, status: str, outcome: str | None = None
) -> VisitView:
    v = await session.get(AdmissionVisit, visit_id)
    if v is None:
        raise NotFound("visit not found")
    e = await _enquiry(session, v.enquiry_id)
    if status not in ("attended", "no_show", "cancelled"):
        raise ValidationFailed("a visit is marked attended, no show or cancelled")
    if v.status != "booked":
        raise Conflict(f"this visit is already {v.status.replace('_', ' ')}")
    if status != "cancelled" and v.scheduled_at > utcnow() + timedelta(hours=12):
        raise Conflict("a visit is marked on the day")
    v.status, v.outcome = status, _text(outcome, 500)
    if status == "attended" and e.status in ("new", "contacted", "visit_booked"):
        e.status = "visited"
    _history(e, e.status, f"visit {status.replace('_', ' ')}")
    await session.flush()
    return await _vview(session, v)


async def visits(
    session: AsyncSession,
    *,
    event_id: uuid.UUID | None = None,
    enquiry_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
) -> list[VisitView]:
    q = select(AdmissionVisit)
    if event_id:
        await _event(session, event_id)
        q = q.where(AdmissionVisit.event_id == event_id)
    elif enquiry_id:
        await _enquiry(session, enquiry_id)
        q = q.where(AdmissionVisit.enquiry_id == enquiry_id)
    elif institution_id:
        inst = await _school(session, institution_id)
        q = q.where(
            AdmissionVisit.institution_id == inst.id,
            AdmissionVisit.event_id.is_(None),
            AdmissionVisit.scheduled_at >= utcnow() - timedelta(days=1),
        )
    else:
        raise ValidationFailed("say which event, enquiry or school")
    q = q.order_by(AdmissionVisit.scheduled_at)
    return [await _vview(session, v) for v in (await session.execute(q)).scalars()]


# --------------------------------------------------------------------------- interviews


@dataclass(frozen=True, slots=True)
class InterviewView:
    id: uuid.UUID
    application_id: uuid.UUID
    application_reference: str
    applicant_name: str
    kind: str
    scheduled_at: datetime
    location: str
    interviewer_user_id: uuid.UUID | None
    status: str
    score: Any
    outcome: str | None
    demo: bool


async def _iview(session: AsyncSession, i: AdmissionInterview) -> InterviewView:
    a = await session.get(AdmissionApplication, i.application_id)
    assert a is not None
    return InterviewView(
        i.id,
        a.id,
        a.reference,
        f"{a.given_name} {a.family_name}",
        i.kind,
        i.scheduled_at,
        i.location,
        i.interviewer_user_id,
        i.status,
        i.score,
        i.outcome,
        is_demo(i.source_system),
    )


async def _application(session: AsyncSession, application_id: uuid.UUID) -> AdmissionApplication:
    a = await session.get(AdmissionApplication, application_id)
    if a is None:
        raise NotFound("application not found")
    await _school(session, a.institution_id)
    return a


async def schedule_interview(
    session: AsyncSession,
    application_id: uuid.UUID,
    *,
    kind: str,
    scheduled_at: datetime,
    location: str,
    interviewer_user_id: uuid.UUID | None,
    demo: bool = False,
) -> InterviewView:
    a = await _application(session, application_id)
    if a.status not in ("submitted", "under_review", "assessment", "waitlisted"):
        raise Conflict(f"this application is {a.status.replace('_', ' ')}; it is not interviewed")
    from syntegra.learners.portal_apply import require_photo  # ADR-064

    await require_photo(session, a)
    if kind not in INTERVIEW_KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(INTERVIEW_KINDS)}")
    loc = _text(location, 200)
    if not loc:
        raise ValidationFailed("say where the interview is")
    if not demo and scheduled_at < utcnow() - timedelta(minutes=5):
        raise ValidationFailed("the interview is in the future")
    i = AdmissionInterview(
        tenant_id=a.tenant_id,
        scope_node_id=a.scope_node_id,
        institution_id=a.institution_id,
        application_id=a.id,
        kind=kind,
        scheduled_at=scheduled_at,
        location=loc,
        interviewer_user_id=interviewer_user_id,
        status="scheduled",
        source_system=DEMO_SOURCE if demo else None,
    )
    session.add(i)
    if a.status in ("submitted", "under_review"):
        a.status = "assessment"
        lrn._log(a, "assessment", f"{kind} on {scheduled_at:%d %b %Y %H:%M} UTC")
    await session.flush()
    return await _iview(session, i)


async def record_interview(
    session: AsyncSession,
    interview_id: uuid.UUID,
    *,
    status: str,
    score: Any = None,
    outcome: str | None = None,
) -> InterviewView:
    """The interview's outcome. A completed interview's score becomes the application's
    assessment score (the mean when there are several), which the waiting list uses."""
    i = await session.get(AdmissionInterview, interview_id)
    if i is None:
        raise NotFound("interview not found")
    a = await _application(session, i.application_id)
    if i.status != "scheduled":
        raise Conflict(f"this interview is already {i.status.replace('_', ' ')}")
    if status not in ("completed", "no_show", "cancelled"):
        raise ValidationFailed("an interview is completed, no show or cancelled")
    text = _text(outcome, 500)
    if status == "completed":
        if score is None:
            raise ValidationFailed("give the score (0-100)")
        try:
            s = Decimal(str(score)).quantize(Decimal("0.01"))
        except Exception as exc:
            raise ValidationFailed("the score is a number") from exc
        if not Decimal(0) <= s <= Decimal(100):
            raise ValidationFailed("the score is 0-100")
        i.score = s
    i.status, i.outcome = status, text
    await session.flush()
    if status == "completed":
        scores = [
            Decimal(x)
            for x in (
                await session.execute(
                    select(AdmissionInterview.score).where(
                        AdmissionInterview.application_id == a.id,
                        AdmissionInterview.status == "completed",
                    )
                )
            ).scalars()
            if x is not None
        ]
        mean = sum(scores, Decimal(0)) / Decimal(len(scores))
        a.assessment_score = mean.quantize(Decimal("0.01"))
        if text:
            a.assessment_note = text
        lrn._log(a, a.status, f"{i.kind} completed: {i.score}")
        await session.flush()
    return await _iview(session, i)


async def interviews(
    session: AsyncSession,
    *,
    institution_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
) -> list[InterviewView]:
    q = select(AdmissionInterview)
    if application_id:
        await _application(session, application_id)
        q = q.where(AdmissionInterview.application_id == application_id)
    elif institution_id:
        inst = await _school(session, institution_id)
        q = q.where(
            AdmissionInterview.institution_id == inst.id,
            AdmissionInterview.scheduled_at >= utcnow() - timedelta(days=1),
        )
    else:
        raise ValidationFailed("say which school or application")
    q = q.order_by(AdmissionInterview.scheduled_at)
    return [await _iview(session, i) for i in (await session.execute(q)).scalars()]


# --------------------------------------------------------------------------- places


async def set_places(
    session: AsyncSession,
    institution_id: uuid.UUID,
    session_id: uuid.UUID,
    year_code: str,
    places: int,
) -> None:
    inst = await _school(session, institution_id)
    await academic.get_session(session, session_id)
    y = _year_for(year_code)
    if y.level not in await academic.institution_levels(session, inst.id):
        raise ValidationFailed(f"{inst.name} does not admit into {y.name}")
    if not 0 <= places <= 5000:
        raise ValidationFailed("places are 0-5000")
    row = await session.scalar(
        select(AdmissionPlace).where(
            AdmissionPlace.institution_id == inst.id,
            AdmissionPlace.session_id == session_id,
            AdmissionPlace.year_code == y.code,
        )
    )
    if row is None:
        session.add(
            AdmissionPlace(
                tenant_id=inst.tenant_id,
                scope_node_id=inst.scope_node_id,
                institution_id=inst.id,
                session_id=session_id,
                year_code=y.code,
                places=places,
            )
        )
    else:
        row.places = places
    await session.flush()


async def _committed(
    session: AsyncSession, institution_id: uuid.UUID, session_id: uuid.UUID, year_code: str
) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(AdmissionApplication)
            .where(
                AdmissionApplication.institution_id == institution_id,
                AdmissionApplication.session_id == session_id,
                AdmissionApplication.year_code == year_code,
                AdmissionApplication.status.in_(COMMITTED),
            )
        )
        or 0
    )


async def free_places(
    session: AsyncSession, institution_id: uuid.UUID, session_id: uuid.UUID, year_code: str
) -> int | None:
    """Places not yet offered, accepted or enrolled; None when the school set no limit."""
    row = await session.scalar(
        select(AdmissionPlace.places).where(
            AdmissionPlace.institution_id == institution_id,
            AdmissionPlace.session_id == session_id,
            AdmissionPlace.year_code == year_code,
        )
    )
    if row is None:
        return None
    return max(0, int(row) - await _committed(session, institution_id, session_id, year_code))


async def check_place_free(session: AsyncSession, a: AdmissionApplication) -> None:
    """Called before an offer (ADR-062): refuse once every place is committed."""
    free = await free_places(session, a.institution_id, a.session_id, a.year_code)
    if free is not None and free <= 0:
        raise Conflict(
            f"every place in {_year_for(a.year_code).name} is offered or taken",
            next_action="Put the applicant on the waiting list, or raise the number of places.",
        )


@dataclass(frozen=True, slots=True)
class PlanningLine:
    year_code: str
    year_name: str
    places: int | None
    applications: int  # live, not yet decided
    waitlisted: int
    offered: int
    accepted: int
    enrolled: int
    free: int | None


async def planning(
    session: AsyncSession, institution_id: uuid.UUID, session_id: uuid.UUID
) -> list[PlanningLine]:
    """The pupil planning list: for each year group, places against what is committed."""
    inst = await _school(session, institution_id)
    await academic.get_session(session, session_id)
    places = {
        r.year_code: r.places
        for r in (
            await session.execute(
                select(AdmissionPlace).where(
                    AdmissionPlace.institution_id == inst.id,
                    AdmissionPlace.session_id == session_id,
                )
            )
        ).scalars()
    }
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for y, st, n in (
        await session.execute(
            select(AdmissionApplication.year_code, AdmissionApplication.status, func.count())
            .where(
                AdmissionApplication.institution_id == inst.id,
                AdmissionApplication.session_id == session_id,
            )
            .group_by(AdmissionApplication.year_code, AdmissionApplication.status)
        )
    ).all():
        counts[y][st] += int(n)
    out: list[PlanningLine] = []
    for code in sorted(set(places) | set(counts), key=_year_rank):
        c = counts[code]
        p = places.get(code)
        committed = sum(c[s] for s in COMMITTED)
        out.append(
            PlanningLine(
                code,
                _year_for(code).name,
                p,
                sum(c[s] for s in lrn.UNDECIDED),
                c["waitlisted"],
                c["offered"],
                c["accepted"],
                c["enrolled"],
                None if p is None else max(0, p - committed),
            )
        )
    return out


# --------------------------------------------------------------------------- waiting list


@dataclass(frozen=True, slots=True)
class CriterionView:
    id: uuid.UUID
    code: str
    label: str
    points: int
    active: bool


async def set_criterion(
    session: AsyncSession, institution_id: uuid.UUID, code: str, label: str, points: int
) -> CriterionView:
    inst = await _school(session, institution_id)
    c_code = code.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,19}", c_code):
        raise ValidationFailed("the code is 2-20 lower-case letters, digits or _")
    lab = _text(label, 120)
    if not lab:
        raise ValidationFailed("describe the criterion")
    if not 0 <= points <= 100:
        raise ValidationFailed("points are 0-100")
    row = await session.scalar(
        select(AdmissionCriterion).where(
            AdmissionCriterion.institution_id == inst.id, AdmissionCriterion.code == c_code
        )
    )
    if row is None:
        row = AdmissionCriterion(
            tenant_id=inst.tenant_id,
            scope_node_id=inst.scope_node_id,
            institution_id=inst.id,
            code=c_code,
            label=lab,
            points=points,
            active=True,
        )
        session.add(row)
    else:
        row.label, row.points, row.active = lab, points, True
    await session.flush()
    return CriterionView(row.id, row.code, row.label, row.points, row.active)


async def retire_criterion(session: AsyncSession, criterion_id: uuid.UUID) -> None:
    c = await session.get(AdmissionCriterion, criterion_id)
    if c is None:
        raise NotFound("criterion not found")
    await _school(session, c.institution_id)
    c.active = False
    await session.flush()


async def criteria(session: AsyncSession, institution_id: uuid.UUID) -> list[CriterionView]:
    inst = await _school(session, institution_id)
    rows = (
        await session.execute(
            select(AdmissionCriterion)
            .where(AdmissionCriterion.institution_id == inst.id)
            .order_by(AdmissionCriterion.points.desc(), AdmissionCriterion.code)
        )
    ).scalars()
    return [CriterionView(c.id, c.code, c.label, c.points, c.active) for c in rows]


async def meet_criterion(
    session: AsyncSession,
    application_id: uuid.UUID,
    criterion_id: uuid.UUID,
    evidence: str | None,
    *,
    met: bool = True,
) -> None:
    a = await _application(session, application_id)
    c = await session.get(AdmissionCriterion, criterion_id)
    if c is None or c.institution_id != a.institution_id:
        raise NotFound("criterion not found")
    row = await session.scalar(
        select(AdmissionApplicationCriterion).where(
            AdmissionApplicationCriterion.application_id == a.id,
            AdmissionApplicationCriterion.criterion_id == c.id,
        )
    )
    if met:
        ev = _text(evidence, 255)
        if not ev:
            raise ValidationFailed("say what evidence was seen")
        if not c.active:
            raise Conflict("this criterion is retired")
        if row is None:
            session.add(
                AdmissionApplicationCriterion(
                    tenant_id=a.tenant_id,
                    scope_node_id=a.scope_node_id,
                    application_id=a.id,
                    criterion_id=c.id,
                    evidence=ev,
                )
            )
        else:
            row.evidence = ev
        lrn._log(a, a.status, f"meets {c.label}")
    elif row is not None:
        await session.delete(row)
        lrn._log(a, a.status, f"no longer meets {c.label}")
    await session.flush()


@dataclass(frozen=True, slots=True)
class WaitingLine:
    rank: int
    application_id: uuid.UUID
    reference: str
    applicant_name: str
    year_code: str
    points: Decimal
    criteria: list[str]
    assessment_score: Any
    applied_on: date
    status: str


def _points(a: AdmissionApplication, crit_points: int) -> Decimal:
    score = Decimal(a.assessment_score or 0) * WAITLIST_SCORE_WEIGHT
    return (Decimal(crit_points) + score).quantize(Decimal("0.01"))


async def waiting_list(
    session: AsyncSession,
    institution_id: uuid.UUID,
    session_id: uuid.UUID,
    year_code: str | None = None,
) -> list[WaitingLine]:
    """Waitlisted applicants ranked by points, then by who applied first."""
    inst = await _school(session, institution_id)
    q = select(AdmissionApplication).where(
        AdmissionApplication.institution_id == inst.id,
        AdmissionApplication.session_id == session_id,
        AdmissionApplication.status == "waitlisted",
    )
    if year_code:
        q = q.where(AdmissionApplication.year_code == _year_for(year_code).code)
    apps = list((await session.execute(q)).scalars())
    met: dict[uuid.UUID, list[tuple[str, int]]] = defaultdict(list)
    if apps:
        for app_id, label, pts in (
            await session.execute(
                select(
                    AdmissionApplicationCriterion.application_id,
                    AdmissionCriterion.label,
                    AdmissionCriterion.points,
                )
                .join(
                    AdmissionCriterion,
                    AdmissionCriterion.id == AdmissionApplicationCriterion.criterion_id,
                )
                .where(
                    AdmissionApplicationCriterion.application_id.in_([a.id for a in apps]),
                    AdmissionCriterion.active.is_(True),
                )
            )
        ).all():
            met[app_id].append((label, int(pts)))
    ranked = sorted(
        apps,
        key=lambda a: (-_points(a, sum(p for _, p in met[a.id])), a.created_at, a.reference),
    )
    return [
        WaitingLine(
            i + 1,
            a.id,
            a.reference,
            f"{a.given_name} {a.family_name}",
            a.year_code,
            _points(a, sum(p for _, p in met[a.id])),
            [label for label, _ in met[a.id]],
            a.assessment_score,
            a.created_at.date(),
            a.status,
        )
        for i, a in enumerate(ranked)
    ]


async def offer_next(
    session: AsyncSession,
    institution_id: uuid.UUID,
    session_id: uuid.UUID,
    year_code: str,
    *,
    offer_days: int = lrn.OFFER_DAYS,
) -> lrn.ApplicationView:
    """Offer the free place to the top of the waiting list (the head's decision, ADR-062)."""
    line = await waiting_list(session, institution_id, session_id, year_code)
    if not line:
        raise Conflict("nobody is waiting for this year group")
    return await lrn.move_application(
        session,
        line[0].application_id,
        "offer",
        note=f"from the waiting list (rank 1, {line[0].points} points)",
        offer_days=offer_days,
    )


# --------------------------------------------------------------------------- letters

MERGE_FIELDS: dict[str, str] = {
    "child_first_name": "The child's first name",
    "child_name": "The child's full name",
    "guardian_name": "The parent or guardian's name",
    "school_name": "The school's name",
    "year_name": "The year group applied for",
    "reference": "The enquiry or application reference",
    "event_title": "The event booked (invitations)",
    "event_date": "The event's date",
    "event_time": "The event's start time",
    "event_location": "Where the event is",
    "interview_date": "The interview's date",
    "interview_time": "The interview's time",
    "interview_location": "Where the interview is",
    "offer_expires_on": "The last day to accept an offer",
    "today": "Today's date",
}
_FIELD = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
_ANY_BRACES = re.compile(r"\{\{|\}\}")
LAGOS = timedelta(hours=1)  # West Africa Time for letters (no daylight saving)


def check_template(subject: str, body: str) -> None:
    for text in (subject, body):
        names = _FIELD.findall(text)
        unknown = sorted({n for n in names if n not in MERGE_FIELDS})
        if unknown:
            raise ValidationFailed(
                f"unknown merge field {', '.join(unknown)}",
                next_action="Use only the fields listed beside the editor.",
            )
        if len(_ANY_BRACES.findall(text)) != 2 * len(names):
            raise ValidationFailed("a merge field is written {{name}}; check the braces")


def render(text: str, values: dict[str, str]) -> str:
    """Substitute merge fields. Plain text: nothing in a template or a value is evaluated."""
    return _FIELD.sub(lambda m: values.get(m.group(1), ""), text)


@dataclass(frozen=True, slots=True)
class TemplateView:
    id: uuid.UUID
    kind: str
    name: str
    subject: str
    body: str
    active: bool


def _tview(t: AdmissionTemplate) -> TemplateView:
    return TemplateView(t.id, t.kind, t.name, t.subject, t.body, t.active)


async def save_template(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    kind: str,
    name: str,
    subject: str,
    body: str,
    template_id: uuid.UUID | None = None,
    active: bool = True,
) -> TemplateView:
    inst = await _school(session, institution_id)
    if kind not in TEMPLATE_KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(TEMPLATE_KINDS)}")
    n, subj = _text(name, 80), _text(subject, 200)
    text = (body or "").replace("\r\n", "\n").strip()
    if not n or not subj or not text:
        raise ValidationFailed("give the template a name, a subject and a body")
    if len(text) > 8000:
        raise ValidationFailed("the body is at most 8,000 characters")
    check_template(subj, text)
    existing: AdmissionTemplate | None = None
    if template_id:
        existing = await session.get(AdmissionTemplate, template_id)
        if existing is None or existing.institution_id != inst.id:
            raise NotFound("template not found")
    q = select(AdmissionTemplate.id).where(
        AdmissionTemplate.institution_id == inst.id, AdmissionTemplate.name == n
    )
    if existing is not None:
        q = q.where(AdmissionTemplate.id != existing.id)
    if await session.scalar(q):
        raise Conflict(f"there is already a template called {n}")
    if existing is None:
        t = AdmissionTemplate(
            tenant_id=inst.tenant_id, scope_node_id=inst.scope_node_id, institution_id=inst.id
        )
        session.add(t)
    else:
        t = existing
    t.kind, t.name, t.subject, t.body, t.active = kind, n, subj, text, active
    await session.flush()
    return _tview(t)


async def templates(session: AsyncSession, institution_id: uuid.UUID) -> list[TemplateView]:
    inst = await _school(session, institution_id)
    rows = (
        await session.execute(
            select(AdmissionTemplate)
            .where(AdmissionTemplate.institution_id == inst.id)
            .order_by(AdmissionTemplate.kind, AdmissionTemplate.name)
        )
    ).scalars()
    return [_tview(t) for t in rows]


def _when(d: datetime) -> tuple[str, str]:
    local = d + LAGOS
    return local.strftime("%A %d %B %Y").replace(" 0", " "), local.strftime("%H:%M")


async def _values(
    session: AsyncSession,
    inst: Any,
    e: AdmissionEnquiry | None,
    a: AdmissionApplication | None,
) -> dict[str, str]:
    v: dict[str, str] = {
        "school_name": inst.name,
        "today": today().strftime("%d %B %Y").lstrip("0"),
    }
    if a is not None:
        v |= {
            "child_first_name": a.given_name,
            "child_name": f"{a.given_name} {a.family_name}",
            "guardian_name": a.guardian_name,
            "year_name": _year_for(a.year_code).name,
            "reference": a.reference,
            "offer_expires_on": a.offer_expires_on.strftime("%d %B %Y").lstrip("0")
            if a.offer_expires_on
            else "",
        }
        i = await session.scalar(
            select(AdmissionInterview)
            .where(
                AdmissionInterview.application_id == a.id,
                AdmissionInterview.status == "scheduled",
            )
            .order_by(AdmissionInterview.scheduled_at)
            .limit(1)
        )
        if i is not None:
            d, t = _when(i.scheduled_at)
            v |= {"interview_date": d, "interview_time": t, "interview_location": i.location}
    elif e is not None:
        v |= {
            "child_first_name": e.child_given_name,
            "child_name": f"{e.child_given_name} {e.child_family_name}",
            "guardian_name": e.guardian_name,
            "year_name": _year_for(e.year_code).name,
            "reference": e.reference,
        }
    if e is not None:
        visit = await session.scalar(
            select(AdmissionVisit)
            .where(AdmissionVisit.enquiry_id == e.id, AdmissionVisit.status == "booked")
            .order_by(AdmissionVisit.scheduled_at)
            .limit(1)
        )
        if visit is not None:
            ev = await session.get(AdmissionEvent, visit.event_id) if visit.event_id else None
            d, t = _when(visit.scheduled_at)
            v |= {
                "event_title": ev.title if ev else f"a {visit.kind} of the school",
                "event_date": d,
                "event_time": t,
                "event_location": ev.location if ev else inst.name,
            }
    return v


@dataclass(frozen=True, slots=True)
class LetterView:
    id: uuid.UUID
    template_name: str
    channel: str
    to_address: str | None
    subject: str
    body: str
    sent_at: datetime
    queued: bool


async def send_letter(
    session: AsyncSession,
    template_id: uuid.UUID,
    *,
    channel: str,
    enquiry_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
) -> LetterView:
    """Render the template for one family and send it by email (through the outbox) or keep it
    for printing. The letter is kept exactly as sent."""
    from syntegra.platform.email import queue_email

    if (enquiry_id is None) == (application_id is None):
        raise ValidationFailed("send a letter about one enquiry or one application")
    if channel not in ("email", "print"):
        raise ValidationFailed("a letter goes by email or is printed")
    t = await session.get(AdmissionTemplate, template_id)
    if t is None:
        raise NotFound("template not found")
    inst = await _school(session, t.institution_id)
    if not t.active:
        raise Conflict("this template is retired")
    e = await _enquiry(session, enquiry_id) if enquiry_id else None
    a = await _application(session, application_id) if application_id else None
    if a is not None and e is None:
        e = await session.scalar(
            select(AdmissionEnquiry).where(AdmissionEnquiry.application_id == a.id)
        )
    owner = a.institution_id if a is not None else e.institution_id if e else None
    if owner != inst.id:
        raise ValidationFailed("that template belongs to another school")
    to = (a.guardian_email if a is not None else e.guardian_email if e else None) or None
    if channel == "email" and not to:
        raise ValidationFailed("the family gave no email address; print the letter instead")
    values = await _values(session, inst, e, a)
    subject, body = render(t.subject, values)[:200], render(t.body, values)
    letter = AdmissionLetter(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        template_id=t.id,
        enquiry_id=e.id if e and a is None else (e.id if e else None),
        application_id=a.id if a else None,
        channel=channel,
        to_address=to if channel == "email" else None,
        subject=subject,
        body=body,
    )
    session.add(letter)
    await session.flush()
    if channel == "email" and to:
        queue_email(
            session,
            tenant_id=inst.tenant_id,
            purpose="admission-letter",
            to=to,
            subject=subject,
            body=body,
            ref=str(letter.id),
        )
    if e is not None:
        _history(e, e.status, f"{t.name} ({'emailed' if channel == 'email' else 'printed'})")
    if a is not None:
        lrn._log(a, a.status, f"{t.name} ({'emailed' if channel == 'email' else 'printed'})")
    await session.flush()
    return LetterView(
        letter.id,
        t.name,
        channel,
        letter.to_address,
        subject,
        body,
        letter.sent_at,
        channel == "email",
    )


async def letters(
    session: AsyncSession,
    *,
    enquiry_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
) -> list[LetterView]:
    q = select(AdmissionLetter, AdmissionTemplate.name).join(
        AdmissionTemplate, AdmissionTemplate.id == AdmissionLetter.template_id
    )
    if enquiry_id:
        await _enquiry(session, enquiry_id)
        q = q.where(AdmissionLetter.enquiry_id == enquiry_id)
    elif application_id:
        await _application(session, application_id)
        q = q.where(AdmissionLetter.application_id == application_id)
    else:
        raise ValidationFailed("say which enquiry or application")
    rows = (await session.execute(q.order_by(AdmissionLetter.sent_at))).all()
    return [
        LetterView(
            x.id, name, x.channel, x.to_address, x.subject, x.body, x.sent_at, x.channel == "email"
        )
        for x, name in rows
    ]


async def _auto_acknowledge(session: AsyncSession, e: AdmissionEnquiry) -> None:
    """A website enquiry with an email address gets the school's acknowledgement at once."""
    if not e.guardian_email:
        return
    t = await session.scalar(
        select(AdmissionTemplate)
        .where(
            AdmissionTemplate.institution_id == e.institution_id,
            AdmissionTemplate.kind == "acknowledgement",
            AdmissionTemplate.active.is_(True),
        )
        .order_by(AdmissionTemplate.name)
        .limit(1)
    )
    if t is not None:
        await send_letter(session, t.id, channel="email", enquiry_id=e.id)


# --------------------------------------------------------------------------- reports

STAGES = ("enquiries", "visited", "applied", "offered", "accepted", "enrolled")


@dataclass(frozen=True, slots=True)
class Funnel:
    counts: dict[str, int]
    ratios: dict[str, float | None]  # each stage as a share of enquiries
    conversion: float | None  # enrolled over enquiries


def _funnel(counts: dict[str, int]) -> Funnel:
    # Each stage as a share of enquiries: a family may apply without visiting, so a ratio to
    # the stage before could pass 100% and mislead.
    total = counts["enquiries"]
    ratios: dict[str, float | None] = {
        k: (round(counts[k] / total, 3) if total else None) for k in STAGES[1:]
    }
    conv = round(counts["enrolled"] / total, 3) if total else None
    return Funnel(counts, ratios, conv)


async def _enquiry_rows(
    session: AsyncSession, inst_id: uuid.UUID, start: date, end: date
) -> list[tuple[AdmissionEnquiry, str | None]]:
    rows = (
        await session.execute(
            select(AdmissionEnquiry, AdmissionApplication.status)
            .outerjoin(
                AdmissionApplication,
                AdmissionApplication.id == AdmissionEnquiry.application_id,
            )
            .where(
                AdmissionEnquiry.institution_id == inst_id,
                AdmissionEnquiry.created_at >= datetime.combine(start, time.min),
                AdmissionEnquiry.created_at < datetime.combine(end + timedelta(days=1), time.min),
            )
        )
    ).all()
    return [(e, st) for e, st in rows]


async def _visited(session: AsyncSession, enquiry_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    if not enquiry_ids:
        return set()
    return set(
        (
            await session.execute(
                select(AdmissionVisit.enquiry_id).where(
                    AdmissionVisit.enquiry_id.in_(list(enquiry_ids)),
                    AdmissionVisit.status == "attended",
                )
            )
        ).scalars()
    )


def _stage_counts(
    rows: Iterable[tuple[AdmissionEnquiry, str | None]], visited: set[uuid.UUID]
) -> dict[str, int]:
    c = dict.fromkeys(STAGES, 0)
    for e, st in rows:
        c["enquiries"] += 1
        c["visited"] += e.id in visited
        c["applied"] += e.application_id is not None
        c["offered"] += st in EVER_OFFERED
        c["accepted"] += st in ("accepted", "enrolled")
        c["enrolled"] += st == "enrolled"
    return c


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    e = end or today()
    s = start if start is not None else e.replace(month=1, day=1)
    if s > e:
        raise ValidationFailed("the period starts before it ends")
    if (e - s).days > 3 * 366:
        raise ValidationFailed("a report covers at most three years")
    return s, e


async def funnel(
    session: AsyncSession,
    institution_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
    *,
    year_code: str | None = None,
) -> Funnel:
    """Enquiries made in the period and how far each has gone."""
    inst = await _school(session, institution_id)
    s, e = _period(start, end)
    rows = await _enquiry_rows(session, inst.id, s, e)
    if year_code:
        rows = [r for r in rows if r[0].year_code == _year_for(year_code).code]
    return _funnel(_stage_counts(rows, await _visited(session, [r[0].id for r in rows])))


@dataclass(frozen=True, slots=True)
class SourceLine:
    source_id: uuid.UUID | None
    name: str
    kind: str | None
    enquiries: int
    visited: int
    applied: int
    enrolled: int
    conversion: float | None
    cost_minor: int
    cost_per_enrolment_minor: int | None


async def marketing(
    session: AsyncSession,
    institution_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
) -> list[SourceLine]:
    """Each source's enquiries and the places they filled, and the cost of each enrolment."""
    inst = await _school(session, institution_id)
    s, e = _period(start, end)
    rows = await _enquiry_rows(session, inst.id, s, e)
    visited = await _visited(session, [r[0].id for r in rows])
    by: dict[uuid.UUID | None, list[tuple[AdmissionEnquiry, str | None]]] = defaultdict(list)
    for r in rows:
        by[r[0].source_id].append(r)
    srcs = {
        x.id: x
        for x in (
            await session.execute(
                select(AdmissionSource).where(AdmissionSource.institution_id == inst.id)
            )
        ).scalars()
    }
    out: list[SourceLine] = []
    for sid in set(by) | set(srcs):
        c = _stage_counts(by.get(sid, []), visited)
        src = srcs.get(sid) if sid else None
        cost = src.cost_minor if src else 0
        out.append(
            SourceLine(
                sid,
                src.name if src else "Not recorded",
                src.kind if src else None,
                c["enquiries"],
                c["visited"],
                c["applied"],
                c["enrolled"],
                round(c["enrolled"] / c["enquiries"], 3) if c["enquiries"] else None,
                cost,
                cost // c["enrolled"] if c["enrolled"] and cost else None,
            )
        )
    return sorted(out, key=lambda x: (-x.enquiries, x.name))


@dataclass(frozen=True, slots=True)
class MonthLine:
    month: str  # 2026-11
    enquiries: int
    applications: int
    enrolments: int


@dataclass(frozen=True, slots=True)
class Dashboard:
    institution_id: uuid.UUID
    period_start: date
    period_end: date
    funnel: Funnel
    open_enquiries: int
    follow_ups_due: int
    prospectus_to_send: int
    undecided_applications: int
    overdue_decisions: int
    waitlisted: int
    offers_awaiting_reply: int
    offers_expiring_soon: int  # within 3 days
    trend: list[MonthLine]
    sources: list[SourceLine]
    upcoming_events: list[EventView]
    interviews_next_7_days: int
    planning: list[PlanningLine]
    places_free_with_waiting_list: list[str]
    demo: bool


def _months_back(n: int) -> list[str]:
    d = today().replace(day=1)
    out = []
    for _ in range(n):
        out.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    return list(reversed(out))


async def dashboard(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
    start: date | None = None,
    end: date | None = None,
) -> Dashboard:
    """The admissions dashboard for leaders and the admissions office."""
    inst = await _school(session, institution_id)
    s, e = _period(start, end)
    f = await funnel(session, inst.id, s, e)
    st = Counter(
        dict(
            (
                await session.execute(
                    select(AdmissionEnquiry.status, func.count())
                    .where(AdmissionEnquiry.institution_id == inst.id)
                    .group_by(AdmissionEnquiry.status)
                )
            ).all()
        )
    )
    open_enq = sum(n for k, n in st.items() if k not in ("applied", "closed"))
    due = int(
        await session.scalar(
            select(func.count())
            .select_from(AdmissionEnquiry)
            .where(
                AdmissionEnquiry.institution_id == inst.id,
                AdmissionEnquiry.status.not_in(("applied", "closed")),
                AdmissionEnquiry.follow_up_on <= today(),
            )
        )
        or 0
    )
    prospectus = int(
        await session.scalar(
            select(func.count())
            .select_from(AdmissionEnquiry)
            .where(
                AdmissionEnquiry.institution_id == inst.id,
                AdmissionEnquiry.prospectus_requested.is_(True),
                AdmissionEnquiry.prospectus_sent_on.is_(None),
                AdmissionEnquiry.status != "closed",
            )
        )
        or 0
    )
    apps = list(
        (
            await session.execute(
                select(AdmissionApplication).where(
                    AdmissionApplication.institution_id == inst.id,
                    AdmissionApplication.status.in_(lrn.OPEN),
                )
            )
        ).scalars()
    )
    undecided = [a for a in apps if a.status in lrn.UNDECIDED]
    offered = [a for a in apps if a.status == "offered"]
    soon = today() + timedelta(days=3)
    # Trend over twelve months: enquiries, applications and enrolments by month.
    months = _months_back(12)
    first = datetime.strptime(months[0] + "-01", "%Y-%m-%d")

    async def by_month(model: Any, col: Any, *where: Any) -> Counter[str]:
        rows = (await session.execute(select(col).where(*where, col >= first))).scalars()
        return Counter(d.strftime("%Y-%m") for d in rows if d is not None)

    enq_m = await by_month(
        AdmissionEnquiry, AdmissionEnquiry.created_at, AdmissionEnquiry.institution_id == inst.id
    )
    app_m = await by_month(
        AdmissionApplication,
        AdmissionApplication.created_at,
        AdmissionApplication.institution_id == inst.id,
    )
    from syntegra.learners.models import Enrolment

    enr_m = Counter(
        d.strftime("%Y-%m")
        for d in (
            await session.execute(
                select(Enrolment.valid_from).where(
                    Enrolment.institution_id == inst.id,
                    Enrolment.source == "admission",
                    Enrolment.valid_from >= first.date(),
                )
            )
        ).scalars()
    )
    upcoming = [
        v
        for v in await events(session, inst.id, upcoming=True)
        if v.starts_at <= utcnow() + timedelta(days=30) and v.status == "scheduled"
    ]
    week = int(
        await session.scalar(
            select(func.count())
            .select_from(AdmissionInterview)
            .where(
                AdmissionInterview.institution_id == inst.id,
                AdmissionInterview.status == "scheduled",
                AdmissionInterview.scheduled_at >= utcnow() - timedelta(hours=12),
                AdmissionInterview.scheduled_at < utcnow() + timedelta(days=7),
            )
        )
        or 0
    )
    plan: list[PlanningLine] = []
    free_waiting: list[str] = []
    sess_id = session_id or next(
        (a.session_id for a in sorted(apps, key=lambda x: x.created_at, reverse=True)), None
    )
    if sess_id is not None:
        plan = await planning(session, inst.id, sess_id)
        free_waiting = [p.year_name for p in plan if p.free and p.free > 0 and p.waitlisted > 0]
    demo = any(
        x
        for x in await session.execute(
            select(AdmissionEnquiry.id)
            .where(
                AdmissionEnquiry.institution_id == inst.id,
                AdmissionEnquiry.source_system == DEMO_SOURCE,
            )
            .limit(1)
        )
    )
    return Dashboard(
        inst.id,
        s,
        e,
        f,
        open_enq,
        due,
        prospectus,
        len(undecided),
        sum(1 for a in undecided if a.due_by < today()),
        sum(1 for a in apps if a.status == "waitlisted"),
        len(offered),
        sum(1 for a in offered if a.offer_expires_on and a.offer_expires_on <= soon),
        [MonthLine(m, enq_m[m], app_m[m], enr_m[m]) for m in months],
        (await marketing(session, inst.id, s, e))[:8],
        upcoming[:6],
        week,
        plan,
        free_waiting,
        demo,
    )


# --------------------------------------------------------------------------- public form


@dataclass(frozen=True, slots=True)
class PublicForm:
    school_name: str
    years: list[dict[str, str]]
    sources: list[str]


async def public_form(session: AsyncSession, institution_id: uuid.UUID) -> PublicForm:
    """What the website enquiry form needs: the school's name, its years and its sources by
    name. Nothing about any family."""
    from syntegra.academic.domain import YEARS

    inst = await _school(session, institution_id)
    levels = await academic.institution_levels(session, inst.id)
    years = [{"code": y.code, "name": y.name} for y in YEARS.values() if y.level in levels]
    return PublicForm(
        inst.name, years, [s.name for s in await sources(session, inst.id, active_only=True)]
    )


async def source_by_name(
    session: AsyncSession, institution_id: uuid.UUID, name: str | None
) -> uuid.UUID | None:
    n = _text(name, 80)
    if not n:
        return None
    return await session.scalar(
        select(AdmissionSource.id).where(
            AdmissionSource.institution_id == institution_id,
            AdmissionSource.name == n,
            AdmissionSource.active.is_(True),
        )
    )
