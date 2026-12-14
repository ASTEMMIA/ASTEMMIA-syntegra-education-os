"""Staff access (ADR-057): requests for administrator roles, waiting for a second
administrator. The new roles (non-teaching staff, education administrator) are added by
`syntegra sync-roles`, as built-in roles always are.

Expand-first: one new table. Nothing existing is rewritten.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-14 15:15:50
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_request",
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("user_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("role_code", sa.String(length=32), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("requested_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("decided_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=500), nullable=True),
        sa.Column("grant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending','approved','refused','cancelled')",
            name=op.f("ck_access_request_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["iam.app_user.id"], name=op.f("fk_access_request_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_request")),
        schema="iam",
    )
    op.create_index(
        op.f("ix_access_request_tenant_id_status"),
        "access_request",
        ["tenant_id", "status"],
        unique=False,
        schema="iam",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_access_request_tenant_id_status"), table_name="access_request", schema="iam"
    )
    op.drop_table("access_request", schema="iam")
