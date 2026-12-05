"""Lesson plans and the head's term reviews (acad schema, ADR-037)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Base, Evidential, TenantScoped

S = "acad"
PLAN_STATUSES = ("draft", "submitted", "approved", "returned")


class LessonPlan(Base, TenantScoped):
    """A teacher's plan for teaching one topic of the scheme of work to one class (an offering)
    in one term. The subject's teacher writes it; the head approves or returns it; an approved
    plan is locked until it is reopened."""

    __tablename__ = "lesson_plan"
    __audit_entity__ = "lesson_plan"
    __table_args__ = (
        UniqueConstraint("tenant_id", "offering_id", "topic_id", "term_id"),
        CheckConstraint("status IN ('draft','submitted','approved','returned')", name="status"),
        Index(None, "tenant_id", "institution_id", "status"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.offering.id"), nullable=False)
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.scheme_topic.id"), nullable=False)
    term_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    objectives: Mapped[str] = mapped_column(String(2000), nullable=False)
    activities: Mapped[str] = mapped_column(String(4000), nullable=False)
    resources: Mapped[str | None] = mapped_column(String(1000))
    assessment: Mapped[str | None] = mapped_column(String(1000))
    author_user_id: Mapped[uuid.UUID | None]
    submitted_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))


class LessonPlanEvent(Base, Evidential):
    """Each step of a plan (saved, submitted, approved, returned, reopened), with a hash of what
    the plan said at the time. Never edited."""

    __tablename__ = "lesson_plan_event"
    __table_args__ = (Index(None, "tenant_id", "plan_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.lesson_plan.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class TermReview(Base, Evidential):
    """The head's sign-off of teaching in a term: a statement, and the oversight findings as they
    stood when signed. Never edited; a later review is a new row."""

    __tablename__ = "term_review"
    __table_args__ = (Index(None, "tenant_id", "institution_id", "term_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    term_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    statement: Mapped[str] = mapped_column(String(1000), nullable=False)
    findings: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)  # the findings, as JSON
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
