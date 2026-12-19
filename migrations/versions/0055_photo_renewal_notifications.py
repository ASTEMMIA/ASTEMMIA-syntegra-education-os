"""Passport photo renewal reminders (ADR-066): a "photos" notification category.

Expand-only: the category check on msg.notification is widened to allow the new value; every
existing value stays allowed. Downgrading removes the reminders first, then narrows the check.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-19 11:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

S = "msg"
OLD = (
    "'message','announcement','emergency','fees','attendance','results','behaviour','send','system'"
)
NEW = OLD + ",'photos'"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_notification_category"), "notification", schema=S, type_="check")
    op.create_check_constraint("category", "notification", f"category IN ({NEW})", schema=S)


def downgrade() -> None:
    op.execute("DELETE FROM msg.notification WHERE category = 'photos'")
    op.drop_constraint(op.f("ck_notification_category"), "notification", schema=S, type_="check")
    op.create_check_constraint("category", "notification", f"category IN ({OLD})", schema=S)
