"""Records tables (rec schema, CEDA §16.3, ADR-027).

Every row belongs to an institution's scope, so a school sees its own records and the bodies
above it (the LGEA, ASUBEB, the Ministry, the State Archives at the state root) see theirs.
Documents and their versions are permanent: versions and the access log are evidential (never
changed), and a document can never be deleted.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, BigInt, Evidential, Permanent, TenantScoped

S = "rec"
CLASSIFICATIONS = "('public','internal','confidential','restricted','special')"


def LongText() -> Any:
    return String(1_000_000).with_variant(mysql.MEDIUMTEXT(), "mysql")


def tenant_fk(column: str, target: str) -> ForeignKeyConstraint:
    """A foreign key that carries the tenant: (column, tenant_id) -> target (id, tenant_id), so a
    row can never point at another tenant's row (ADR-053)."""
    return ForeignKeyConstraint([column, "tenant_id"], [f"{target}.id", f"{target}.tenant_id"])


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class RecordsSeries(Base, TenantScoped):
    """One series of an institution's file plan: adopted from a model plan or added locally."""

    __tablename__ = "records_series"
    __audit_entity__ = "records_series"
    __table_args__ = (
        UniqueConstraint("tenant_id", "institution_id", "code"),
        CheckConstraint("numbering IN ('single','annual','self','alphabetical')", name="numbering"),
        CheckConstraint(f"classification IN {CLASSIFICATIONS}", name="classification"),
        CheckConstraint(
            "paper_rule IN ('destroy','transfer_archives','retain')", name="paper_rule"
        ),
        CheckConstraint(
            "paper_retain_years IS NULL OR paper_retain_years BETWEEN 0 AND 100", name="years"
        ),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    plan: Mapped[str] = mapped_column(String(16), nullable=False)  # primary|secondary|…|local
    function_code: Mapped[str] = mapped_column(String(8), nullable=False)
    function_name: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    activity: Mapped[str | None] = mapped_column(String(200))
    numbering: Mapped[str] = mapped_column(String(12), nullable=False)
    classification: Mapped[str] = mapped_column(String(12), nullable=False)
    paper_retain_years: Mapped[int | None] = mapped_column(Integer)
    paper_rule: Mapped[str] = mapped_column(String(20), nullable=False)
    vital: Mapped[bool] = mapped_column(nullable=False, default=False)
    active: Mapped[bool] = mapped_column(nullable=False, default=True)


class PaperFile(Base, TenantScoped):
    """A physical file (folder). Its cover carries the reference, title, classification, dates
    and volume; its location and holder are always known."""

    __tablename__ = "paper_file"
    __audit_entity__ = "paper_file"
    __table_args__ = (
        UniqueConstraint("tenant_id", "institution_id", "file_number", "volume"),
        CheckConstraint("status IN ('open','closed','disposed','transferred')", name="status"),
        CheckConstraint(f"classification IN {CLASSIFICATIONS}", name="classification"),
        CheckConstraint("volume >= 1", name="volume"),
        CheckConstraint("closed_on IS NULL OR closed_on >= opened_on", name="dates"),
        Index(None, "tenant_id", "series_id"),
        Index(None, "tenant_id", "person_id"),
        Index(None, "tenant_id", "status"),
        UniqueConstraint("id", "tenant_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    series_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rec.records_series.id"), nullable=False
    )
    file_number: Mapped[str] = mapped_column(String(40), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)
    letter: Mapped[str | None] = mapped_column(String(1))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mdm.person.id"))
    classification: Mapped[str] = mapped_column(String(12), nullable=False)
    volume: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    previous_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rec.paper_file.id"))
    opened_on: Mapped[date] = mapped_column(nullable=False)
    closed_on: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    home_location: Mapped[str] = mapped_column(String(120), nullable=False)  # cabinet, shelf
    holder_user_id: Mapped[uuid.UUID | None]  # who has it now; None = in its home location
    holder_name: Mapped[str | None] = mapped_column(String(120))  # or an outside office
    out_since: Mapped[datetime | None]
    due_back: Mapped[date | None]
    digitised: Mapped[bool] = mapped_column(nullable=False, default=False)
    legal_hold: Mapped[bool] = mapped_column(nullable=False, default=False)
    keywords: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class FileMovement(Base, TenantScoped, Evidential):
    """Every time a paper file leaves or comes back: the tracking history, never edited."""

    __tablename__ = "file_movement"
    __audit_entity__ = "file_movement"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('issue','return','pass','external_out','to_archives')", name="kind"
        ),
        Index(None, "tenant_id", "file_id"),
        {"schema": S},
    )

    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rec.paper_file.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(14), nullable=False)
    to_user_id: Mapped[uuid.UUID | None]
    to_name: Mapped[str | None] = mapped_column(String(120))
    moved_at: Mapped[datetime] = mapped_column(nullable=False)
    due_back: Mapped[date | None]
    note: Mapped[str | None] = mapped_column(String(255))


class DigitisationBatch(Base, TenantScoped):
    """A box of paper going through capture, in-house or by a contractor. Only the assigned
    operator captures into it, and someone else checks a sample before it is accepted."""

    __tablename__ = "digitisation_batch"
    __audit_entity__ = "digitisation_batch"
    __table_args__ = (
        UniqueConstraint("tenant_id", "batch_number"),
        CheckConstraint("operator_kind IN ('in_house','contractor')", name="operator_kind"),
        CheckConstraint("status IN ('open','captured','accepted','rejected')", name="status"),
        CheckConstraint(
            "operator_kind = 'in_house' OR contractor_name IS NOT NULL", name="contractor"
        ),
        Index(None, "tenant_id", "operator_user_id"),
        UniqueConstraint("id", "tenant_id"),
        tenant_fk("contract_id", "rec.digitisation_contract"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    # The digitisation contract it is billed under (ADR-053); None for in-house batches.
    contract_id: Mapped[uuid.UUID | None]
    batch_number: Mapped[str] = mapped_column(String(20), nullable=False)  # BAT-2026-000001
    operator_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    contractor_name: Mapped[str | None] = mapped_column(String(200))
    contract_reference: Mapped[str | None] = mapped_column(String(60))
    operator_user_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    captured_at: Mapped[datetime | None]
    qc_by: Mapped[uuid.UUID | None]
    qc_at: Mapped[datetime | None]
    qc_sampled: Mapped[int | None] = mapped_column(Integer)
    qc_defects: Mapped[int | None] = mapped_column(Integer)
    qc_note: Mapped[str | None] = mapped_column(String(500))


class Document(Base, TenantScoped, Permanent):
    """One record in the repository, registered to its institution. Permanent: it can be
    reclassified, re-indexed and given new versions, but never deleted."""

    __tablename__ = "document"
    __audit_entity__ = "document"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_number"),
        CheckConstraint(f"classification IN {CLASSIFICATIONS}", name="classification"),
        CheckConstraint("status IN ('captured','indexed','verified')", name="status"),
        CheckConstraint("source IN ('scanned','born_digital','email','upload')", name="source"),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "tenant_id", "file_id"),
        Index(None, "tenant_id", "batch_id"),
        Index(None, "tenant_id", "search_revision"),
        # MySQL ranks the database search with this (natural-language mode, ADR-053).
        Index("ft_document_search_text", "search_text", mysql_prefix="FULLTEXT"),
        UniqueConstraint("id", "tenant_id"),
        {"schema": S},
    )

    document_number: Mapped[str] = mapped_column(String(30), nullable=False)  # DOC-NG-AB-2026-…
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rec.records_series.id"))
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rec.paper_file.id"))
    folio: Mapped[int | None] = mapped_column(Integer)  # position in the paper file
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rec.digitisation_batch.id"))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    classification: Mapped[str] = mapped_column(String(12), nullable=False)
    document_date: Mapped[date | None]
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="captured")
    keywords: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    proposed: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # suggested metadata (AI/OCR)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    page_count: Mapped[int | None] = mapped_column(Integer)
    search_text: Mapped[str] = mapped_column(LongText(), nullable=False, default="")
    # Ranked search (ADR-053): every change that matters to search raises search_revision; the
    # worker copies the document to the search index and records indexed_revision.
    search_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    indexed_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    captured_by: Mapped[uuid.UUID | None]
    indexed_by: Mapped[uuid.UUID | None]
    indexed_at: Mapped[datetime | None]
    verified_by: Mapped[uuid.UUID | None]
    verified_at: Mapped[datetime | None]


class DocumentVersion(Base, TenantScoped, Evidential):
    """One stored file of a document. Versions are added, never replaced."""

    __tablename__ = "document_version"
    __audit_entity__ = "document_version"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", "version"),
        UniqueConstraint("tenant_id", "blob_key"),
        UniqueConstraint("id", "tenant_id"),
        {"schema": S},
    )

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rec.document.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    blob_key: Mapped[str] = mapped_column(String(200), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime: Mapped[str] = mapped_column(String(40), nullable=False)
    original_name: Mapped[str | None] = mapped_column(String(255))
    ocr_text: Mapped[str | None] = mapped_column(LongText())
    note: Mapped[str | None] = mapped_column(String(255))


class DocumentLink(Base, TenantScoped):
    """What a document is about: a learner, member of staff, person, institution, application."""

    __tablename__ = "document_link"
    __audit_entity__ = "document_link"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", "kind", "target_id"),
        CheckConstraint(
            "kind IN ('learner','staff','person','institution','application')", name="kind"
        ),
        Index(None, "tenant_id", "kind", "target_id"),
        {"schema": S},
    )

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rec.document.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(nullable=False)


class DocumentAccess(Base, TenantScoped, Evidential):
    """Who opened, downloaded or shared a document, when and why. Never edited."""

    __tablename__ = "document_access"
    __audit_entity__ = "document_access"
    __table_args__ = (
        CheckConstraint("action IN ('view','download','print','share')", name="action"),
        Index(None, "tenant_id", "document_id"),
        Index(None, "tenant_id", "user_id"),
        {"schema": S},
    )

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rec.document.id"), nullable=False)
    user_id: Mapped[uuid.UUID | None]
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    version: Mapped[int | None] = mapped_column(Integer)
    purpose: Mapped[str | None] = mapped_column(String(255))
    at: Mapped[datetime] = mapped_column(nullable=False)


class PaperDisposition(Base, TenantScoped):
    """What happens to a closed paper original: destroy, transfer to the State Archives, or
    retain. Requested by one person, decided by another (four-eyes)."""

    __tablename__ = "paper_disposition"
    __audit_entity__ = "paper_disposition"
    __table_args__ = (
        CheckConstraint("action IN ('destroy','transfer_archives','retain')", name="action"),
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        Index(None, "tenant_id", "file_id"),
        Index(None, "tenant_id", "status"),
        {"schema": S},
    )

    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rec.paper_file.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    requested_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(255))
    certificate_reference: Mapped[str | None] = mapped_column(String(60))  # destruction / transfer


# --------------------------------------------------------------------------- ADR-053

OCR_STATUSES = ("queued", "running", "done", "failed")


class OcrRun(Base, TenantScoped):
    """One OCR of one version of a document: queued, running (an asynchronous job), done (the
    text and its confidence) or failed after its retries. Re-OCR adds a new run; the latest run
    that is done gives the version's OCR text."""

    __tablename__ = "ocr_run"
    __audit_entity__ = "ocr_run"
    __audit_exclude__ = frozenset({"row_version", "updated_at", "text"})
    __table_args__ = (
        CheckConstraint(_in("status", OCR_STATUSES), name="status"),
        CheckConstraint("attempts >= 0", name="attempts"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 100", name="confidence"),
        tenant_fk("document_id", "rec.document"),
        Index(None, "tenant_id", "document_id", "version"),
        Index(None, "status", "next_attempt_at"),
        {"schema": S},
    )

    document_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="queued")
    engine: Mapped[str] = mapped_column(String(12), nullable=False)
    job_id: Mapped[str | None] = mapped_column(String(100))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(500))
    text: Mapped[str | None] = mapped_column(LongText())
    confidence: Mapped[float | None] = mapped_column(Float)
    pages: Mapped[int | None] = mapped_column(Integer)
    finished_at: Mapped[datetime | None]


SCAN_STATUSES = ("review", "filed")


class CaptureScan(Base, TenantScoped):
    """A multi-document scan (several documents behind separator and cover sheets), kept with its
    SHA-256 while its operator reviews how it is split, then filed as documents."""

    __tablename__ = "capture_scan"
    __audit_entity__ = "capture_scan"
    __table_args__ = (
        CheckConstraint(_in("status", SCAN_STATUSES), name="status"),
        CheckConstraint("pages >= 1", name="pages"),
        UniqueConstraint("tenant_id", "blob_key"),
        tenant_fk("batch_id", "rec.digitisation_batch"),
        Index(None, "tenant_id", "batch_id", "status"),
        {"schema": S},
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    blob_key: Mapped[str] = mapped_column(String(200), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime: Mapped[str] = mapped_column(String(40), nullable=False)
    original_name: Mapped[str | None] = mapped_column(String(255))
    pages: Mapped[int] = mapped_column(Integer, nullable=False)
    # [{"first", "last", "doc_type", "file_id", "title", "note"}], as detected then corrected.
    parts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="review")
    filed_at: Mapped[datetime | None]
    filed_documents: Mapped[int | None] = mapped_column(Integer)


class DigitisationContract(Base, TenantScoped):
    """A contract for scanning by an outside firm: its rates per page and per document."""

    __tablename__ = "digitisation_contract"
    __audit_entity__ = "digitisation_contract"
    __table_args__ = (
        UniqueConstraint("tenant_id", "contract_reference"),
        UniqueConstraint("id", "tenant_id"),
        CheckConstraint("rate_per_page >= 0 AND rate_per_document >= 0", name="rates"),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="dates"),
        CheckConstraint(_in("status", ("active", "closed")), name="status"),
        {"schema": S},
    )

    contract_reference: Mapped[str] = mapped_column(String(60), nullable=False)
    contractor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    rate_per_page: Mapped[int] = mapped_column(Integer, nullable=False)  # minor units (kobo)
    rate_per_document: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    starts_on: Mapped[date] = mapped_column(nullable=False)
    ends_on: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="active")
    demo: Mapped[bool] = mapped_column(nullable=False, default=False)


STATEMENT_STATUSES = ("draft", "approved", "rejected")


class BillingStatement(Base, TenantScoped):
    """What a contractor is owed for one accepted batch, at the contract's rates (CEDA §6.3).
    Drawn up when the batch passes its check; approved or rejected by the records officer."""

    __tablename__ = "billing_statement"
    __audit_entity__ = "billing_statement"
    __table_args__ = (
        UniqueConstraint("tenant_id", "statement_number"),
        UniqueConstraint("tenant_id", "batch_id"),
        CheckConstraint(_in("status", STATEMENT_STATUSES), name="status"),
        CheckConstraint("pages >= 0 AND documents >= 0 AND amount >= 0", name="amounts"),
        tenant_fk("contract_id", "rec.digitisation_contract"),
        tenant_fk("batch_id", "rec.digitisation_batch"),
        Index(None, "tenant_id", "contract_id", "status"),
        {"schema": S},
    )

    statement_number: Mapped[str] = mapped_column(String(20), nullable=False)  # DBS-2026-000001
    contract_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    pages: Mapped[int] = mapped_column(Integer, nullable=False)
    documents: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_per_page: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_per_document: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[int] = mapped_column(BigInt, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="draft")
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(255))


class ShareLink(Base, TenantScoped):
    """A time-limited link that lets one outside party (an examination body, a court) open one
    document. Only the SHA-256 of its token is kept. Every use is a disclosure."""

    __tablename__ = "share_link"
    __audit_entity__ = "share_link"
    __table_args__ = (
        UniqueConstraint("token_hash"),
        UniqueConstraint("id", "tenant_id"),
        tenant_fk("document_id", "rec.document"),
        Index(None, "tenant_id", "document_id"),
        {"schema": S},
    )

    document_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[uuid.UUID | None]
    opened: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Disclosure(Base, TenantScoped, Evidential):
    """The disclosure log (CEDA §8.4): a share link created, opened by its recipient, revoked."""

    __tablename__ = "record_disclosure"
    __audit_entity__ = "record_disclosure"
    __table_args__ = (
        CheckConstraint(_in("action", ("created", "opened", "revoked")), name="action"),
        tenant_fk("share_link_id", "rec.share_link"),
        tenant_fk("document_id", "rec.document"),
        Index(None, "tenant_id", "document_id"),
        {"schema": S},
    )

    share_link_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    recipient: Mapped[str] = mapped_column(String(200), nullable=False)
    user_id: Mapped[uuid.UUID | None]  # who created or revoked it; None when the recipient opens
    at: Mapped[datetime] = mapped_column(nullable=False)


class IntegrityIncident(Base, TenantScoped):
    """A stored file that no longer matches its SHA-256, or is missing (ADR-027 §5)."""

    __tablename__ = "integrity_incident"
    __audit_entity__ = "integrity_incident"
    __table_args__ = (
        CheckConstraint(_in("kind", ("mismatch", "missing")), name="kind"),
        CheckConstraint(_in("status", ("open", "resolved")), name="status"),
        tenant_fk("version_id", "rec.document_version"),
        tenant_fk("document_id", "rec.document"),
        Index(None, "tenant_id", "status"),
        {"schema": S},
    )

    version_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    expected_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_sha256: Mapped[str | None] = mapped_column(String(64))
    detected_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="open")
    resolved_by: Mapped[uuid.UUID | None]
    resolved_at: Mapped[datetime | None]
    resolution: Mapped[str | None] = mapped_column(String(255))


class IntegritySweep(Base, TenantScoped):
    """Where the periodic integrity sweep of a tenant's stored files has got to."""

    __tablename__ = "integrity_sweep"
    __audit_entity__ = "integrity_sweep"
    __table_args__ = (UniqueConstraint("tenant_id"), {"schema": S})

    after_version_id: Mapped[uuid.UUID | None]  # resume after this version (None: from start)
    checked: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # full cycles done
    last_run_at: Mapped[datetime | None]


TRANSFER_STATUSES = ("draft", "approved", "handed_over", "received", "cancelled")


class ArchiveTransfer(Base, TenantScoped):
    """A consignment of digitised paper files going to the Abia State Archives (State decision,
    11 December 2026): prepared by the records officer, approved by a second person, handed over
    with a transfer reference, and received by a State Archives officer."""

    __tablename__ = "archive_transfer"
    __audit_entity__ = "archive_transfer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "consignment_number"),
        UniqueConstraint("id", "tenant_id"),
        CheckConstraint(_in("status", TRANSFER_STATUSES), name="status"),
        CheckConstraint("boxes >= 1", name="boxes"),
        Index(None, "tenant_id", "institution_id", "status"),
        {"schema": S},
    )

    consignment_number: Mapped[str] = mapped_column(String(20), nullable=False)  # ATC-2026-…
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    boxes: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    note: Mapped[str | None] = mapped_column(String(255))
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[datetime | None]
    transfer_reference: Mapped[str | None] = mapped_column(String(60))
    handed_over_on: Mapped[date | None]
    handed_over_by: Mapped[uuid.UUID | None]
    received_by: Mapped[uuid.UUID | None]
    received_at: Mapped[datetime | None]
    receipt_note: Mapped[str | None] = mapped_column(String(255))


class ArchiveTransferItem(Base, TenantScoped):
    """One paper file in a consignment: its box, and what was digitised from it."""

    __tablename__ = "archive_transfer_item"
    __audit_entity__ = "archive_transfer_item"
    __table_args__ = (
        UniqueConstraint("tenant_id", "transfer_id", "file_id"),
        tenant_fk("transfer_id", "rec.archive_transfer"),
        tenant_fk("file_id", "rec.paper_file"),
        Index(None, "tenant_id", "file_id"),
        {"schema": S},
    )

    transfer_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    box: Mapped[str] = mapped_column(String(20), nullable=False)
    documents: Mapped[int] = mapped_column(Integer, nullable=False)
    pages: Mapped[int] = mapped_column(Integer, nullable=False)
    batches: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
