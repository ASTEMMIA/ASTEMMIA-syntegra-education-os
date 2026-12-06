"""Safeguarding (sg schema, CEDA §5 and §8.5, ADR-041).

Any member of staff raises a **concern** about a learner; they cannot see it again once it is
sent. The school's designated safeguarding lead (DSL) triages it: no further action, or a
**case**. A case has a **team** (the lead DSL and the deputies they name), a **chronology** of
entries, **referrals** to other agencies, **disclosure decisions** and, when the learner moves
school, a **handover** to the receiving DSL. Every opening of a case is written to the **access
log**. Someone outside the team who must see a case (the head, the State) opens it by
**break-glass**: a stated reason, a few hours' access, the DSL told, and a review.

Text that describes a child (what was seen, chronology entries) is encrypted with the safeguarding
key, separate from every other key (§10, §15). Events and notifications carry the case reference,
never content (§5).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, Evidential, TenantScoped

S = "sg"
CATEGORIES = (
    "physical",
    "emotional",
    "sexual",
    "neglect",
    "online",
    "bullying",
    "self_harm",
    "exploitation",
    "other",
)
CASE_STATUSES = ("open", "referred", "monitoring", "closed")
RISKS = ("low", "medium", "high", "critical")
ENTRY_KINDS = ("note", "action", "meeting", "contact", "decision")
AGENCIES = ("police", "social_welfare", "health", "naptip", "court", "ngo", "other")
RECIPIENTS = ("parent", "agency", "court", "other")
# Entries written by the system for what happened to the case, beside those a person adds.
SYSTEM_KINDS = ("concern", "referral", "disclosure", "handover", "status")


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


class Concern(Base, TenantScoped):
    """What a member of staff saw or was told, sealed when sent. The reporter keeps only the
    receipt. Triage links it to a case or closes it with a reason."""

    __tablename__ = "concern"
    __audit_entity__ = "sg_concern"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "body_enc"})
    __table_args__ = (
        CheckConstraint(f"category IN ({_in(CATEGORIES)})", name="category"),
        CheckConstraint("status IN ('new','linked','no_further_action')", name="status"),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    reporter_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    raised_at: Mapped[datetime] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(String(14), nullable=False)
    immediate_danger: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    body_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # Where it happened, filled in for the reporter: {"class_id", "offering_id", "lesson_on"}.
    context: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(18), nullable=False, default="new")
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sg.safeguarding_case.id"))
    triaged_by: Mapped[uuid.UUID | None]
    triaged_at: Mapped[datetime | None]
    triage_reason: Mapped[str | None] = mapped_column(String(500))


class SafeguardingCase(Base, TenantScoped):
    """One child's case at one school. It moves with the child when the receiving DSL accepts a
    handover; the sending school's team then loses access."""

    __tablename__ = "safeguarding_case"
    __audit_entity__ = "sg_case"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference"),
        CheckConstraint(f"status IN ({_in(CASE_STATUSES)})", name="status"),
        CheckConstraint(f"risk IN ({_in(RISKS)})", name="risk"),
        CheckConstraint("status <> 'closed' OR closed_at IS NOT NULL", name="closed"),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    reference: Mapped[str] = mapped_column(String(16), nullable=False)  # SG-<year>-<seq>
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    risk: Mapped[str] = mapped_column(String(8), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    closed_at: Mapped[datetime | None]
    closure_reason: Mapped[str | None] = mapped_column(String(500))
    legal_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    legal_hold_reason: Mapped[str | None] = mapped_column(String(500))
    retain_until: Mapped[date | None]  # set on closure; never disposed of under a legal hold


class CaseMember(Base, TenantScoped):
    """Who may read and add to a case: its lead and the deputies the lead names."""

    __tablename__ = "case_member"
    __audit_entity__ = "sg_case_member"
    __table_args__ = (
        CheckConstraint("role IN ('lead','deputy')", name="role"),
        Index(None, "tenant_id", "case_id", "removed_at"),
        Index(None, "tenant_id", "user_id", "removed_at"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    role: Mapped[str] = mapped_column(String(6), nullable=False)
    added_by: Mapped[uuid.UUID | None]
    added_at: Mapped[datetime] = mapped_column(nullable=False)
    removed_at: Mapped[datetime | None]


class CaseEntry(Base, TenantScoped, Evidential):
    """One line of the chronology, hashed when written. A correction is a new entry naming the
    one it corrects."""

    __tablename__ = "case_entry"
    __audit_entity__ = "sg_case_entry"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "body_enc"})
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(ENTRY_KINDS + SYSTEM_KINDS)})", name="kind"),
        Index(None, "tenant_id", "case_id", "occurred_at"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    body_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_by: Mapped[uuid.UUID | None]
    recorded_at: Mapped[datetime] = mapped_column(nullable=False)
    corrects_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sg.case_entry.id"))


class Referral(Base, TenantScoped):
    """A referral to another agency, and what came of it."""

    __tablename__ = "referral"
    __audit_entity__ = "sg_referral"
    __table_args__ = (
        CheckConstraint(f"agency IN ({_in(AGENCIES)})", name="agency"),
        Index(None, "tenant_id", "case_id"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    agency: Mapped[str] = mapped_column(String(14), nullable=False)
    agency_name: Mapped[str] = mapped_column(String(200), nullable=False)
    sent_on: Mapped[date] = mapped_column(nullable=False)
    their_reference: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str | None] = mapped_column(String(500))
    outcome_on: Mapped[date | None]
    referred_by: Mapped[uuid.UUID | None]


class Disclosure(Base, TenantScoped, Evidential):
    """A decision to release, or withhold, part of a case to someone outside the team. Parents
    never see safeguarding records except through one of these (§8.5)."""

    __tablename__ = "disclosure"
    __audit_entity__ = "sg_disclosure"
    __table_args__ = (
        CheckConstraint(f"recipient_kind IN ({_in(RECIPIENTS)})", name="recipient_kind"),
        CheckConstraint("decision IN ('release','withhold')", name="decision"),
        Index(None, "tenant_id", "case_id"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    recipient_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    recipient: Mapped[str] = mapped_column(String(200), nullable=False)
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    what: Mapped[str] = mapped_column(String(500), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    decided_by: Mapped[uuid.UUID] = mapped_column(nullable=False)
    decided_at: Mapped[datetime] = mapped_column(nullable=False)


class CaseAccess(Base, TenantScoped, Evidential):
    """Every opening of a case, by whom and why (case_access_log, §8.5). Never edited."""

    __tablename__ = "case_access"
    __audit_entity__ = "sg_case_access"
    __table_args__ = (
        CheckConstraint("action IN ('view','break_glass')", name="action"),
        Index(None, "tenant_id", "case_id", "at"),
        Index(None, "tenant_id", "user_id", "at"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    action: Mapped[str] = mapped_column(String(11), nullable=False)
    at: Mapped[datetime] = mapped_column(nullable=False)


class BreakGlass(Base, TenantScoped):
    """Time-boxed access for someone outside the team, with a reason; the DSL is told and must
    review it within 24 hours (§8.3)."""

    __tablename__ = "break_glass"
    __audit_entity__ = "sg_break_glass"
    __table_args__ = (
        Index(None, "tenant_id", "case_id", "expires_at"),
        Index(None, "tenant_id", "user_id", "expires_at"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    reviewed_by: Mapped[uuid.UUID | None]
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None] = mapped_column(String(500))


class Handover(Base, TenantScoped):
    """The DSL-to-DSL handover when the child moves school (§8.5): sent by the sending school's
    lead, accepted by a DSL at the receiving school, after which the case moves there."""

    __tablename__ = "handover"
    __audit_entity__ = "sg_handover"
    __table_args__ = (
        CheckConstraint("status IN ('sent','accepted','withdrawn')", name="status"),
        Index(None, "tenant_id", "to_institution_id", "status"),
        Index(None, "tenant_id", "case_id"),
        {"schema": S},
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sg.safeguarding_case.id"), nullable=False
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
    sent_by: Mapped[uuid.UUID] = mapped_column(nullable=False)
    sent_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="sent")
    accepted_by: Mapped[uuid.UUID | None]
    accepted_at: Mapped[datetime | None]
