"""Certificate 360: qualifications, award lists, certificates and their verification (acad schema,
CEDA §3, §7.1 and §9.3; ADR-047).

* A **qualification** is what the State's certificate authority awards: a school certificate at
  the end of a stage (Primary School Leaving Certificate at Primary 6, the junior and senior
  school leaving certificates at JSS 3 and SSS 3) or a micro-credential. A certificate has
  award rules, read against the learner's published report cards, attendance and conduct.
* An **award list** is one school's candidates for one qualification in one session. The school
  runs the eligibility check, resolves exceptions with a reason and submits; the certificate
  authority approves it (never whoever submitted it) and every awarded learner's certificate is
  issued and signed.
* A **certificate** is exactly one authoritative award record. Its number
  (``NG-AB-2026-004417``: country, authority, year, sequence and check digit) is never reused,
  even after revocation. It carries what was awarded, its hash, an Open Badge 3.0 / W3C
  Verifiable Credential signed by the authority key, and the hash of the code printed in its QR
  code.
* Every change is a **certificate event** (issued, revoked, superseded); a revocation or a
  reissue only follows an approved **certificate request** (four-eyes), so any past
  verification stays explainable.
* Each **verification** (the public page, the API or a credential) is logged, and limited per
  client.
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
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, Evidential, Hash32, Permanent, TenantScoped, Text_

S = "acad"
QUALIFICATION_KINDS = ("certificate", "micro_credential")
AWARD_YEARS = ("P5", "P6", "JSS3", "SSS3")  # P5 where primary ends there (ADR-049)
QUALIFICATION_STATUSES = ("active", "retired")
ROUND_STATUSES = ("draft", "submitted", "returned", "issued")
DECISIONS = ("award", "withhold")
CERTIFICATE_STATUSES = ("valid", "revoked", "superseded")
EVENT_KINDS = ("issued", "revoked", "superseded")
REQUEST_KINDS = ("reissue", "revoke")
REQUEST_STATUSES = ("pending", "approved", "rejected")
VERIFY_VIA = ("page", "api", "credential")
VERIFY_OUTCOMES = ("valid", "revoked", "superseded", "not_found", "invalid", "limited")


def VarBinary(n: int) -> Any:
    return LargeBinary(n).with_variant(mysql.VARBINARY(n), "mysql")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Qualification(Base, TenantScoped, Permanent):
    """What the authority awards. ``scope_node_id`` is the authority (the State's root).
    ``rules`` for a certificate: min_average, pass_mark, min_subjects, required_subjects,
    min_attendance, all_terms and no_conduct_hold; a micro-credential is awarded on a school's
    nomination."""

    __tablename__ = "qualification"
    __audit_entity__ = "qualification"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code"),
        CheckConstraint(_in("kind", QUALIFICATION_KINDS), name="kind"),
        CheckConstraint(_in("status", QUALIFICATION_STATUSES), name="status"),
        CheckConstraint(
            f"kind = 'micro_credential' OR {_in('year_code', AWARD_YEARS)}", name="year_code"
        ),
        {"schema": S},
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    year_code: Mapped[str | None] = mapped_column(String(4))  # the stage it closes
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    rules: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="active")


class AwardRound(Base, TenantScoped, Permanent):
    """One school's award list for one qualification in one session. ``scope_node_id`` is the
    school's. ``rules`` is the qualification's rules as they were when the list was checked."""

    __tablename__ = "award_round"
    __audit_entity__ = "award_round"
    __table_args__ = (
        UniqueConstraint("tenant_id", "qualification_id", "institution_id", "session_id"),
        CheckConstraint(_in("status", ROUND_STATUSES), name="status"),
        {"schema": S},
    )

    qualification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.qualification.id"), nullable=False
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="draft")
    rules: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    checked_at: Mapped[datetime | None]
    submitted_by: Mapped[uuid.UUID | None]
    submitted_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    returned_reason: Mapped[str | None] = mapped_column(String(500))


class AwardCandidate(Base, TenantScoped, Permanent):
    """A learner on an award list: what the check found and what the school decided. A decision
    against the check (an exception) needs a reason."""

    __tablename__ = "award_candidate"
    __audit_entity__ = "award_candidate"
    __table_args__ = (
        UniqueConstraint("round_id", "learner_id"),
        CheckConstraint(_in("decision", DECISIONS), name="decision"),
        {"schema": S},
    )

    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.award_round.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    eligible: Mapped[bool | None] = mapped_column(Boolean)  # None: nominated, no rules to check
    checks: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))  # why, against the check
    certificate_id: Mapped[uuid.UUID | None]


class Certificate(Base, TenantScoped, Permanent):
    """One authoritative award. Only ``status`` and ``superseded_by`` ever change, through a
    certificate event. ``scope_node_id`` is the school's."""

    __tablename__ = "certificate"
    __audit_entity__ = "certificate"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "code_hash"})
    __table_args__ = (
        UniqueConstraint("tenant_id", "certificate_no"),
        CheckConstraint(_in("status", CERTIFICATE_STATUSES), name="status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    certificate_no: Mapped[str] = mapped_column(String(24), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    qualification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.qualification.id"), nullable=False
    )
    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.award_round.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    issued_on: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="valid")
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    vc_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    signature: Mapped[str] = mapped_column(String(120), nullable=False)  # multibase Ed25519
    code_hash: Mapped[bytes] = mapped_column(Hash32(), nullable=False)  # the QR code's secret
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(f"{S}.certificate.id"))
    superseded_by: Mapped[uuid.UUID | None]


class CertificateEvent(Base, TenantScoped, Evidential):
    """Issued, revoked or superseded: the history that explains every verification."""

    __tablename__ = "certificate_event"
    __audit_entity__ = "certificate_event"
    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind"),
        Index(None, "tenant_id", "certificate_id"),
        {"schema": S},
    )

    certificate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.certificate.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    at: Mapped[datetime] = mapped_column(nullable=False)
    by: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(String(500))
    request_id: Mapped[uuid.UUID | None]


class CertificateRequest(Base, TenantScoped, Permanent):
    """A request to reissue (a correction or a replacement) or revoke a certificate, with the
    evidence. Decided by the certificate authority, never by whoever asked."""

    __tablename__ = "certificate_request"
    __audit_entity__ = "certificate_request"
    __table_args__ = (
        CheckConstraint(_in("kind", REQUEST_KINDS), name="kind"),
        CheckConstraint(_in("status", REQUEST_STATUSES), name="status"),
        Index(None, "tenant_id", "status"),
        {"schema": S},
    )

    certificate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.certificate.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    evidence: Mapped[str] = mapped_column(Text_(), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="pending")
    requested_by: Mapped[uuid.UUID | None]
    requested_at: Mapped[datetime] = mapped_column(nullable=False)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
    new_certificate_id: Mapped[uuid.UUID | None]


class CertificateVerification(Base, TenantScoped, Evidential):
    """One check of a certificate. ``client_hash`` is a keyed hash of the client's address, for
    the rate limit; the address itself is not kept."""

    __tablename__ = "certificate_verification"
    __audit_entity__ = "certificate_verification"
    __table_args__ = (
        CheckConstraint(_in("via", VERIFY_VIA), name="via"),
        CheckConstraint(_in("outcome", VERIFY_OUTCOMES), name="outcome"),
        Index(None, "tenant_id", "client_hash", "checked_at"),
        Index(None, "tenant_id", "certificate_id"),
        {"schema": S},
    )

    certificate_no: Mapped[str] = mapped_column(String(40), nullable=False)
    certificate_id: Mapped[uuid.UUID | None]
    via: Mapped[str] = mapped_column(String(10), nullable=False)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(nullable=False)
    client_hash: Mapped[bytes] = mapped_column(Hash32(), nullable=False)


REISSUE_STATUSES = (
    "unconfirmed",  # the email address is not confirmed yet
    "choose",  # more than one certificate matches: the applicant picks one
    "review",  # a check needs the certificate authority's decision
    "payment",  # every check passed: waiting for the fee
    "paid",  # paid: the new certificate is being issued and sent
    "issued",  # issued, emailed, authorities told
    "rejected",  # the details did not match (the applicant is not told which)
    "refused",  # the certificate authority refused it after review
    "expired",  # not confirmed, or not paid, in time
)


class ReissueApplication(Base, TenantScoped, Permanent):
    """A past student's application to reissue a lost or misplaced certificate (ADR-058), made
    without an account: the NIN (and BVN from 16) are kept encrypted with blind indexes, the
    email address confirmed by a code, the documents scanned, every check recorded, the fee
    paid electronically into the certificate authority's account."""

    __tablename__ = "reissue_application"
    __audit_entity__ = "reissue_application"
    __audit_exclude__ = frozenset(
        {"nin_enc", "bvn_enc", "code_hash", "token_hash", "row_version", "updated_at"}
    )
    __table_args__ = (
        CheckConstraint(_in("status", REISSUE_STATUSES), name="status"),
        CheckConstraint("reason IN ('lost','misplaced')", name="reason"),
        UniqueConstraint("tenant_id", "reference"),
        Index(None, "tenant_id", "status"),
        Index(None, "tenant_id", "nin_hmac"),
        Index(None, "status", "updated_at"),
        {"schema": S},
    )

    reference: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="unconfirmed")
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(10), nullable=False)
    circumstances: Mapped[str] = mapped_column(String(1000), nullable=False)
    certificate_no_given: Mapped[str | None] = mapped_column(String(24))
    nin_enc: Mapped[bytes] = mapped_column(VarBinary(255), nullable=False)
    nin_hmac: Mapped[bytes] = mapped_column(Hash32(), nullable=False)
    nin_suffix: Mapped[str] = mapped_column(String(4), nullable=False)
    bvn_enc: Mapped[bytes | None] = mapped_column(VarBinary(255))
    bvn_hmac: Mapped[bytes | None] = mapped_column(Hash32())
    token_hash: Mapped[bytes] = mapped_column(Hash32(), nullable=False)  # the applicant's key
    code_hash: Mapped[bytes | None] = mapped_column(Hash32())
    code_expires_at: Mapped[datetime | None]
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    email_confirmed_at: Mapped[datetime | None]
    client_hash: Mapped[bytes] = mapped_column(Hash32(), nullable=False)
    documents: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    learner_id: Mapped[uuid.UUID | None]
    certificate_id: Mapped[uuid.UUID | None]
    candidates: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    fee_minor: Mapped[int | None] = mapped_column(Integer)
    payment_ref: Mapped[str | None] = mapped_column(String(40))
    paid_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
    request_id: Mapped[uuid.UUID | None]
    new_certificate_id: Mapped[uuid.UUID | None]
    issued_at: Mapped[datetime | None]
