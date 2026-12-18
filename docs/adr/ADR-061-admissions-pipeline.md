# ADR-061: The admissions pipeline: enquiries, events and visits, interviews, places, the waiting list, letters and reports

**Status:** Accepted 2026-12-18. Extends ADR-029 (applications to enrolment) and ADR-045
(entrance placements arrive as applications). Closes SMIS-ADM-001 to SMIS-ADM-018 of the SMIS
traceability (`docs/smis/requirements-traceability.md`). Built:
* `syntegra.learners.pipeline` (domain), `syntegra.learners.pipeline_demo` (demonstration data),
  `syntegra.web.routers.admissions` (API), migration 0049 (ten tables in `acad`).
* The Admissions screen gains Overview (the dashboard), Enquiries, Open days and tours, the
  Waiting list, and Places and letters; each application shows its interviews, the criteria it
  meets and the letters sent. The public website enquiry form is at `/app/enquire`.
* `syntegra demo-admissions --tenant-code NG-AB`: demonstration admissions for the schools that
  hold demonstration learners. It is refused in production.

**Open:**
* HawkScan has not been run against a deployment: no API key in the build environment (as in
  ADR-054). The security rules below are covered by the integration tests instead.
* Admissions counted across the regulatory link for private schools (ADR-054 open item).
* SMS invitations and reminders for open days (ADR-034 can send them; the wording is to agree).
* Deposits paid on acceptance (SMIS-FIN-002, phase S11).

## Context
The owner's SMIS functional document asks for admissions "from first enquiry to enrolment":
* online and offline enquiries, entered straight from the school's website;
* the source of each enquiry, so marketing can be judged;
* open days, tours and meetings;
* customisable stages, standard letters and emails;
* an automated, points-based waiting list;
* conversion ratios, marketing reports, pupil planning lists and an admissions dashboard.

ADR-029 began at the application. A school could not record a phone call, see which advert
brought families, plan an open day, or rank a waiting list.

## Decision

### Enquiries and sources
* An **enquiry** (`ENQ-YYYY-NNNNNN`) records:
  * the child, the year wanted and the family's contact details;
  * the channel (phone, walk-in, email, website, event, referral, other);
  * the **marketing source** (a school-defined list with a cost in kobo);
  * a follow-up date (two working days at first), the person it is assigned to, and notes;
  * the prospectus asked for and sent (email, post, in person), and a history.
* An enquiry is contacted, rescheduled, noted, closed with the reason the family went elsewhere,
  or reopened.
* **The family applies:** the enquiry's details carry into a normal ADR-029 application. Like an
  application, an enquiry never creates a person or learner record. Enquiries that go nowhere
  leave no master records behind.

### Events and visits
* **Events** (open day, tour, taster day, information evening, meeting) have a time, a place and
  a capacity counted in people. A cancelled event cancels its bookings.
* A **visit** is either a family's place at an event, or a private tour or meeting. It is booked
  against the enquiry and marked attended, no show or cancelled. Marking is allowed on the day
  only.
* A booking that would overfill an event is refused with what to do instead.

### Interviews
* An applicant's **interviews and assessments** are scheduled with an interviewer and a place,
  and completed with a score (0 to 100) and an outcome.
* Scheduling one moves the application to assessment.
* The mean score of completed interviews becomes the application's assessment score.

### Places
* Each school sets **places** per year group and session.
* An **offer** (ADR-029 `offer`) is refused once offered, accepted and enrolled applicants fill
  every place. The head is told to waitlist instead, or to raise the number.
* Without a number, there is no limit, as before.
* Entrance-examination placements (ADR-045) are the State's decision and are not limited here.
* The **planning list** shows, per year: places, applications still being decided, waiting,
  offered, accepted, enrolled and free.

### The waiting list
* The head publishes **criteria** (a sibling at the school, lives in the catchment, a staff
  child), each with points from 0 to 100.
* The registrar records which criteria an applicant meets, with the evidence seen.
* **Points** = the criteria met + a tenth of the assessment score (0 to 10). Ties go to whoever
  applied first.
* Retiring a criterion removes its points from every applicant.
* When places are free, the dashboard names the year groups. The head **offers the free place
  to number 1** in one step; the offer's note records the rank and points.
* The offer is never made automatically: it stays a head's decision, as every offer is in
  ADR-029.

### Letters and emails
* Heads keep **templates** (acknowledgement, prospectus, invitation, interview, offer, waitlist,
  regret, custom) with merge fields from a published list:
  * the child's first and full name, the guardian's name, the school, the year and the reference;
  * the event's title, date, time and place;
  * the interview's date, time and place;
  * the date an offer expires, and today's date.
* An unknown field, or unbalanced braces, is refused when the template is saved.
* Rendering substitutes text only. Nothing in a template or a value is evaluated, and a value
  is never expanded again. So a template cannot run code, and a parent's name cannot inject a
  field.
* Times are shown in West Africa Time.
* A letter is emailed through the outbox (ADR-015/017) or kept for printing. Either way it is
  **stored exactly as sent**, and listed on the enquiry or application.
* A website enquiry with an email address gets the school's acknowledgement at once.

### Reports
* The **funnel** for a period follows the enquiries made in it: visited, applied, offered,
  accepted, enrolled. Each stage is shown as a share of enquiries. (A family can apply without
  visiting, so a ratio to the previous stage could pass 100%.)
* **Marketing** gives, per source: enquiries, visits, applications, enrolments, conversion, and
  cost per enrolment.
* The **dashboard** shows:
  * open enquiries, follow-ups due and prospectuses to send;
  * applications to decide and decisions overdue;
  * offers awaiting a reply or expiring within three days, and the waiting list;
  * interviews in the next seven days;
  * twelve months of enquiries, applications and enrolments;
  * sources, events in the next 30 days, the planning list, and the years with free places and
    families waiting.
* The planning list and the marketing report download as CSV. A cell that a spreadsheet would
  read as a formula (starting `=`, `+`, `-`, `@`) is prefixed with `'`.

### The website enquiry form
* `GET /v1/public/{state}/institutions/{id}/enquiry-form` gives the school's name, its years,
  its source names and the CAPTCHA settings. It gives nothing about any family.
* `POST …/enquiries` needs the CAPTCHA (ADR-015) and is **rate limited**: six a minute per
  address, and a smaller allowance per address and email. The existing online application form
  gets the same limit, which it lacked.
* The school links to `/app/enquire?school=…&state=…&accent=%23rrggbb`.
* The page is **not framed**: the app's Content-Security-Policy keeps `frame-ancestors 'none'`
  against clickjacking.
* The accent colour is taken only as a six-digit hex value and set through the CSSOM, so the
  strict `style-src 'self'` stays.

### Who and where
* `learner:register` (registrars and heads) runs enquiries, events, visits, interviews and
  letters.
* `admission:decide` (heads) sets places, criteria, sources and templates, and offers from the
  waiting list.
* Every row sits at the school's scope node, and every lookup by id goes back through the
  school under the caller's tenant and scope. Another school's enquiry, event, applicant or
  template is "not found" (tested over HTTP and in the domain).
* The admissions routes are registered ahead of ADR-029's `/applications/{id}/{action}`, so
  `/applications/{id}/interviews` and `/criteria` reach their own handlers.

### Demonstration data
* `pipeline_demo.load_demo` fills a school with a year of enquiries, sources, open days,
  applications at every stage, interviews, criteria, letters, and a few enrolments.
* Everything is marked `source_system = "demo"` and shown with the Demonstration badge, and none
  of it is loaded in production.
* Phone numbers are business numbers (0700…) and there are no email addresses, so nothing
  reaches a real family.
* A demonstration application enrols a demonstration learner (ADR-031): never matched with a
  real person.

## Consequences
* Schools can run recruitment in the platform, and leaders see conversion and the return on
  marketing.
* The application keeps ADR-029's states. Interviews and criteria sit beside it, so entrance
  placements, transfers and enrolment are unchanged.
* Ten new tables. The migration is expand-only and rewrites nothing.
* The Admissions screen opens on the Overview, and the existing walk-through opens the
  Applications tab explicitly.
