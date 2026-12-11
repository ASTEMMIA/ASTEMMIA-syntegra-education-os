"""Primary 5 ends primary education in Army and Command Schools (ADR-049): a certificate may close
Primary 5 where the curriculum has no Primary 6. Expand-first: the qualification year check only
widens.

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-11 18:30:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

S = "acad"
T = "qualification"
OLD = "kind = 'micro_credential' OR year_code IN ('P6','JSS3','SSS3')"
NEW = "kind = 'micro_credential' OR year_code IN ('P5','P6','JSS3','SSS3')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_qualification_year_code"), T, schema=S, type_="check")
    op.create_check_constraint("year_code", T, NEW, schema=S)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_qualification_year_code"), T, schema=S, type_="check")
    op.create_check_constraint("year_code", T, OLD, schema=S)
