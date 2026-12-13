"""The private education providers portal (ADR-054): provider accounts that own several
schools, supporting documents for registration applications, the regulator's requests for
information (which stop the stage's clock), and the link from a private school's register entry
to its working record in its own tenant.

Expand-first: two new tables, and only nullable new columns on org.institution and
org.registration_application. Nothing existing is rewritten.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-13 13:51:43
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "private_provider",
        sa.Column("reference", sa.String(length=20), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("cac_number", sa.String(length=20), nullable=True),
        sa.Column("contact_name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("user_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column(
            "email_token_hash",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=True,
        ),
        sa.Column("email_token_expires_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("verification_sends", sa.Integer(), nullable=False),
        sa.Column("last_verification_sent_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("verified_at", syntegra.platform.db.UTCDateTime(), nullable=True),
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
            "kind IN ('proprietor','organisation','individual')",
            name=op.f("ck_private_provider_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('pending','active','suspended')", name=op.f("ck_private_provider_status")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["iam.app_user.id"], name=op.f("fk_private_provider_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_private_provider")),
        sa.UniqueConstraint("email_token_hash", name=op.f("uq_private_provider_email_token_hash")),
        sa.UniqueConstraint("tenant_id", "email", name=op.f("uq_private_provider_tenant_id_email")),
        sa.UniqueConstraint(
            "tenant_id", "reference", name=op.f("uq_private_provider_tenant_id_reference")
        ),
        schema="org",
    )
    op.create_table(
        "application_document",
        sa.Column("application_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=False),
        sa.Column("mime", sa.String(length=64), nullable=False),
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
            "kind IN ('cac_certificate','premises','safety','other')",
            name=op.f("ck_application_document_kind"),
        ),
        sa.CheckConstraint(
            "scan_status IN ('clean','pending','infected')",
            name=op.f("ck_application_document_scan_status"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["org.registration_application.id"],
            name=op.f("fk_application_document_application_id_registration_application"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_document")),
        schema="org",
    )
    op.create_index(
        op.f("ix_application_document_tenant_id_application_id"),
        "application_document",
        ["tenant_id", "application_id"],
        unique=False,
        schema="org",
    )
    op.add_column(
        "institution",
        sa.Column(
            "operational_institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True
        ),
        schema="org",
    )
    op.add_column(
        "registration_application",
        sa.Column("provider_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        schema="org",
    )
    op.add_column(
        "registration_application",
        sa.Column("stage_due_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        schema="org",
    )
    op.add_column(
        "registration_application",
        sa.Column("info_request", sa.String(length=1000), nullable=True),
        schema="org",
    )
    op.add_column(
        "registration_application",
        sa.Column("info_requested_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        schema="org",
    )
    op.create_foreign_key(
        op.f("fk_registration_application_provider_id_private_provider"),
        "registration_application",
        "private_provider",
        ["provider_id"],
        ["id"],
        source_schema="org",
        referent_schema="org",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_registration_application_provider_id_private_provider"),
        "registration_application",
        schema="org",
        type_="foreignkey",
    )
    op.drop_column("registration_application", "info_requested_at", schema="org")
    op.drop_column("registration_application", "info_request", schema="org")
    op.drop_column("registration_application", "stage_due_at", schema="org")
    op.drop_column("registration_application", "provider_id", schema="org")
    op.drop_column("institution", "operational_institution_id", schema="org")
    op.drop_index(
        op.f("ix_application_document_tenant_id_application_id"),
        table_name="application_document",
        schema="org",
    )
    op.drop_table("application_document", schema="org")
    op.drop_table("private_provider", schema="org")
