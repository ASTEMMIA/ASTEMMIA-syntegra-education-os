"""Army education tables (org schema, ADR-049): the military school profile."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.defence.domain import (
    BOARDING,
    EMPHASES,
    GENDERS,
    PROVIDERS,
    SCHOOL_TYPES,
    VERIFICATION,
)
from syntegra.platform.db import Base, Permanent, TenantScoped

S = "org"


def _in(column: str, values: tuple[str, ...] | list[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class MilitarySchool(Base, TenantScoped, Permanent):
    """What makes an institution one of the Army's: its kind (Command Children School, Command
    Secondary School, college of education…), who provides it, the barracks or cantonment it
    serves, the state and local government area it is in, and its boarding arrangements.
    ``scope_node_id`` is the institution's."""

    __tablename__ = "military_school"
    __audit_entity__ = "military_school"
    __table_args__ = (
        UniqueConstraint("tenant_id", "institution_id"),
        CheckConstraint(_in("school_type", list(SCHOOL_TYPES)), name="school_type"),
        CheckConstraint(_in("provider", PROVIDERS), name="provider"),
        CheckConstraint(_in("boarding", BOARDING), name="boarding"),
        CheckConstraint(_in("gender", GENDERS), name="gender"),
        CheckConstraint(_in("emphasis", EMPHASES), name="emphasis"),
        CheckConstraint(_in("verification", VERIFICATION), name="verification"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    school_type: Mapped[str] = mapped_column(String(8), nullable=False)
    provider: Mapped[str] = mapped_column(String(8), nullable=False, default="army")
    formation: Mapped[str] = mapped_column(String(80), nullable=False)
    barracks: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    lga: Mapped[str] = mapped_column(String(80), nullable=False)
    boarding: Mapped[str] = mapped_column(String(16), nullable=False, default="day")
    gender: Mapped[str] = mapped_column(String(6), nullable=False, default="mixed")
    emphasis: Mapped[str] = mapped_column(String(10), nullable=False, default="general")
    model_school: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification: Mapped[str] = mapped_column(
        String(12), nullable=False, default="confirmed", server_default="confirmed"
    )
    verification_note: Mapped[str | None] = mapped_column(String(500))
    sources: Mapped[str | None] = mapped_column(Text)  # one URL per line
