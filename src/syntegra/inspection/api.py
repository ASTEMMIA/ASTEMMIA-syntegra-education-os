"""Inspection and quality assurance (CEDA §29.2, ADR-040).

* **Frameworks.** The State writes a framework: who issues it, the areas judged and the grade
  scale (best first). Publishing fixes it; a change is a new version, and the version it replaces
  is retired. Inspections keep the version they were planned under.
* **Inspections.** An inspector plans an inspection of an institution in their scope (full,
  focused, or a follow-up of a published one) and leads it: starts it, records evidence (each item
  hashed when captured, never edited) and a finding per area (a grade, what was seen, and how
  serious any weakness is), and submits it with an overall grade and summary. Publishing makes the
  report visible to the school and the State and turns every finding with a weakness into an
  improvement action.
* **Improvement actions.** The school names who leads each action and says what it did; an
  inspector verifies it, or sends it back with a reason.

Rights are checked by the caller; reads and writes stay within the caller's scope.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam import api as iam
from syntegra.inspection.models import (
    KINDS,
    SEVERITIES,
    ImprovementAction,
    Inspection,
    InspectionEvidence,
    InspectionFinding,
    InspectionFramework,
)
from syntegra.institutions.models import Institution
from syntegra.notifications import api as notifications
from syntegra.platform import media
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.scanning import Scanner
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
CODE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,15}$")
OPEN = ("planned", "in_progress", "submitted")
RECENT_DAYS = 365


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class Area:
    code: str
    name: str


@dataclass(frozen=True, slots=True)
class Grade:
    code: str
    label: str


@dataclass(frozen=True, slots=True)
class FrameworkView:
    id: uuid.UUID
    code: str
    name: str
    authority: str
    version: int
    status: str
    areas: list[Area]
    grades: list[Grade]
    published_at: datetime | None


@dataclass(frozen=True, slots=True)
class EvidenceView:
    id: uuid.UUID
    area_code: str
    note: str
    latitude: float | None
    longitude: float | None
    captured_at: datetime
    content_sha256: str
    intact: bool
    recorded_by: str | None


@dataclass(frozen=True, slots=True)
class VideoView:
    video: media.VideoView
    uploaded_by: str | None


@dataclass(frozen=True, slots=True)
class FindingView:
    id: uuid.UUID
    area_code: str
    area: str
    judgement: str
    judgement_label: str
    note: str
    severity: str
    required_action: str | None
    due_on: date | None


@dataclass(frozen=True, slots=True)
class ActionView:
    id: uuid.UUID
    inspection_id: uuid.UUID
    institution_id: uuid.UUID
    institution_name: str
    area_code: str
    severity: str
    required_action: str
    due_on: date
    overdue: bool
    owner: str | None
    status: str
    response: str | None
    done_at: datetime | None
    verified_at: datetime | None
    verify_note: str | None


@dataclass(frozen=True, slots=True)
class InspectionRow:
    id: uuid.UUID
    institution_id: uuid.UUID
    institution_name: str
    framework: str
    kind: str
    planned_start: date
    planned_end: date
    lead: str | None
    lead_user_id: uuid.UUID
    status: str
    overall_grade: str | None
    overall_label: str | None
    published_at: datetime | None


@dataclass(frozen=True, slots=True)
class InspectionView:
    row: InspectionRow
    framework: FrameworkView
    follows_id: uuid.UUID | None
    summary: str | None
    cancelled_reason: str | None
    evidence: list[EvidenceView]
    findings: list[FindingView]
    actions: list[ActionView]
    videos: list[VideoView]


@dataclass(frozen=True, slots=True)
class FrameworkIn:
    code: str
    name: str
    authority: str
    areas: list[tuple[str, str]]
    grades: list[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class FindingIn:
    area_code: str
    judgement: str
    note: str
    severity: str = "none"
    required_action: str | None = None
    due_on: date | None = None


@dataclass(frozen=True, slots=True)
class Summary:
    inspected_12_months: int
    institutions: int
    latest_grades: dict[str, int]  # grade label → institutions, latest published report each
    open_actions: int
    overdue_actions: int
    planned: int


# --------------------------------------------------------------------------- frameworks


def _framework(f: InspectionFramework) -> FrameworkView:
    return FrameworkView(
        f.id,
        f.code,
        f.name,
        f.authority,
        f.version,
        f.status,
        [Area(a["code"], a["name"]) for a in f.areas],
        [Grade(g["code"], g["label"]) for g in f.grades],
        f.published_at,
    )


def _pairs(items: list[tuple[str, str]], what: str, low: int, high: int) -> list[dict[str, str]]:
    if not low <= len(items) <= high:
        raise ValidationFailed(f"a framework has {low} to {high} {what}")
    out, seen = [], set()
    for code, label in items:
        code, label = code.strip().upper(), label.strip()
        if not CODE.match(code):
            raise ValidationFailed(f"{what} codes are 1 to 16 capital letters, digits, - or _")
        if code in seen:
            raise ValidationFailed(f"the {what} code {code} is used twice")
        if not 2 <= len(label) <= 120:
            raise ValidationFailed(f"name each of the {what} in 2 to 120 characters")
        seen.add(code)
        out.append({"code": code, "name" if what == "areas" else "label": label})
    return out


async def _framework_row(session: AsyncSession, framework_id: uuid.UUID) -> InspectionFramework:
    f = (
        await session.execute(
            select(InspectionFramework).where(
                InspectionFramework.id == framework_id,
                InspectionFramework.tenant_id == current_context().tenant_id,
            )
        )
    ).scalar_one_or_none()
    if f is None:
        raise NotFound("framework not found")
    return f


async def create_framework(session: AsyncSession, d: FrameworkIn) -> FrameworkView:
    """A draft: the next version of the code, or its first."""
    ctx = current_context()
    code = d.code.strip().upper()
    if not CODE.match(code):
        raise ValidationFailed("the framework code is 1 to 16 capital letters, digits, - or _")
    name, authority = d.name.strip(), d.authority.strip()
    if not 3 <= len(name) <= 200 or not 3 <= len(authority) <= 200:
        raise ValidationFailed("give the framework a name and an authority (3 to 200 characters)")
    areas = _pairs(d.areas, "areas", 1, 20)
    grades = _pairs(d.grades, "grades", 2, 8)
    last = (
        await session.execute(
            select(func.max(InspectionFramework.version)).where(
                InspectionFramework.tenant_id == ctx.tenant_id, InspectionFramework.code == code
            )
        )
    ).scalar_one()
    if last is not None:
        draft = (
            await session.execute(
                select(InspectionFramework.id).where(
                    InspectionFramework.tenant_id == ctx.tenant_id,
                    InspectionFramework.code == code,
                    InspectionFramework.status == "draft",
                )
            )
        ).first()
        if draft:
            raise Conflict("publish or discard the draft of this framework first")
    f = InspectionFramework(
        tenant_id=ctx.tenant_id,
        code=code,
        name=name,
        authority=authority,
        version=(last or 0) + 1,
        areas=areas,
        grades=grades,
        status="draft",
        created_by=ctx.user_id,
    )
    session.add(f)
    await session.flush()
    return _framework(f)


async def publish_framework(session: AsyncSession, framework_id: uuid.UUID) -> FrameworkView:
    f = await _framework_row(session, framework_id)
    if f.status != "draft":
        raise Conflict("only a draft can be published")
    for old in (
        await session.execute(
            select(InspectionFramework).where(
                InspectionFramework.tenant_id == f.tenant_id,
                InspectionFramework.code == f.code,
                InspectionFramework.status == "published",
            )
        )
    ).scalars():
        old.status = "retired"
    f.status = "published"
    f.published_at = utcnow()
    await session.flush()
    return _framework(f)


async def frameworks(session: AsyncSession) -> list[FrameworkView]:
    rows = await session.execute(
        select(InspectionFramework)
        .where(InspectionFramework.tenant_id == current_context().tenant_id)
        .order_by(InspectionFramework.code, InspectionFramework.version.desc())
    )
    return [_framework(f) for f in rows.scalars()]


# --------------------------------------------------------------------------- inspections


def evidence_digest(
    area_code: str,
    note: str,
    latitude: float | None,
    longitude: float | None,
    captured_at: datetime,
) -> str:
    """The SHA-256 taken when evidence is captured (§29.2), over a canonical form."""
    body = {
        "area": area_code,
        "note": note,
        "lat": latitude,
        "lon": longitude,
        "captured_at": captured_at.isoformat(timespec="seconds"),
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


async def _row(session: AsyncSession, inspection_id: uuid.UUID) -> Inspection:
    i = (
        await session.execute(select(Inspection).where(Inspection.id == inspection_id))
    ).scalar_one_or_none()
    if i is None:
        raise NotFound("inspection not found")
    return i


def _lead(i: Inspection) -> None:
    if current_context().user_id != i.lead_user_id:
        raise Forbidden("only the lead inspector can do this")


def _status(i: Inspection, *allowed: str) -> None:
    if i.status not in allowed:
        raise Conflict(f"the inspection is {i.status.replace('_', ' ')}")


async def plan(
    session: AsyncSession,
    institution_id: uuid.UUID,
    framework_id: uuid.UUID,
    kind: str,
    planned_start: date,
    planned_end: date,
    follows_id: uuid.UUID | None = None,
) -> InspectionRow:
    """The caller leads it."""
    ctx = current_context()
    inst = (
        await session.execute(
            select(Institution).where(
                Institution.id == institution_id, Institution.tenant_id == ctx.tenant_id
            )
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFound("institution not found")
    f = await _framework_row(session, framework_id)
    if f.status != "published":
        raise ValidationFailed("use a published framework")
    if kind not in KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(KINDS)}")
    if planned_end < planned_start or (planned_end - planned_start).days > 30:
        raise ValidationFailed("an inspection lasts 1 to 31 days, ending after it starts")
    if planned_start < today():
        raise ValidationFailed("plan an inspection from today on")
    if (kind == "follow_up") != (follows_id is not None):
        raise ValidationFailed("a follow-up names the published inspection it follows, and only it")
    if follows_id is not None:
        prev = await _row(session, follows_id)
        if prev.institution_id != inst.id or prev.status != "published":
            raise ValidationFailed("a follow-up follows a published inspection of the same place")
    busy = (
        await session.execute(
            select(Inspection.id).where(
                Inspection.institution_id == inst.id, Inspection.status.in_(OPEN)
            )
        )
    ).first()
    if busy:
        raise Conflict("this institution already has an inspection under way")
    i = Inspection(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        framework_id=f.id,
        kind=kind,
        follows_id=follows_id,
        planned_start=planned_start,
        planned_end=planned_end,
        lead_user_id=ctx.user_id,
        status="planned",
        created_by=ctx.user_id,
    )
    session.add(i)
    await session.flush()
    return (await _rows(session, [i]))[0]


async def start(session: AsyncSession, inspection_id: uuid.UUID) -> InspectionRow:
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "planned")
    i.status = "in_progress"
    i.started_at = utcnow()
    await session.flush()
    return (await _rows(session, [i]))[0]


async def cancel(session: AsyncSession, inspection_id: uuid.UUID, reason: str) -> InspectionRow:
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "planned", "in_progress")
    text = reason.strip()
    if not 5 <= len(text) <= 500:
        raise ValidationFailed("give the reason in 5 to 500 characters")
    i.status = "cancelled"
    i.cancelled_reason = text
    await session.flush()
    return (await _rows(session, [i]))[0]


def _area(f: InspectionFramework, code: str) -> str:
    for a in f.areas:
        if a["code"] == code:
            return str(a["name"])
    raise ValidationFailed(f"{code} is not an area of this framework")


def _grade(f: InspectionFramework, code: str) -> str:
    for g in f.grades:
        if g["code"] == code:
            return str(g["label"])
    raise ValidationFailed(f"{code} is not a grade of this framework")


async def add_evidence(
    session: AsyncSession,
    inspection_id: uuid.UUID,
    area_code: str,
    note: str,
    captured_at: datetime,
    latitude: float | None = None,
    longitude: float | None = None,
) -> EvidenceView:
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "in_progress")
    f = await _framework_row(session, i.framework_id)
    _area(f, area_code)
    text = note.strip()
    if not 3 <= len(text) <= 2000:
        raise ValidationFailed("describe the evidence in 3 to 2,000 characters")
    if captured_at.tzinfo is not None:
        captured_at = captured_at.astimezone(UTC).replace(tzinfo=None)
    at = captured_at.replace(microsecond=0)
    began = (i.started_at or utcnow()) - timedelta(days=1)
    if not began <= at <= utcnow() + timedelta(minutes=5):
        raise ValidationFailed("evidence is captured during the inspection")
    if (latitude is None) != (longitude is None):
        raise ValidationFailed("give both latitude and longitude, or neither")
    if (
        latitude is not None
        and longitude is not None
        and not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
    ):
        raise ValidationFailed("the location is not on the map")
    ctx = current_context()
    e = InspectionEvidence(
        tenant_id=ctx.tenant_id,
        scope_node_id=i.scope_node_id,
        inspection_id=i.id,
        area_code=area_code,
        note=text,
        latitude=latitude,
        longitude=longitude,
        captured_at=at,
        content_sha256=evidence_digest(area_code, text, latitude, longitude, at),
        created_by=ctx.user_id,
    )
    session.add(e)
    await session.flush()
    names = await iam.user_names(session, ctx.tenant_id, [ctx.user_id] if ctx.user_id else [])
    return _evidence(e, names)


async def add_video(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    inspection_id: uuid.UUID,
    *,
    area_code: str,
    title: str,
    occurred_at: datetime,
    description: str,
    data: bytes,
) -> VideoView:
    """A video recorded as evidence by the lead inspector while the inspection is in progress,
    with the name, time and description of the event it shows (the platform's video rule)."""
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "in_progress")
    _area(await _framework_row(session, i.framework_id), area_code)
    report = media.check_report(
        title, occurred_at, description, not_before=utcnow() - timedelta(days=RECENT_DAYS)
    )
    v = await media.store_video(
        session,
        store,
        scanner,
        subject_type="inspection",
        subject_id=i.id,
        scope_node_id=i.scope_node_id,
        stage="evidence",
        report=report,
        data=data,
        area_code=area_code,
    )
    ctx = current_context()
    names = await iam.user_names(session, ctx.tenant_id, [ctx.user_id] if ctx.user_id else [])
    return VideoView(v, names.get(ctx.user_id) if ctx.user_id else None)


async def video_file(
    session: AsyncSession, store: BlobStore, inspection_id: uuid.UUID, video_id: uuid.UUID
) -> tuple[str, str, bytes]:
    """A video of an inspection in the caller's scope, once scanned clean."""
    i = await _row(session, inspection_id)
    return await media.video_file(session, store, "inspection", i.id, video_id)


def _evidence(e: InspectionEvidence, names: dict[uuid.UUID, str]) -> EvidenceView:
    intact = e.content_sha256 == evidence_digest(
        e.area_code, e.note, e.latitude, e.longitude, e.captured_at
    )
    return EvidenceView(
        e.id,
        e.area_code,
        e.note,
        e.latitude,
        e.longitude,
        e.captured_at,
        e.content_sha256,
        intact,
        names.get(e.created_by) if e.created_by else None,
    )


async def record_finding(
    session: AsyncSession, inspection_id: uuid.UUID, d: FindingIn
) -> FindingView:
    """One finding per area; recording an area again replaces its finding until submission."""
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "in_progress")
    f = await _framework_row(session, i.framework_id)
    area = _area(f, d.area_code)
    label = _grade(f, d.judgement)
    note = d.note.strip()
    if not 10 <= len(note) <= 2000:
        raise ValidationFailed("write the finding in 10 to 2,000 characters")
    if d.severity not in SEVERITIES:
        raise ValidationFailed(f"severity is one of {', '.join(SEVERITIES)}")
    action = (d.required_action or "").strip() or None
    if d.severity == "none":
        if action or d.due_on:
            raise ValidationFailed("a finding with no weakness needs no action")
    else:
        if not action or not 10 <= len(action) <= 1000:
            raise ValidationFailed("say what the school must do, in 10 to 1,000 characters")
        if d.due_on is None or d.due_on <= today():
            raise ValidationFailed("give the action a due date after today")
    ctx = current_context()
    row = (
        await session.execute(
            select(InspectionFinding).where(
                InspectionFinding.inspection_id == i.id,
                InspectionFinding.area_code == d.area_code,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = InspectionFinding(
            tenant_id=ctx.tenant_id,
            scope_node_id=i.scope_node_id,
            inspection_id=i.id,
            area_code=d.area_code,
            created_by=ctx.user_id,
        )
        session.add(row)
    row.judgement, row.note, row.severity = d.judgement, note, d.severity
    row.required_action, row.due_on = action, d.due_on
    await session.flush()
    return FindingView(
        row.id, row.area_code, area, row.judgement, label, note, row.severity, action, d.due_on
    )


async def submit(
    session: AsyncSession, inspection_id: uuid.UUID, overall_grade: str, summary: str
) -> InspectionRow:
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "in_progress")
    f = await _framework_row(session, i.framework_id)
    _grade(f, overall_grade)
    text = summary.strip()
    if not 20 <= len(text) <= 4000:
        raise ValidationFailed("write the summary in 20 to 4,000 characters")
    judged = set(
        (
            await session.execute(
                select(InspectionFinding.area_code).where(InspectionFinding.inspection_id == i.id)
            )
        ).scalars()
    )
    if i.kind == "full":
        missing = [a["code"] for a in f.areas if a["code"] not in judged]
        if missing:
            raise ValidationFailed(
                f"a full inspection judges every area; missing {', '.join(missing)}"
            )
    elif not judged:
        raise ValidationFailed("record at least one finding")
    i.overall_grade, i.summary = overall_grade, text
    i.status = "submitted"
    i.submitted_at = utcnow()
    await session.flush()
    return (await _rows(session, [i]))[0]


async def publish(
    session: AsyncSession, inspection_id: uuid.UUID, *, link: str | None = None
) -> InspectionRow:
    """The report goes to the school; findings with a weakness become improvement actions, and
    the school's leaders are told."""
    i = await _row(session, inspection_id)
    _lead(i)
    _status(i, "submitted")
    ctx = current_context()
    for fd in (
        await session.execute(
            select(InspectionFinding).where(
                InspectionFinding.inspection_id == i.id, InspectionFinding.severity != "none"
            )
        )
    ).scalars():
        session.add(
            ImprovementAction(
                tenant_id=ctx.tenant_id,
                scope_node_id=i.scope_node_id,
                finding_id=fd.id,
                inspection_id=i.id,
                institution_id=i.institution_id,
                area_code=fd.area_code,
                severity=fd.severity,
                required_action=fd.required_action,
                due_on=fd.due_on,
                status="open",
                created_by=ctx.user_id,
            )
        )
    i.status = "published"
    i.published_at = utcnow()
    await session.flush()
    row = (await _rows(session, [i]))[0]
    leaders = await iam.users_with(session, "inspection:respond", i.scope_node_id)
    await notifications.notify(
        session,
        leaders,
        category="system",
        title=f"Inspection report published: {row.institution_name}",
        body=f"Overall: {row.overall_label}. Read the findings and answer the improvement actions.",
        link=link,
        source=("inspection", i.id),
    )
    return row


async def _rows(session: AsyncSession, items: list[Inspection]) -> list[InspectionRow]:
    if not items:
        return []
    tenant = current_context().tenant_id
    insts = dict(
        (
            await session.execute(
                select(Institution.id, Institution.name)
                .where(Institution.id.in_({i.institution_id for i in items}))
                .execution_options(**BYPASS)
            )
        ).all()
    )
    fws = {
        f.id: f
        for f in (
            await session.execute(
                select(InspectionFramework).where(
                    InspectionFramework.id.in_({i.framework_id for i in items})
                )
            )
        ).scalars()
    }
    leads = await iam.user_names(session, tenant, list({i.lead_user_id for i in items}))
    out = []
    for i in items:
        f = fws[i.framework_id]
        label = next((g["label"] for g in f.grades if g["code"] == i.overall_grade), None)
        out.append(
            InspectionRow(
                i.id,
                i.institution_id,
                insts.get(i.institution_id, ""),
                f"{f.name} (v{f.version})",
                i.kind,
                i.planned_start,
                i.planned_end,
                leads.get(i.lead_user_id),
                i.lead_user_id,
                i.status,
                i.overall_grade,
                label,
                i.published_at,
            )
        )
    return out


async def inspections(
    session: AsyncSession, *, published_only: bool = False, institution_id: uuid.UUID | None = None
) -> list[InspectionRow]:
    q = select(Inspection).order_by(Inspection.planned_start.desc()).limit(300)
    if published_only:
        q = q.where(Inspection.status == "published")
    if institution_id is not None:
        q = q.where(Inspection.institution_id == institution_id)
    return await _rows(session, list((await session.execute(q)).scalars()))


async def get(
    session: AsyncSession, inspection_id: uuid.UUID, *, published_only: bool = False
) -> InspectionView:
    """Schools and others without the right to conduct inspections see published reports only."""
    i = await _row(session, inspection_id)
    if published_only and i.status != "published":
        raise NotFound("inspection not found")
    f = await _framework_row(session, i.framework_id)
    areas = {a["code"]: a["name"] for a in f.areas}
    grades = {g["code"]: g["label"] for g in f.grades}
    ev = list(
        (
            await session.execute(
                select(InspectionEvidence)
                .where(InspectionEvidence.inspection_id == i.id)
                .order_by(InspectionEvidence.captured_at)
            )
        ).scalars()
    )
    vids = [] if published_only else (await media.videos(session, "inspection", [i.id]))[i.id]
    names = await iam.user_names(
        session,
        i.tenant_id,
        list(
            {e.created_by for e in ev if e.created_by}
            | {v.uploaded_by_id for v in vids if v.uploaded_by_id}
        ),
    )
    order = {a["code"]: n for n, a in enumerate(f.areas)}
    fds = sorted(
        (
            await session.execute(
                select(InspectionFinding).where(InspectionFinding.inspection_id == i.id)
            )
        ).scalars(),
        key=lambda x: order.get(x.area_code, 99),
    )
    return InspectionView(
        (await _rows(session, [i]))[0],
        _framework(f),
        i.follows_id,
        i.summary,
        i.cancelled_reason,
        [_evidence(e, names) for e in ev] if not published_only else [],
        [
            FindingView(
                x.id,
                x.area_code,
                areas.get(x.area_code, x.area_code),
                x.judgement,
                grades.get(x.judgement, x.judgement),
                x.note,
                x.severity,
                x.required_action,
                x.due_on,
            )
            for x in fds
        ],
        await actions(session, inspection_id=i.id),
        [VideoView(v, names.get(v.uploaded_by_id) if v.uploaded_by_id else None) for v in vids],
    )


# --------------------------------------------------------------------------- actions


async def actions(
    session: AsyncSession,
    *,
    inspection_id: uuid.UUID | None = None,
    open_only: bool = False,
) -> list[ActionView]:
    q = select(ImprovementAction).order_by(ImprovementAction.due_on, ImprovementAction.area_code)
    if inspection_id is not None:
        q = q.where(ImprovementAction.inspection_id == inspection_id)
    if open_only:
        q = q.where(ImprovementAction.status != "verified")
    rows = list((await session.execute(q)).scalars())
    insts = dict(
        (
            await session.execute(
                select(Institution.id, Institution.name)
                .where(Institution.id.in_({r.institution_id for r in rows}))
                .execution_options(**BYPASS)
            )
        ).all()
    )
    d = today()
    return [
        ActionView(
            r.id,
            r.inspection_id,
            r.institution_id,
            insts.get(r.institution_id, ""),
            r.area_code,
            r.severity,
            r.required_action,
            r.due_on,
            r.status == "open" and r.due_on < d,
            r.owner,
            r.status,
            r.response,
            r.done_at,
            r.verified_at,
            r.verify_note,
        )
        for r in rows
    ]


async def _action(session: AsyncSession, action_id: uuid.UUID) -> ImprovementAction:
    a = (
        await session.execute(select(ImprovementAction).where(ImprovementAction.id == action_id))
    ).scalar_one_or_none()
    if a is None:
        raise NotFound("improvement action not found")
    return a


async def _one(session: AsyncSession, a: ImprovementAction) -> ActionView:
    return next(x for x in await actions(session, inspection_id=a.inspection_id) if x.id == a.id)


async def respond(
    session: AsyncSession,
    action_id: uuid.UUID,
    *,
    owner: str | None,
    response: str | None,
    done: bool,
) -> ActionView:
    """The school names who leads the action, says what it has done, and marks it done."""
    a = await _action(session, action_id)
    if a.status != "open":
        raise Conflict("the action is already marked done")
    who = (owner or "").strip() or None
    text = (response or "").strip() or None
    if who and len(who) > 120:
        raise ValidationFailed("keep the owner to 120 characters")
    if text and len(text) > 2000:
        raise ValidationFailed("keep the response to 2,000 characters")
    if done and (not text or len(text) < 10):
        raise ValidationFailed("say what was done (at least 10 characters) to mark it done")
    ctx = current_context()
    a.owner, a.response = who, text
    if done:
        a.status, a.done_at, a.done_by = "done", utcnow(), ctx.user_id
    a.updated_by = ctx.user_id
    await session.flush()
    return await _one(session, a)


async def verify(
    session: AsyncSession, action_id: uuid.UUID, *, accepted: bool, note: str | None
) -> ActionView:
    """An inspector accepts what the school did, or sends the action back with a reason."""
    a = await _action(session, action_id)
    if a.status != "done":
        raise Conflict("only an action the school has marked done can be verified")
    text = (note or "").strip() or None
    if not accepted and (not text or len(text) < 10):
        raise ValidationFailed("say why it is sent back (at least 10 characters)")
    if text and len(text) > 1000:
        raise ValidationFailed("keep the note to 1,000 characters")
    ctx = current_context()
    a.verify_note = text
    if accepted:
        a.status, a.verified_at, a.verified_by = "verified", utcnow(), ctx.user_id
    else:
        a.status, a.done_at, a.done_by = "open", None, None
    a.updated_by = ctx.user_id
    await session.flush()
    return await _one(session, a)


# --------------------------------------------------------------------------- dashboard


async def summary(session: AsyncSession, institution_ids: list[uuid.UUID]) -> Summary:
    """For the monitoring dashboard: counts only, for these institutions."""
    d = today()
    since = utcnow() - timedelta(days=RECENT_DAYS)
    published = list(
        (
            await session.execute(
                select(Inspection)
                .where(
                    Inspection.institution_id.in_(institution_ids),
                    Inspection.status == "published",
                )
                .order_by(Inspection.published_at)
            )
        ).scalars()
    )
    latest: dict[uuid.UUID, Inspection] = {}
    for i in published:
        latest[i.institution_id] = i  # the latest wins
    labels: dict[uuid.UUID, dict[str, str]] = {}
    for f in (
        await session.execute(
            select(InspectionFramework).where(
                InspectionFramework.id.in_({i.framework_id for i in latest.values()})
            )
        )
    ).scalars():
        labels[f.id] = {g["code"]: g["label"] for g in f.grades}
    grades = Counter(
        labels[i.framework_id].get(i.overall_grade or "", i.overall_grade or "")
        for i in latest.values()
    )
    acts = list(
        (
            await session.execute(
                select(ImprovementAction.status, ImprovementAction.due_on).where(
                    ImprovementAction.institution_id.in_(institution_ids),
                    ImprovementAction.status != "verified",
                )
            )
        ).all()
    )
    planned = (
        await session.execute(
            select(func.count())
            .select_from(Inspection)
            .where(
                Inspection.institution_id.in_(institution_ids),
                Inspection.status.in_(("planned", "in_progress")),
            )
        )
    ).scalar_one()
    return Summary(
        len({i.institution_id for i in published if i.published_at and i.published_at >= since}),
        len(institution_ids),
        dict(sorted(grades.items())),
        len(acts),
        sum(1 for s, due in acts if s == "open" and due < d),
        int(planned),
    )
