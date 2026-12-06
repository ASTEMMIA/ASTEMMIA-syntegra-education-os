"""SEND and inclusion (send schema, CEDA §5, §13 and §23.2, ADR-043).

A **SEND profile** records a learner's special educational needs: the primary need, any others,
and the stage of support. It is special-category data. Its background (what is known and from
whom) is encrypted with the SEND key, separate from every other key, and every reading of a
profile is written to the **access log**.

A **support plan** sets outcomes and the provision that meets them. It is written by the SEND
coordinator (SENCO), approved by the head, and versioned: a new version replaces the active one.
A **review** records progress against each outcome, the views of the parents and of the learner,
and when the next review is due. Reviews are never changed.

An **adjustment** is what a teacher does differently, in plain words, with no diagnosis. Teachers
see the adjustments of the learners they teach. An **access arrangement** is what a learner has
in examinations (extra time, a reader, a scribe, a separate room). **Specialist involvement**
records the other professionals working with the learner.

When the learner moves school, the SENCO hands the profile over and a SENCO at the receiving
school accepts it (CEDA §8.4).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, Evidential, Permanent, TenantScoped

S = "send"
NEEDS = (
    "learning",
    "specific_learning",
    "speech_language",
    "autism",
    "social_emotional",
    "hearing",
    "vision",
    "multi_sensory",
    "physical",
    "medical",
    "other",
)
STAGES = ("monitoring", "school_support", "statutory_plan")
PLAN_KINDS = ("iep", "isp", "statutory")
PLAN_STATUSES = ("draft", "submitted", "returned", "active", "superseded", "ended")
PROGRESS = ("not_started", "progressing", "achieved")
ADJUSTMENTS = (
    "seating",
    "instructions",
    "materials",
    "time",
    "movement",
    "sensory",
    "communication",
    "assessment",
    "personal_care",
    "other",
)
ARRANGEMENTS = (
    "extra_time",
    "reader",
    "scribe",
    "separate_room",
    "rest_breaks",
    "word_processor",
    "enlarged_papers",
    "braille",
    "sign_interpreter",
    "other",
)
AGENCIES = (
    "educational_psychologist",
    "speech_therapist",
    "occupational_therapist",
    "physiotherapist",
    "audiologist",
    "eye_specialist",
    "doctor",
    "social_welfare",
    "special_school_outreach",
    "other",
)


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


class SendProfile(Base, TenantScoped, Permanent):
    """A learner's needs and stage of support at one school. Closed, never deleted."""

    __tablename__ = "send_profile"
    __audit_entity__ = "send_profile"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "background_enc"})
    __table_args__ = (
        CheckConstraint(f"primary_need IN ({_in(NEEDS)})", name="primary_need"),
        CheckConstraint(f"stage IN ({_in(STAGES)})", name="stage"),
        CheckConstraint("status IN ('open','closed')", name="status"),
        CheckConstraint(
            "status <> 'closed' OR (closed_on IS NOT NULL AND closed_reason IS NOT NULL)",
            name="closed",
        ),
        Index(None, "tenant_id", "learner_id", "status"),
        Index(None, "tenant_id", "institution_id", "status"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    primary_need: Mapped[str] = mapped_column(String(18), nullable=False)
    other_needs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    stage: Mapped[str] = mapped_column(String(14), nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")
    identified_on: Mapped[date] = mapped_column(nullable=False)
    background_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    opened_by: Mapped[uuid.UUID | None]
    closed_on: Mapped[date | None]
    closed_by: Mapped[uuid.UUID | None]
    closed_reason: Mapped[str | None] = mapped_column(String(500))


class SupportPlan(Base, TenantScoped, Permanent):
    """Outcomes and provision. Written by the SENCO, approved by the head; versioned."""

    __tablename__ = "support_plan"
    __audit_entity__ = "send_support_plan"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(PLAN_KINDS)})", name="kind"),
        CheckConstraint(f"status IN ({_in(PLAN_STATUSES)})", name="status"),
        CheckConstraint("version >= 1", name="version"),
        Index(None, "tenant_id", "profile_id", "version", unique=True),
        Index(None, "tenant_id", "institution_id", "status", "review_due"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(9), nullable=False)
    outcomes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    provision: Mapped[str] = mapped_column(String(2000), nullable=False)
    starts_on: Mapped[date] = mapped_column(nullable=False)
    review_due: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    written_by: Mapped[uuid.UUID | None]
    submitted_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    parents_told_at: Mapped[datetime | None]


class PlanReview(Base, TenantScoped, Evidential):
    """Progress against each outcome and everyone's views. Never changed."""

    __tablename__ = "plan_review"
    __audit_entity__ = "send_plan_review"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "notes_enc"})
    __table_args__ = (Index(None, "tenant_id", "plan_id", "held_on"), {"schema": S})

    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("send.support_plan.id"), nullable=False)
    held_on: Mapped[date] = mapped_column(nullable=False)
    # [{"outcome": "...", "progress": "progressing", "comment": "..."}], one per plan outcome.
    progress: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    parent_views: Mapped[str | None] = mapped_column(String(1000))
    learner_views: Mapped[str | None] = mapped_column(String(1000))
    notes_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    next_review_due: Mapped[date] = mapped_column(nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_by: Mapped[uuid.UUID | None]


class Adjustment(Base, TenantScoped, Permanent):
    """What a teacher does differently, in plain words. No diagnosis."""

    __tablename__ = "adjustment"
    __audit_entity__ = "send_adjustment"
    __table_args__ = (
        CheckConstraint(f"category IN ({_in(ADJUSTMENTS)})", name="category"),
        CheckConstraint("ended_at IS NULL OR end_reason IS NOT NULL", name="end_reason"),
        Index(None, "tenant_id", "learner_id", "ended_at"),
        Index(None, "tenant_id", "profile_id"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(13), nullable=False)
    teacher_text: Mapped[str] = mapped_column(String(500), nullable=False)
    starts_on: Mapped[date] = mapped_column(nullable=False)
    ends_on: Mapped[date | None]
    added_by: Mapped[uuid.UUID | None]
    ended_at: Mapped[datetime | None]
    ended_by: Mapped[uuid.UUID | None]
    end_reason: Mapped[str | None] = mapped_column(String(500))


class AccessArrangement(Base, TenantScoped, Permanent):
    """What the learner has in examinations."""

    __tablename__ = "access_arrangement"
    __audit_entity__ = "send_access_arrangement"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(ARRANGEMENTS)})", name="kind"),
        CheckConstraint(
            "kind <> 'extra_time' OR extra_time_percent BETWEEN 5 AND 100", name="extra_time"
        ),
        CheckConstraint("ended_at IS NULL OR end_reason IS NOT NULL", name="end_reason"),
        Index(None, "tenant_id", "learner_id", "ended_at"),
        Index(None, "tenant_id", "profile_id"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    extra_time_percent: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[str] = mapped_column(String(500), nullable=False)
    starts_on: Mapped[date] = mapped_column(nullable=False)
    ends_on: Mapped[date | None]
    approved_by: Mapped[uuid.UUID | None]
    ended_at: Mapped[datetime | None]
    ended_by: Mapped[uuid.UUID | None]
    end_reason: Mapped[str | None] = mapped_column(String(500))


class Involvement(Base, TenantScoped, Permanent):
    """Another professional working with the learner."""

    __tablename__ = "specialist_involvement"
    __audit_entity__ = "send_specialist_involvement"
    __table_args__ = (
        CheckConstraint(f"agency IN ({_in(AGENCIES)})", name="agency"),
        Index(None, "tenant_id", "profile_id"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    agency: Mapped[str] = mapped_column(String(24), nullable=False)
    professional: Mapped[str] = mapped_column(String(200), nullable=False)
    started_on: Mapped[date] = mapped_column(nullable=False)
    ended_on: Mapped[date | None]
    note: Mapped[str | None] = mapped_column(String(500))
    recorded_by: Mapped[uuid.UUID | None]


class ProfileAccess(Base, TenantScoped, Evidential):
    """Every reading of a full profile: who, when, and why (CEDA §15: 100% of special-category
    reads logged)."""

    __tablename__ = "profile_access"
    __audit_entity__ = "send_profile_access"
    __table_args__ = (
        CheckConstraint("mode IN ('senco','purpose','approval','handover','parent')", name="mode"),
        Index(None, "tenant_id", "profile_id", "at"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    purpose: Mapped[str | None] = mapped_column(String(500))
    at: Mapped[datetime] = mapped_column(nullable=False)


class ProfileHandover(Base, TenantScoped):
    """SENCO to SENCO when the learner moves school."""

    __tablename__ = "profile_handover"
    __audit_entity__ = "send_profile_handover"
    __table_args__ = (
        CheckConstraint("status IN ('sent','accepted','withdrawn')", name="status"),
        Index(None, "tenant_id", "to_institution_id", "status"),
        Index(None, "tenant_id", "profile_id"),
        {"schema": S},
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("send.send_profile.id"), nullable=False
    )
    from_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    to_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    transfer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.learner_transfer.id"), nullable=False
    )
    note: Mapped[str | None] = mapped_column(String(1000))
    sent_by: Mapped[uuid.UUID] = mapped_column(nullable=False)
    sent_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="sent")
    accepted_by: Mapped[uuid.UUID | None]
    accepted_at: Mapped[datetime | None]
