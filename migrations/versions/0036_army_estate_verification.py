"""Army estate (ADR-049): Training and Doctrine Command school types (training schools and medical
schools), vocational centres, and whether each Army school record is confirmed or still to
confirm, with its sources. Additive: the new columns have defaults and the school-type check only widens.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-06 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

S = "org"
T = "military_school"
OLD = "'CCS', 'NAPS', 'ACS', 'NAOWA', 'CSS', 'CSSS', 'CSTS', 'CDSS', 'NMS', 'AEC', 'NACOE', 'NATI', 'NAU', 'ACAD'"
NEW = OLD.replace("'CDSS', ", "'CDSS', 'VOC', ") + ", 'TRG', 'MED'"


def upgrade() -> None:
    op.add_column(
        T,
        sa.Column("verification", sa.String(12), nullable=False, server_default="confirmed"),
        schema=S,
    )
    op.add_column(T, sa.Column("verification_note", sa.String(500), nullable=True), schema=S)
    op.add_column(T, sa.Column("sources", sa.Text(), nullable=True), schema=S)
    op.create_check_constraint(
        "verification", T, "verification IN ('confirmed', 'to_confirm')", schema=S
    )
    op.drop_constraint(op.f("ck_military_school_school_type"), T, schema=S, type_="check")
    op.create_check_constraint("school_type", T, f"school_type IN ({NEW})", schema=S)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_military_school_school_type"), T, schema=S, type_="check")
    op.create_check_constraint("school_type", T, f"school_type IN ({OLD})", schema=S)
    op.drop_constraint(op.f("ck_military_school_verification"), T, schema=S, type_="check")
    op.drop_column(T, "sources", schema=S)
    op.drop_column(T, "verification_note", schema=S)
    op.drop_column(T, "verification", schema=S)
