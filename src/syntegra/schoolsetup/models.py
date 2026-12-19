"""School set-up (ADR-068): a school's own fields on learner and staff records, its own words for
classes, terms and the rest, and lists of learners kept for reuse (org schema)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, TenantScoped

S = "org"
ENTITIES = ("learner", "staff")
KINDS = ("text", "number", "date", "yesno", "choice")


class CustomField(Base, TenantScoped):
    """A field a school adds to its learner or staff records (a house, a bus route, a locker)."""

    __tablename__ = "custom_field"
    __audit_entity__ = "custom_field"
    __table_args__ = (
        UniqueConstraint("institution_id", "entity", "code"),
        CheckConstraint("entity IN ('learner','staff')", name="entity"),
        CheckConstraint("kind IN ('text','number','date','yesno','choice')", name="kind"),
        Index(None, "tenant_id", "institution_id", "entity", "active"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    entity: Mapped[str] = mapped_column(String(8), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    choices: Mapped[list[str] | None] = mapped_column(JSON)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Sensitive: seen and changed only by the office and the head, never by every teacher.
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position: Mapped[int] = mapped_column(nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CustomValue(Base, TenantScoped):
    """One learner's or member of staff's value for a custom field, as text in a fixed form
    (numbers as written, dates as YYYY-MM-DD, yes/no as "yes" or "no")."""

    __tablename__ = "custom_value"
    __audit_entity__ = "custom_value"
    __table_args__ = (
        UniqueConstraint("field_id", "subject_id"),
        Index(None, "tenant_id", "subject_id"),
        {"schema": S},
    )

    field_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.custom_field.id"), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # the learner's or staff id
    value: Mapped[str] = mapped_column(String(500), nullable=False)


class Terminology(Base, TenantScoped):
    """The school's own word for one of the platform's terms ("Form" for class, "House")."""

    __tablename__ = "terminology"
    __audit_entity__ = "terminology"
    __table_args__ = (UniqueConstraint("institution_id", "term"), {"schema": S})

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    term: Mapped[str] = mapped_column(String(24), nullable=False)
    label: Mapped[str] = mapped_column(String(40), nullable=False)


class SavedList(Base, TenantScoped):
    """A list of learners kept for reuse: picked by hand, or a filter worked out when opened."""

    __tablename__ = "saved_list"
    __audit_entity__ = "saved_list"
    __table_args__ = (
        CheckConstraint("kind IN ('static','filter')", name="kind"),
        Index(None, "tenant_id", "institution_id", "owner_user_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    criteria: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class SavedListMember(Base, TenantScoped):
    __tablename__ = "saved_list_member"
    __audit_entity__ = "saved_list_member"
    __table_args__ = (UniqueConstraint("list_id", "learner_id"), {"schema": S})

    list_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.saved_list.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
