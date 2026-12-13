"""Payment channels, school payment accounts and authorised deposits (ADR-055): each school's
(or regulator's) own payment account with its encrypted gateway secret, bank details, channels
and webhook key; deposit claims awaiting a second officer's authorisation; and the regulator's
registration fee on an application.

Expand-first: two new tables and one nullable column. Nothing existing is rewritten.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-13 14:47:01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import syntegra.platform.db

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "payment_account",
        sa.Column("gateway", sa.String(length=12), nullable=False),
        sa.Column(
            "secret_enc",
            sa.LargeBinary(length=512).with_variant(sa.VARBINARY(length=512), "mysql"),
            nullable=True,
        ),
        sa.Column("secret_hint", sa.String(length=8), nullable=True),
        sa.Column("webhook_key", sa.String(length=40), nullable=False),
        sa.Column("channels", sa.JSON(), nullable=False),
        sa.Column("bank_name", sa.String(length=80), nullable=True),
        sa.Column("account_name", sa.String(length=120), nullable=True),
        sa.Column("account_number", sa.String(length=10), nullable=True),
        sa.Column("instructions", sa.String(length=500), nullable=True),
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
        sa.CheckConstraint("gateway IN ('paystack')", name=op.f("ck_payment_account_gateway")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_account")),
        sa.UniqueConstraint(
            "tenant_id", "scope_node_id", name=op.f("uq_payment_account_tenant_id_scope_node_id")
        ),
        sa.UniqueConstraint("webhook_key", name=op.f("uq_payment_account_webhook_key")),
        schema="fin",
    )
    op.create_table(
        "deposit_claim",
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("invoice_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("channel", sa.String(length=14), nullable=False),
        sa.Column(
            "amount_minor", sa.BigInteger().with_variant(mysql.BIGINT(), "mysql"), nullable=False
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("payer_name", sa.String(length=120), nullable=True),
        sa.Column("proof_key", sa.String(length=200), nullable=True),
        sa.Column("proof_mime", sa.String(length=32), nullable=True),
        sa.Column("proof_scan", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("recorded_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("decided_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("payment_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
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
            "channel IN ('bank_transfer','cash_deposit')", name=op.f("ck_deposit_claim_channel")
        ),
        sa.CheckConstraint(
            "proof_scan IN ('clean','pending')", name=op.f("ck_deposit_claim_proof_scan")
        ),
        sa.CheckConstraint(
            "status IN ('pending','authorised','rejected')", name=op.f("ck_deposit_claim_status")
        ),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_deposit_claim_amount")),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_deposit_claim_institution_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["fin.invoice.id"], name=op.f("fk_deposit_claim_invoice_id_invoice")
        ),
        sa.ForeignKeyConstraint(
            ["learner_id"], ["acad.learner.id"], name=op.f("fk_deposit_claim_learner_id_learner")
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"], ["fin.payment.id"], name=op.f("fk_deposit_claim_payment_id_payment")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deposit_claim")),
        sa.UniqueConstraint(
            "tenant_id", "reference", name=op.f("uq_deposit_claim_tenant_id_reference")
        ),
        schema="fin",
    )
    op.create_index(
        op.f("ix_deposit_claim_tenant_id_institution_id_status"),
        "deposit_claim",
        ["tenant_id", "institution_id", "status"],
        unique=False,
        schema="fin",
    )
    op.add_column(
        "registration_application",
        sa.Column("fee_minor", sa.Integer(), nullable=True),
        schema="org",
    )


def downgrade() -> None:
    op.drop_column("registration_application", "fee_minor", schema="org")
    op.drop_index(
        op.f("ix_deposit_claim_tenant_id_institution_id_status"),
        table_name="deposit_claim",
        schema="fin",
    )
    op.drop_table("deposit_claim", schema="fin")
    op.drop_table("payment_account", schema="fin")
