"""Video evidence and building repairs (ADR-056): one store for every video on the platform,
each with the name, time and description of the event it reports; and building repair reports
for government schools, routed to the works department over them.

Expand-first: two new tables. Nothing existing is rewritten.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-14 14:52:34
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "video_evidence",
        sa.Column("subject_type", sa.String(length=12), nullable=False),
        sa.Column("subject_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("stage", sa.String(length=10), nullable=False),
        sa.Column("area_code", sa.String(length=16), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("occurred_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=False),
        sa.Column("mime", sa.String(length=32), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("blob_key", sa.String(length=200), nullable=False),
        sa.Column("scan_status", sa.String(length=8), nullable=False),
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
            "scan_status IN ('clean','pending','infected')",
            name=op.f("ck_video_evidence_scan_status"),
        ),
        sa.CheckConstraint(
            "stage IN ('evidence','reported','completed')", name=op.f("ck_video_evidence_stage")
        ),
        sa.CheckConstraint(
            "subject_type IN ('inspection','repair')", name=op.f("ck_video_evidence_subject")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_evidence")),
        schema="ops",
    )
    op.create_index(
        op.f("ix_video_evidence_scan_status"),
        "video_evidence",
        ["scan_status"],
        unique=False,
        schema="ops",
    )
    op.create_index(
        op.f("ix_video_evidence_tenant_id_subject_type_subject_id"),
        "video_evidence",
        ["tenant_id", "subject_type", "subject_id"],
        unique=False,
        schema="ops",
    )
    op.create_table(
        "repair_report",
        sa.Column("reference", sa.String(length=20), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("urgency", sa.String(length=10), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("observed_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("reported_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("assigned_to", sa.String(length=120), nullable=True),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("completed_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("closed_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("history", sa.JSON(), nullable=False),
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
            "category IN ('roof','walls','floor','doors_windows','toilets','water','electrical','furniture','fence','other')",
            name=op.f("ck_repair_report_category"),
        ),
        sa.CheckConstraint(
            "status IN ('reported','scheduled','in_progress','completed','verified','declined')",
            name=op.f("ck_repair_report_status"),
        ),
        sa.CheckConstraint(
            "urgency IN ('routine','urgent','emergency')", name=op.f("ck_repair_report_urgency")
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_repair_report_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_repair_report")),
        sa.UniqueConstraint(
            "tenant_id", "reference", name=op.f("uq_repair_report_tenant_id_reference")
        ),
        schema="infra",
    )
    op.create_index(
        op.f("ix_repair_report_tenant_id_institution_id"),
        "repair_report",
        ["tenant_id", "institution_id"],
        unique=False,
        schema="infra",
    )
    op.create_index(
        op.f("ix_repair_report_tenant_id_status_reported_at"),
        "repair_report",
        ["tenant_id", "status", "reported_at"],
        unique=False,
        schema="infra",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_repair_report_tenant_id_status_reported_at"),
        table_name="repair_report",
        schema="infra",
    )
    op.drop_index(
        op.f("ix_repair_report_tenant_id_institution_id"),
        table_name="repair_report",
        schema="infra",
    )
    op.drop_table("repair_report", schema="infra")
    op.drop_index(
        op.f("ix_video_evidence_tenant_id_subject_type_subject_id"),
        table_name="video_evidence",
        schema="ops",
    )
    op.drop_index(op.f("ix_video_evidence_scan_status"), table_name="video_evidence", schema="ops")
    op.drop_table("video_evidence", schema="ops")
