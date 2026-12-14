"""Curriculum catalogue (ADR-059): a record of each load of curriculum content into a curriculum
version, with its catalogue source, licence, permission reference, file checksum and loader.

Expand-first: one new table. Nothing existing is rewritten.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-14 18:59:59
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "curriculum_source_load",
        sa.Column("version_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("source_id", sa.String(length=60), nullable=False),
        sa.Column("licence", sa.String(length=20), nullable=False),
        sa.Column("permission_ref", sa.String(length=200), nullable=True),
        sa.Column("file_name", sa.String(length=200), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("topics_added", sa.Integer(), nullable=False),
        sa.Column("topics_skipped", sa.Integer(), nullable=False),
        sa.Column("loaded_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("loaded_at", syntegra.platform.db.UTCDateTime(), nullable=False),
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
            "topics_added >= 0 AND topics_skipped >= 0",
            name=op.f("ck_curriculum_source_load_counts"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["acad.curriculum_version.id"],
            name=op.f("fk_curriculum_source_load_version_id_curriculum_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_curriculum_source_load")),
        schema="acad",
    )
    op.create_index(
        op.f("ix_curriculum_source_load_tenant_id_version_id"),
        "curriculum_source_load",
        ["tenant_id", "version_id"],
        unique=False,
        schema="acad",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_curriculum_source_load_tenant_id_version_id"),
        table_name="curriculum_source_load",
        schema="acad",
    )
    op.drop_table("curriculum_source_load", schema="acad")
