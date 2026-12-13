# ADR-033: Fees, billing and payments

**Status:** Accepted 2026-12-04. Built: package `syntegra.billing`, the payment gateway port in
`syntegra.platform.payments`, migration 0021 (schema `fin`), and the Fees screens for the bursary
and for families. Extended by [ADR-055](ADR-055-payment-channels-and-school-accounts.md): each
school's own payment account and webhook, transfer and deposit channels with four-eyes
authorisation, automatic matching of virtual-account transfers, and reconciliation.

**Open:**
* each school's fee amounts and the State's levies;
* the Student Digital Access Fee tiers and the operator's share;
* the Paystack (or Remita) merchant account, live keys and webhook address;
* Remita and Flutterwave behind the same gateway port;
* per-family virtual accounts and bank statement matching;
* hardship assessment and the recovery policy;
* budgets and procurement, platform subscriptions and digitisation billing;
* SMS reminders of overdue invoices (with ADR-034).

## Context
CEDA §25 specifies the billing engine, funding and the ledger; §21 already names the permissions
`payment:record`, `fee_rules:publish` and `invoice:view_pay`. The pilot needs termly school fees
from published rules through to receipts, and the State needs the Student Digital Access Fee
(SDAF) collected and reconciled.

## Decision

### Fee rules (`fee_rules:publish`)
* **Who sets them.** The State, a board or a school. Each rule names a charge (tuition,
  development levy, examination, PTA, books, uniform, boarding, transport, ICT, sports,
  acceptance), an amount in kobo, and a period: every term, or once a session (first term).
* **Who they apply to.** Optionally restricted to levels, years, institution types and ownership.
  Codes are normalised, so "Primary" and "primary" are the same level and "School" is the type
  code `school`.
* **Lifecycle.** Drafted, then published at the level that set it. A revision supersedes the old
  version from a date; retiring ends it. A HEAD cannot see or publish a State rule ("not found at
  your level").
* **Precedence.** For each charge, the highest priority wins, then the level nearest the school.
* **Conflicts are refused at publication:** two rules for the same charge, at the same level and
  priority, that could apply to the same learner.

### Discounts and funding
* **Discounts.** A sibling discount from the second child (children sharing a guardian, eldest
  first) and a staff child's discount, each a percentage of some or all charges.
  * Stacking is `best` (default) or `additive`, the setting `billing.discount_stacking` at any
    level; additive never exceeds 100%.
  * The access fee is never discounted.
* **Funding awards** per learner, a percentage or an amount, for some or every charge, applied in
  the order government, scholarship, sponsor, employer, never more than is owed. A fixed award
  runs down across charges.

### Billing runs (four eyes)
* The bursar (`payment:record`) prepares a run for an institution and term: every learner's
  invoice in **preview**, with exceptions (no fee applies; already invoiced).
* Someone else approves it (`fee_rules:publish` or `payment:record`); the preparer cannot.
* The bursar issues the invoices (`INV-2026-000001`) or cancels the run. A learner is never
  invoiced twice for a term.

### Payments
* **Recorded payments.** Bank transfer, cash, cheque and POS, each with a receipt
  (`RCT-2026-000001`).
  * A second payment with the same bank, teller or gateway reference is refused.
  * The same payer and amount within ten minutes is flagged as a possible duplicate, not refused.
* **Allocation.** Money goes to the invoice quoted, then the learner's oldest open invoices; the
  rest waits unallocated and can be allocated later.
* **Online payment.** The family is sent to the gateway's hosted page. Only the gateway's signed
  webhook (Paystack: HMAC-SHA512 in `x-paystack-signature`) confirms a payment; the return to
  `/app/fees` only shows a message.
  * The webhook is idempotent on the reference.
  * A bad signature gets 403. An amount or currency that does not match the pending payment gets
    200 `{"status": "refused"}`, so the gateway does not retry for ever, and nothing is
    receipted.
* **Outside production**, a development gateway sends the payer to `/app/pay/dev/{ref}`, which
  completes the payment through a dev-only endpoint. Startup outside dev/test refuses to run
  without a real gateway and its secret key (from Secrets Manager).

### Corrections
* Credit notes with a reason.
* Instalment plans whose instalments add up to the balance.
* Refunds of unallocated money only, approved by a second person.

### Ledger
Every invoice, receipt, allocation, credit and refund posts a balanced journal to an append-only
double-entry ledger; zero lines are dropped. The trial balance is on screen (`payment:record`).

### Student Digital Access Fee
* The State sets the fee per institution type and ownership, with the operator's share.
* It is charged on every invoice as a published rule at priority 1000, so nothing below overrides
  it, and it is never discounted.
* Reconciliation per term snapshots, per institution, enrolment, the amount charged and the
  amount collected; each remittance is recorded once.

### Families
* A parent sees each child's invoices, receipts and balance (only their own children, as in
  ADR-032) and can pay online.
* **Unpaid fees never block education.** Arrears never stop attendance, results, report cards or
  transcripts, and nothing can configure that.

## Consequences
* Fees come only from published rules, and every amount on an invoice can be traced to a rule,
  discount or award.
* No receipt exists without confirmed money, and the ledger always balances.
* The gateway is behind a port: Remita or Flutterwave can be added without touching billing.
* The fee amounts, the SDAF tiers and the merchant account must be confirmed before live
  billing.
