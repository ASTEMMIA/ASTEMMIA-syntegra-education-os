# ADR-066: Staff passport photos, and renewal of every photo

**Status:** Accepted 2026-12-19. Extends ADR-065 (applications and the photo rule) and ADR-024
(Staff 360). Closes SMIS-HR-009 and SMIS-HR-010.

Built:
* `hr.appoint(..., photo)`, and `POST /v1/staff` as a form: the appointment as JSON in `data`
  and the required `photo`.
* `syntegra.platform.photo_care`: each school's photo status, `require_current`, and the daily
  renewal sweep.
* Routes:
  * `GET` and `POST /v1/staff/{id}/photo(s)` and `/v1/learners/{id}/photo(s)`;
  * `GET /v1/institutions/{id}/photo-status`;
  * the decision and link routes now check permissions by whose photo it is.
* `syntegra photo-renewals`, to run daily.
* Migration 0055: the notification category "photos" (in-app, push, email and text). Expand-only.
* The Photos screen (`/photos`): counts, the people needing action, upload, and approve or
  reject. The photo panel on the learner's page.

**Open:**
* Staff renewing their own photo from the staff app; today the HR office uploads it.
* ID cards, examination seat plans and register thumbnails call `require_current` when those
  screens are built.
* Demonstration staff are loaded without photos and show as "no photo".
* HawkScan against a deployment (no key in the build environment).

## Context
The owner asks that every staff registration carry a passport photograph, like every
application. Every photo is renewed every two years. A daily job reminds people from 60 days
before expiry: the parent for a learner, and the member of staff plus HR for staff. "Photo
renewal overdue" shows on profiles and in dashboard counts. Expiry never blocks access, but ID
cards and examination uses need a current photo. Renewal is uploaded, then approved or rejected
with a reason by an authorised user who is not the uploader.

## Decision
* **Registration.** `POST /v1/staff` is a form with the appointment (`data`, JSON) and the photo
  (`photo`), which is required. A request without the photo is refused with "a passport
  photograph is required". The same photo rule as ADR-065 applies:
  * content sniffed, JPEG or PNG;
  * at least 600 px, portrait or square;
  * re-encoded without EXIF or GPS;
  * virus-scanned.

  The idempotency key covers the appointment and the photo's hash. The domain function takes the
  photo optionally, so bulk loading (demonstration data, migration from another system) can
  appoint without one. Those staff count as "no photo" until the office adds it.
* **Approval, maker-checker.**
  * Who may approve depends on whose photo it is: `staff:edit` for staff, `learner:register` for
    learners and applicants.
  * Whoever uploaded the photo cannot approve it.
  * A rejection needs a reason, which the person is told.
  * Approving a new photo supersedes the earlier one, and the history is kept.
* **Viewing.** A five-minute signed link is issued only to someone who may see that kind of photo
  through their scope:
  * staff photos: `staff:view` or `staff:edit`;
  * learner photos: `learner:register`, `learner:view` or `admission:decide`.

  Every link issued is logged (`ops.photo_view`).
* **Status.** For a school, every learner on roll and every member of staff posted there is
  counted as one of:
  * **current**;
  * **due**: expires within 60 days;
  * **overdue**: expired;
  * **pending**: waiting for approval;
  * **missing**.

  The rows name the people, with the most urgent first. A registrar sees only learners, and HR
  only staff; a head with both permissions sees both. Staff are often registered by the State's
  board, above the school, so names are read by id within the tenant, only for the people the
  school's own query returned.
* **Renewal reminders.** `syntegra photo-renewals` runs daily across every State. Each approved
  learner or staff photo that is due or overdue is reminded at most once every 30 days
  (`reminded_on`):
  * for a learner still on roll: the parents with parental responsibility;
  * for a member of staff not exited: the member of staff and everyone with `staff:edit` at
    their place of work or above.

  The reminder uses the new "photos" category: in-app always, plus push, email and text as each
  person's preferences allow. It contains no photo and no personal data beyond the first name of
  the member of staff, for HR.
* **Expiry never blocks access.** `photo_care.require_current` refuses ID-card and examination
  uses when there is no approved photo or it has expired.

## Consequences
* Integrations that registered staff with JSON must send a form with the photo. Inside the
  platform, only the staff test did.
* The Photos screen is where the office works through missing and expiring photos. The learner's
  page shows "Photo renewal overdue" when it applies.
* Tests:
  * `tests/integration/test_photo_renewals.py`: registration with a photo, maker-checker, status
    counts, `require_current`, reminders to the parent, the staff member and HR (not registrars),
    at most once every 30 days, and isolation between schools over HTTP;
  * `test_staff.py`: registration refused without the photo;
  * `web/src/test/photos.test.tsx`;
  * the walk-through `web/e2e/photos.e2e.mjs`.
