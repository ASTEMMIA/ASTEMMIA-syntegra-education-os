# ADR-035: Lesson registers, absence requests and absence alerts

**Status:** Accepted 2026-12-05. Built: `syntegra.attendance.lessons` and
`syntegra.attendance.absence`, migration 0023 (tables in `att`), and the Lesson register, Absence
requests and "My children" absence screens. Closes the items ADR-032 left open (lesson-by-lesson
registers, SMS alerts to parents for absence) and the absence alerts ADR-034 named.

Since ADR-037 a register names the topic taught (where the subject has a scheme of work) and
whoever is not the subject's teacher gives the reason for taking the lesson.

**Open:**
* whether alerts should also go for lateness, and from what time (the State to say);
* the wording of the alert text and the school's telephone number in it (needs the institution
  contact on file);
* a timetable, so that the lesson register can offer "your lesson now" instead of the teacher
  choosing the period (CEDA §5 lists it under the LMS);
* follow-up of persistent missed lessons (a pastoral case, ADR-026's safeguarding workflow).

## Context
ADR-032 built class registers twice a day. Secondary schools also need to know who is in each
lesson: a learner can be at registration and then miss lessons ("post-registration truancy").
Parents in the pilot asked for two things: to tell the school in advance that a child will be
away, without a letter; and to be told on the day when their child is marked absent, by text
message because most use basic phones and many have no account.

## Decision

### Lesson registers
* A **lesson register** is one subject (an offering) on one school day in one numbered period
  (1 to 12). There is no timetable yet, so the teacher chooses the period.
* Everyone taking the subject that day is marked, with the same four marks as the class register
  (present, late, absent, excused with a reason): the class's members for a core subject of a
  class; for electives and courses, those registered for it.
* **Who:** the subject's teacher (a current teaching assignment) or the class's teacher; heads
  and administrators (`attendance:amend`) for any subject.
* **When:** the same rules as class registers. Only a school day of the subject's term (weekends,
  closures and days outside term are refused), up to 7 days late, changes after the day only with
  `attendance:amend` and a reason, kept as an evidential `att.lesson_correction`.
* **Missed lessons.** A learner newly marked absent from a lesson taken on the day, who was
  present or late at that day's class register, is reported at once to the class teacher (one
  notification per teacher per lesson, naming the learners). The register shows each learner's
  mark at registration beside the lesson mark.

### Absence requests
* A parent with parental responsibility (no court order) asks for a child to be absent: the
  first and last day (at most 30 days; starting at most 7 days back, for a child already off sick,
  and at most 90 days ahead), a reason (illness, medical appointment, bereavement, religious
  observance, family reasons, other) and, for "other", what it is for. Requests may not overlap a
  live one.
* The class teacher (or assistant) is notified. The class teacher, or anyone holding
  `attendance:amend` at the school, approves or declines it; declining needs a reason. The parent
  is notified of the decision.
* **Approved means excused.** When a register (class or lesson) is taken, an absence covered by
  an approved request is recorded as excused with the request's reason. Absences already
  recorded on those days are corrected when the request is approved (after the day, with an
  evidential correction "absence request approved").
* Registers show any request covering the day ("Illness (requested)", "Illness (approved)"), and
  an approved request pre-fills "excused".
* The parent may withdraw a request while it waits, or once approved until its first day.

### Absence alerts
* When a learner is marked absent at a class register taken on the day itself, and nothing
  excuses it, the parents are told, **once per learner per day** (`att.absence_alert`, unique on
  learner and day): the afternoon register does not alert again, and a register taken late for a
  past day alerts nobody.
* Guardians with an account (parental responsibility, no court order) get an attendance
  notification on their own channels (ADR-034: app, push and, by default, text).
* If none of the child's guardians has an account, the main contact (lowest contact priority)
  gets a text message at the mobile number on file (Person 360), queued in the same transaction
  as the register. This is how most parents in the pilot are reached.
* A school, a board or the State can turn alerts off with the setting
  `attendance.absence_alerts` (`off`); the setting nearest the school applies, as for every scoped setting.
* Lesson absences do not alert parents; missed lessons go to the class teacher (above).

## Consequences
* Teachers see "Lesson register" and "Absence requests"; parents see an "Absence" part on "My
  children" with their requests and their status.
* Each alert by text costs one SMS segment (at most two); one per child per day bounds it.
* The alert text names the child's first name and the school only, never the reason.
* Tests: integration tests on SQLite and MySQL (lesson registers and missed lessons, alerts by
  notification and by text, requests and their effect on class and lesson registers, HTTP access),
  unit tests for the screen helpers, and a browser walk-through (`web/e2e/attendance.e2e.mjs`).
