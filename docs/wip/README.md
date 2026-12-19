# Work in progress: links between the assessment modules

`module-links.patch` holds unfinished work on SMIS-ASM-010, 011 and 012. It is parked here
because the owner chose to merge `feat/private-providers-portal` and write CEDA v1.44 first.
It is **not** applied to the code: nothing in it runs until it is applied, finished and tested.

It applies to `feat/smis` at the merge commit `ac020ca` (and later commits that do not touch the
same lines).

## Apply it

```
git apply --check docs/wip/module-links.patch   # see that it applies
git apply docs/wip/module-links.patch
```

The same work is in the `git stash` of the session that wrote it ("module links WIP: exam paper
marks, report-card notices, online tests"). That stash lives only in that container, which is
discarded when the session ends; this patch is the copy that lasts.

## What is in it (written, type-checked, not yet tested)

1. **Exam paper to result sheet (SMIS-ASM-010).**
   * `assessment.models.ExamPaper.component`: the result-sheet part (EXAM, CA2 and so on) that
     the paper's marks go to.
   * `schedule_paper(..., component=)`: checks that the part is on the sheet, one paper per part.
   * `paper_marks` and `enter_paper_marks`. Marks entered against the paper land on its part.
     A candidate given no mark whom the register shows absent or excused at that session is
     entered ABS.
   * Routes: `component` on `POST /v1/exam-papers`; `GET` and `PUT /v1/exam-papers/{id}/marks`.
     Who may do it is the same as for the result sheet: the subject's teacher, or the head.
2. **Report cards tell families (SMIS-ASM-011).** `publish_reports` tells each learner's parents
   (with parental responsibility) and the learner's own student account. The "results"
   notification category is used, with a link to the card. A corrected card says "has been
   corrected".
3. **Online tests (SMIS-ASM-012).** A new `syntegra.lms.online_tests` module.
   * An LMS assignment with `time_limit_minutes` has multiple-choice questions
     (`lms.test_question`, `lms.test_attempt`).
   * Setting the test needs questions whose marks add up to its maximum.
   * One timed sitting per learner, with questions and options shuffled per learner.
   * Marked automatically, and the grade is released at once. It posts to the result sheet like
     any graded assignment (SMIS-ASM-009).
   * An ordinary upload to an online test is refused.

## Still to do

* Migration 0056 (expand-only):
  * `assess.exam_paper.component`;
  * `lms.assignment.time_limit_minutes`;
  * the tables `lms.test_question` and `lms.test_attempt`.

  Then regenerate `schema/ceda/*.sql` and run `alembic check`.
* Routes for online tests: questions (teacher), start, answer, hand in (learner), results
  (teacher). `component` and `time_limit_minutes` on the assignment and exam-paper bodies.
* Screens:
  * the exam timetable: the part a paper fills, and entering marks against a paper;
  * the assignment page: writing questions, and sitting the test with a countdown.
* Tests:
  * marks through a paper, with ABS from the register;
  * notifications on publishing and on correcting a card;
  * the online test: readiness, timing, shuffling, auto-marking, refusal after the deadline,
    posting to the sheet, and isolation between classes.
* A walk-through, ADR-067, STATUS, and the catalogue rows SMIS-ASM-010 to 012 changed from
  Missing to Covered.
* The full MySQL suite, every walk-through, then CI.
