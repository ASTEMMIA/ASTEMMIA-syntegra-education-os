# ADR-048: The learning management system: courses, resources, assignments, rubrics and the gradebook

**Status:** Accepted 2026-12-11. Built:
* `syntegra.lms`: courses opened from a subject's offering, resources (documents checked for
  viruses, links and video links), school rubrics, assignments from draft to set to closed,
  versioned submissions, grades by score or rubric released to families, the gradebook, and
  posting released grades to the term's result sheet (ADR-032).
* Tables in `lms` (migration 0037): `course`, `learning_resource`, `rubric`,
  `rubric_criterion`, `assignment`, `submission`, `grade`, `lms_event`.
* `/v1/lms/...` for teachers, heads, learners and parents.
* Screens: **Courses and lectures** (a teacher's subjects, opened or not; a learner's courses; a
  parent's children's), a course (lectures, resources, assignments), an assignment (set, hand in,
  grade, release, post to the result sheet) and the gradebook. Learner 360 (ADR-046) has a
  **Coursework** section.
* **Rubrics** (`/rubrics/{school}`, from a course): the school's rubrics with what each is out of
  and how much it is used; the school's teachers (`markbook:edit`) build one (criteria in order,
  2 to 6 levels each, best first, with points and descriptions), reorder, preview it as it will
  be marked and read, change it in place, or make a copy. `PUT /v1/lms/rubrics/{id}` changes a
  rubric until work has been graded with it; a criterion taken out is kept (below position 1,
  never shown), as nothing is deleted. While assignments use a rubric its highest total stays
  what they are out of.
* **Posting from the screen:** an assignment drafted to count towards a part of a term's sheet
  (chosen on the draft) shows, on its page and from the gradebook, what posting would write
  (`GET /v1/lms/assignments/{id}/posting`): the term, the part and its maximum, how grades are
  scaled, the sheet's state, parts and pass mark, and each learner ready (with what their score
  replaces), posted or skipped and why (not graded, not released, not on the term's sheet).
  Posting skips a learner who was not in the class during the term instead of refusing everyone.

**Open:**
* Plagiarism checks and offline submission on the learner's phone.

## Context
CEDA §24.2 asks for a learning system inside the platform, not beside it: teachers publish
materials and set work, learners hand it in, teachers mark it (by score or rubric) and the marks
reach families and, where the school wants, the term's result sheet. Who may do what must follow
what the school already records: who teaches the subject, who takes it, whose child they are.

## Decision
* **Access comes from the offering.** The subject's teacher (a current teaching assignment) runs
  the course; the head (`results:approve`) reads every course of the school; a learner who takes
  the subject reads and submits; a parent with parental responsibility reads their child's work
  and released grades. Anyone else gets "not found".
* **Nothing is overwritten.** Each submission is a new version with its files' SHA-256; a grade
  is a draft until released; every step is an `lms_event`.
* **Files are scanned** before anyone can download them (ADR-034 scanner); an infected file is
  withheld and its submission flagged.
* **Families are told** when work is set, when work is handed back and when grades are released
  (notifications, ADR-034).
* **Posting** scales each released grade to the result-sheet part's maximum and goes through
  `assessment.enter_scores`, so the sheet's own state and the head's approval still apply. The
  teacher sees what will be posted, learner by learner, before posting.
* **A rubric is kept once it has graded work**, so a grade always shows the rubric it was given
  by; a copy is made to change it.

## Consequences
* Teachers keep one place for materials, homework and marks; parents see marks only when the
  teacher releases them.
* The gradebook and Learner 360 read the same records; nothing is copied.
* Lectures (ADR-050) hang off the same course and the same access rules.
