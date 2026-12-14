"""Certificate reissue portal (ADR-058): past students' applications to reissue a lost or
misplaced certificate, with their checks, documents and payment; and one attachment on an
outbound email (the reissued certificate), wiped once sent.

Expand-first: one new table and three nullable columns. Nothing existing is rewritten.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-14 17:57:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import syntegra.platform.db

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reissue_application",
        sa.Column("reference", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=10), nullable=False),
        sa.Column("circumstances", sa.String(length=1000), nullable=False),
        sa.Column("certificate_no_given", sa.String(length=24), nullable=True),
        sa.Column(
            "nin_enc",
            sa.LargeBinary(length=255).with_variant(sa.VARBINARY(length=255), "mysql"),
            nullable=False,
        ),
        sa.Column(
            "nin_hmac",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=False,
        ),
        sa.Column("nin_suffix", sa.String(length=4), nullable=False),
        sa.Column(
            "bvn_enc",
            sa.LargeBinary(length=255).with_variant(sa.VARBINARY(length=255), "mysql"),
            nullable=True,
        ),
        sa.Column(
            "bvn_hmac",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=True,
        ),
        sa.Column(
            "token_hash",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=False,
        ),
        sa.Column(
            "code_hash",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=True,
        ),
        sa.Column("code_expires_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("code_attempts", sa.Integer(), nullable=False),
        sa.Column("email_confirmed_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column(
            "client_hash",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=False,
        ),
        sa.Column("documents", sa.JSON(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("certificate_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.Column("fee_minor", sa.Integer(), nullable=True),
        sa.Column("payment_ref", sa.String(length=40), nullable=True),
        sa.Column("paid_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("decided_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=500), nullable=True),
        sa.Column("request_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("new_certificate_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("issued_at", syntegra.platform.db.UTCDateTime(), nullable=True),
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
            "reason IN ('lost','misplaced')", name=op.f("ck_reissue_application_reason")
        ),
        sa.CheckConstraint(
            "status IN ('unconfirmed','choose','review','payment','paid','issued','rejected','refused','expired')",
            name=op.f("ck_reissue_application_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reissue_application")),
        sa.UniqueConstraint(
            "tenant_id", "reference", name=op.f("uq_reissue_application_tenant_id_reference")
        ),
        schema="acad",
    )
    op.create_index(
        op.f("ix_reissue_application_status_updated_at"),
        "reissue_application",
        ["status", "updated_at"],
        unique=False,
        schema="acad",
    )
    op.create_index(
        op.f("ix_reissue_application_tenant_id_nin_hmac"),
        "reissue_application",
        ["tenant_id", "nin_hmac"],
        unique=False,
        schema="acad",
    )
    op.create_index(
        op.f("ix_reissue_application_tenant_id_status"),
        "reissue_application",
        ["tenant_id", "status"],
        unique=False,
        schema="acad",
    )
    op.add_column(
        "outbound_email",
        sa.Column("attachment_name", sa.String(length=120), nullable=True),
        schema="ops",
    )
    op.add_column(
        "outbound_email",
        sa.Column("attachment_mime", sa.String(length=64), nullable=True),
        schema="ops",
    )
    op.add_column(
        "outbound_email",
        sa.Column(
            "attachment", sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql"), nullable=True
        ),
        schema="ops",
    )


def downgrade() -> None:
    op.drop_column("outbound_email", "attachment", schema="ops")
    op.drop_column("outbound_email", "attachment_mime", schema="ops")
    op.drop_column("outbound_email", "attachment_name", schema="ops")
    op.drop_index(
        op.f("ix_reissue_application_tenant_id_status"),
        table_name="reissue_application",
        schema="acad",
    )
    op.drop_index(
        op.f("ix_reissue_application_tenant_id_nin_hmac"),
        table_name="reissue_application",
        schema="acad",
    )
    op.drop_index(
        op.f("ix_reissue_application_status_updated_at"),
        table_name="reissue_application",
        schema="acad",
    )
    op.drop_table("reissue_application", schema="acad")
