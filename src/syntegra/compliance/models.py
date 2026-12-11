"""Curriculum compliance snapshots (acad schema, CEDA §24.3, ADR-052).

* A **compliance run** is one measurement of every class beneath a scope on a day, made on demand
  or by the scheduled job. It is never edited; trends are read across runs.
* A **class result** is one class in a run: its term, figures, score and status, and whether its
  learners are demonstration data (ADR-031).
* A **gap** is one shortfall of a class: its kind, severity, subject and reason.
* A **roll-up** is the sums for one scope node in a run: a school, an LGEA or formation, a board,
  the State or the Army. It carries the node's own scope, so each office sees its own and below.

Every foreign key to a tenant-owned row carries ``tenant_id`` with it, so a row can never point at
another tenant's class, term, subject, institution or run.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.compliance.domain import SEVERITIES, STATUSES
from syntegra.platform.db import Base, Evidential, TenantScoped

S = "acad"
RUN_KINDS = ("on_demand", "scheduled")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


def _fk(column: str, target: str) -> ForeignKeyConstraint:
    """A foreign key that carries the tenant: (tenant_id, column) → target (tenant_id, id)."""
    return ForeignKeyConstraint(["tenant_id", column], [f"{target}.tenant_id", f"{target}.id"])


class ComplianceRun(Base, TenantScoped, Evidential):
    """One measurement of every class beneath ``scope_node_id`` on ``on_date``."""

    __tablename__ = "compliance_run"
    __audit_entity__ = "compliance_run"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(_in("kind", RUN_KINDS), name="kind"),
        Index(None, "tenant_id", "scope_node_id", "created_at"),
        {"schema": S},
    )

    on_date: Mapped[date] = mapped_column(nullable=False)
    kind: Mapped[str] = mapped_column(String(9), nullable=False)  # on demand or scheduled
    by_user: Mapped[uuid.UUID | None]
    institutions: Mapped[int] = mapped_column(Integer, nullable=False)
    classes: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)


class ComplianceClass(Base, TenantScoped, Evidential):
    """One class in a run, measured against its curriculum in its current term."""

    __tablename__ = "compliance_class"
    __audit_entity__ = "compliance_class"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "run_id", "class_group_id"),
        _fk("run_id", f"{S}.compliance_run"),
        _fk("institution_id", "org.institution"),
        _fk("class_group_id", f"{S}.class_group"),
        _fk("term_id", f"{S}.academic_period"),
        CheckConstraint(_in("status", STATUSES), name="status"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score"),
        Index(None, "tenant_id", "class_group_id"),
        Index(None, "tenant_id", "institution_id"),
        {"schema": S},
    )

    run_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    class_group_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    term_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    class_name: Mapped[str] = mapped_column(String(60), nullable=False)
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(9), nullable=False)
    week_now: Mapped[int | None] = mapped_column(Integer)
    weeks: Mapped[int] = mapped_column(Integer, nullable=False)
    required: Mapped[int] = mapped_column(Integer, nullable=False)
    offered_required: Mapped[int] = mapped_column(Integer, nullable=False)
    due: Mapped[int] = mapped_column(Integer, nullable=False)
    taught_due: Mapped[int] = mapped_column(Integer, nullable=False)
    to_assess: Mapped[int] = mapped_column(Integer, nullable=False)
    assessed: Mapped[int] = mapped_column(Integer, nullable=False)
    lessons: Mapped[int] = mapped_column(Integer, nullable=False)
    lessons_due: Mapped[int] = mapped_column(Integer, nullable=False)
    high: Mapped[int] = mapped_column(Integer, nullable=False)
    medium: Mapped[int] = mapped_column(Integer, nullable=False)
    low: Mapped[int] = mapped_column(Integer, nullable=False)
    demo: Mapped[bool] = mapped_column(nullable=False, default=False)


class ComplianceGap(Base, TenantScoped, Evidential):
    """One shortfall of a class in a run."""

    __tablename__ = "compliance_gap"
    __audit_entity__ = "compliance_gap"
    __table_args__ = (
        _fk("class_result_id", f"{S}.compliance_class"),
        _fk("subject_id", f"{S}.subject"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        Index(None, "tenant_id", "class_result_id"),
        {"schema": S},
    )

    class_result_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    subject_id: Mapped[uuid.UUID | None]
    subject: Mapped[str | None] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    severity: Mapped[str] = mapped_column(String(6), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)


class ComplianceRollup(Base, TenantScoped, Evidential):
    """The sums for one scope node (``scope_node_id``) in a run."""

    __tablename__ = "compliance_rollup"
    __audit_entity__ = "compliance_rollup"
    __table_args__ = (
        UniqueConstraint("tenant_id", "run_id", "scope_node_id"),
        _fk("run_id", f"{S}.compliance_run"),
        _fk("institution_id", "org.institution"),
        CheckConstraint(_in("status", STATUSES), name="status"),
        Index(None, "tenant_id", "scope_node_id", "created_at"),
        {"schema": S},
    )

    run_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    parent_node_id: Mapped[uuid.UUID | None]
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    institution_id: Mapped[uuid.UUID | None]  # when the node is an institution
    institutions: Mapped[int] = mapped_column(Integer, nullable=False)
    classes: Mapped[int] = mapped_column(Integer, nullable=False)
    demo_classes: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(9), nullable=False)
    due: Mapped[int] = mapped_column(Integer, nullable=False)
    taught_due: Mapped[int] = mapped_column(Integer, nullable=False)
    required: Mapped[int] = mapped_column(Integer, nullable=False)
    offered_required: Mapped[int] = mapped_column(Integer, nullable=False)
    to_assess: Mapped[int] = mapped_column(Integer, nullable=False)
    assessed: Mapped[int] = mapped_column(Integer, nullable=False)
    high: Mapped[int] = mapped_column(Integer, nullable=False)
    medium: Mapped[int] = mapped_column(Integer, nullable=False)
    low: Mapped[int] = mapped_column(Integer, nullable=False)
    off_track: Mapped[int] = mapped_column(Integer, nullable=False)
