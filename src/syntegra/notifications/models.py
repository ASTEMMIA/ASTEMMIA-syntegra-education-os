"""Notification tables (msg schema, CEDA §26.1, ADR-034): one notification per person, its
deliveries by channel, each person's preferences, and their browsers' push subscriptions.

These rows belong to one user; every query filters by tenant and user explicitly."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Base

S = "msg"
_CATEGORIES = (
    "'message','announcement','emergency','fees','attendance','results','behaviour','send',"
    "'system','photos'"
)


class NotificationPreference(Base):
    __tablename__ = "notification_preference"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iam.app_user.id"), nullable=False)
    quiet_start: Mapped[int | None] = mapped_column(Integer)  # minutes after midnight, WAT
    quiet_end: Mapped[int | None] = mapped_column(Integer)
    email_digest: Mapped[bool] = mapped_column(nullable=False, default=False)
    channels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class Notification(Base):
    """What one person is told, kept in-app as the record. The text names what happened and
    where; it never carries a message's own words, which stay encrypted in the conversation."""

    __tablename__ = "notification"
    __table_args__ = (
        CheckConstraint(f"category IN ({_CATEGORIES})", name="category"),
        Index(None, "tenant_id", "user_id", "created_at"),
        Index(None, "tenant_id", "source_type", "source_id"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iam.app_user.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(14), nullable=False)
    emergency: Mapped[bool] = mapped_column(nullable=False, default=False)
    title: Mapped[str] = mapped_column(String(140), nullable=False)
    body: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    link: Mapped[str | None] = mapped_column(String(200))  # a path in the web app
    source_type: Mapped[str | None] = mapped_column(String(24))  # message, broadcast, invoice…
    source_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    read_at: Mapped[datetime | None]


class NotificationDelivery(Base):
    """One notification by one channel. In-app is delivered when written; push and SMS may wait
    for quiet hours to end; email may wait for the daily digest."""

    __tablename__ = "notification_delivery"
    __table_args__ = (
        UniqueConstraint("notification_id", "channel"),
        CheckConstraint("channel IN ('in_app','email','sms','push')", name="channel"),
        CheckConstraint("status IN ('pending','sent','failed','skipped')", name="status"),
        Index(None, "status", "due_at"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("msg.notification.id"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(7), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="pending")
    due_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    digest: Mapped[bool] = mapped_column(nullable=False, default=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_at: Mapped[datetime | None]
    detail: Mapped[str | None] = mapped_column(String(200))  # why skipped or failed; queue ref


class PushSubscription(Base):
    """A browser or installed app that accepted push for this person (Web Push, RFC 8030)."""

    __tablename__ = "push_subscription"
    __table_args__ = (
        UniqueConstraint("tenant_id", "endpoint_hash"),
        Index(None, "tenant_id", "user_id"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iam.app_user.id"), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1000), nullable=False)
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    p256dh: Mapped[str] = mapped_column(String(100), nullable=False)
    auth: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str | None] = mapped_column(String(80))  # "Chrome on Android"
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
