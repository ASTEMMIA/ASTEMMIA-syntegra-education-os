# Development status

Where the education platform stands on 19 December 2026. This mirrors CEDA §34.11 (v1.43). Every
row marked built has its ADR, a database migration, tests on MySQL that cover its new code and,
where it has screens, a browser walk-through.

| Area | Status | What is in it |
|------|--------|---------------|
| Foundations | Built | Tenants and governance, sign-in with MFA, institutions, gazetteer addresses, ownership, education bodies (ADR-000 to ADR-022) |
| Staff | Built | Staff 360, postings, appraisal, performance management and CPD (ADR-023 to ADR-026) |
| Records | Built | Document and records management; OCR, ranked search, separator sheets, disclosure, billing, integrity sweeps, paper originals to the Abia State Archives (ADR-027, ADR-028, ADR-053) |
| Phase 1 school operations | Built and merged | Learners and classes, messaging, the monitoring dashboard, attendance and examinations, fees, notifications, lesson registers, external examinations, curriculum delivery, the Daybook, transfers and the learner portal (ADR-029 to ADR-040) |
| Phase 2 A to F | Built | Safeguarding, behaviour and wellbeing, SEND and inclusion, entrance examinations, Learner 360, Certificate 360, the LMS and lectures, curriculum compliance (ADR-041 to ADR-048, ADR-050, ADR-052) |
| Army education | Built | The Nigerian Army tenant, its bodies and schools, the Command Schools curriculum, the Depot school, the Army dashboard, Army C (ADR-049, ADR-051) |
| Private education providers | Built (branch `feat/private-providers-portal`) | Provider accounts owning several schools, sign-in with an authenticator app, documents scanned before release, the regulator's queue, requests for information and register of providers, school workspaces, and private schools beside government schools on the monitoring dashboard (ADR-054, migration 0043) |
| Billing for every school | Built (same branch) | Each school's own payment account and webhook, card, transfer and teller-deposit channels, deposits authorised by a second officer, automatic matching of virtual-account transfers, reconciliation, provider and authority fee totals, the regulator's registration fee (ADR-055, migration 0044) |
| Video evidence and building repairs | Built (same branch) | One rule for every video (name, time and description of the event; type, size, scan, fingerprint), inspection video evidence, building repair reports from government schools with video sent to the works department over the school, scheduled, completed with video and confirmed by the school (ADR-056, migration 0045) |
| Staff access and privileges | Built (same branch) | Accounts from HR records for teaching and non-teaching staff and education administrators, roles at a place with a delegation list and clearance limit, second-administrator approval for administrator roles, suspension, access withdrawn when employment ends; new roles NTS and EDA (ADR-057, migration 0046) |
| Certificate reissue portal | Built (same branch) | Past students apply without an account (NIN, BVN from 16, affidavit, police report), email confirmed, identity and record checks with review by the certificate authority, online fee, new certificate emailed, statutory authorities told with the payment details, signed QR codes (ADR-058, migration 0047) |
| Curriculum catalogue | Built (same branch) | Every year from Creche to doctorate has a framework: NERDC 2025 subject offerings, 219 NUC CCMAS programmes with course structures, placeholders where the source is not yet obtained, and 12 military institutions; source register with licences; topic templates and permission-gated loads with a record of each (ADR-059, migration 0048) |
| Signed-in identity and signing key | Built (same branch) | Every page shows who is signed in (name and user name) in the top-right corner; opening it shows where they are working (the school's name, code and address) and the previous sign-in; one token signing key for every web worker ends the random sign-outs on the test server (ADR-060) |
| School finances and teaching on the head's dashboard | Built (same branch) | Spending recorded by the bursar and approved by the head, monthly bank reconciliation, ledger dated when money moved; fees, spending, reconciliation and assignments on the head's dashboard; Attendance for officers; demonstration bursars (Abia, Army Depot) and a primary teacher, secondary teacher and university lecturer with assignments to the result sheet (ADR-061, migration 0049) |
| Portal and billing hardening | Built (same branch) | Rate limits on sign-in codes, the providers portal's writes and the payment webhooks, with forwarded addresses trusted only from the server's own network; up to five administrators per provider (migration 0050); private schools counted in every section of the authority dashboard; green builds deployed to the test server from CI (ADR-054, ADR-055) |
| Security pass across the portal and billing | Built (same branch) | Two people for any change to where a school's money goes and for every write-off (`finance:approve`, a 24-hour wait for a sole proprietor); payments never settle another school's invoices; refunds pay out once; card retries receipted; amount ceilings; nothing dated into a reconciled month; school workspaces end with the provider session and when an administrator is removed; invitations capped and never revealing an address; status checks without the email in the URL; notices kept in the school's own tenant; security headers on every response (ADR-062, migration 0051) |

## Open for the deployment
* The Army's crest image and records to confirm; Army C reference data (ADR-049, ADR-051).
* The video service and recording storage; plagiarism checks; compliance thresholds (ADR-048, ADR-050, ADR-052).
* Textract region, the records Terraform and scanning hardware (ADR-053).
* WAF rate limits across instances on public endpoints (each process limits on its own today);
  a HawkScan run against a deployment (ADR-054, ADR-062). HawkScan could not run in the build
  environment: no API key was available there.
* Verifying a school's Paystack key with Paystack before its approval; maker-checker on the
  regulator's registration decisions; a pending provider's re-sign-up replacing unconfirmed
  details (ADR-062).
* The one-time AWS set-up for deploys from CI: run `deploy/aws-free-tier/setup-github-deploy.sh`
  and set the repository variable `AWS_DEPLOY_ROLE_ARN`.
* Paystack accounts, secret keys and Dedicated Virtual Accounts for each school and the regulator;
  the registration fee amount; Flutterwave, Remita and Monnify (ADR-055).
* Where each State's works department sits (granting WRK); ClamAV `StreamMaxLength` of at least
  50 MB; retention of videos; repair costs and procurement (ADR-056).
* Where each State places its education administrators; bulk staff accounts and directory
  provisioning (ADR-057).
* A licensed NIMC and NIBSS verification partner and its keys; each organisation's reissue fee
  and statutory list (ADR-058).
* NERDC's permission for its curriculum content; the NBTE, NCCE, NMEC and NUC postgraduate
  curricula; the Services' confirmation of the military list and their training syllabi; checking
  the CCMAS course lines marked for checking (ADR-059).
* Work-account sign-in with an authenticator app for real users before live use; alerts on a
  sign-in from a new device; "sign out everywhere" (ADR-060).
* Receipts attached to spending, budgets per category, bank statement import and approval limits
  by amount (ADR-061).

## Quality gate
CI (`.github/workflows/ci.yml`): ruff, mypy strict on the domain packages, import-linter, generated
DDL current, tests on SQLite, `alembic upgrade` and `alembic check` and tests on MySQL 9.7 (Python
3.14 and 3.15) with a coverage gate, the same tests on RHEL 10 UBI, the web app's types, unit tests,
build and dependency audit, the browser walk-throughs, and the UBI image smoke test.
