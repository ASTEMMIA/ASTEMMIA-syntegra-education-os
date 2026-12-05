"""Inspection and quality assurance (gov schema, CEDA §29.2, ADR-040).

The State publishes an inspection **framework** (its judgement areas and grade scale). An inspector
plans an **inspection** of an institution, records **evidence** (each item hashed when captured)
and **findings** by area, and publishes the report. A finding that needs action becomes an
**improvement action** the school answers; the inspector verifies it, usually at a follow-up
inspection.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Float, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Audited, Base, Evidential, TenantScoped

S = "gov"
KINDS = ("full", "focused", "follow_up")
STATUSES = ("planned", "in_progress", "submitted", "published", "cancelled")
SEVERITIES = ("none", "minor", "major", "critical")
ACTION_STATUSES = ("open", "done", "verified")


class InspectionFramework(Base, Audited):
    """A State's inspection framework, owned by the tenant: areas judged and the grade scale,
    best grade first. Published versions are fixed; a change is a new version."""

    __tablename__ = "inspection_framework"
    __audit_entity__ = "inspection_framework"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", "version"),
        CheckConstraint("status IN ('draft','published','retired')", name="status"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    authority: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    areas: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)  # [{code, name}]
    grades: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)  # [{code, label}]
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    published_at: Mapped[datetime | None]

    def audit_tenant_id(self) -> uuid.UUID:
        return self.tenant_id


class Inspection(Base, TenantScoped):
    """One visit to one institution under one framework version."""

    __tablename__ = "inspection"
    __audit_entity__ = "inspection"
    __table_args__ = (
        CheckConstraint("kind IN ('full','focused','follow_up')", name="kind"),
        CheckConstraint(
            "status IN ('planned','in_progress','submitted','published','cancelled')",
            name="status",
        ),
        CheckConstraint("planned_end >= planned_start", name="dates"),
        CheckConstraint("kind <> 'follow_up' OR follows_id IS NOT NULL", name="follow_up"),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "tenant_id", "lead_user_id", "status"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    framework_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gov.inspection_framework.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    follows_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("gov.inspection.id"))
    planned_start: Mapped[date] = mapped_column(nullable=False)
    planned_end: Mapped[date] = mapped_column(nullable=False)
    lead_user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="planned")
    overall_grade: Mapped[str | None] = mapped_column(String(16))
    summary: Mapped[str | None] = mapped_column(String(4000))
    started_at: Mapped[datetime | None]
    submitted_at: Mapped[datetime | None]
    published_at: Mapped[datetime | None]
    cancelled_reason: Mapped[str | None] = mapped_column(String(500))


class InspectionEvidence(Base, TenantScoped, Evidential):
    """What the inspector saw or was shown, hashed when captured: never edited."""

    __tablename__ = "inspection_evidence"
    __audit_entity__ = "inspection_evidence"
    __table_args__ = (
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="lat"),
        CheckConstraint("longitude IS NULL OR longitude BETWEEN -180 AND 180", name="lon"),
        Index(None, "tenant_id", "inspection_id"),
        {"schema": S},
    )

    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gov.inspection.id"), nullable=False
    )
    area_code: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(String(2000), nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    captured_at: Mapped[datetime] = mapped_column(nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class InspectionFinding(Base, TenantScoped):
    """The judgement on one area, and what must be done about it."""

    __tablename__ = "inspection_finding"
    __audit_entity__ = "inspection_finding"
    __table_args__ = (
        UniqueConstraint("inspection_id", "area_code"),
        CheckConstraint("severity IN ('none','minor','major','critical')", name="severity"),
        CheckConstraint(
            "severity = 'none' OR (required_action IS NOT NULL AND due_on IS NOT NULL)",
            name="action",
        ),
        {"schema": S},
    )

    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gov.inspection.id"), nullable=False
    )
    area_code: Mapped[str] = mapped_column(String(16), nullable=False)
    judgement: Mapped[str] = mapped_column(String(16), nullable=False)  # a grade code
    note: Mapped[str] = mapped_column(String(2000), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    required_action: Mapped[str | None] = mapped_column(String(1000))
    due_on: Mapped[date | None]


class ImprovementAction(Base, TenantScoped):
    """A finding the school must act on: it says what it did; an inspector verifies it."""

    __tablename__ = "improvement_action"
    __audit_entity__ = "improvement_action"
    __table_args__ = (
        UniqueConstraint("finding_id"),
        CheckConstraint("status IN ('open','done','verified')", name="status"),
        Index(None, "tenant_id", "institution_id", "status"),
        {"schema": S},
    )

    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gov.inspection_finding.id"), nullable=False
    )
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gov.inspection.id"), nullable=False
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    area_code: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    required_action: Mapped[str] = mapped_column(String(1000), nullable=False)
    due_on: Mapped[date] = mapped_column(nullable=False)
    owner: Mapped[str | None] = mapped_column(String(120))  # who at the school leads it
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="open")
    response: Mapped[str | None] = mapped_column(String(2000))
    done_at: Mapped[datetime | None]
    done_by: Mapped[uuid.UUID | None]
    verified_at: Mapped[datetime | None]
    verified_by: Mapped[uuid.UUID | None]
    verify_note: Mapped[str | None] = mapped_column(String(1000))
