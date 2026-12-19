# ADR-055: Billing for every school: own payment accounts, payment channels, authorised deposits

**Status:** Accepted 2026-12-13. Extends ADR-033 (fees, billing and payments) and ADR-054 (the
private education providers portal). Built:
* `syntegra.billing.channels`: payment accounts, payment options per invoice, deposit claims with
  four-eyes authorisation, automatic matching of verified transfers, the daily reconciliation, and
  fee totals per institution.
* Web API (`syntegra.web.routers.payments`): `GET/PUT /v1/payment-account`,
  `GET /v1/invoices/{id}/payment-options`, `POST /v1/invoices/{id}/deposits`,
  `GET /v1/institutions/{id}/deposits`, `POST /v1/deposits/{id}/decide`,
  `GET /v1/deposits/{id}/proof`, `GET /v1/institutions/{id}/reconciliation`, and one webhook per
  payment account, `POST /v1/payments/webhooks/paystack/{key}`. In the providers portal:
  `GET /v1/provider/billing` and `POST /v1/provider/applications/{reference}/fee`.
* Screens: on the Fees page, the payment options on each invoice and "I have paid by transfer /
  deposit" for families; "Deposits to authorise", "Reconciliation" and "Payment account" for the
  bursary; fees across a provider's schools and the registration fee in the providers portal; fee
  totals per school on the monitoring dashboard.
* Migration 0044 (expand-only): tables `fin.payment_account` and `fin.deposit_claim`; nullable
  column `org.registration_application.fee_minor`.

## Context
The owner asked that the providers portal "allow to use all the functionality of the platform
including billing with payment integration", and that "multi payment billing channel must be
possible e.g card electronic payment or cash transfer through their respective bank and
acknowledgement and authorisation must be instantly linked to the respective schools account".
(The second message was cut off; anything more the owner adds is an open item.)

ADR-033 built fee rules, billing runs, invoices, receipts, the ledger, recorded payments and card
payments through Paystack, but with **one gateway account for the whole platform**. A private
school must be paid into **its own** account, configure its own credentials, and offer transfers
and teller deposits that are acknowledged against the right invoice.

## Decision
**1. Every school has the whole platform.** Modules are not switched on per tenant: every module is
open to every tenant, and roles and permissions decide who uses it. An approved private school's
working record in its own tenant (ADR-054) is what its modules attach to. A test signs in to a newly
approved private school as its administrator and opens each module's main screen: institutions,
academic sessions and curricula, staff, the LMS, messaging, notifications, the Daybook,
infrastructure, inspections, entrance examinations, fee rules, invoices, the billing summary, the
records file plan, the payment account and the reconciliation.

**2. A payment account per school (or regulator).** `fin.payment_account`, one per scope node, in
the school's own tenant:
* **Gateway credentials:** the school's Paystack secret key, **field-encrypted** (AES-256-GCM
  under the tenant's key, bound to the row), never returned by the API, never in the audit chain
  (only the names of changed fields are audited, and the secret's column is excluded), never logged.
  Only its last four characters are kept in clear so the bursar can recognise it.
* **Its own bank account** (bank, account name, 10-digit NUBAN) for transfers and teller deposits,
  and instructions for families.
* **The channels it accepts:** card (the gateway's hosted page), bank transfer, cash or teller
  deposit. Card needs the secret; transfers and deposits need the bank account.
* **Its own webhook address** (`/v1/payments/webhooks/paystack/{key}`, a random key).
* Set by the bursary (`payment:record` or `fee_rules:publish`) at the school. The State's officers
  cannot see a private school's account: it lives in the school's tenant.

**3. Money settles into the school's own account.**
* A card payment goes through the school's own gateway account. A **private school without one is
  refused**: its money never goes to a platform account. A government school without one keeps
  paying through the State's gateway (ADR-033).
* **Each webhook is checked with its own account's secret and reaches only that account's
  payments.** A notification genuinely signed for one school that names another school's payment
  credits nothing. The State's webhook no longer confirms payments of schools that have their own
  account.
* **Regulator fees** go to the regulator's own account (below).

**4. Payment channels on every invoice.** The family sees each channel the school accepts, each
with its own instructions and the invoice number as the payment reference.

**5. Instant acknowledgement.**
* **Automatic, where the gateway confirms it:** a verified `charge.success` on the school's
  dedicated virtual account (`channel = dedicated_nuban`) naming an invoice
  (`metadata.invoice_number`) is receipted at once, on that invoice, in that school.
  * **Idempotent:** the same notice again credits nothing more (the gateway reference is unique).
  * **The currency must match** the invoice, or nothing is applied.
  * **Partial payments** are allocated to the invoice; **overpayments** are kept as unallocated money
    on the school's ledger (ADR-033), shown in the reconciliation.
* **Authorised, where no gateway confirms it:** the family (or the bursar) records the transfer or
  teller deposit with its reference, date and amount, and optionally a proof (PDF, JPEG or PNG, at
  most 5 MB, checked by its first bytes and scanned before anyone can open it, ADR-034).
  * It is a **deposit claim, pending, never paid**, until a finance officer authorises it against
    the bank statement.
  * **The person who recorded it cannot authorise it.** A rejection needs a reason, which the family
    sees.
  * A reference already used, by a claim or a payment, is refused.
  * Authorising creates the payment, its receipt, its allocation and its ledger entries.
* **Linked at once:** every confirmed payment, from any channel, is on the school's tenant and
  invoice, the family's statement and receipt, the school's ledger, the provider's view and the
  authority's totals. The family is notified with the receipt and **the bursary is notified of every
  confirmed payment**; the bursary is also told when a deposit waits for authorisation.
* Every recording, authorisation and rejection is in the audit chain and raises an event
  (`PMT.DEPOSIT_RECORDED`, `…_AUTHORISED`, `…_REJECTED`).

**6. Daily reconciliation per school:** money confirmed that day by channel, and flags for
deposits waiting for authorisation, payments not matched to an invoice, and online payments
started and not confirmed.

**7. The provider's view.** In the providers portal, invoiced, collected, outstanding and overdue
figures for each of the provider's own schools, counted in each school's tenant: totals only, no
family or payment detail.

**8. The authority's view.** The monitoring dashboard adds fees invoiced, collected and outstanding
per school, as totals. Parents' payment details are never shown (ADR-054's boundary).

**9. The regulator's registration fee is configuration.** `private.registration_fee`
(`{"amount_minor": …}`) at the regulator's scope; **no fee is charged unless an amount is set**.
When set, the application records the fee; the provider pays it online from the portal through the
**regulator's own payment account**; **approval is refused until it is paid**; the payment is on
the regulator's ledger. An annual licence fee would use the same path; it is not built.

## Payment providers
* **Built:** Paystack, for cards and bank apps (hosted page, HMAC-SHA512 signed webhooks) and for
  transfers into Paystack **dedicated virtual accounts** (`dedicated_nuban`), each school with its
  own Paystack account.
* **Not built:** Flutterwave, Remita and Monnify behind the same gateway port (ADR-033); bank
  statement files.
* **Production needs, supplied by the owner and each school:** a verified Paystack business
  account per school (or per provider, for its schools), with its secret key entered on the
  Payment account screen, Dedicated Virtual Accounts enabled by Paystack for automatic transfer
  matching, and the school's webhook address registered in its Paystack dashboard; each school's
  bank account details; the regulator's own Paystack and bank accounts; the fee amounts. Outside
  production the development gateway stands in, as ADR-033 requires.

## Security, with tests (`tests/integration/test_payment_channels.py`)
* **Tenant and school isolation:** another school's bursar sees and decides nothing; the State's
  officers cannot see or set a private school's account (found in the review pass: a private
  school's root sits under its LGEA, so an officer could point at it; setting an account now needs
  a scope in the caller's own tenant); a parent reaches only their child's invoices.
* **Webhook forgery:** a bad signature is refused (403); an unknown account answers 404; a
  notification signed for one account cannot credit another's payment or invoice; the State's
  webhook cannot confirm a school's own-account payment.
* **Replay and duplicates:** the same notice twice credits once; a reference is never credited
  twice, across claims and payments.
* **Amounts:** a different amount or currency is refused and the payment stays pending; partial
  and overpayments are explicit.
* **Four eyes:** whoever recorded a deposit cannot authorise it; a pending deposit never counts as
  paid.
* **Secrets:** the secret is never in an API response or the audit chain, and is encrypted at rest.
* **Uploads:** proofs are type-checked, size-capped (and refused with 413 before the body is read
  when too large) and scanned; one with malware is refused.

## Amendments (19 December 2026, ADR-062)
* **Where the money goes needs two people.** A new secret, a new bank account or the first
  set-up of a payment account is a proposal until an officer holding `finance:approve` who did not
  propose it approves it. A sole proprietor confirms their own after 24 hours. A new secret gets a
  new webhook address.
* **Write-offs** (credit notes) are requests approved by a second officer.
* **Allocation and results:**
  * A payment settles only its own school's invoices.
  * Refund approval locks the refund.
  * A card success after a failure on the same reference is receipted.
  * A signed webhook with a malformed amount is ignored.
* **Dates and amounts:** nothing is dated into a reconciled month, and every amount has a
  ceiling of ₦100 billion.

## Open
* Verifying a school's Paystack key with Paystack before its approval.
* The rest of the owner's second message, which was cut off.
* Fee amounts (registration, any annual licence fee) for the State to set.
* Flutterwave, Remita and Monnify; bank statement file matching; virtual-account creation from the
  platform (today each school's virtual account is set up in its Paystack dashboard, and the
  invoice number travels as metadata).
