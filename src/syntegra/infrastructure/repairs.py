"""Building repairs at government schools, reported with video (ADR-056).

* **Report.** The school (head, administrator) or a State officer reports a building in need of
  repair: what (roof, toilets, water…), where, how urgent, and a **video** carrying the name,
  time and description of what is being reported (the platform's video rule). Only government
  schools: a private school's buildings are its proprietor's.
* **Routing.** The report goes to the **works department over the school**: everyone holding
  ``infrastructure:repair`` at the school's scope or above it (the LGEA, the board, the State)
  is told, and sees it in their queue. Nobody outside that line sees it.
* **Work.** The department schedules it (team or contractor, target date), starts it, and
  completes it with a **video of the finished repair**. It may decline a report, with a reason.
* **Close.** The school confirms the repair (verified) or sends it back with a reason, which
  reopens the work. Every step is kept in the report's history and the audit chain.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam import api as iam
from syntegra.infrastructure.models import (
    REPAIR_CATEGORIES,
    REPAIR_URGENCIES,
    RepairReport,
)
from syntegra.institutions.models import Institution
from syntegra.notifications import api as notifications
from syntegra.platform import media
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.scanning import Scanner
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS

OPEN = ("reported", "scheduled", "in_progress", "completed")
OBSERVED_WITHIN_DAYS = 90
LINK = "/infrastructure/repairs"


@dataclass(frozen=True, slots=True)
class Video:
    video: media.VideoView
    uploaded_by: str | None


@dataclass(frozen=True, slots=True)
class RepairRow:
    id: uuid.UUID
    reference: str
    institution_id: uuid.UUID
    institution_name: str
    category: str
    urgency: str
    location: str
    title: str
    status: str
    observed_at: datetime
    reported_at: datetime
    assigned_to: str | None
    target_date: date | None
    overdue: bool


@dataclass(frozen=True, slots=True)
class RepairView:
    row: RepairRow
    description: str
    completed_at: datetime | None
    closed_at: datetime | None
    history: list[dict[str, str]]
    videos: list[Video]


# --------------------------------------------------------------------------- helpers


async def _school(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    inst = (
        await session.execute(
            select(Institution).where(
                Institution.id == institution_id,
                Institution.tenant_id == current_context().tenant_id,
            )
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFound("school not found")
    return inst


async def _repair(session: AsyncSession, repair_id: uuid.UUID) -> RepairReport:
    r = (
        await session.execute(select(RepairReport).where(RepairReport.id == repair_id))
    ).scalar_one_or_none()
    if r is None:  # also another scope's or tenant's: the platform filter hides it
        raise NotFound("repair report not found")
    return r


def _step(r: RepairReport, event: str, note: str | None = None) -> None:
    ctx = current_context()
    entry = {"event": event, "at": utcnow().isoformat(), "by": str(ctx.user_id)}
    if note:
        entry["note"] = note
    r.history = [*r.history, entry]
    r.updated_by = ctx.user_id


def _status(r: RepairReport, *allowed: str) -> None:
    if r.status not in allowed:
        raise Conflict(f"the repair is {r.status.replace('_', ' ')}")


def _text(value: str | None, what: str, low: int, high: int) -> str:
    text = (value or "").strip()
    if not low <= len(text) <= high:
        raise ValidationFailed(f"{what} in {low} to {high:,} characters")
    return text


async def _names(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Institution.id, Institution.name)
        .where(Institution.id.in_(set(ids)))
        .execution_options(**{PLATFORM_BYPASS: True})
    )
    return {i: n for i, n in rows.all()}


def _row(r: RepairReport, names: dict[uuid.UUID, str]) -> RepairRow:
    overdue = r.status in OPEN[:3] and r.target_date is not None and r.target_date < today()
    return RepairRow(
        r.id,
        r.reference,
        r.institution_id,
        names.get(r.institution_id, ""),
        r.category,
        r.urgency,
        r.location,
        r.title,
        r.status,
        r.observed_at,
        r.reported_at,
        r.assigned_to,
        r.target_date,
        overdue,
    )


async def _video(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    r: RepairReport,
    stage: str,
    report: media.VideoReport,
    data: bytes,
) -> media.VideoView:
    return await media.store_video(
        session,
        store,
        scanner,
        subject_type="repair",
        subject_id=r.id,
        scope_node_id=r.scope_node_id,
        stage=stage,
        report=report,
        data=data,
    )


async def _tell(
    session: AsyncSession, permission: str, scope_id: uuid.UUID, r: RepairReport, title: str
) -> None:
    ctx = current_context()
    people = await iam.users_with(session, permission, scope_id) - {ctx.user_id}
    await notifications.notify(
        session,
        people,
        category="emergency"
        if r.urgency == "emergency" and permission.endswith("repair")
        else "system",
        title=title,
        body=f"{r.reference}: {r.title} ({r.location})",
        link=f"{LINK}/{r.id}",
        source=("repair", r.id),
    )


# --------------------------------------------------------------------------- the school


async def report(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    institution_id: uuid.UUID,
    *,
    category: str,
    urgency: str,
    location: str,
    title: str,
    observed_at: datetime,
    description: str,
    data: bytes,
) -> RepairView:
    """Report a government school building in need of repair, with its video."""
    inst = await _school(session, institution_id)
    if inst.ownership != "public":
        raise ValidationFailed(
            "repairs are reported for government schools; a private school's proprietor "
            "maintains its buildings"
        )
    if inst.status != "active":
        raise Conflict("the school is closed")
    if category not in REPAIR_CATEGORIES:
        raise ValidationFailed("say what needs repair: " + ", ".join(REPAIR_CATEGORIES))
    if urgency not in REPAIR_URGENCIES:
        raise ValidationFailed("say how urgent it is: routine, urgent or emergency")
    where = _text(location, "say where (building, room)", 3, 200)
    evidence = media.check_report(
        title,
        observed_at,
        description,
        not_before=utcnow() - timedelta(days=OBSERVED_WITHIN_DAYS),
    )
    media.check_video(data)  # before anything is written
    ctx = current_context()
    seq = await next_value(session, ctx.tenant_id, "repair_report")
    r = RepairReport(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        reference=f"RP-{today():%Y}-{seq:06d}",
        institution_id=inst.id,
        category=category,
        urgency=urgency,
        location=where,
        title=evidence.title,
        description=evidence.description,
        observed_at=evidence.occurred_at,
        status="reported",
        reported_at=utcnow(),
        history=[],
        created_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    await _video(session, store, scanner, r, "reported", evidence, data)
    _step(r, "reported")
    await session.flush()
    await _tell(
        session,
        "infrastructure:repair",
        r.scope_node_id,
        r,
        f"Repair needed ({r.urgency}): {inst.name}",
    )
    return await get(session, r.id)


async def add_video(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    repair_id: uuid.UUID,
    *,
    title: str,
    occurred_at: datetime,
    description: str,
    data: bytes,
) -> RepairView:
    """More video of an open report (from the school or the department)."""
    r = await _repair(session, repair_id)
    _status(r, *OPEN)
    evidence = media.check_report(title, occurred_at, description, not_before=r.observed_at)
    await _video(session, store, scanner, r, "reported", evidence, data)
    _step(r, "video_added", evidence.title)
    await session.flush()
    return await get(session, r.id)


async def confirm(
    session: AsyncSession, repair_id: uuid.UUID, *, accepted: bool, note: str | None
) -> RepairView:
    """The school confirms the finished repair, or sends it back with a reason."""
    r = await _repair(session, repair_id)
    _status(r, "completed")
    finished_by = next(h["by"] for h in reversed(r.history) if h["event"] == "completed")
    if finished_by == str(current_context().user_id):
        raise Forbidden("the school confirms a repair, not the officer who completed it")
    if accepted:
        r.status = "verified"
        r.closed_at = utcnow()
        _step(r, "verified", (note or "").strip()[:500] or None)
    else:
        reason = _text(note, "say what is still wrong", 5, 500)
        r.status = "in_progress"
        r.completed_at = None
        _step(r, "sent_back", reason)
        await _tell(
            session, "infrastructure:repair", r.scope_node_id, r, "Repair sent back by the school"
        )
    await session.flush()
    return await get(session, r.id)


# --------------------------------------------------------------------------- the department


async def schedule(
    session: AsyncSession,
    repair_id: uuid.UUID,
    *,
    assigned_to: str,
    target_date: date,
    note: str | None = None,
) -> RepairView:
    r = await _repair(session, repair_id)
    _status(r, "reported", "scheduled")
    who = _text(assigned_to, "name the team or contractor", 2, 120)
    if not today() <= target_date <= today() + timedelta(days=730):
        raise ValidationFailed("the target date is from today and within two years")
    r.assigned_to, r.target_date, r.status = who, target_date, "scheduled"
    _step(
        r, "scheduled", f"{who}, by {target_date:%d %b %Y}" + (f". {note.strip()}" if note else "")
    )
    await session.flush()
    await _tell(session, "infrastructure:record", r.scope_node_id, r, "Repair scheduled")
    return await get(session, r.id)


async def start(session: AsyncSession, repair_id: uuid.UUID) -> RepairView:
    r = await _repair(session, repair_id)
    _status(r, "scheduled")
    r.status = "in_progress"
    _step(r, "started")
    await session.flush()
    return await get(session, r.id)


async def complete(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    repair_id: uuid.UUID,
    *,
    title: str,
    occurred_at: datetime,
    description: str,
    data: bytes,
) -> RepairView:
    """The work is done: closed with a video of the finished repair, for the school to confirm."""
    r = await _repair(session, repair_id)
    _status(r, "scheduled", "in_progress")
    evidence = media.check_report(title, occurred_at, description, not_before=r.observed_at)
    await _video(session, store, scanner, r, "completed", evidence, data)
    r.status, r.completed_at = "completed", utcnow()
    _step(r, "completed", evidence.title)
    await session.flush()
    await _tell(
        session, "infrastructure:record", r.scope_node_id, r, "Repair completed: please confirm"
    )
    return await get(session, r.id)


async def decline(session: AsyncSession, repair_id: uuid.UUID, reason: str) -> RepairView:
    r = await _repair(session, repair_id)
    _status(r, "reported", "scheduled")
    why = _text(reason, "say why the report is declined", 5, 500)
    r.status, r.closed_at = "declined", utcnow()
    _step(r, "declined", why)
    await session.flush()
    await _tell(session, "infrastructure:record", r.scope_node_id, r, "Repair report declined")
    return await get(session, r.id)


# --------------------------------------------------------------------------- reading


async def repairs(
    session: AsyncSession, *, open_only: bool = True, institution_id: uuid.UUID | None = None
) -> list[RepairRow]:
    """Reports beneath the caller's scope: emergencies first, then oldest first."""
    q = select(RepairReport).limit(500)
    if open_only:
        q = q.where(RepairReport.status.in_(OPEN))
    if institution_id is not None:
        q = q.where(RepairReport.institution_id == institution_id)
    rows = list((await session.execute(q)).scalars())
    rank = {u: n for n, u in enumerate(reversed(REPAIR_URGENCIES))}
    rows.sort(key=lambda r: (rank[r.urgency], r.reported_at))
    names = await _names(session, [r.institution_id for r in rows])
    return [_row(r, names) for r in rows]


async def get(session: AsyncSession, repair_id: uuid.UUID) -> RepairView:
    r = await _repair(session, repair_id)
    vids = (await media.videos(session, "repair", [r.id]))[r.id]
    people = await iam.user_names(
        session,
        r.tenant_id,
        list({v.uploaded_by_id for v in vids if v.uploaded_by_id}),
    )
    return RepairView(
        _row(r, await _names(session, [r.institution_id])),
        r.description,
        r.completed_at,
        r.closed_at,
        list(r.history),
        [Video(v, people.get(v.uploaded_by_id) if v.uploaded_by_id else None) for v in vids],
    )


async def video_file(
    session: AsyncSession, store: BlobStore, repair_id: uuid.UUID, video_id: uuid.UUID
) -> tuple[str, str, bytes]:
    r = await _repair(session, repair_id)
    return await media.video_file(session, store, "repair", r.id, video_id)
