# ADR-067: Module links: examination papers, report cards and school online tests

**Status:** Accepted 2026-12-19. Extends ADR-032 (assessment and examinations), ADR-048 (the
learning system) and ADR-061 (demonstration teachers). Closes SMIS-ASM-010, SMIS-ASM-011 and
SMIS-ASM-012.

Built:
* **The examination paper feeds its part of the result sheet.**
  * `acad.exam_paper.component` and `ass.schedule_paper(..., component)`. The part must be on the
    subject's result sheet, and each part has at most one paper.
  * `ass.paper_marks` and `ass.enter_paper_marks`.
  * `GET` and `PUT /v1/exam-papers/{id}/marks`.
* **Publishing report cards tells families.** `ass.publish_reports` notifies each learner's
  guardians and the learner's own account (category "results").
* **School online tests score into the result sheet.**
  * `lms.assignment.time_limit_minutes`; the tables `lms.test_question` and `lms.test_attempt`.
  * `syntegra.lms.online_tests`.
  * Routes under `/v1/lms/assignments/{id}/`: `questions` (`GET`, `POST`, `DELETE`), `test`,
    `test/answer`, `test/hand-in` and `test/results`.
* Migration 0056. Expand-only: two new tables and two nullable columns.
* **Screens:**
  * The examination timetable: "Marks go to" when a paper is set, and a "Marks" link on each
    linked paper.
  * The paper's mark-entry page (`/exam-papers/{id}/marks`).
  * On the assignment page: "Online test" in the draft form, the question editor, who has sat
    the test, and the learner's timed sitting.
* **Demonstration data:** each demonstration teacher's course has an open four-question online
  test.

**Open:**
* Question banks shared across a school, and questions with images. Today each test has its own
  text questions.
* Learners with access arrangements: extra time is not yet a per-learner setting.
* The entrance-examination CBT (ADR-045) stays separate. Its candidates are applicants, not
  learners on roll.
* HawkScan against a deployment (no key in the build environment).

## Context
The owner asked whether the modules are linked: "examination module must have relationships
with result module or assignment module must have relationships with result". The audit found
three gaps:
* Assignments already posted to the result sheet (ADR-048).
* An examination paper on the timetable and the subject's result sheet shared a subject and term
  but nothing else. Marks were typed into the markbook by hand, and a learner absent from the
  paper had to be remembered.
* Publishing report cards put them on the portal but told no one.
* Computer-based testing served only entrance examinations, so a class test sat on screen could
  not count.

## Decision
* **Paper to part.**
  * A paper may name one part of its subject's result sheet (EXAM, CA2 and so on). The part is
    checked against the sheet's own rules, and a part has at most one paper in a term.
  * The paper's marks can be entered only once it has been sat, and only while the sheet is open
    (the same lock as the markbook).
  * They are written to that part through the markbook's own function, so the same validation,
    audit and totals apply.
  * A learner left blank who was marked absent or excused at that day's register (morning before
    noon, afternoon after) is entered as ABS. A mark typed by the teacher always wins.
  * Who may see and enter the marks is decided as for the markbook:
    * the subject's teacher, through `markbook:edit` with the own-classes condition;
    * the head, through `results:approve`.
* **Report cards.**
  * When a class's report cards are published, each learner's guardians with accounts, and the
    learner if they have one, get a notification: "X's report card for First term is ready".
  * A re-published (corrected) card says "has been corrected".
  * The notification links to the card. It goes through the normal notification preferences
    (in-app, push, email).
* **School online tests.**
  * An assignment with a time limit (5 to 240 minutes) is an online test.
  * **Questions.** Its teacher writes multiple-choice questions while it is a draft: two to six
    options, one right, marks of at least 0.5, at most 100 questions. It cannot be set until the
    questions' marks equal the test's total, and it cannot be marked by a rubric.
  * **The sitting.**
    * Each learner has one sitting. The clock starts when they start and ends at the time limit
      or the due time, whichever is first.
    * Questions and options are shuffled per learner from a stored seed, and the right answers
      are never sent to the learner.
    * Answers are saved as they are chosen.
    * A sitting past its time is handed in on the next request, by the learner or by the
      teacher opening the results.
  * **Marking.**
    * Handing in marks it at once. It records a submission and a released grade with the right
      count, and logs an event.
    * The grade then posts to the result sheet like any assignment (ADR-048), scaled to the
      part. Teachers cannot grade an online test by hand.
  * **Why not the entrance CBT (ADR-045)?** Its sittings are for applicants under examination
    conditions with access codes. A class test belongs to the course, its learners and its
    grade, so it is built on the assignment.

## Consequences
* A head sets the term's papers with their parts. Teachers enter each paper's marks from the
  timetable, and they appear on the result sheet, with register absences as ABS.
* Families hear about report cards without checking the portal.
* A teacher can give a class test on screen whose mark counts towards continuous assessment with
  no re-typing.
* Attempts are permanent records. Questions can be removed only while the test is a draft.
