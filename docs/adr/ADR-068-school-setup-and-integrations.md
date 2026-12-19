# ADR-068: School set-up, interface languages, saved lists and read-only API keys

**Status:** Accepted 2026-12-19. The SMIS phase-one Platform slice. Closes SMIS-PLT-006 and
SMIS-SIS-004. Moves SMIS-PLT-007, SMIS-PLT-009 and SMIS-PLT-R04 to Partial.

Built:
* `syntegra.schoolsetup` provides:
  * custom fields and values;
  * the school's terminology;
  * saved lists;
  * each school's roll.
* `syntegra.integrations`: API keys and the integration API.
* `learners.school_roll` and `current_institution`, `hr.current_institution`,
  `attendance.day_marks`, `iam.set_locale` and `locale_of`.
* **Routes:**
  * custom fields: `/v1/institutions/{id}/custom-fields` (`GET`, `POST`) and
    `PATCH /v1/custom-fields/{id}`;
  * values: `GET` and `PUT` on `/v1/learners/{id}/custom-values` and
    `/v1/staff/{id}/custom-values`;
  * terminology: `GET` and `PUT /v1/institutions/{id}/terminology`;
  * the roll: `GET /v1/institutions/{id}/roll`;
  * lists: `GET` and `POST /v1/institutions/{id}/lists`, and `GET`, `PATCH` and `DELETE`
    `/v1/lists/{id}` (`?format=csv`);
  * language: `PUT /v1/me/locale`;
  * API keys: `GET` and `POST /v1/institutions/{id}/api-keys`, and
    `POST /v1/api-keys/{id}/revoke`;
  * the integration API, called with `X-Api-Key`: `GET /v1/integration/learners`, `/staff`,
    `/attendance?on=` and `/results?term_id=`, each also as `?format=csv`.
* `/v1/me` adds `locale` and `terms`.
* New permissions: `school_setup:manage` and `integration:manage`, for the head and the
  institution administrator.
* Migration 0057. Expand-only: six new tables and `iam.app_user.locale`.
* **Screens:**
  * School set-up (`/school-setup`): fields, terminology and API keys.
  * Lists (`/lists`, `/lists/{id}`).
  * The School fields panel on the learner's page.
  * The language picker in the header, with `<html lang>` set to match.
  * The school's word for "class" on the learner screens and lists.
* **Demonstration data:** each demonstration school's learners are put in four houses.

**Open:**
* Translating the rest of the screens. The packs cover the navigation and the page frame.
* Native-speaker review of every translation. The Hausa, Yorùbá, Igbo and French text are
  first drafts.
* Subject names and attendance codes in the packs.
* A staff screen for staff custom values (they can be recorded through the API today).
* Group-wide (State) API keys.
* HawkScan against a deployment (no key in the build environment).

## Context
The functional document asks for:
* custom fields and the school's own terminology (PLT-006);
* a multi-lingual interface (PLT-007);
* a REST API that other systems can use (PLT-004);
* export to BI tools (PLT-009);
* houses and custom groups (SIS-004).

The phase-one research adds locale packs for en-NG, Hausa, Yorùbá, Igbo and French (PLT-R04).
The platform already had an OpenAPI REST API, but only for signed-in people. Each school's
other systems (its website, a finance package, Power BI) had no safe way in.

## Decision
* **Custom fields.**
  * A school adds fields to its learner or staff records: text, a number, a date, yes or no, or
    one of 2 to 30 choices. There are at most 40 active fields per kind of record.
  * Values are stored as text in a fixed form (numbers normalised, dates ISO, yes/no as words).
    A record's values are refused as a whole if any one is wrong. A required field cannot be
    blanked.
  * Fields are switched off, never deleted, so what was recorded keeps its meaning. A choice
    still in use cannot be taken away.
  * **Sensitive fields** (medical, religion, anything the school marks) are seen and changed only
    by those who register learners (`learner:register`) or manage staff (`staff:edit`), and by
    the head. Teachers never see them, and lists cannot filter on them.
  * Ordinary values are seen by whoever may see the record. A teacher limited to their own
    classes sees values only for learners in those classes (the same rule as the learner record).
* **Terminology.**
  * The school's own word for twelve fixed terms (class, year, term, head and so on), at most 40
    characters each. A blank, or the platform's own word, goes back to the default.
  * The words come with `/v1/me`, so every screen can use them. The first screens to do so are
    the learner screens and lists ("Form" for "Class").
* **Languages.**
  * Each user picks English (Nigeria), Hausa, Yorùbá, Igbo or French. It is kept on their
    account, so it follows them across devices.
  * The packs are keyed by the English text, so a string not yet translated shows in English.
    The page's `lang` attribute follows the choice (WCAG 3.1.1).
* **Saved lists.**
  * A list of learners is picked by hand, up to 2,000. Or it is a filter (years, classes, sex,
    one choice or yes/no field) that is worked out again each time it is opened, so it follows
    the roll. A learner who leaves drops off either kind.
  * A list belongs to whoever made it. Shared lists are seen by the school's staff who may see
    learners, and are changed or deleted only by their owner.
  * A teacher limited to their own classes sees and picks only their own learners, whoever
    shared the list.
  * Every list downloads as CSV. Cells a spreadsheet would run as a formula are quoted.
* **Read-only API keys.**
  * The head or administrator issues a key for one school. It names what it may read: learners,
    staff, attendance or results (approved sheets only). It lasts 1 to 366 days, with at most 20
    live keys per school.
  * The key (`sk_<prefix>_<secret>`, 256 bits of secret) is shown once. Only its SHA-256 is kept,
    and it is compared in constant time.
  * A missing, wrong, expired or revoked key gets the same 401. Revoking takes effect on the next
    request.
  * A key's requests run in the school's scope, so the tenant filter confines them to it. Keys
    never write, and the data is names and numbers only: no contact details, no sensitive fields.
  * Every use is counted and its time kept. Requests are rate-limited per client address and per
    key.
  * Data comes as JSON or CSV, which Power BI and spreadsheets read directly.
  * Issuing a key is deliberately not replayable with an idempotency key. The secret is never
    stored, so a retry issues a new key, and the old one can be revoked.

## Consequences
* A school records what matters to it without a schema change, and calls things by its own names.
* Staff can work in the language they read best as the packs grow. The draft translations need
  native-speaker review before a State-wide release.
* Houses, teams and trips can be listed, downloaded and, in the Messaging slice, messaged.
* A school's website or BI tool reads its data with a key it controls and can revoke, never with
  a person's password.
