"""The State programme's infrastructure at each site (infra schema, CEDA §28, ADR-040).

A **site survey** records what a school has: classrooms, working devices, where its electricity
and internet come from. The programme's own installations are kept as assets: the broadband
**network link** and the **power system** (solar panels, battery, inverter). Telemetry arrives as
**hourly summaries** only (raw samples stay in the operator's IoT store, §28.2) and decides each
site's status; outages open and close **incidents**.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.platform.db import Base, Evidential, TenantScoped

S = "infra"
ELECTRICITY = ("none", "grid", "generator", "solar", "grid_and_solar")
INTERNET = ("none", "mobile", "broadband")
BACKHAULS = ("fibre", "microwave", "satellite", "mobile")
INCIDENT_KINDS = ("network", "power")


class SiteSurvey(Base, TenantScoped, Evidential):
    """What a site has on the day it was surveyed. Never changed: a new survey is a new row, and
    the latest one is the site's register."""

    __tablename__ = "site_survey"
    __audit_entity__ = "site_survey"
    __table_args__ = (
        CheckConstraint(
            "electricity IN ('none','grid','generator','solar','grid_and_solar')",
            name="electricity",
        ),
        CheckConstraint("internet IN ('none','mobile','broadband')", name="internet"),
        CheckConstraint(
            "classrooms >= 0 AND usable_classrooms BETWEEN 0 AND classrooms", name="classrooms"
        ),
        CheckConstraint("learner_devices >= 0 AND staff_devices >= 0", name="devices"),
        Index(None, "tenant_id", "institution_id", "surveyed_on"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    surveyed_on: Mapped[date] = mapped_column(nullable=False)
    classrooms: Mapped[int] = mapped_column(Integer, nullable=False)
    usable_classrooms: Mapped[int] = mapped_column(Integer, nullable=False)
    learner_devices: Mapped[int] = mapped_column(Integer, nullable=False)  # working
    staff_devices: Mapped[int] = mapped_column(Integer, nullable=False)  # working
    electricity: Mapped[str] = mapped_column(String(16), nullable=False)
    internet: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000))


class NetworkLink(Base, TenantScoped):
    """The education broadband at a site (§28.1 pillar 01). One in service at a time."""

    __tablename__ = "network_link"
    __audit_entity__ = "network_link"
    __table_args__ = (
        CheckConstraint("backhaul IN ('fibre','microwave','satellite','mobile')", name="backhaul"),
        CheckConstraint("bandwidth_mbps > 0 AND access_points >= 0", name="capacity"),
        CheckConstraint("retired_on IS NULL OR retired_on >= installed_on", name="dates"),
        Index(None, "tenant_id", "institution_id", "retired_on"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    backhaul: Mapped[str] = mapped_column(String(10), nullable=False)
    bandwidth_mbps: Mapped[int] = mapped_column(Integer, nullable=False)
    access_points: Mapped[int] = mapped_column(Integer, nullable=False)  # Wi-Fi
    installed_on: Mapped[date] = mapped_column(nullable=False)
    retired_on: Mapped[date | None]


class PowerSystem(Base, TenantScoped):
    """The solar installation at a site (§28.1 pillar 06). One in service at a time."""

    __tablename__ = "power_system"
    __audit_entity__ = "power_system"
    __table_args__ = (
        CheckConstraint("pv_watts > 0 AND battery_wh >= 0 AND inverter_va > 0", name="capacity"),
        CheckConstraint("retired_on IS NULL OR retired_on >= installed_on", name="dates"),
        Index(None, "tenant_id", "institution_id", "retired_on"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    pv_watts: Mapped[int] = mapped_column(Integer, nullable=False)
    battery_wh: Mapped[int] = mapped_column(Integer, nullable=False)
    inverter_va: Mapped[int] = mapped_column(Integer, nullable=False)
    installed_on: Mapped[date] = mapped_column(nullable=False)
    retired_on: Mapped[date | None]


class SiteHour(Base):
    """One hour at one site, summarised by the operator's telemetry pipeline (§28.2). Sent again,
    an hour replaces what was held: the pipeline may correct late samples."""

    __tablename__ = "site_hour"
    __table_args__ = (
        UniqueConstraint("institution_id", "hour"),
        CheckConstraint("link_up_minutes BETWEEN 0 AND 60", name="link"),
        CheckConstraint(
            "grid_minutes >= 0 AND solar_minutes >= 0 AND battery_minutes >= 0 "
            "AND grid_minutes + solar_minutes + battery_minutes <= 60",
            name="power",
        ),
        CheckConstraint("battery_soc_min IS NULL OR battery_soc_min BETWEEN 0 AND 100", name="soc"),
        Index(None, "tenant_id", "hour"),
        {"schema": S},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    hour: Mapped[datetime] = mapped_column(nullable=False)  # UTC, on the hour
    link_up_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    grid_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    solar_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    battery_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    battery_soc_min: Mapped[int | None] = mapped_column(Integer)  # per cent
    generation_wh: Mapped[int | None] = mapped_column(Integer)
    load_wh: Mapped[int | None] = mapped_column(Integer)
    received_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class Incident(Base, TenantScoped):
    """A network or power outage at a site: reported by someone, or opened by telemetry when a
    whole hour is down, and closed when service is back."""

    __tablename__ = "incident"
    __audit_entity__ = "infra_incident"
    __table_args__ = (
        CheckConstraint("kind IN ('network','power')", name="kind"),
        CheckConstraint("source IN ('reported','telemetry')", name="source"),
        CheckConstraint("resolved_at IS NULL OR resolved_at >= opened_at", name="dates"),
        Index(None, "tenant_id", "institution_id", "kind", "resolved_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    resolved_at: Mapped[datetime | None]
    resolution: Mapped[str | None] = mapped_column(String(500))
    resolved_by: Mapped[uuid.UUID | None]


REPAIR_CATEGORIES = (
    "roof",
    "walls",
    "floor",
    "doors_windows",
    "toilets",
    "water",
    "electrical",
    "furniture",
    "fence",
    "other",
)
REPAIR_URGENCIES = ("routine", "urgent", "emergency")
REPAIR_STATUSES = ("reported", "scheduled", "in_progress", "completed", "verified", "declined")


class RepairReport(Base, TenantScoped):
    """A government school building in need of repair (ADR-056): reported by the school with
    video evidence, routed to the works department over it, which schedules the work and closes
    it with a video of the finished repair; the school confirms it or sends it back."""

    __tablename__ = "repair_report"
    __audit_entity__ = "repair_report"
    __table_args__ = (
        CheckConstraint(
            "category IN ('roof','walls','floor','doors_windows','toilets','water',"
            "'electrical','furniture','fence','other')",
            name="category",
        ),
        CheckConstraint("urgency IN ('routine','urgent','emergency')", name="urgency"),
        CheckConstraint(
            "status IN ('reported','scheduled','in_progress','completed','verified','declined')",
            name="status",
        ),
        UniqueConstraint("tenant_id", "reference"),
        Index(None, "tenant_id", "status", "reported_at"),
        Index(None, "tenant_id", "institution_id"),
        {"schema": S},
    )

    reference: Mapped[str] = mapped_column(String(20), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    urgency: Mapped[str] = mapped_column(String(10), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)  # building and room
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="reported")
    reported_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    assigned_to: Mapped[str | None] = mapped_column(String(120))  # team or contractor
    target_date: Mapped[date | None]
    completed_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    history: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
