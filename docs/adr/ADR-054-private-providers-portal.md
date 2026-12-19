# ADR-054: The private education providers portal

**Status:** Accepted 2026-12-13. Extends ADR-014 (private school registration) and ADR-015
(CAPTCHA and email verification); billing for the providers' schools is ADR-055. Built:
* `syntegra.institutions.providers`: provider accounts, the provider's own applications,
  documents, answers to the regulator, schools and workspace accounts, and the regulator's
  register of providers. `syntegra.institutions.registration` gains provider-owned applications,
  the stage clock, requests for information and each private school's working record.
* `syntegra.iam`: the role **PPA** (private education provider administrator) with the single
  permission `provider:manage`; sign-in by emailed code followed by the authenticator app
  (`auth.request_provider_code`, `auth.check_provider_code`, `sso.provider_challenge`); linked
  sessions for a school's workspace (`auth.open_linked_session`).
* Web API: `/v1/public/{jurisdiction}/providers` (sign-up, confirmation),
  `/v1/auth/provider/email-code` (sign-in), `/v1/provider/*` (the portal),
  `/v1/private-school-applications/{reference}/information-request` and `…/documents/{id}`, and
  `/v1/private-providers` (the register). `GET /v1/monitoring/overview?ownership=` takes
  `government`, `private` or `all`.
* Screens at `/app/providers` (public and signed-in portal) and `/app/registrations` (regulator),
  the ownership filter on the monitoring dashboard, and the browser walk-through
  `web/e2e/providers.e2e.mjs`.
* Migration 0043 (expand-only): tables `org.private_provider` and `org.application_document`;
  nullable columns `registration_application.provider_id`, `stage_due_at`, `info_request`,
  `info_requested_at`, and `institution.operational_institution_id`.
* Demonstration data: `syntegra demo-providers` and the browser walk-through seed.

## Context
The owner asked for a portal where private education providers register their schools, "in order
for the educational authority to see the activities of all the schools irrespective whether they're
private education or government schools", and that it be "fully secured in all functionality".

ADR-014 built a public, account-less application for one school and the regulator's workflow, but
no screens. A provider often owns several schools, needs to send documents and answer the
regulator, and must then run each school. The authority needs to see private schools' activity on
the monitoring dashboard (ADR-031) without reaching into their own tenants.

## Decision
**1. Provider accounts.**
* A provider is a **proprietor, an organisation (with its CAC number, required) or an
  individual**, held in the state tenant at its root (`org.private_provider`, reference
  `PPR-YYYY-NNNNNN`).
* **Sign-up** is public, behind the CAPTCHA (checked before any database work) and email
  verification (a 192-bit code, 48 hours, stored as a SHA-256 hash, at most five emails per
  sign-up and one a minute). **The answer is always the same**, whatever the address: an address
  that already has a provider account, or belongs to staff or a parent, receives an email saying
  so instead; a suppressed address (ADR-018) receives nothing. Only the mailbox learns the
  difference.
* **Confirmation opens the account:** a user in the state tenant with the PPA role at the tenant
  root. Applications made earlier without an account from the same, verified address join it.

**2. Sign-in with a second factor, confined to the portal.**
* **First factor:** a 6-digit code by email (10 minutes, five wrong tries, five codes an hour; the
  same answer whether or not the address has an account).
* **Second factor, always:** the authenticator app (TOTP, ADR-016), set up at the first sign-in
  with ten recovery codes. The emailed code produces an MFA challenge, not a session; the
  existing `/v1/auth/mfa/*` endpoints finish it. Sessions record `amr = email otp mfa`.
* **Confinement:** an account whose only roles are portal roles is refused on **every** endpoint
  outside `/v1/provider/` by the unit of work itself, before any endpoint's own checks. The
  portal endpoints need `provider:manage` **and** a session that passed the second factor.
  Parents' one-factor email sign-in (ADR-030) refuses provider accounts, and the provider sign-in
  refuses staff and parents.

**3. Several schools per provider, each object checked.**
* A further school is the ADR-014 application, owned by the provider (`provider_id`), with the
  provider's details as the proprietor's. Its email is already verified, so it goes straight to
  the regulator's queue. Duplicates are refused as before.
* **Every provider endpoint looks objects up by the provider's own id.** Another provider's
  application, document or school answers **404, never 403**, so nothing confirms it exists.

**4. Supporting documents.**
* Kinds: CAC certificate, premises, safety, other. **PDF, JPEG or PNG only, checked by their
  first bytes** (the declared type and name are ignored); at most **10 MB** each and **20** per
  application; only while the application is open.
* **Scanned before anyone can open them** (ADR-034): malware is refused, nothing is stored, and
  the refusal is recorded (`INS.APPLICATION_DOCUMENT_REFUSED`, committed before answering); a
  scanner that is down leaves the file **held** until the notifications worker scans it.
* **Private storage:** encrypted in the document store under a key the server makes
  (`<tenant>/registration/<uuid7>-<sha256 prefix>`), never the uploaded name, so a crafted name
  cannot reach another path. The name kept for display is reduced to its last part and safe
  characters. Downloads go to the owning provider and the regulator only, as attachments with
  `nosniff`, `no-store` and a sandboxing CSP.

**5. The regulator's screens and the clock.**
* Queue, application with documents and history, transitions (rejection needs a reason) and the
  register of providers, all limited to the officer's scope by the tenancy filter (an officer of
  another body sees nothing; a school's staff are refused or see nothing).
* **Each stage has a deadline** from the workflow's working days (10 for review, 20 for
  inspection). **A request for more information stops the clock**: the application cannot move
  on (except to rejection) until the provider answers, and the deadline moves back by the time the
  request was open. The proprietor is emailed to sign in; the request and answer are in the
  history, the audit chain and events (`INS.APPLICATION_INFO_REQUESTED`, `…_PROVIDED`).

**6. Each school's own workspace.**
* Approval now also creates the school's **working record in its own tenant** (an
  `org.institution` row there), so its classes, learners and registers have an institution to
  point to; the state register entry links to it (`operational_institution_id`). Schools approved
  earlier get theirs when first opened.
* From the portal the provider opens an approved school's workspace: a **linked session** for the
  administrator account made at approval in the school's tenant, keeping the portal session's
  second factor (it is refused without one). Nothing is created at that point; if the school's
  own administrators switch the account off, the provider cannot open it. The browser ends the
  portal session first, so only one session is live in the tab. Tokens are never stored for
  idempotent replay.

**7. Oversight of all schools, and the boundary.**
* The monitoring dashboard counts approved private schools beside government schools, with an
  **ownership filter (government, private, all)** and the same indicators: enrolment (with girls,
  boys and demonstration learners), teachers, classes and places, attendance, approved results,
  and infrastructure and inspection where recorded.
* **How it reaches them:** a private school's register entry sits in the state tenant under its
  LGEA (ADR-014). Its figures are counted in its own tenant **through that entry's link to its
  working record**, as numbers per school. Admissions, documents and curriculum compliance
  snapshots are counted where the state tenant holds them.
* **The boundary:** the authority sees **aggregates and per-school indicators, never
  learner-level personal data**. A private school's learners, guardians, staff records, messages
  and documents stay in its tenant; the state's officers cannot search or open them (tested:
  learner search and Learner 360 both refuse). The dashboard's per-school figures are counts.
  Safeguarding, behaviour and SEND summaries remain those the state tenant holds.

**8. Demonstration data.** Two providers and three schools, every name starting "DEMO",
addresses at `example.org`, people marked `source_system = "demo"` (ADR-031), application
histories saying "Demonstration data". They go through the real workflow, so each school has its
own tenant, learners, teachers, classes and (optionally) registers. In the browser walk-through
seed and as `syntegra demo-providers`; refused in production.

## Security
"Fully secured in all functionality", item by item, with the tests that hold it
(`tests/integration/test_providers_portal.py` unless named):

| Area | What holds | Tests |
|------|------------|-------|
| Object-level access | Provider endpoints look up by the provider's id; 404 for others' objects (applications, documents, answers, uploads, workspaces) | `test_one_provider_never_reaches_another_providers_applications` |
| Cross-tenant and cross-scope | Regulator endpoints and the register see only the officer's scope; other bodies' officers see nothing; school staff are refused | `test_regulators_see_only_applications_in_their_own_scope` |
| Least privilege | PPA has one permission and is confined to `/v1/provider/`; the portal needs MFA; staff cannot use it; a suspended provider is refused | `test_the_portal_is_all_a_provider_account_can_reach` |
| No enumeration | Same answers for known, unknown, staff and provider addresses at sign-up and sign-in; unknown and wrong codes look alike (including ADR-015's verify step, which used to tell an unknown reference apart) | `test_public_answers_never_say_whether_an_address_is_known` |
| CAPTCHA and verification | CAPTCHA before any work; email codes hashed, expiring, limited; resends limited | `test_sign_up_is_checked_and_rate_limited`, `test_resending_and_details_before_confirmation` |
| Rate limiting | Per client address and per email hash on every public endpoint (sign-up, confirmation, sign-in codes, the account-less application, status, verify, resend) | `test_sign_up_is_checked_and_rate_limited`, `test_rate_limiter_window_and_memory_bound` |
| Uploads | Sniffed type, size and count caps, malware refused and recorded, held until scanned, server-made keys, safe names, attachment and `nosniff` downloads | `test_a_provider_registers_several_schools…`, `test_a_held_document_opens_only_after_a_clean_scan`, `test_filenames_and_types`, `test_edges_of_every_rule` |
| Audit | Providers, applications and documents audited in the same transaction; an event for every state change | `test_a_provider_registers_several_schools…` |
| Input validation | Every field bounded and pattern-checked at the API (unknown fields refused), and checked again in the domain | `test_sign_up_is_checked_and_rate_limited`, `test_edges_of_every_rule` |
| Secrets | No secret in code; codes only in queued email bodies (wiped once sent, ADR-015) and as hashes; nothing logged | review |
| The authority's boundary | Figures per school, no learner-level data | `tests/integration/test_private_oversight.py` |

* **The web app's CSP** gains only the CAPTCHA provider's origin, taken from
  `SYNTEGRA_CAPTCHA_SCRIPT_URL` (validated as an `https://` URL) for its script and frame.
  Development uses the `dev-ok` stand-in.
* **The rate limiter is per instance** (memory-bounded). The WAF limits in front of `/v1/public/*`
  and `/v1/auth/*` (ADR-014) remain the limit across instances; per-account limits that must hold
  everywhere are in the database.
* **Behind a load balancer**, the per-client limit needs the client's real address: run uvicorn
  with `FORWARDED_ALLOW_IPS` set to the load balancer's addresses (the image trusts forwarded
  headers only from 127.0.0.1 by default, so every client would otherwise share one bucket).
* **Fixed in the security review pass** (tested in `test_review_fixes_hold`, the last in the main journey test):
  * five sign-ups for someone else's address could lock its pending sign-up for good; the send
    count now starts again once the last code has lapsed (at most five emails per 48 hours);
  * the "already registered" and "cannot be used" notices could flood a mailbox through the form;
    they are now limited to three an hour per address, in the database;
  * the multipart body of an upload was parsed whatever its size; uploads now declare a length
    of at most one 10 MB file, or are refused with 413 before the body is read;
  * a provider's view of an application no longer shows which staff account took each step.
* **Fixed after an independent review** (tested in `test_second_review_fixes_hold` and the
  sign-in and sign-up tests):
  * every refusal of a provider sign-in code reads the same, so "too many wrong codes" no longer
    tells an existing account from a missing one; and the per-minute limit for an address is kept
    per caller, never one bucket per address that anyone could fill to lock its owner out;
  * a pending sign-up's details can no longer be rewritten by a later form while its code is
    live, and the confirmation email repeats nothing the sender typed (no phishing text);
  * a workspace session never outlives the portal session it was opened from;
  * at most 20 open applications per provider;
  * idempotent answers and their replays carry `Cache-Control: no-store`;
  * a file found infected by a later scan is recorded like one refused at upload.
* **Residual:** an attacker who knows a provider's address can use up its five codes an hour or
  its current code's five tries (both needed against guessing); the WAF limits and the
  authenticator app remain the protection. Limits are per API worker process.
* **HawkScan was not run:** no HawkScan API key is available in this environment. It should be run
  against a deployment before production.

## Amendments (18 and 19 December 2026)
* **Rate limits** on the sign-in and MFA code endpoints (20 a minute per client), the portal's
  writes and uploads, and the payment webhooks (300 a minute). uvicorn now trusts forwarded
  addresses only from the server's own network (`FORWARDED_ALLOW_IPS`, default `172.16.0.0/12`).
* **Up to five administrators per provider** (`org.provider_administrator`, migration 0050):
  * Invited by an administrator; they join by confirming the emailed link, then sign in like the
    founding account.
  * Removed by another administrator, never by themselves, and never the founding account.
    Removal suspends the account and withdraws its role.
  * Every step is audited.
* **Private schools in every section of the authority dashboard:** admissions, safeguarding,
  wellbeing, SEND and compliance are counted across the regulatory link, as figures only.
* **Security pass (ADR-062):**
  * A school workspace ends with the provider session it was opened from, and when its
    administrator is removed.
  * Invitations are capped at ten a day and never reveal whether an address has an account.
  * The public status check takes the email in a POST body.
  * Sign-in code checks lock the code, so parallel guesses count one by one.

## Open
* **WAF rate limits** across instances (infrastructure, as in ADR-014 and ADR-015).
* Moving a provider account to a new email address.
* **HawkScan** against a deployment.

## Schema
Migration 0043: new tables `org.private_provider` and `org.application_document`; new nullable
columns on `org.registration_application` (`provider_id`, `stage_due_at`, `info_request`,
`info_requested_at`) and `org.institution` (`operational_institution_id`). Upgrade, `alembic
check` and downgrade were run on MySQL 9.7.
