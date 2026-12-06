# ADR-039: Transfer records and the learner portal

**Status:** Accepted 2026-12-05. Built: the sealed transfer record (`syntegra.learners.record`,
table `acad.learner_transfer_record`), the sending school's handover note, parent and student
access that moves with the learner, student accounts from JSS 1, `syntegra.portal` (My learning
and published lesson notes), migration 0027, the My learning and transfer record screens, and the
installable app (manifest, icons and an offline page served by the service worker).

**Open:**
* **Transfers to schools outside the State.** The record moves between schools of one tenant. A
  signed export for another State's system is not built.
* **Invoices in the portal.** Parents see fees on the Fees screen (ADR-033). Students do not see
  invoices; the school decides later whether they should.
* **Offline reading.** The app keeps no records on the device by design. Caching report cards for
  reading offline would need a decision on shared phones first.

## Context
When a learner moved school, the receiving school got a name and a year and nothing else: the
attendance, report cards, subjects and the sending school's knowledge of the child stayed behind.
Parents lost their account's view of the child at the move, and a parent with children at both
schools had to be given a second account by hand. Secondary and tertiary learners had no way to
see their own attendance, subjects, timetable or results, and the families most likely to use the
app do so on phones with patchy data.

## Decision

### The transfer record
* When the receiving school **accepts** a transfer, the system compiles the learner's record at
  the sending school and seals it, inside the same transaction as the move, before the learner's
  enrolment changes. Nothing has to be sent by hand and nothing can be added afterwards.
* The record holds: the learner (number, name, sex, date of birth, first enrolled); both schools;
  the move (year, date, reason, handover note); parents and guardians (name, relationship,
  parental responsibility, court order flag; no contact details); enrolments at the sending
  school; attendance by term; the report cards published there, each with its own hash; the
  subjects registered; and external examinations (ADR-036).
* The content is stored as JSON with its **SHA-256** over a canonical form (sorted keys, no
  spaces). The row is evidential (immutable). Every read recomputes the hash and shows "Sealed" or
  "Altered since it was sealed".
* The sending school may add a **handover note** of up to 2,000 characters when it asks the
  receiving school to take the learner. The receiving school sees it before deciding, and it is
  sealed into the record.
* Who may read the record: anyone who may see the learner now (the receiving school's staff by
  the learner rule of ADR-029, the learner's parents, the learner) and, afterwards, the sending
  school's registrar. Another school's staff may not, even with the transfer's id.

### Access that moves with the learner
* On acceptance, a parent's account (current guardian with parental responsibility and no court
  order) and the learner's own account are granted the same role at the receiving school.
  The grant at the sending school is revoked, unless a parent still has another child actively
  enrolled there. Staff grants of the same person are never touched.

### Student accounts
* From **JSS 1** (and for adult and tertiary learners), the registrar may give a learner their
  own account with an email address. The learner signs in with an emailed code, like parents
  (ADR-030). Below JSS 1 the request is refused; parents act for younger children.
* A student sees only their own learner record. The student role has no access to the school's
  screens, records or other learners.

### The portal
* **My learning** (students) shows: class, school and term; attendance this term; their subjects
  (class core subjects, chosen electives and registered courses) with teachers; the school's
  examination timetable for those subjects; report cards; external examinations; transfer records.
* **Lessons this term** (students and parents): the lessons of plans the head has approved
  (ADR-037), by week: subject, topic, objectives, outcomes, what to bring or read, and teacher.
  Classroom activities and assessment notes are not shown.
* Parents' My children screen adds lessons and transfer records for each child. Messages are as
  ADR-030.

### The installable app
* The browser app has a web manifest (start at `/app/`, standalone, the State's emblem as icon).
  The service worker caches only an offline page, its stylesheet and an icon, and answers page
  loads from the network, falling back to the offline page. The API and the app's own files are
  never cached by it, so nothing about a learner is kept on a phone.
* Browsers that support it offer "Install the app" on My learning and My children.

## Consequences
* Records are compiled with platform reads across the sending school's tables; the router checks
  scope itself, because the record table sits outside the scoped tables.
* A record is a snapshot: corrections made at the sending school after the move are not in it.
  The sending school tells the receiving school by message.
* Migration 0027 is additive (one table, one column).
