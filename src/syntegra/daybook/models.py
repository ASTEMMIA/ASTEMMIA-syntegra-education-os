"""The Daybook: school task management (msg schema, ADR-038).

Tasks are reached through who sent them and who they are allocated to, not through the scope
hierarchy, so (like conversations) they carry ``tenant_id`` and are filtered by it explicitly.
The scope node a task was created at decides who may supervise it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Audited, Base, Evidential

S = "msg"
KINDS = ("learner", "personal", "announcement", "notification")
PRIORITIES = ("low", "normal", "high", "urgent")
TASK_STATUSES = ("open", "done", "cancelled")
ASSIGNEE_STATUSES = ("new", "accepted", "declined", "done")


class DaybookTemplate(Base, Audited):
    """A task kept for reuse (a repeat re-authorisation, a weekly stock request). Used by hand,
    or issued again every ``repeat_days`` from ``next_on``."""

    __tablename__ = "daybook_template"
    __audit_entity__ = "daybook_template"
    __table_args__ = (
        CheckConstraint("kind IN ('learner','personal','announcement')", name="kind"),
        CheckConstraint("priority IN ('low','normal','high','urgent')", name="priority"),
        CheckConstraint("repeat_days IS NULL OR repeat_days BETWEEN 1 AND 366", name="repeat"),
        Index(None, "tenant_id", "scope_node_id", "active"),
        Index(None, "active", "next_on"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    scope_node_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    priority: Mapped[str] = mapped_column(String(6), nullable=False, default="normal")
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(String(4000))
    needs_acceptance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    learner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.learner.id"))
    assignees: Mapped[str] = mapped_column(Text, nullable=False)  # JSON list of user ids
    group_code: Mapped[str | None] = mapped_column(String(20))
    due_in_days: Mapped[int | None]
    repeat_days: Mapped[int | None]
    next_on: Mapped[date | None]
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class DaybookTask(Base, Audited):
    """One task: what to do, for whom, by when, how urgent; about a learner, or not."""

    __tablename__ = "daybook_task"
    __audit_entity__ = "daybook_task"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('learner','personal','announcement','notification')", name="kind"
        ),
        CheckConstraint("priority IN ('low','normal','high','urgent')", name="priority"),
        CheckConstraint("status IN ('open','done','cancelled')", name="status"),
        CheckConstraint("kind <> 'learner' OR learner_id IS NOT NULL", name="learner"),
        Index(None, "tenant_id", "created_by", "status"),
        Index(None, "tenant_id", "scope_node_id", "status"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    scope_node_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # who supervises it
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    priority: Mapped[str] = mapped_column(String(6), nullable=False, default="normal")
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(String(4000))
    due_on: Mapped[date | None]
    remind_on: Mapped[date | None]
    needs_acceptance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    learner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.learner.id"))
    history: Mapped[str | None] = mapped_column(Text)  # copied from the learner's record
    group_label: Mapped[str | None] = mapped_column(String(60))
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("msg.daybook_template.id"))
    about_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("msg.daybook_task.id"))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    closed_by: Mapped[uuid.UUID | None]
    closed_at: Mapped[datetime | None]


class DaybookAssignee(Base, Audited):
    """A member of staff a task is allocated to, and where they have got to with it."""

    __tablename__ = "daybook_assignee"
    __audit_entity__ = "daybook_assignee"
    __table_args__ = (
        UniqueConstraint("task_id", "user_id"),
        CheckConstraint("status IN ('new','accepted','declined','done')", name="status"),
        Index(None, "tenant_id", "user_id", "status"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("msg.daybook_task.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="new")
    note: Mapped[str | None] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow, onupdate=utcnow)


class DaybookEvent(Base, Evidential):
    """The audit trail of a task: created, allocated, accepted, declined, noted, completed,
    cancelled, closed. Never edited."""

    __tablename__ = "daybook_event"
    __table_args__ = (Index(None, "tenant_id", "task_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("msg.daybook_task.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(12), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
