"""Infrastructure register and telemetry (CEDA §28, ADR-040).

* **Register.** A site survey per school (classrooms, working devices, electricity, internet), and
  the programme's installations: the broadband link and the solar power system. One link and one
  power system are in service at a site at a time; replacing one retires the old.
* **Telemetry.** The operator's pipeline posts **hourly summaries** per site, signed with the
  programme's shared secret. Raw samples never come here (§28.2). An hour sent again replaces the
  one held.
* **Status** (§28.2, shown on the site and the dashboard): *Connected* when the link was up for
  57 minutes or more of the latest hour, *Degraded* when up for part of it, *Offline* when down
  all hour or when nothing has arrived for two hours; and *Grid*, *Solar* or *Battery* by where
  most of the latest hour's power came from.
* **Incidents.** People report outages and close them. Telemetry also opens one when a whole hour
  is down at a site with an installation, and closes its own when an hour is back to normal.

The caller checks rights; reads and writes are confined to the caller's scope by the platform.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.infrastructure.models import (
    BACKHAULS,
    ELECTRICITY,
    INCIDENT_KINDS,
    INTERNET,
    Incident,
    NetworkLink,
    PowerSystem,
    SiteHour,
    SiteSurvey,
)
from syntegra.institutions.models import Institution
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
FULL_HOUR = 57  # minutes up that count as a whole hour of service
STALE = timedelta(hours=2)  # nothing heard for this long: offline
UPTIME_DAYS = 30
MAX_ROWS = 2000  # hours in one telemetry post
MAX_AGE = timedelta(days=400)

NETWORK_LABELS = {
    "connected": "Connected",
    "degraded": "Degraded",
    "offline": "Offline",
    "no_telemetry": "No telemetry yet",
    "no_link": "No broadband link",
}
POWER_LABELS = {
    "grid": "Grid",
    "solar": "Solar",
    "battery": "Battery",
    "none": "No power",
    "no_telemetry": "No telemetry yet",
    "no_system": "No solar system",
}


# --------------------------------------------------------------------------- pure rules


def network_status(has_link: bool, last: SiteHour | None, now: datetime) -> str:
    """Connected, degraded or offline from the latest hour heard (§28.2)."""
    if not has_link:
        return "no_link"
    if last is None:
        return "no_telemetry"
    if now - (last.hour + timedelta(hours=1)) > STALE or last.link_up_minutes == 0:
        return "offline"
    return "connected" if last.link_up_minutes >= FULL_HOUR else "degraded"


def power_source(has_system: bool, last: SiteHour | None, now: datetime) -> str:
    """Where most of the latest hour's power came from: grid first on a tie, then solar."""
    if not has_system:
        return "no_system"
    if last is None or now - (last.hour + timedelta(hours=1)) > STALE:
        return "no_telemetry"
    minutes = {
        "grid": last.grid_minutes,
        "solar": last.solar_minutes,
        "battery": last.battery_minutes,
    }
    best = max(minutes, key=lambda k: minutes[k])  # dict order breaks ties: grid, solar, battery
    return best if minutes[best] > 0 else "none"


def uptime(hours: Iterable[SiteHour]) -> tuple[float | None, int]:
    """Share of reported minutes the link was up, and how many hours were reported."""
    rows = list(hours)
    if not rows:
        return None, 0
    return round(sum(h.link_up_minutes for h in rows) / (60 * len(rows)), 4), len(rows)


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class SurveyView:
    id: uuid.UUID
    surveyed_on: date
    classrooms: int
    usable_classrooms: int
    learner_devices: int
    staff_devices: int
    electricity: str
    internet: str
    note: str | None
    recorded_by: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class LinkView:
    id: uuid.UUID
    backhaul: str
    bandwidth_mbps: int
    access_points: int
    installed_on: date
    retired_on: date | None


@dataclass(frozen=True, slots=True)
class PowerView:
    id: uuid.UUID
    pv_watts: int
    battery_wh: int
    inverter_va: int
    installed_on: date
    retired_on: date | None


@dataclass(frozen=True, slots=True)
class HourView:
    hour: datetime
    link_up_minutes: int
    latency_ms: int | None
    grid_minutes: int
    solar_minutes: int
    battery_minutes: int
    battery_soc_min: int | None
    generation_wh: int | None
    load_wh: int | None


@dataclass(frozen=True, slots=True)
class IncidentView:
    id: uuid.UUID
    institution_id: uuid.UUID
    institution_name: str
    kind: str
    source: str
    summary: str
    opened_at: datetime
    resolved_at: datetime | None
    resolution: str | None


@dataclass(frozen=True, slots=True)
class SiteRow:
    institution_id: uuid.UUID
    name: str
    code: str
    lga: str
    surveyed_on: date | None
    classrooms: int | None
    usable_classrooms: int | None
    learner_devices: int | None
    staff_devices: int | None
    electricity: str | None
    internet: str | None
    bandwidth_mbps: int | None
    access_points: int | None
    pv_watts: int | None
    network: str
    network_label: str
    power: str
    power_label: str
    last_hour: datetime | None
    uptime_30d: float | None
    hours_30d: int
    open_incidents: int


@dataclass(frozen=True, slots=True)
class SiteView:
    row: SiteRow
    survey: SurveyView | None
    surveys: list[SurveyView]
    link: LinkView | None
    power: PowerView | None
    last_24h: list[HourView]
    incidents: list[IncidentView]


@dataclass
class IngestResult:
    accepted: int = 0
    rejected: list[dict[str, Any]] = field(default_factory=list)
    incidents_opened: int = 0
    incidents_resolved: int = 0


@dataclass(frozen=True, slots=True)
class SurveyIn:
    surveyed_on: date
    classrooms: int
    usable_classrooms: int
    learner_devices: int
    staff_devices: int
    electricity: str
    internet: str
    note: str | None = None


@dataclass(frozen=True, slots=True)
class LinkIn:
    backhaul: str
    bandwidth_mbps: int
    access_points: int
    installed_on: date


@dataclass(frozen=True, slots=True)
class PowerIn:
    pv_watts: int
    battery_wh: int
    inverter_va: int
    installed_on: date


def _survey(s: SiteSurvey) -> SurveyView:
    return SurveyView(
        s.id,
        s.surveyed_on,
        s.classrooms,
        s.usable_classrooms,
        s.learner_devices,
        s.staff_devices,
        s.electricity,
        s.internet,
        s.note,
        s.created_by,
    )


def _link(x: NetworkLink) -> LinkView:
    return LinkView(
        x.id, x.backhaul, x.bandwidth_mbps, x.access_points, x.installed_on, x.retired_on
    )


def _power(x: PowerSystem) -> PowerView:
    return PowerView(x.id, x.pv_watts, x.battery_wh, x.inverter_va, x.installed_on, x.retired_on)


def _hour(h: SiteHour) -> HourView:
    return HourView(
        h.hour,
        h.link_up_minutes,
        h.latency_ms,
        h.grid_minutes,
        h.solar_minutes,
        h.battery_minutes,
        h.battery_soc_min,
        h.generation_wh,
        h.load_wh,
    )


# --------------------------------------------------------------------------- register


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    """An institution within the caller's scope."""
    inst = (
        await session.execute(
            select(Institution).where(
                Institution.id == institution_id,
                Institution.tenant_id == current_context().tenant_id,
            )
        )
    ).scalar_one_or_none()
    if inst is None:
        raise NotFound("institution not found")
    return inst


def _count(value: int, what: str, *, low: int = 0, high: int = 100_000) -> None:
    if not low <= value <= high:
        raise ValidationFailed(f"{what} must be between {low:,} and {high:,}")


async def record_survey(
    session: AsyncSession, institution_id: uuid.UUID, d: SurveyIn
) -> SurveyView:
    inst = await _institution(session, institution_id)
    if d.surveyed_on > today():
        raise ValidationFailed("a survey cannot be dated in the future")
    _count(d.classrooms, "classrooms", high=1000)
    _count(d.usable_classrooms, "usable classrooms", high=d.classrooms)
    _count(d.learner_devices, "learners' devices")
    _count(d.staff_devices, "staff devices")
    if d.electricity not in ELECTRICITY:
        raise ValidationFailed(f"electricity must be one of {', '.join(ELECTRICITY)}")
    if d.internet not in INTERNET:
        raise ValidationFailed(f"internet must be one of {', '.join(INTERNET)}")
    note = (d.note or "").strip() or None
    if note and len(note) > 1000:
        raise ValidationFailed("keep the note to 1,000 characters")
    ctx = current_context()
    row = SiteSurvey(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        surveyed_on=d.surveyed_on,
        classrooms=d.classrooms,
        usable_classrooms=d.usable_classrooms,
        learner_devices=d.learner_devices,
        staff_devices=d.staff_devices,
        electricity=d.electricity,
        internet=d.internet,
        note=note,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    return _survey(row)


async def _in_service(
    session: AsyncSession, model: type[NetworkLink] | type[PowerSystem], institution_id: uuid.UUID
) -> Any:
    return (
        await session.execute(
            select(model).where(model.institution_id == institution_id, model.retired_on.is_(None))
        )
    ).scalar_one_or_none()


async def _retire_for(
    session: AsyncSession,
    model: type[NetworkLink] | type[PowerSystem],
    institution_id: uuid.UUID,
    on: date,
) -> None:
    old = await _in_service(session, model, institution_id)
    if old is not None:
        if on < old.installed_on:
            raise Conflict("the new installation is dated before the one it replaces")
        old.retired_on = on
        old.updated_by = current_context().user_id


async def install_link(session: AsyncSession, institution_id: uuid.UUID, d: LinkIn) -> LinkView:
    """A broadband link put into service; the one it replaces is retired that day."""
    inst = await _institution(session, institution_id)
    if d.backhaul not in BACKHAULS:
        raise ValidationFailed(f"backhaul must be one of {', '.join(BACKHAULS)}")
    _count(d.bandwidth_mbps, "bandwidth (Mbit/s)", low=1, high=100_000)
    _count(d.access_points, "Wi-Fi access points", high=500)
    if d.installed_on > today():
        raise ValidationFailed("an installation cannot be dated in the future")
    await _retire_for(session, NetworkLink, inst.id, d.installed_on)
    ctx = current_context()
    row = NetworkLink(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        backhaul=d.backhaul,
        bandwidth_mbps=d.bandwidth_mbps,
        access_points=d.access_points,
        installed_on=d.installed_on,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    return _link(row)


async def install_power(session: AsyncSession, institution_id: uuid.UUID, d: PowerIn) -> PowerView:
    """A solar power system put into service; the one it replaces is retired that day."""
    inst = await _institution(session, institution_id)
    _count(d.pv_watts, "solar panels (W)", low=1, high=10_000_000)
    _count(d.battery_wh, "battery (Wh)", high=100_000_000)
    _count(d.inverter_va, "inverter (VA)", low=1, high=10_000_000)
    if d.installed_on > today():
        raise ValidationFailed("an installation cannot be dated in the future")
    await _retire_for(session, PowerSystem, inst.id, d.installed_on)
    ctx = current_context()
    row = PowerSystem(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        pv_watts=d.pv_watts,
        battery_wh=d.battery_wh,
        inverter_va=d.inverter_va,
        installed_on=d.installed_on,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    return _power(row)


async def retire(session: AsyncSession, kind: str, asset_id: uuid.UUID, on: date) -> None:
    """Take a link or power system out of service without replacing it."""
    model: type[NetworkLink] | type[PowerSystem] = NetworkLink if kind == "link" else PowerSystem
    row = cast(
        "NetworkLink | PowerSystem | None",
        (await session.execute(select(model).where(model.id == asset_id))).scalar_one_or_none(),
    )
    if row is None:
        raise NotFound("installation not found")
    if row.retired_on is not None:
        raise Conflict("it is already out of service")
    if on < row.installed_on or on > today():
        raise ValidationFailed("the date must be between its installation and today")
    row.retired_on = on
    row.updated_by = current_context().user_id
    await session.flush()


# --------------------------------------------------------------------------- incidents


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    want = list(set(ids))
    if not want:
        return {}
    rows = await session.execute(
        select(Institution.id, Institution.name)
        .where(Institution.id.in_(want))
        .execution_options(**BYPASS)
    )
    return {i: n for i, n in rows.all()}


def _incident(x: Incident, names: dict[uuid.UUID, str]) -> IncidentView:
    return IncidentView(
        x.id,
        x.institution_id,
        names.get(x.institution_id, ""),
        x.kind,
        x.source,
        x.summary,
        x.opened_at,
        x.resolved_at,
        x.resolution,
    )


async def report_incident(
    session: AsyncSession, institution_id: uuid.UUID, kind: str, summary: str
) -> IncidentView:
    inst = await _institution(session, institution_id)
    if kind not in INCIDENT_KINDS:
        raise ValidationFailed("an incident is about the network or power")
    text = summary.strip()
    if not 5 <= len(text) <= 500:
        raise ValidationFailed("describe the outage in 5 to 500 characters")
    ctx = current_context()
    row = Incident(
        tenant_id=ctx.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        kind=kind,
        source="reported",
        summary=text,
        opened_at=utcnow(),
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    return _incident(row, {inst.id: inst.name})


async def resolve_incident(
    session: AsyncSession, incident_id: uuid.UUID, resolution: str
) -> IncidentView:
    row = (
        await session.execute(select(Incident).where(Incident.id == incident_id))
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("incident not found")
    if row.resolved_at is not None:
        raise Conflict("the incident is already resolved")
    text = resolution.strip()
    if not 3 <= len(text) <= 500:
        raise ValidationFailed("say what was done in 3 to 500 characters")
    ctx = current_context()
    row.resolved_at = max(utcnow(), row.opened_at)
    row.resolution = text
    row.resolved_by = ctx.user_id
    row.updated_by = ctx.user_id
    await session.flush()
    return _incident(row, await _names(session, [row.institution_id]))


async def incidents(session: AsyncSession, *, open_only: bool = True) -> list[IncidentView]:
    """Outages at the sites beneath the caller's scope, newest first."""
    q = select(Incident).order_by(Incident.opened_at.desc()).limit(200)
    if open_only:
        q = q.where(Incident.resolved_at.is_(None))
    rows = list((await session.execute(q)).scalars())
    names = await _names(session, [r.institution_id for r in rows])
    return [_incident(r, names) for r in rows]


# --------------------------------------------------------------------------- telemetry


def _int(value: Any, what: str, low: int, high: int, *, optional: bool = False) -> int | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{what} must be a whole number from {low} to {high}")
    return value


def _parse_hour(value: Any, now: datetime) -> datetime:
    if not isinstance(value, str):
        raise ValueError("hour must be an ISO 8601 time")
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError("hour must be an ISO 8601 time") from e
    if at.tzinfo is None:
        raise ValueError("hour must carry a time zone")
    at = at.astimezone(UTC).replace(tzinfo=None)  # stored as naive UTC
    if at.minute or at.second or at.microsecond:
        raise ValueError("hour must be on the hour")
    if at + timedelta(hours=1) > now + timedelta(minutes=5):
        raise ValueError("that hour has not finished yet")
    if now - at > MAX_AGE:
        raise ValueError("that hour is too old to accept")
    return at


# name: (high, optional); missing power minutes count as 0
FIELDS: dict[str, tuple[int, bool]] = {
    "link_up_minutes": (60, False),
    "latency_ms": (60_000, True),
    "grid_minutes": (60, False),
    "solar_minutes": (60, False),
    "battery_minutes": (60, False),
    "battery_soc_min": (100, True),
    "generation_wh": (10**9, True),
    "load_wh": (10**9, True),
}
ZERO_IF_MISSING = ("grid_minutes", "solar_minutes", "battery_minutes")


def _values(r: dict[str, Any], now: datetime) -> dict[str, Any]:
    """One hour's figures, checked; raises ValueError naming what is wrong."""
    out: dict[str, Any] = {"hour": _parse_hour(r.get("hour"), now)}
    for name, (high, optional) in FIELDS.items():
        raw = r.get(name, 0 if name in ZERO_IF_MISSING else None)
        out[name] = _int(raw, name, 0, high, optional=optional)
    if sum(out[k] for k in ZERO_IF_MISSING) > 60:
        raise ValueError("grid, solar and battery minutes add up to more than 60")
    return out


async def _open_auto(session: AsyncSession, inst: Institution, kind: str) -> Incident | None:
    return (
        await session.execute(
            select(Incident).where(
                Incident.institution_id == inst.id,
                Incident.kind == kind,
                Incident.source == "telemetry",
                Incident.resolved_at.is_(None),
            )
        )
    ).scalar_one_or_none()


async def _installed_at(
    session: AsyncSession,
    model: type[NetworkLink] | type[PowerSystem],
    institution_id: uuid.UUID,
    on: date,
) -> bool:
    return (
        await session.execute(
            select(func.count())
            .select_from(model)
            .where(
                model.institution_id == institution_id,
                model.installed_on <= on,
                (model.retired_on.is_(None)) | (model.retired_on > on),
            )
        )
    ).scalar_one() > 0


async def _incidents_from(
    session: AsyncSession, inst: Institution, h: SiteHour, result: IngestResult
) -> None:
    """A whole hour down opens an incident; a whole hour back closes telemetry's own."""
    checks = (
        ("network", NetworkLink, h.link_up_minutes, "The broadband link was down for a whole hour"),
        (
            "power",
            PowerSystem,
            h.grid_minutes + h.solar_minutes + h.battery_minutes,
            "The site had no power for a whole hour",
        ),
    )
    for kind, model, minutes, text in checks:
        if not await _installed_at(session, model, inst.id, h.hour.date()):
            continue
        current = await _open_auto(session, inst, kind)
        if minutes == 0 and current is None:
            session.add(
                Incident(
                    tenant_id=inst.tenant_id,
                    scope_node_id=inst.scope_node_id,
                    institution_id=inst.id,
                    kind=kind,
                    source="telemetry",
                    summary=text,
                    opened_at=h.hour,
                )
            )
            await session.flush()
            result.incidents_opened += 1
        elif minutes >= FULL_HOUR and current is not None and h.hour > current.opened_at:
            current.resolved_at = h.hour
            current.resolution = "Service back for a whole hour (telemetry)"
            result.incidents_resolved += 1


async def ingest(session: AsyncSession, rows: list[Any]) -> IngestResult:
    """Hourly summaries from the operator's pipeline, for the tenant in the current (system)
    context. Each row is checked on its own; bad rows are reported back, good ones kept."""
    ctx = current_context()
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValidationFailed(f"send a list of at most {MAX_ROWS:,} hours")
    now = utcnow()
    result = IngestResult()
    parsed: list[tuple[int, Institution, dict[str, Any]]] = []
    codes = {r.get("site") for r in rows if isinstance(r, dict)}
    insts = {
        i.institution_code: i
        for i in (
            await session.execute(
                select(Institution)
                .where(Institution.tenant_id == ctx.tenant_id, Institution.institution_code.in_(
                    [c for c in codes if isinstance(c, str)]
                ))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }  # fmt: skip
    for n, r in enumerate(rows):
        try:
            if not isinstance(r, dict):
                raise ValueError("each hour is an object")
            inst = insts.get(r.get("site"))  # type: ignore[arg-type]
            if inst is None:
                raise ValueError("unknown site code")
            values = _values(r, now)
        except ValueError as e:
            result.rejected.append({"index": n, "reason": str(e)})
            continue
        parsed.append((n, inst, values))
    parsed.sort(key=lambda p: (p[1].institution_code, p[2]["hour"]))
    for _, inst, values in parsed:
        h = (
            await session.execute(
                select(SiteHour).where(
                    SiteHour.institution_id == inst.id, SiteHour.hour == values["hour"]
                )
            )
        ).scalar_one_or_none()
        if h is None:
            h = SiteHour(tenant_id=ctx.tenant_id, institution_id=inst.id, **values)
            session.add(h)
        else:
            for k, v in values.items():
                setattr(h, k, v)
            h.received_at = now
        await session.flush()
        await _incidents_from(session, inst, h, result)
        result.accepted += 1
    await session.flush()  # incidents closed by the last hour, while the context holds
    return result


# --------------------------------------------------------------------------- sites


async def _latest_surveys(
    session: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, SiteSurvey]:
    out: dict[uuid.UUID, SiteSurvey] = {}
    for s in (
        await session.execute(
            select(SiteSurvey)
            .where(SiteSurvey.institution_id.in_(ids))
            .order_by(SiteSurvey.surveyed_on, SiteSurvey.created_at)
        )
    ).scalars():
        out[s.institution_id] = s  # the latest wins
    return out


async def _current(
    session: AsyncSession, model: type[NetworkLink] | type[PowerSystem], ids: list[uuid.UUID]
) -> dict[uuid.UUID, Any]:
    rows = await session.execute(
        select(model).where(model.institution_id.in_(ids), model.retired_on.is_(None))
    )
    found = cast("list[NetworkLink | PowerSystem]", list(rows.scalars()))
    return {r.institution_id: r for r in found}


async def _hours(
    session: AsyncSession, ids: list[uuid.UUID], since: datetime
) -> dict[uuid.UUID, list[SiteHour]]:
    out: dict[uuid.UUID, list[SiteHour]] = {i: [] for i in ids}
    rows = await session.execute(
        select(SiteHour)
        .where(SiteHour.institution_id.in_(ids), SiteHour.hour >= since)
        .order_by(SiteHour.hour)
    )
    for h in rows.scalars():
        out[h.institution_id].append(h)
    return out


async def _last_hours(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, SiteHour]:
    latest = (
        select(SiteHour.institution_id, func.max(SiteHour.hour).label("hour"))
        .where(SiteHour.institution_id.in_(ids))
        .group_by(SiteHour.institution_id)
        .subquery()
    )
    rows = await session.execute(
        select(SiteHour).join(
            latest,
            (SiteHour.institution_id == latest.c.institution_id) & (SiteHour.hour == latest.c.hour),
        )
    )
    return {h.institution_id: h for h in rows.scalars()}


async def _rows(session: AsyncSession, insts: list[Institution]) -> list[SiteRow]:
    ids = [i.id for i in insts]
    now = utcnow()
    surveys = await _latest_surveys(session, ids)
    links = await _current(session, NetworkLink, ids)
    powers = await _current(session, PowerSystem, ids)
    month = await _hours(session, ids, now - timedelta(days=UPTIME_DAYS))
    last = await _last_hours(session, ids)
    counted = await session.execute(
        select(Incident.institution_id, func.count())
        .where(Incident.institution_id.in_(ids), Incident.resolved_at.is_(None))
        .group_by(Incident.institution_id)
    )
    open_counts: dict[uuid.UUID, int] = {i: c for i, c in counted.all()}
    out = []
    for i in insts:
        s, ln, pw, lh = surveys.get(i.id), links.get(i.id), powers.get(i.id), last.get(i.id)
        net = network_status(ln is not None, lh, now)
        pwr = power_source(pw is not None, lh, now)
        up, n = uptime(month[i.id])
        out.append(
            SiteRow(
                i.id,
                i.name,
                i.institution_code,
                i.location,
                s.surveyed_on if s else None,
                s.classrooms if s else None,
                s.usable_classrooms if s else None,
                s.learner_devices if s else None,
                s.staff_devices if s else None,
                s.electricity if s else None,
                s.internet if s else None,
                ln.bandwidth_mbps if ln else None,
                ln.access_points if ln else None,
                pw.pv_watts if pw else None,
                net,
                NETWORK_LABELS[net],
                pwr,
                POWER_LABELS[pwr],
                lh.hour if lh else None,
                up,
                n,
                int(open_counts.get(i.id, 0)),
            )
        )
    return out


@dataclass(frozen=True, slots=True)
class Summary:
    """For the monitoring dashboard: counts only."""

    institutions: int
    surveyed: int
    classrooms: int
    usable_classrooms: int
    learner_devices: int
    staff_devices: int
    with_link: int
    connected: int
    degraded: int
    offline: int
    with_power: int
    on_solar: int  # running on solar or battery in the last hour
    uptime_30d: float | None  # broadband, over every hour reported at every site
    open_incidents: int


async def summary(session: AsyncSession, insts: list[Institution]) -> Summary:
    rows = await _rows(session, insts)
    surveyed = [r for r in rows if r.surveyed_on]
    hours = sum(r.hours_30d for r in rows)
    up = sum((r.uptime_30d or 0) * r.hours_30d for r in rows)
    nets = Counter(r.network for r in rows)
    return Summary(
        len(rows),
        len(surveyed),
        sum(r.classrooms or 0 for r in surveyed),
        sum(r.usable_classrooms or 0 for r in surveyed),
        sum(r.learner_devices or 0 for r in surveyed),
        sum(r.staff_devices or 0 for r in surveyed),
        len(rows) - nets["no_link"],
        nets["connected"],
        nets["degraded"],
        nets["offline"],
        sum(1 for r in rows if r.power != "no_system"),
        sum(1 for r in rows if r.power in ("solar", "battery")),
        round(up / hours, 4) if hours else None,
        sum(r.open_incidents for r in rows),
    )


async def sites(session: AsyncSession) -> list[SiteRow]:
    """Every institution beneath the caller's scope, with its register and status."""
    insts = list(
        (
            await session.execute(
                select(Institution)
                .where(Institution.tenant_id == current_context().tenant_id)
                .order_by(Institution.name)
            )
        ).scalars()
    )
    return await _rows(session, insts)


async def site(session: AsyncSession, institution_id: uuid.UUID) -> SiteView:
    inst = await _institution(session, institution_id)
    row = (await _rows(session, [inst]))[0]
    surveys = list(
        (
            await session.execute(
                select(SiteSurvey)
                .where(SiteSurvey.institution_id == inst.id)
                .order_by(SiteSurvey.surveyed_on.desc(), SiteSurvey.created_at.desc())
            )
        ).scalars()
    )
    link = await _in_service(session, NetworkLink, inst.id)
    power = await _in_service(session, PowerSystem, inst.id)
    day = await _hours(session, [inst.id], utcnow() - timedelta(hours=24))
    recent = list(
        (
            await session.execute(
                select(Incident)
                .where(Incident.institution_id == inst.id)
                .order_by(Incident.opened_at.desc())
                .limit(20)
            )
        ).scalars()
    )
    names = {inst.id: inst.name}
    return SiteView(
        row,
        _survey(surveys[0]) if surveys else None,
        [_survey(s) for s in surveys],
        _link(link) if link else None,
        _power(power) if power else None,
        [_hour(h) for h in day[inst.id]],
        [_incident(x, names) for x in recent],
    )
