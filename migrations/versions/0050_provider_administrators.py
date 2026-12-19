"""Provider administrators (ADR-054): more than one administrator per private provider, each
invited by email and signed in like the founding account; removed ones are kept.

Expand-first: one new table. Nothing existing is rewritten.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-18 18:33:29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_administrator",
        sa.Column("provider_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("user_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("invited_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("invited_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column(
            "invite_token_hash",
            sa.LargeBinary(length=32).with_variant(sa.BINARY(length=32), "mysql"),
            nullable=True,
        ),
        sa.Column("invite_expires_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("accepted_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("removed_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("removed_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("removal_reason", sa.String(length=300), nullable=True),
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
            "status IN ('invited','active','removed')",
            name=op.f("ck_provider_administrator_status"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["org.private_provider.id"],
            name=op.f("fk_provider_administrator_provider_id_private_provider"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["iam.app_user.id"],
            name=op.f("fk_provider_administrator_user_id_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_administrator")),
        sa.UniqueConstraint(
            "invite_token_hash", name=op.f("uq_provider_administrator_invite_token_hash")
        ),
        schema="org",
    )
    op.create_index(
        op.f("ix_provider_administrator_tenant_id_email"),
        "provider_administrator",
        ["tenant_id", "email"],
        unique=False,
        schema="org",
    )
    op.create_index(
        op.f("ix_provider_administrator_tenant_id_provider_id_status"),
        "provider_administrator",
        ["tenant_id", "provider_id", "status"],
        unique=False,
        schema="org",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_provider_administrator_tenant_id_provider_id_status"),
        table_name="provider_administrator",
        schema="org",
    )
    op.drop_index(
        op.f("ix_provider_administrator_tenant_id_email"),
        table_name="provider_administrator",
        schema="org",
    )
    op.drop_table("provider_administrator", schema="org")
