"""Behaviour, wellbeing checks and interventions (well schema, CEDA §5 and §8.6, ADR-042).

Staff record **behaviour events**, positive and negative, with points. A negative event may lead
to a **sanction**: a warning or a detention set by any member of staff, an internal exclusion or a
suspension decided by the head. People decide every sanction; the platform only tells parents and
staff (CEDA: no automated consequential decisions).

A **wellbeing check** is a learner's mood (1 to 5) on a day, given by the learner in the portal or
recorded by staff. A low mood, or a wish to talk, is flagged for pastoral staff to follow up.

An **intervention** is a plan for one learner with a measure taken at the start (the baseline),
a target, reviews every six weeks and an outcome measured when it closes. Notes on an intervention
are never changed.

Nothing here is deleted. A behaviour event recorded in error is withdrawn with a reason.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, Evidential, Permanent, TenantScoped

S = "well"
POSITIVE = ("effort", "achievement", "kindness", "leadership", "community", "other")
NEGATIVE = ("lateness", "disruption", "homework", "uniform", "unkindness", "damage", "defiance")
CATEGORIES = tuple(dict.fromkeys(POSITIVE + NEGATIVE))
SANCTIONS = ("warning", "detention", "internal_exclusion", "suspension")
SANCTION_STATUSES = ("set", "served", "missed", "cancelled")
AREAS = ("attendance", "behaviour", "wellbeing", "learning", "other")
MEASURES = ("attendance_rate", "negative_points", "wellbeing_mood", "none")
OUTCOMES = ("met", "partly_met", "not_met", "stopped")
NOTE_KINDS = ("session", "review", "note")


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


class BehaviourEvent(Base, TenantScoped, Permanent):
    """Something a learner did, good or not, with points. Withdrawn, never deleted."""

    __tablename__ = "behaviour_event"
    __audit_entity__ = "behaviour_event"
    __table_args__ = (
        CheckConstraint("kind IN ('positive','negative')", name="kind"),
        CheckConstraint(f"category IN ({_in(CATEGORIES)})", name="category"),
        CheckConstraint("points BETWEEN 1 AND 5", name="points"),
        CheckConstraint(
            "withdrawn_at IS NULL OR withdrawn_reason IS NOT NULL", name="withdrawn_reason"
        ),
        Index(None, "tenant_id", "learner_id", "occurred_at"),
        Index(None, "tenant_id", "institution_id", "occurred_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    class_group_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.class_group.id"))
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    category: Mapped[str] = mapped_column(String(12), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    recorded_by: Mapped[uuid.UUID | None]
    withdrawn_at: Mapped[datetime | None]
    withdrawn_by: Mapped[uuid.UUID | None]
    withdrawn_reason: Mapped[str | None] = mapped_column(String(500))


class Sanction(Base, TenantScoped, Permanent):
    """A warning, detention, internal exclusion or suspension, decided by a person."""

    __tablename__ = "behaviour_sanction"
    __audit_entity__ = "behaviour_sanction"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(SANCTIONS)})", name="kind"),
        CheckConstraint(f"status IN ({_in(SANCTION_STATUSES)})", name="status"),
        CheckConstraint("kind <> 'suspension' OR days IS NOT NULL", name="suspension_days"),
        CheckConstraint("kind <> 'detention' OR minutes IS NOT NULL", name="detention_minutes"),
        Index(None, "tenant_id", "learner_id", "on_date"),
        Index(None, "tenant_id", "institution_id", "status", "on_date"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("well.behaviour_event.id"))
    kind: Mapped[str] = mapped_column(String(18), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    minutes: Mapped[int | None] = mapped_column(Integer)  # a detention's length
    days: Mapped[int | None] = mapped_column(Integer)  # a suspension's length
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="set")
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime] = mapped_column(nullable=False)
    parents_told_at: Mapped[datetime | None]
    closed_by: Mapped[uuid.UUID | None]
    closed_at: Mapped[datetime | None]
    closing_note: Mapped[str | None] = mapped_column(String(500))


class WellbeingCheck(Base, TenantScoped, Permanent):
    """How a learner is on a day. A low mood or a wish to talk is followed up by pastoral
    staff."""

    __tablename__ = "wellbeing_check"
    __audit_entity__ = "wellbeing_check"
    __table_args__ = (
        CheckConstraint("mood BETWEEN 1 AND 5", name="mood"),
        CheckConstraint("given_by IN ('learner','staff')", name="given_by"),
        CheckConstraint(
            "followed_up_at IS NULL OR follow_up_note IS NOT NULL", name="follow_up_note"
        ),
        Index(None, "tenant_id", "learner_id", "checked_on"),
        Index(None, "tenant_id", "institution_id", "flagged", "followed_up_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    checked_on: Mapped[date] = mapped_column(nullable=False)
    checked_at: Mapped[datetime] = mapped_column(nullable=False)
    given_by: Mapped[str] = mapped_column(String(7), nullable=False)
    recorded_by: Mapped[uuid.UUID | None]
    mood: Mapped[int] = mapped_column(Integer, nullable=False)
    wants_to_talk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(String(500))
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    followed_up_by: Mapped[uuid.UUID | None]
    followed_up_at: Mapped[datetime | None]
    follow_up_note: Mapped[str | None] = mapped_column(String(500))


class Intervention(Base, TenantScoped, Permanent):
    """A plan for one learner, measured at the start and at the close, reviewed every six
    weeks."""

    __tablename__ = "intervention"
    __audit_entity__ = "intervention"
    __table_args__ = (
        CheckConstraint(f"area IN ({_in(AREAS)})", name="area"),
        CheckConstraint(f"measure IN ({_in(MEASURES)})", name="measure"),
        CheckConstraint("status IN ('open','closed')", name="status"),
        CheckConstraint(f"outcome IS NULL OR outcome IN ({_in(OUTCOMES)})", name="outcome"),
        CheckConstraint(
            "status <> 'closed' OR (closed_on IS NOT NULL AND outcome IS NOT NULL)", name="closed"
        ),
        Index(None, "tenant_id", "institution_id", "status", "review_due"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    area: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    plan: Mapped[str] = mapped_column(String(2000), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    measure: Mapped[str] = mapped_column(String(16), nullable=False)
    baseline: Mapped[float | None] = mapped_column(Numeric(6, 3, asdecimal=False))
    target: Mapped[float | None] = mapped_column(Numeric(6, 3, asdecimal=False))
    started_on: Mapped[date] = mapped_column(nullable=False)
    review_due: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")
    closed_on: Mapped[date | None]
    closed_by: Mapped[uuid.UUID | None]
    outcome: Mapped[str | None] = mapped_column(String(10))
    outcome_value: Mapped[float | None] = mapped_column(Numeric(6, 3, asdecimal=False))
    outcome_note: Mapped[str | None] = mapped_column(String(1000))


class InterventionNote(Base, TenantScoped, Evidential):
    """A session delivered, a review held, or a note. Never changed."""

    __tablename__ = "intervention_note"
    __audit_entity__ = "intervention_note"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(NOTE_KINDS)})", name="kind"),
        Index(None, "tenant_id", "intervention_id", "on_date"),
        {"schema": S},
    )

    intervention_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("well.intervention.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(7), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    text: Mapped[str] = mapped_column(String(2000), nullable=False)
    # A review records the measure as it stands that day.
    value: Mapped[float | None] = mapped_column(Numeric(6, 3, asdecimal=False))
    recorded_by: Mapped[uuid.UUID | None]
