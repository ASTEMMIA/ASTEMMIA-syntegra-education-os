"""Transfer records and the learner portal (ADR-039): the record sealed when a transfer is
accepted, and the sending school's handover note on the request. Additive only.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-05 18:25:54.285908
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learner_transfer_record",
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("transfer_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column(
            "from_institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False
        ),
        sa.Column("to_institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("compiled_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("compiled_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["from_institution_id"],
            ["org.institution.id"],
            name=op.f("fk_learner_transfer_record_from_institution_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["learner_id"],
            ["acad.learner.id"],
            name=op.f("fk_learner_transfer_record_learner_id_learner"),
        ),
        sa.ForeignKeyConstraint(
            ["to_institution_id"],
            ["org.institution.id"],
            name=op.f("fk_learner_transfer_record_to_institution_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["transfer_id"],
            ["acad.learner_transfer.id"],
            name=op.f("fk_learner_transfer_record_transfer_id_learner_transfer"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learner_transfer_record")),
        sa.UniqueConstraint("transfer_id", name=op.f("uq_learner_transfer_record_transfer_id")),
        schema="acad",
    )
    op.create_index(
        op.f("ix_learner_transfer_record_tenant_id_learner_id"),
        "learner_transfer_record",
        ["tenant_id", "learner_id"],
        unique=False,
        schema="acad",
    )
    op.add_column(
        "learner_transfer",
        sa.Column("handover_note", sa.String(length=2000), nullable=True),
        schema="acad",
    )


def downgrade() -> None:
    op.drop_column("learner_transfer", "handover_note", schema="acad")
    op.drop_index(
        op.f("ix_learner_transfer_record_tenant_id_learner_id"),
        table_name="learner_transfer_record",
        schema="acad",
    )
    op.drop_table("learner_transfer_record", schema="acad")
