"""School expenses and the monthly bank reconciliation (ADR-061): spending recorded by the bursar
and approved by a second officer, and each month's bank statement against the books.

Expand-first: two new tables. Nothing existing is rewritten.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-15 10:50:03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import syntegra.platform.db

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bank_reconciliation",
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column(
            "statement_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column(
            "book_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column(
            "income_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column(
            "spent_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("reconciled_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("reconciled_at", syntegra.platform.db.UTCDateTime(), nullable=False),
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
            "status IN ('reconciled','difference')", name=op.f("ck_bank_reconciliation_status")
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_bank_reconciliation_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_reconciliation")),
        schema="fin",
    )
    op.create_index(
        op.f("ix_bank_reconciliation_tenant_id_institution_id_month"),
        "bank_reconciliation",
        ["tenant_id", "institution_id", "month"],
        unique=False,
        schema="fin",
    )
    op.create_table(
        "expense",
        sa.Column("number", sa.String(length=20), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("spent_on", sa.Date(), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("payee", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column(
            "amount_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("method", sa.String(length=14), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("recorded_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("recorded_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("decided_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=300), nullable=True),
        sa.Column("journal_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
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
            "method IN ('bank_transfer','cash','cheque','pos')", name=op.f("ck_expense_method")
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected')", name=op.f("ck_expense_status")
        ),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_expense_amount")),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_expense_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expense")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_expense_tenant_id_number")),
        schema="fin",
    )
    op.create_index(
        op.f("ix_expense_tenant_id_institution_id_spent_on"),
        "expense",
        ["tenant_id", "institution_id", "spent_on"],
        unique=False,
        schema="fin",
    )
    op.create_index(
        op.f("ix_expense_tenant_id_institution_id_status"),
        "expense",
        ["tenant_id", "institution_id", "status"],
        unique=False,
        schema="fin",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_expense_tenant_id_institution_id_status"), table_name="expense", schema="fin"
    )
    op.drop_index(
        op.f("ix_expense_tenant_id_institution_id_spent_on"), table_name="expense", schema="fin"
    )
    op.drop_table("expense", schema="fin")
    op.drop_index(
        op.f("ix_bank_reconciliation_tenant_id_institution_id_month"),
        table_name="bank_reconciliation",
        schema="fin",
    )
    op.drop_table("bank_reconciliation", schema="fin")
