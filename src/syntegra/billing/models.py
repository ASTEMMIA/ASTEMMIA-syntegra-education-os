"""Billing tables (fin schema, CEDA §25, ADR-033): fee rules, discounts, funding awards, billing
runs, invoices, payments and their allocation, credit notes, refunds, instalment plans, the
double-entry ledger, and the Student Digital Access Fee schedule and remittances."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Base, BigInt, Evidential, TenantScoped

S = "fin"


def _varbinary(n: int) -> Any:
    return LargeBinary(n).with_variant(mysql.VARBINARY(n), "mysql")


class FeeRule(Base, TenantScoped):
    """A versioned price for one charge, with the conditions it applies under. Set at any level:
    the State, a board or a school. A published rule is never edited: a change is a new version
    that retires the old one from its start date."""

    __tablename__ = "fee_rule"
    __audit_entity__ = "fee_rule"
    __table_args__ = (
        CheckConstraint("status IN ('draft','published','retired')", name="status"),
        CheckConstraint("period IN ('term','session')", name="period"),
        CheckConstraint("ownership IS NULL OR ownership IN ('public','private')", name="ownership"),
        CheckConstraint("amount_minor >= 0", name="amount"),
        Index(None, "tenant_id", "charge_code", "status"),
        {"schema": S},
    )

    charge_code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    period: Mapped[str] = mapped_column(String(8), nullable=False, default="term")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    levels: Mapped[list[str] | None] = mapped_column(JSON)  # None: every level
    years: Mapped[list[str] | None] = mapped_column(JSON)
    institution_types: Mapped[list[str] | None] = mapped_column(JSON)
    ownership: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.fee_rule.id"))
    effective_from: Mapped[date] = mapped_column(nullable=False)
    effective_to: Mapped[date | None]
    published_by: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime | None]


class DiscountRule(Base, TenantScoped):
    """A sibling discount (from the nth child at the same institution) or a staff child's
    discount, as a percentage of the charges it covers."""

    __tablename__ = "discount_rule"
    __audit_entity__ = "discount_rule"
    __table_args__ = (
        CheckConstraint("kind IN ('sibling','staff_child')", name="kind"),
        CheckConstraint("percent_bp BETWEEN 1 AND 10000", name="percent"),
        CheckConstraint("status IN ('active','ended')", name="status"),
        {"schema": S},
    )

    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    percent_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    charges: Mapped[list[str] | None] = mapped_column(JSON)  # None: every charge except SDAF
    min_child: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="active")


class FundingAward(Base, TenantScoped):
    """Funding for one learner: government capitation, a scholarship or bursary, a sponsor or an
    employer. A percentage of the charges it covers, or a fixed amount per period."""

    __tablename__ = "funding_award"
    __audit_entity__ = "funding_award"
    __table_args__ = (
        CheckConstraint(
            "source IN ('government','scholarship','sponsor','employer')", name="source"
        ),
        CheckConstraint("(percent_bp IS NULL) <> (amount_minor IS NULL)", name="percent_or_amount"),
        CheckConstraint("status IN ('active','ended')", name="status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    funder: Mapped[str] = mapped_column(String(120), nullable=False)  # who pays
    percent_bp: Mapped[int | None] = mapped_column(Integer)
    amount_minor: Mapped[int | None] = mapped_column(BigInt)
    charges: Mapped[list[str] | None] = mapped_column(JSON)  # None: every charge
    starts_on: Mapped[date] = mapped_column(nullable=False)
    ends_on: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="active")


class BillingRun(Base, TenantScoped):
    """One institution's bills for one term or semester: preview, approval by someone else,
    then issue. Exceptions (no applicable rule, a learner already invoiced) are shown first."""

    __tablename__ = "billing_run"
    __audit_entity__ = "billing_run"
    __table_args__ = (
        CheckConstraint("status IN ('preview','approved','issued','cancelled')", name="status"),
        Index(None, "tenant_id", "institution_id", "period_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    period_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="preview")
    due_on: Mapped[date] = mapped_column(nullable=False)
    prepared_by: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[datetime | None]
    issued_at: Mapped[datetime | None]
    totals: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    exceptions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    preview: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class Invoice(Base, TenantScoped):
    """A learner's bill for a period. One per learner per institution per period."""

    __tablename__ = "invoice"
    __audit_entity__ = "invoice"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        UniqueConstraint("tenant_id", "learner_id", "institution_id", "period_id"),
        CheckConstraint("status IN ('open','paid','void')", name="status"),
        Index(None, "tenant_id", "institution_id", "period_id"),
        {"schema": S},
    )

    number: Mapped[str] = mapped_column(String(20), nullable=False)  # INV-2026-000001
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    period_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.billing_run.id"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    gross_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    discount_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    funded_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    liability_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    paid_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    credited_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    issued_on: Mapped[date] = mapped_column(nullable=False)
    due_on: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")
    void_reason: Mapped[str | None] = mapped_column(String(200))
    overdue_flagged_at: Mapped[datetime | None]  # BIL.INVOICE_OVERDUE announced once


class InvoiceLine(Base, TenantScoped):
    __tablename__ = "invoice_line"
    __audit_entity__ = "invoice_line"
    __table_args__ = (Index(None, "tenant_id", "invoice_id"), {"schema": S})

    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    charge_code: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(120), nullable=False)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.fee_rule.id"))
    gross_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    discount_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    funding: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    liability_minor: Mapped[int] = mapped_column(BigInt, nullable=False)


class Payment(Base, TenantScoped):
    """Money received. A gateway payment is confirmed by its verified webhook (or a check with
    the gateway) before a receipt is issued; ``gateway_ref`` is unique, so a webhook delivered
    twice is applied once."""

    __tablename__ = "payment"
    __audit_entity__ = "payment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "gateway_ref"),
        UniqueConstraint("tenant_id", "receipt_number"),
        CheckConstraint(
            "channel IN ('paystack','remita','flutterwave','bank_transfer','cash','cheque','pos')",
            name="channel",
        ),
        CheckConstraint("status IN ('pending','confirmed','failed','refunded')", name="status"),
        CheckConstraint("amount_minor > 0", name="amount"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    channel: Mapped[str] = mapped_column(String(14), nullable=False)
    gateway_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(40))  # what the payer quoted
    learner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.learner.id"))
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.invoice.id"))
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    fx_rate: Mapped[str | None] = mapped_column(String(24))  # to the reporting currency
    payer_name: Mapped[str | None] = mapped_column(String(120))
    payer_contact: Mapped[str | None] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    received_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    confirmed_at: Mapped[datetime | None]
    receipt_number: Mapped[str | None] = mapped_column(String(20))  # RCT-2026-000001
    recorded_by: Mapped[uuid.UUID | None]
    possible_duplicate_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.payment.id"))
    unallocated_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)


class Allocation(Base, Evidential):
    """Part of a payment applied to an invoice. Never edited: a reversal is a refund."""

    __tablename__ = "allocation"
    __table_args__ = (Index(None, "tenant_id", "invoice_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.payment.id"), nullable=False)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class CreditNote(Base, Evidential):
    """A reduction of an invoice, with the reason. Never edited."""

    __tablename__ = "credit_note"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        Index(None, "tenant_id", "invoice_id"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    number: Mapped[str] = mapped_column(String(20), nullable=False)  # CRN-2026-000001
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class Refund(Base, TenantScoped):
    """Money paid back: requested by one person, approved by another (four eyes)."""

    __tablename__ = "refund"
    __audit_entity__ = "refund"
    __table_args__ = (
        CheckConstraint("status IN ('requested','approved','rejected')", name="status"),
        CheckConstraint("amount_minor > 0", name="amount"),
        {"schema": S},
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.payment.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="requested")
    requested_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]


class InstalmentPlan(Base, TenantScoped):
    """An agreed schedule for paying an invoice in parts. Arrears never stop schooling."""

    __tablename__ = "instalment_plan"
    __audit_entity__ = "instalment_plan"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_id"), {"schema": S})

    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    instalments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    agreed_by: Mapped[uuid.UUID | None]


class LedgerEntry(Base, Evidential):
    """One line of a balanced journal. Append-only: a correction is a new journal."""

    __tablename__ = "ledger_entry"
    __table_args__ = (
        CheckConstraint(
            "(debit_minor > 0 AND credit_minor = 0) OR (credit_minor > 0 AND debit_minor = 0)",
            name="one_side",
        ),
        Index(None, "tenant_id", "journal_id"),
        Index(None, "tenant_id", "scope_node_id", "account"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    scope_node_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # the institution
    journal_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    account: Mapped[str] = mapped_column(String(40), nullable=False)
    debit_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    credit_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    memo: Mapped[str] = mapped_column(String(120), nullable=False)
    invoice_id: Mapped[uuid.UUID | None]
    payment_id: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class AccessFeeSchedule(Base, TenantScoped):
    """The Student Digital Access Fee per enrolled learner per term or semester, by tier."""

    __tablename__ = "access_fee_schedule"
    __audit_entity__ = "access_fee_schedule"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "scope_node_id", "institution_type", "ownership", "valid_from"
        ),
        CheckConstraint("ownership IN ('public','private')", name="ownership"),
        {"schema": S},
    )

    institution_type: Mapped[str] = mapped_column(String(24), nullable=False)
    ownership: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    operator_share_bp: Mapped[int] = mapped_column(Integer, nullable=False)  # remitted onward
    valid_from: Mapped[date] = mapped_column(nullable=False)
    fee_rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.fee_rule.id"))


class Remittance(Base, TenantScoped):
    """The State's remittance of the access fee to the operator for one period, reconciled
    against an enrolment snapshot so both sides see the same numbers."""

    __tablename__ = "remittance"
    __audit_entity__ = "remittance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "scope_node_id", "period_name"),
        CheckConstraint("status IN ('reconciled','remitted')", name="status"),
        {"schema": S},
    )

    period_name: Mapped[str] = mapped_column(String(60), nullable=False)  # 2026/2027 First term
    snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    enrolled: Mapped[int] = mapped_column(Integer, nullable=False)
    charged_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    collected_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    due_minor: Mapped[int] = mapped_column(BigInt, nullable=False)  # operator share of collected
    remitted_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    remittance_ref: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="reconciled")


class PaymentAccount(Base, TenantScoped):
    """Where a school's (or a regulator's) money goes (ADR-055): its own gateway credentials,
    its own bank account for transfers and deposits, and the channels its payers may use.

    One per scope node: a school's root, or a regulator's office. The gateway secret is
    field-encrypted and never returned or audited in clear; ``webhook_key`` names the account in
    its own webhook address, so a notification is checked with this account's secret and can only
    reach this account's payments."""

    __tablename__ = "payment_account"
    __audit_entity__ = "payment_account"
    __audit_exclude__ = frozenset({"secret_enc"})
    __table_args__ = (
        UniqueConstraint("tenant_id", "scope_node_id"),
        UniqueConstraint("webhook_key"),
        CheckConstraint("gateway IN ('paystack')", name="gateway"),
        {"schema": S},
    )

    gateway: Mapped[str] = mapped_column(String(12), nullable=False, default="paystack")
    secret_enc: Mapped[bytes | None] = mapped_column(_varbinary(512))
    secret_hint: Mapped[str | None] = mapped_column(String(8))  # the last four characters
    webhook_key: Mapped[str] = mapped_column(String(40), nullable=False)
    channels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    bank_name: Mapped[str | None] = mapped_column(String(80))
    account_name: Mapped[str | None] = mapped_column(String(120))
    account_number: Mapped[str | None] = mapped_column(String(10))  # NUBAN
    instructions: Mapped[str | None] = mapped_column(String(500))


class PaymentAccountChange(Base, TenantScoped):
    """A proposed change to where a school's money goes (ADR-062): a new gateway secret, a new
    bank account, or the account's first set-up. It takes effect only when an officer other than
    the one who proposed it approves it, so no single insider can redirect the school's money.
    The proposed secret is field-encrypted here too, and dropped once decided."""

    __tablename__ = "payment_account_change"
    __audit_entity__ = "payment_account_change"
    __audit_exclude__ = frozenset({"secret_enc"})
    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        Index(None, "tenant_id", "scope_node_id", "status"),
        {"schema": S},
    )

    channels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    secret_enc: Mapped[bytes | None] = mapped_column(_varbinary(512))
    secret_hint: Mapped[str | None] = mapped_column(String(8))
    bank_name: Mapped[str | None] = mapped_column(String(80))
    account_name: Mapped[str | None] = mapped_column(String(120))
    account_number: Mapped[str | None] = mapped_column(String(10))
    instructions: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    requested_by: Mapped[uuid.UUID | None]
    requested_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))


class CreditNoteRequest(Base, TenantScoped):
    """A write-off waiting for a second officer (ADR-062). Approved, it becomes a credit note on
    the invoice; rejected, nothing changes. The officer who asked never approves."""

    __tablename__ = "credit_note_request"
    __audit_entity__ = "credit_note_request"
    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        CheckConstraint("amount_minor > 0", name="amount"),
        Index(None, "tenant_id", "invoice_id", "status"),
        {"schema": S},
    )

    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    requested_by: Mapped[uuid.UUID | None]
    requested_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))
    credit_note_id: Mapped[uuid.UUID | None]


class DepositClaim(Base, TenantScoped):
    """A transfer or teller deposit into the school's own bank account that no gateway confirmed
    (ADR-055). Pending until a finance officer who did not record it authorises it; only then is
    it a payment with a receipt. The proof, if any, is scanned before anyone can open it."""

    __tablename__ = "deposit_claim"
    __audit_entity__ = "deposit_claim"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference"),
        Index(None, "tenant_id", "institution_id", "status"),
        CheckConstraint("channel IN ('bank_transfer','cash_deposit')", name="channel"),
        CheckConstraint("status IN ('pending','authorised','rejected')", name="status"),
        CheckConstraint("amount_minor > 0", name="amount"),
        CheckConstraint("proof_scan IN ('clean','pending')", name="proof_scan"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fin.invoice.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    channel: Mapped[str] = mapped_column(String(14), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    reference: Mapped[str] = mapped_column(String(64), nullable=False)  # teller or transfer
    paid_on: Mapped[date] = mapped_column(nullable=False)
    payer_name: Mapped[str | None] = mapped_column(String(120))
    proof_key: Mapped[str | None] = mapped_column(String(200))
    proof_mime: Mapped[str | None] = mapped_column(String(32))
    proof_scan: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    recorded_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None] = mapped_column(String(300))
    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.payment.id"))


class Expense(Base, TenantScoped):
    """Money the school spent (ADR-061). Recorded by the bursar, approved or rejected by a
    second officer (never the one who recorded it); on approval it is posted to the ledger
    (expense against bank and cash), so the month's books can be reconciled with the bank."""

    __tablename__ = "expense"
    __audit_entity__ = "expense"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        CheckConstraint("method IN ('bank_transfer','cash','cheque','pos')", name="method"),
        CheckConstraint("amount_minor > 0", name="amount"),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "tenant_id", "institution_id", "spent_on"),
        {"schema": S},
    )

    number: Mapped[str] = mapped_column(String(20), nullable=False)  # EXP-2026-000001
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    spent_on: Mapped[date] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    payee: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    method: Mapped[str] = mapped_column(String(14), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(60))  # cheque or transfer reference
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    recorded_by: Mapped[uuid.UUID | None]
    recorded_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))
    journal_id: Mapped[uuid.UUID | None]


class BankReconciliation(Base, TenantScoped):
    """One month's bank reconciliation (ADR-061): the bank statement's closing balance against
    the books' bank and cash balance at the month's end. A difference must be explained; a later
    reconciliation of the same month supersedes an earlier one (both are kept)."""

    __tablename__ = "bank_reconciliation"
    __audit_entity__ = "bank_reconciliation"
    __table_args__ = (
        CheckConstraint("status IN ('reconciled','difference')", name="status"),
        Index(None, "tenant_id", "institution_id", "month"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False)  # 2026-11
    statement_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    book_minor: Mapped[int] = mapped_column(BigInt, nullable=False)
    income_minor: Mapped[int] = mapped_column(BigInt, nullable=False)  # into bank in the month
    spent_minor: Mapped[int] = mapped_column(BigInt, nullable=False)  # out of bank in the month
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    reconciled_by: Mapped[uuid.UUID | None]
    reconciled_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
