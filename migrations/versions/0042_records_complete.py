"""Documents and records, complete (ADR-053): OCR runs per version, multi-document scans split
at separator and cover sheets, digitisation contracts and billing statements, share links and
the disclosure log, integrity incidents and the sweep's position; consignments of digitised
paper files to the Abia State Archives; ranked search (a FULLTEXT index
on the search text, and a search revision per document for the index worker).

Expand-first: only new tables, nullable or defaulted new columns, new unique keys and indexes.
The (id, tenant_id) unique keys let the new tables' foreign keys carry the tenant. Adding the
first FULLTEXT index rebuilds rec.document (InnoDB adds its FTS_DOC_ID column).

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-11 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import syntegra.platform.db

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


KIND_OLD = "kind IN ('issue','return','pass','external_out')"
KIND_NEW = "kind IN ('issue','return','pass','external_out','to_archives')"


def upgrade() -> None:
    op.create_unique_constraint(
        op.f("uq_paper_file_id_tenant_id"), "paper_file", ["id", "tenant_id"], schema="rec"
    )
    # A paper file's custody moves to the State Archives (State decision, 11 December 2026).
    op.drop_constraint(op.f("ck_file_movement_kind"), "file_movement", schema="rec", type_="check")
    op.create_check_constraint("kind", "file_movement", KIND_NEW, schema="rec")
    op.add_column(
        "digitisation_batch",
        sa.Column("contract_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        schema="rec",
    )
    op.create_unique_constraint(
        op.f("uq_digitisation_batch_id_tenant_id"),
        "digitisation_batch",
        ["id", "tenant_id"],
        schema="rec",
    )
    op.add_column(
        "document",
        sa.Column("search_revision", sa.Integer(), server_default="0", nullable=False),
        schema="rec",
    )
    op.add_column(
        "document",
        sa.Column("indexed_revision", sa.Integer(), server_default="0", nullable=False),
        schema="rec",
    )
    op.create_index(
        "ft_document_search_text",
        "document",
        ["search_text"],
        unique=False,
        schema="rec",
        mysql_prefix="FULLTEXT",
    )
    op.create_index(
        op.f("ix_document_tenant_id_search_revision"),
        "document",
        ["tenant_id", "search_revision"],
        unique=False,
        schema="rec",
    )
    op.create_unique_constraint(
        op.f("uq_document_id_tenant_id"), "document", ["id", "tenant_id"], schema="rec"
    )
    op.create_unique_constraint(
        op.f("uq_document_version_id_tenant_id"),
        "document_version",
        ["id", "tenant_id"],
        schema="rec",
    )
    op.create_table(
        "digitisation_contract",
        sa.Column("contract_reference", sa.String(length=60), nullable=False),
        sa.Column("contractor_name", sa.String(length=200), nullable=False),
        sa.Column("rate_per_page", sa.Integer(), nullable=False),
        sa.Column("rate_per_document", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('active','closed')", name=op.f("ck_digitisation_contract_status")
        ),
        sa.CheckConstraint(
            "ends_on IS NULL OR ends_on >= starts_on", name=op.f("ck_digitisation_contract_dates")
        ),
        sa.CheckConstraint(
            "rate_per_page >= 0 AND rate_per_document >= 0",
            name=op.f("ck_digitisation_contract_rates"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_digitisation_contract")),
        sa.UniqueConstraint("id", "tenant_id", name=op.f("uq_digitisation_contract_id_tenant_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "contract_reference",
            name=op.f("uq_digitisation_contract_tenant_id_contract_reference"),
        ),
        schema="rec",
    )
    op.create_foreign_key(
        op.f("fk_digitisation_batch_contract_id_digitisation_contract"),
        "digitisation_batch",
        "digitisation_contract",
        ["contract_id", "tenant_id"],
        ["id", "tenant_id"],
        source_schema="rec",
        referent_schema="rec",
    )
    op.create_table(
        "integrity_sweep",
        sa.Column("after_version_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("checked", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("passes", sa.Integer(), nullable=False),
        sa.Column("last_run_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integrity_sweep")),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_integrity_sweep_tenant_id")),
        schema="rec",
    )
    op.create_table(
        "billing_statement",
        sa.Column("statement_number", sa.String(length=20), nullable=False),
        sa.Column("contract_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("batch_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("documents", sa.Integer(), nullable=False),
        sa.Column("rate_per_page", sa.Integer(), nullable=False),
        sa.Column("rate_per_document", sa.Integer(), nullable=False),
        sa.Column("amount", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("decided_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=255), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft','approved','rejected')", name=op.f("ck_billing_statement_status")
        ),
        sa.CheckConstraint(
            "pages >= 0 AND documents >= 0 AND amount >= 0",
            name=op.f("ck_billing_statement_amounts"),
        ),
        sa.ForeignKeyConstraint(
            ["batch_id", "tenant_id"],
            ["rec.digitisation_batch.id", "rec.digitisation_batch.tenant_id"],
            name=op.f("fk_billing_statement_batch_id_digitisation_batch"),
        ),
        sa.ForeignKeyConstraint(
            ["contract_id", "tenant_id"],
            ["rec.digitisation_contract.id", "rec.digitisation_contract.tenant_id"],
            name=op.f("fk_billing_statement_contract_id_digitisation_contract"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_statement")),
        sa.UniqueConstraint(
            "tenant_id", "batch_id", name=op.f("uq_billing_statement_tenant_id_batch_id")
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "statement_number",
            name=op.f("uq_billing_statement_tenant_id_statement_number"),
        ),
        schema="rec",
    )
    op.create_index(
        op.f("ix_billing_statement_tenant_id_contract_id_status"),
        "billing_statement",
        ["tenant_id", "contract_id", "status"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "capture_scan",
        sa.Column("batch_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("blob_key", sa.String(length=200), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("mime", sa.String(length=40), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("parts", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("filed_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("filed_documents", sa.Integer(), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint("status IN ('review','filed')", name=op.f("ck_capture_scan_status")),
        sa.CheckConstraint("pages >= 1", name=op.f("ck_capture_scan_pages")),
        sa.ForeignKeyConstraint(
            ["batch_id", "tenant_id"],
            ["rec.digitisation_batch.id", "rec.digitisation_batch.tenant_id"],
            name=op.f("fk_capture_scan_batch_id_digitisation_batch"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_capture_scan")),
        sa.UniqueConstraint(
            "tenant_id", "blob_key", name=op.f("uq_capture_scan_tenant_id_blob_key")
        ),
        schema="rec",
    )
    op.create_index(
        op.f("ix_capture_scan_tenant_id_batch_id_status"),
        "capture_scan",
        ["tenant_id", "batch_id", "status"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "ocr_run",
        sa.Column("document_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("engine", sa.String(length=12), nullable=False),
        sa.Column("job_id", sa.String(length=100), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column(
            "text",
            sa.String(length=1000000).with_variant(mysql.MEDIUMTEXT(), "mysql"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=True),
        sa.Column("finished_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued','running','done','failed')", name=op.f("ck_ocr_run_status")
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_ocr_run_attempts")),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence BETWEEN 0 AND 100", name=op.f("ck_ocr_run_confidence")
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["rec.document.id", "rec.document.tenant_id"],
            name=op.f("fk_ocr_run_document_id_document"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ocr_run")),
        schema="rec",
    )
    op.create_index(
        op.f("ix_ocr_run_status_next_attempt_at"),
        "ocr_run",
        ["status", "next_attempt_at"],
        unique=False,
        schema="rec",
    )
    op.create_index(
        op.f("ix_ocr_run_tenant_id_document_id_version"),
        "ocr_run",
        ["tenant_id", "document_id", "version"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "share_link",
        sa.Column("document_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("recipient", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("expires_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("revoked_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("revoked_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("opened", sa.Integer(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["rec.document.id", "rec.document.tenant_id"],
            name=op.f("fk_share_link_document_id_document"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_share_link")),
        sa.UniqueConstraint("id", "tenant_id", name=op.f("uq_share_link_id_tenant_id")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_share_link_token_hash")),
        schema="rec",
    )
    op.create_index(
        op.f("ix_share_link_tenant_id_document_id"),
        "share_link",
        ["tenant_id", "document_id"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "record_disclosure",
        sa.Column("share_link_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("document_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("recipient", sa.String(length=200), nullable=False),
        sa.Column("user_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "action IN ('created','opened','revoked')", name=op.f("ck_record_disclosure_action")
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["rec.document.id", "rec.document.tenant_id"],
            name=op.f("fk_record_disclosure_document_id_document"),
        ),
        sa.ForeignKeyConstraint(
            ["share_link_id", "tenant_id"],
            ["rec.share_link.id", "rec.share_link.tenant_id"],
            name=op.f("fk_record_disclosure_share_link_id_share_link"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_record_disclosure")),
        schema="rec",
    )
    op.create_index(
        op.f("ix_record_disclosure_tenant_id_document_id"),
        "record_disclosure",
        ["tenant_id", "document_id"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "integrity_incident",
        sa.Column("version_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("document_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("expected_sha256", sa.String(length=64), nullable=False),
        sa.Column("actual_sha256", sa.String(length=64), nullable=True),
        sa.Column("detected_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("resolved_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("resolved_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("resolution", sa.String(length=255), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "kind IN ('mismatch','missing')", name=op.f("ck_integrity_incident_kind")
        ),
        sa.CheckConstraint(
            "status IN ('open','resolved')", name=op.f("ck_integrity_incident_status")
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["rec.document.id", "rec.document.tenant_id"],
            name=op.f("fk_integrity_incident_document_id_document"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id", "tenant_id"],
            ["rec.document_version.id", "rec.document_version.tenant_id"],
            name=op.f("fk_integrity_incident_version_id_document_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integrity_incident")),
        schema="rec",
    )
    op.create_index(
        op.f("ix_integrity_incident_tenant_id_status"),
        "integrity_incident",
        ["tenant_id", "status"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "archive_transfer",
        sa.Column("consignment_number", sa.String(length=20), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("boxes", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.Column("approved_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("approved_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("transfer_reference", sa.String(length=60), nullable=True),
        sa.Column("handed_over_on", sa.Date(), nullable=True),
        sa.Column("handed_over_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("received_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("received_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("receipt_note", sa.String(length=255), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft','approved','handed_over','received','cancelled')",
            name=op.f("ck_archive_transfer_status"),
        ),
        sa.CheckConstraint("boxes >= 1", name=op.f("ck_archive_transfer_boxes")),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_archive_transfer_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_archive_transfer")),
        sa.UniqueConstraint("id", "tenant_id", name=op.f("uq_archive_transfer_id_tenant_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "consignment_number",
            name=op.f("uq_archive_transfer_tenant_id_consignment_number"),
        ),
        schema="rec",
    )
    op.create_index(
        op.f("ix_archive_transfer_tenant_id_institution_id_status"),
        "archive_transfer",
        ["tenant_id", "institution_id", "status"],
        unique=False,
        schema="rec",
    )
    op.create_table(
        "archive_transfer_item",
        sa.Column("transfer_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("file_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("box", sa.String(length=20), nullable=False),
        sa.Column("documents", sa.Integer(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("batches", sa.JSON(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["file_id", "tenant_id"],
            ["rec.paper_file.id", "rec.paper_file.tenant_id"],
            name=op.f("fk_archive_transfer_item_file_id_paper_file"),
        ),
        sa.ForeignKeyConstraint(
            ["transfer_id", "tenant_id"],
            ["rec.archive_transfer.id", "rec.archive_transfer.tenant_id"],
            name=op.f("fk_archive_transfer_item_transfer_id_archive_transfer"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_archive_transfer_item")),
        sa.UniqueConstraint(
            "tenant_id",
            "transfer_id",
            "file_id",
            name=op.f("uq_archive_transfer_item_tenant_id_transfer_id_file_id"),
        ),
        schema="rec",
    )
    op.create_index(
        op.f("ix_archive_transfer_item_tenant_id_file_id"),
        "archive_transfer_item",
        ["tenant_id", "file_id"],
        unique=False,
        schema="rec",
    )


def downgrade() -> None:
    for table in (
        "archive_transfer_item",
        "archive_transfer",
        "integrity_incident",
        "record_disclosure",
        "share_link",
        "ocr_run",
        "capture_scan",
        "billing_statement",
        "integrity_sweep",
    ):
        op.drop_table(table, schema="rec")
    op.drop_constraint(
        op.f("fk_digitisation_batch_contract_id_digitisation_contract"),
        "digitisation_batch",
        schema="rec",
        type_="foreignkey",
    )
    op.drop_table("digitisation_contract", schema="rec")
    op.drop_constraint(
        op.f("uq_document_version_id_tenant_id"), "document_version", schema="rec", type_="unique"
    )
    op.drop_constraint(op.f("uq_document_id_tenant_id"), "document", schema="rec", type_="unique")
    op.drop_index(op.f("ix_document_tenant_id_search_revision"), "document", schema="rec")
    op.drop_index("ft_document_search_text", "document", schema="rec")
    op.drop_column("document", "indexed_revision", schema="rec")
    op.drop_column("document", "search_revision", schema="rec")
    op.drop_constraint(
        op.f("uq_digitisation_batch_id_tenant_id"),
        "digitisation_batch",
        schema="rec",
        type_="unique",
    )
    op.drop_column("digitisation_batch", "contract_id", schema="rec")
    op.drop_constraint(op.f("ck_file_movement_kind"), "file_movement", schema="rec", type_="check")
    op.create_check_constraint("kind", "file_movement", KIND_OLD, schema="rec")
    op.drop_constraint(
        op.f("uq_paper_file_id_tenant_id"), "paper_file", schema="rec", type_="unique"
    )
