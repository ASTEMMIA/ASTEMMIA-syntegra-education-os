# ADR-064: Attendance, complete: the school day, codes and lateness, early leavers, follow-up, persistent absence, the fire roll, analytics, the State's return, off-site registers and the family's view

**Status:** Accepted 2026-12-18. Extends ADR-032 (class registers) and ADR-035 (lesson
registers, absence requests, alerts). Closes SMIS-ATT-002 to SMIS-ATT-006 and SMIS-ATT-009 to
SMIS-ATT-018. Built:
* `syntegra.attendance.smis` (domain) and `syntegra.attendance.smis_demo` (demonstration data).
* `syntegra.web.routers.attendance_smis` (API).
* Migration 0053: seven tables in `att`, and three nullable columns on `att.learner_mark`.
* The Attendance office screen (`/attendance-office`). Codes and arrival times on the class
  register. The attendance overview in "My children" and in the student's "My learning".
* `syntegra attendance-followup`, to run daily.
* `governance.set_config(..., replace_same_day=True)`, so a school can correct a setting it
  made earlier the same day.

**Open:**
* Lateness alerts to parents (ADR-035 open item): the State is to decide the wording and the
  cut-off.
* House registers: houses and groups belong to the pupil record (SMIS-SIS-004, phase S5).
* The Daybook link for attendance notes (SMIS-ATT-022).
* NEMIS and the annual school census format for the return (phase-one research).
* HawkScan against a deployment (no key in the build environment).

## Context
The SMIS functional document asks for:
* attendance "customisable to match school day and teaching periods", with school-defined
  "types of absence or presence";
* Quick Mark;
* late handling, with alerts and actions;
* automated follow-up, and spotting teachers who have not taken the register;
* fire-drill reports;
* "visualisation of attendance reporting alongside Excel and print export";
* attendance on trips and sports events;
* parents and students seeing attendance in their portals.

ADR-032 had fixed morning and afternoon registers, four marks, a fixed 90% flag and no times.

## Decision

### The school day and the codes
* A school sets its day:
  * the morning (`am`) and afternoon (`pm`) sessions, each with the time its register closes;
  * numbered lesson periods and breaks, with times.
* Lessons may not overlap, and a register closes during its own session.
* A school without a plan uses the default (08:00, closing 08:30; 12:30, closing 12:45).
* A school's **codes** each carry a meaning: present, off site, late, authorised absence or
  unauthorised absence. The meaning decides which of the four marks every report counts, so
  ADR-032's figures, report cards, the monitoring dashboard and compliance (ADR-052) are
  unchanged.
* The defaults:
  * `/` present
  * `L` late, before the register closed
  * `U` late, after the register closed
  * `B` educated off site
  * `I` illness
  * `M` medical appointment
  * `R` religious observance
  * `E` excluded
  * `C` other authorised
  * `O` unauthorised
  * `G` holiday not agreed
  * `N` no reason yet
* `/` and `N` are fixed: the platform relies on them. Schools add their own codes.
* A mark keeps its code. An approved absence request is recorded as `C` with the request's
  reason, as before.

### Lateness
* A late mark may carry the arrival time. The minutes late are counted from the session's start.
* Arriving after the register closed is recorded as an unauthorised absence `U`, with the time.
* The register screen offers the arrival time on a late mark, and a code on an absence.
* Mark everyone present stays as the Quick Mark.

### Early leavers and the fire roll
* A learner is **signed out** with the time, the reason and who collected them, and signed back
  in if they return. A learner can be signed out only once at a time.
* The **fire roll** shows who should be on site now, class by class:
  * from the latest register today (afternoon after it starts);
  * less early leavers not back, learners on a trip, and absentees;
  * a class with no register yet shows everyone on its list, marked as such;
  * staff signed in and not signed out.
* The fire roll prints one panel per class, with tick boxes.

### Follow-up
* Every absence with no reason (absent, with no code or `N`, and no reason) in the last five
  school days becomes a **follow-up**. The daily run, or the office on demand, opens them, and
  running it again opens nothing twice.
* The office records each contact with the family. It **resolves** the follow-up with the code
  for the reason given, or **closes** it as unauthorised (`O`).
* The mark is corrected with an evidential `attendance_correction` ("follow-up: Illness").
* Follow-ups show the main guardian and their phone number.

### Persistent absence and interventions
* Persistent absence means below the school's threshold (90% unless set, 50% to 100%) over at
  least its minimum number of registers (10 unless set). The school sets both as scope settings
  (`attendance.pa_threshold`, `attendance.pa_min_sessions`). The period defaults to the current
  term of the school's own calendar.
* An **intervention** is one of: a letter, a meeting, an attendance plan, a home visit, a
  referral, or other.
  * It is opened with a written plan, a review date within 120 days, and the learner's rate over
    the last 90 days.
  * At **review**, the rate since it began is recorded beside the outcome. The intervention is
    then closed, or continued with a new review date.
  * A review that is due is shown.

### Missing registers
* After a session's register has closed (and for any earlier school day), each class with
  members and no register is listed with its class teacher.
* The office reminds the class teachers in one step: one notification per teacher (category
  attendance), naming the classes.

### Analytics, export and the return
* For a period of at most 400 days:
  * the rate and the registers taken;
  * each kind of mark (shown as a pie);
  * the rate by class, by weekday and by week, and marks by code;
  * late arrivals and their average minutes;
  * persistent absentees, and follow-ups still open.
* The by-class table downloads as CSV, protected against formulas as in ADR-063. The page prints.
* The **attendance return** covers every school beneath the caller's office (`monitoring:view`,
  or `attendance:amend` at a school). For each school it gives:
  * registers, possible sessions and attended;
  * authorised and unauthorised absence;
  * the rate and persistent absentees.
* The return downloads as CSV.

### Off-site registers
* A trip, sports fixture or event lists who is going. On the day it is taken: present or absent.
* Learners on an off-site register today are counted off site in the fire roll.

### The family's view
* `GET /v1/learners/{id}/attendance-overview` serves a parent with parental responsibility, the
  learner, and staff who may see the learner (ADR-039's rule). It gives:
  * the rate and the marks by kind;
  * the weekly trend;
  * the latest absences and late arrivals, with their reasons and minutes;
  * how often the learner left early.
* "My children" and "My learning" show it with the pie and the weekly bars.

### Who
* `attendance:mark` (teachers):
  * sees the day, the codes, missing registers, early leavers and the fire roll;
  * signs learners out;
  * takes off-site registers.
* `attendance:amend` (heads, the school office):
  * sets the day, the codes and the threshold;
  * chases and resolves absences, and runs interventions;
  * reminds teachers.
* `monitoring:view` reads the analytics and the return.
* Every object goes back through its school under the caller's tenant and scope. Another
  school's follow-up, fire roll, early leaver, off-site register or learner is "not found"
  (tested in the domain and over HTTP).

### Demonstration data
* `smis_demo.load_demo` works on a school whose demonstration registers exist:
  * it codes the absences and gives late marks arrival times;
  * it signs one learner out, plans a fixture, opens the follow-ups, and opens interventions for
    demonstration learners below the threshold.
* It touches only demonstration learners, and marks every new row as demonstration.

## Consequences
* Every existing count stays the same. Codes, times, follow-ups and interventions sit beside
  the four marks.
* `att.learner_mark` grows three nullable columns. Existing marks have no code and read as
  before.
* The Attendance office is a new screen for heads, the school office and officers. Teachers
  keep the register screen, now with codes and arrival times.
