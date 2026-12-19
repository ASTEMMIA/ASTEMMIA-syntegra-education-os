"""Integration keys (ADR-068): read-only API keys a school issues to another system, each limited
to the school and to the kinds of data it names (iam schema)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, TenantScoped

S = "iam"
SCOPES = ("learners:read", "staff:read", "attendance:read", "results:read")


class ApiKey(Base, TenantScoped):
    """Only the key's SHA-256 is kept; the key itself is shown once, when it is made."""

    __tablename__ = "api_key"
    __audit_entity__ = "api_key"
    __table_args__ = (
        UniqueConstraint("prefix"),
        Index(None, "tenant_id", "institution_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[uuid.UUID | None]
    last_used_at: Mapped[datetime | None]
    uses: Mapped[int] = mapped_column(nullable=False, default=0)
