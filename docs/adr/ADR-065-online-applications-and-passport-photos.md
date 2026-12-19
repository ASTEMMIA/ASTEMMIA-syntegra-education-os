# ADR-065: Online applications and passport photographs

**Status:** Accepted 2026-12-19. Extends ADR-029 (applications), ADR-063 (the admissions
pipeline) and ADR-045 (entrance tests). Closes SMIS-ADM-021 to SMIS-ADM-032. Built:
* `syntegra.learners.portal_apply`: intakes, slots, applicant accounts, drafts, documents, fees,
  submission, status, slot booking, the family's answer to an offer, withdrawal, retention.
* `syntegra.platform.photos`: the photo rule, storage, approval, signed links, retention.
* `syntegra.web.routers.applicant_portal`: the family's routes, the school's routes, and the
  photo file route.
* Migration 0054: nine new tables (`acad.applicant_account`, `applicant_code`,
  `applicant_session`, `admission_intake`, `intake_slot`, `online_application`,
  `applicant_document`; `ops.photo`, `ops.photo_view`). Expand-only.
* The family's page `/app/apply?school=<id>&state=<code>` and, in Admissions, the online
  applications panel (intakes, slots, fees paid at the office), the passport photo panel and
  the online form on each application.

**Open:**
* Staff photos at registration, the daily renewal reminder and the overdue counts (slice S1c,
  next).
* Photos on ID cards, exam seat plans and register thumbnails come with those screens.
* A paid antivirus scanner in production (clamd is supported; the development scanner flags
  only the EICAR test file).
* HawkScan against a deployment (no key in the build environment).

## Context
The SMIS functional document and the owner ask for a public admissions portal: open intakes; an
applicant account; a multi-step form, configurable per school and intake, saved and resumed;
document uploads; an application fee through billing (card, transfer, cash); a reference with
an email and text acknowledgement; status from submitted to enrolled; booking an interview or
test; accepting or declining an offer; enrolment with no re-keying; the school's inbox, review,
dashboard and reports. Every application (online and keyed in at the office) and every member
of staff needs a passport photograph, renewed every two years, carried to the learner at
enrolment, kept private.

## Decision
### Applicant accounts
* One account per email address in a State (tenant). The family asks for a six-digit code by
  email, behind the CAPTCHA. The answer is the same whether or not the address has an account.
  At most three live codes per account; the route is rate limited per address and per email.
* A code is kept only as a SHA-256 hash with the account id, lasts ten minutes, allows five
  tries and works once. A wrong, used or expired code gets the same refusal.
* Signing in gives an opaque random token, kept only as a hash, for eight hours. It is sent in
  `X-Applicant-Token`, never in a URL, and held in the browser tab's session storage only.
  Signing out revokes it. A missing or ended token answers 401.
* Every family-side call first finds the application by id **and** by the account and tenant.
  Anything else is "not found", so one family never reaches another's application. The work is
  then done as the platform at the school's scope.

### Intakes and the form
* Heads (`admission:decide`) set up an intake: session, years, open and close dates, fee, and
  which optional sections the form has (previous school, health, SEND, a second guardian).
  They also set which documents are required (birth certificate, report, other) and up to ten
  questions of the school's own. Registrars add interview and test slots with a capacity.
* The draft is a whitelist: only the form's own fields are kept, as trimmed short text, capped
  at 20 KB. Anything else the browser sends is dropped.
* Submission needs:
  * the child's names, date of birth, sex and year;
  * the guardian's name, phone and relationship;
  * the sections and questions the intake requires, and its documents;
  * the photo, consent and the fee.

  It then becomes an ordinary ADR-029 application on channel `online`. It appears in the
  school's inbox, dashboard, funnel and reports, and is acknowledged by email and text with its
  reference.
* Documents are recognised by their content (PDF, JPEG, PNG), capped at 10 MB and 12 per
  application, scanned (malware refused), stored privately under a random key, and downloaded by
  staff only as attachments with a sandboxing CSP. File names are reduced to safe characters.

### The fee
* Online, through the school's own Paystack account (ADR-055) or the development gateway, as a
  pending billing payment quoting `APPLY-<id>`. The gateway's webhook confirms it.
* At the office, cash, transfer or POS: the registrar or bursar records it against the draft
  (`learner:register`), as a billing payment with its receipt. The school sees the drafts
  awaiting their fee.

### After submission
The family sees the status in plain words and the history. They can:
* book a free slot (it becomes an ADR-063 interview);
* accept or decline an offer;
* withdraw while the application is open.

Enrolment by the school uses the application's details. There is no re-keying.

### The passport photograph
* **The rule:**
  * a JPEG or PNG, recognised by its content, up to 6 MB and 40 megapixels;
  * at least 600 by 600 pixels;
  * portrait or square (width / height 0.65 to 1.0).

  The photo is re-encoded as a new JPEG with nothing but the pixels: no EXIF, GPS, ICC profile
  or comments. Above 1600 pixels it is scaled down. It is virus-scanned. The family may give a
  "taken on" date within the last year. The upload date is kept, and `valid_until` is the
  upload date plus two years. The upload screen shows a head-and-shoulders guide.
* **Required before review, assessment, an interview or an offer**, for applications made
  online or keyed in at the office (a 409 says so). Entrance placements (ADR-045) and transfers
  come from the State and the sending school. Their photo is taken at enrolment, in slice S1c,
  rather than holding up the State's placement.
* **Approval, maker-checker:** an authorised user (`learner:register`) who did not upload the
  photo approves it, or rejects it with a reason the family sees. A family's own upload is
  therefore always checked by the school. A photo uploaded by the office is checked by a second
  member of staff. Until then the application's latest photo counts for the rule above. A new
  photo from the family supersedes the earlier one, and the history is kept.
* **Carried at enrolment:** the approved file becomes the learner's photo, with the same dates.
* **Privacy:**
  * Files sit in the private document store and are never public.
  * They are shown only through a link signed with the platform's keyed hash (HMAC) that lasts
    five minutes and names the photo.
  * The link is issued only to someone who can already see the photo through tenant and school
    scope (`learner:register`, `admission:decide` or `learner:view`), or to the family for their
    own application.
  * Every link issued is logged in `ops.photo_view`: who, which photo, why, when.
  * The file response is `private, no-store`, `nosniff`, sandboxed, and same-origin.
  * Photos, documents and tokens are never logged.
* **Retention:** when an application is rejected or withdrawn, its photo and documents are
  deleted (`deleted_at`; the file is no longer served). The record of who uploaded, decided and
  viewed stays for audit. A learner's photo stays while the learner is on roll; leavers' photos
  follow the records retention schedule (ADR-027).
* **Demonstration data:** demonstration applicants get a generated silhouette marked "DEMO"
  across the image, never a real face.

## Consequences
* An application keyed in at the office cannot move past "submitted" until someone adds a
  photo. The application panel says so and offers the upload.
* Applications made through the earlier public form (ADR-029, no photo) wait at "submitted"
  until the school adds one.
* The family's account belongs to the State, not to one school, so a family applies to several
  schools with one sign-in. Each school sees only the applications made to it. Account emails
  are read by id, within the tenant, only for the school's own applications.
* Tests: `tests/integration/test_applicant_portal.py` (the rule, EXIF stripping, signed links,
  the family's journey to enrolment, isolation between families and schools, fees online and at
  the office, maker-checker, withdrawal erasing the photo). Also the photo gate in
  `test_learners.py` and `test_admissions_pipeline.py`, `web/src/test/apply.test.tsx`, and the
  walk-through `web/e2e/apply.e2e.mjs`.
