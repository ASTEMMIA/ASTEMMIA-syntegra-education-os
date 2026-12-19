# ADR-062: Security pass across the providers portal and billing

**Status:** Accepted 2026-12-19. Hardens ADR-033 and ADR-055 (fees and payment channels), ADR-054
(providers portal), ADR-061 (school spending and reconciliation) and ADR-016 (sessions). Built:
* `syntegra.web.headers.SecurityHeaders`: baseline security headers on every response.
* Four eyes on money: `fin.payment_account_change` (a change to where a school's money goes) and
  `fin.credit_note_request` (a write-off), each approved by a second officer; new permission
  `finance:approve` (HEAD, IADM, STA).
* Closed months: nothing is dated into a month whose books are reconciled
  (`billing.api.ensure_books_open`).
* Linked sessions end with their parent (`iam.auth_session.parent_session_id`); removing a
  provider administrator revokes their sessions.
* Web API: `PUT /v1/payment-account` answers 202 with the proposed change when it moves money;
  `GET /v1/payment-account/changes`; `POST /v1/payment-account/changes/{id}/decide`;
  `POST /v1/invoices/{id}/credit-notes` answers 202 with the request;
  `GET /v1/institutions/{id}/credit-requests`; `POST /v1/credit-requests/{id}/decide`;
  `POST /v1/public/{j}/private-school-applications/{ref}/status` (replaces the GET with the
  email in the query string).
* Screens: on **Fees → Payment account**, the waiting change with Approve and Reject for an
  approver; on an invoice, write-offs waiting for approval.
* Migration 0051 (expand-only): two new tables and one nullable column.

## Context
The owner asked for the providers portal and billing to be "fully secured in all functionality",
and for a security pass with a test for each fix. Two independent read-only reviews (portal;
billing, payments and finance) and a check of the cross-cutting controls (headers, CSRF,
sessions, logs, amounts) found the issues below. HawkScan could not run in this environment.

## Decision
**Where the money goes needs two people.** Before, any officer who could record payments could
replace the school's Paystack secret and bank account in one request. Card payments would then
settle to the new key's owner, and parents would be shown the new account number. Now a change
that moves money (the first set-up, a new secret, or a different bank account) is stored as a
proposal, with the secret field-encrypted. Approvers are told. It takes effect only when an
officer holding `finance:approve` who did not propose it approves. Choosing channels or
rewording instructions still applies at once.

A new secret also gets a new webhook address, so notices signed with the old account stop
arriving. A school with nobody else able to approve, such as a private school run by its
proprietor alone, lets the proposer confirm it themselves only after 24 hours, having been told
when it was proposed. A stolen session cannot redirect the money at once.

**Write-offs need two people.** A credit note used to apply at once. It is now a request.
Requests already waiting count against the balance. A second officer approves it, after which
the credit note and ledger entries are made, or rejects it with a reason. The same 24-hour rule
covers a sole officer.

**A payment at one school settles only that school's invoices.** A payment quoting another
school's invoice number now stays unallocated instead of settling it. Naming another school's
invoice directly is refused, including by an officer whose scope covers both schools. Before,
the session layer's write guard refused the write as an error, not a clear answer, and an officer
above both schools could still cross them.

**Refunds and card results.** Approving a refund locks the refund, so two approvals racing pay
out once. A card payment that failed and then succeeded on the same reference is now receipted;
before, the success was swallowed and the payer was charged without a receipt. A late failure
cannot undo a confirmed payment.

**Closed months.** Once a month is reconciled, no payment or expense may be dated in it or
before it, and spending that waited while its month was closed cannot be approved into it. A
reconciliation now means the books for that month are final. Money received is dated no later
than today and no more than a year back.

**Amounts.** Every amount in the money APIs has a ceiling, `MAX_MINOR` = ₦100 billion in kobo. A
signed webhook with a malformed amount is ignored instead of crashing. Money stays in integer
kobo end to end; the review found no floats in money paths.

**Sessions.** A school workspace opened from a provider's session records its parent. It stops
working, for both access and refresh, as soon as the parent is signed out or revoked, or the
parent's user is suspended. Removing an administrator also revokes their sessions. Before, a
removed administrator kept full school-admin access through a workspace opened earlier. The
parent link also shows in the audit trail which administrator acted.

Sign-in code checks lock the code row, so parallel guesses count one by one against the
five-attempt limit.

**Invitations.** At most 10 invitations a provider a day, counted whatever became of them, so
withdrawing one does not free another email. Inviting an address that already has an account
answers exactly like any other address. Only the address's owner learns, by email, that it
cannot be used, and the invitation can never be accepted.

**The public status check** takes the email in a POST body, not the query string, so the address
stays out of proxy and access logs. It is limited per caller and per caller and address.

**Notices stay in the school's tenant.** `iam.users_with` returns only users of the scope's own
tenant. A private school's root sits under its LGEA, so State officers were being counted as its
approvers and sent its notices, including safeguarding and inclusion ones. For government
schools nothing changes.

**Headers.** Every response gets `X-Content-Type-Options: nosniff`, `Referrer-Policy:
no-referrer`, `X-Frame-Options: DENY` and `Cross-Origin-Opener-Policy: same-origin`. API answers
also get `Cache-Control: no-store` and `Content-Security-Policy: default-src 'none';
frame-ancestors 'none'`. A header a route sets itself is kept; the browser app keeps its own
policy and caching. HSTS stays at the TLS front door (Caddy).

**SQL echo** is refused outside dev and test, because it writes every bound value (codes,
tokens, bank details) to the log.

**Checked and found sound:**
* **CSRF:** not applicable. The API reads bearer tokens from a header and sets no cookies; only
  the site gate cookie exists, and it is `Secure`, `HttpOnly` and `SameSite=Lax`.
* **Session fixation:** none. Every sign-in opens a new server-side session after MFA, and the
  MFA step is single-use.
* **Refresh tokens:** they rotate, and a reused token revokes the whole session.
* **Webhooks:** HMAC-SHA512 over the raw body, checked in constant time, with one secret per
  account bound to its tenant. Amount and currency are checked against the pending payment, and
  a replayed notice credits once.
* **Idempotency:**
  * Unique gateway references and receipt numbers.
  * `Idempotency-Key` on every write.
  * Row locks on deposit and expense decisions.
* **Other maker-checker:** billing runs, deposit claims, expenses and refunds were already four
  eyes.
* **Uploads:**
  * The declared size is checked before parsing.
  * The type is decided by magic bytes.
  * Storage keys are generated by the server.
  * Files are scanned before anyone can open them.
  * Downloads are served as attachments, with `nosniff` and a sandboxing policy.
* **Provider isolation:** every provider route resolves objects through the caller's own
  provider.
* **Secrets:**
  * Field-encrypted.
  * Excluded from the audit chain.
  * Never returned; only the last four characters are shown.
  * Never logged.
  * Validation errors do not echo input back.

## Consequences
* A school's first payment-account set-up now takes two people, or a 24-hour wait for a sole
  proprietor. The fees walk-through shows the bursar saving and the head approving.
* A write-off is no longer instant. The head sees it waiting on the invoice and is notified.
* A bursar who reconciles a month cannot then backdate into it. A late receipt is dated in the
  current month, with a note of when it really happened.

**Still open:**
* The Paystack key is not verified with Paystack before approval, as that needs the live API.
* The reconciled statement balance is still typed in; bank statement import is still to come.
* Rate limits live in each process's memory.
* Regulator decisions on private-school registration share `institution:edit` with no
  maker-checker.
* Re-signing up a pending provider can replace its unconfirmed details.
* A full DAST scan (HawkScan) has not been run.

## Tests
* `tests/integration/test_billing_security.py`:
  * cross-school settlement;
  * refund lock;
  * failed then succeeded card payment;
  * amount ceilings;
  * malformed webhook;
  * closed months;
  * write-off rules;
  * payment-account change rules.
* `tests/integration/test_provider_security.py`:
  * a removed administrator loses the workspace;
  * invitations never reveal an address;
  * the daily invitation cap;
  * sign-in code locking.
* `tests/integration/test_security_headers.py`.
* Updates to `test_billing.py`, `test_payment_channels.py` (two-person account changes, the
  sole-proprietor wait, rotation), `test_provider_administrators.py` and
  `test_private_registration.py`.
* `web/e2e/fees.e2e.mjs`: the head approves the payment account.
