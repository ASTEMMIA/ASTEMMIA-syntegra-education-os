# ADR-037: Curriculum delivery: schemes of work, lesson plans and the head's oversight

**Status:** Accepted 2026-12-05. Built: `syntegra.academic.scheme`, `syntegra.curriculum`
(lesson plans, oversight, term sign-off), the topic and cover rules on lesson registers
(`syntegra.attendance.lessons`), the taught-subject check on exam entries
(`syntegra.assessment.external`), migration 0025, and the Schemes of work, Lesson plans and
Curriculum oversight screens. Builds ADR-023's lesson-planning phase (W1) as far as plans approved
by the head; ADR-035's lesson registers now name what was taught.

**Open:**
* **Publishing approved plans and lesson notes to students** with the student portal (ADR-039),
  and the reusable lesson library per subject.
* **Heads of department** as approvers below the head (a role, granted at the school).
* **NERDC schemes of work loaded as data** for every subject and year. The curriculum authority
  types them in until the files are agreed.
* **The timetable** (ADR-035): with it, "behind" can count lessons owed, not only topics.

## Context
The owner asked that "the lessons register, the candidates, the teachers must all be linked together
with the curriculum for each subject, and the head teachers or principal must pay oversight to ensure
there is no shortcut". Before this ADR:
* the curriculum listed subjects by year, but not what is taught week by week;
* a lesson register recorded who was there, not what was taught or who taught it;
* any assigned or class teacher could take a register without explanation;
* a school could enter a candidate for an external examination in a subject the school never taught
  them;
* the head had no single view of whether teaching was keeping up with the curriculum.

## Decision

### Schemes of work
* Each subject of each year in a curriculum version (a **curriculum entry**) has **topics** for
  terms 1 to 3 and weeks 1 to 16, with learning outcomes. Topics are ordered within a week.
* They are written where the curriculum is owned (`scheme:manage`, checked at the entry's scope):
  the State's curriculum authority for the state curriculum, a tertiary institution for its own
  courses. A school cannot change the State's scheme.
* A topic that has been planned or taught cannot be removed; it can be retitled or moved to
  another week of the same term.
* A class's subject (an offering) finds its scheme through the class's curriculum version, or the
  version adopted above the school.

### Lesson registers name the topic and the teacher
* Where the subject has topics for the term, the register **names the topic taught**, chosen from
  that term's scheme.
* Anyone other than the subject's assigned teacher (the class teacher, the head, a colleague) who
  takes the register gives **the reason** (cover, at least 5 characters). Both are kept on the
  register and shown to the head.

### Lesson plans vetted by the head
* Only the **subject's assigned teacher** writes a plan for a topic of its scheme, for the term
  the topic falls in: objectives, activities, resources, and how learning is checked.
* A plan moves draft → submitted → approved, or → returned (with a note, at least 5 characters) →
  draft. An approved plan is locked; reopening it (the teacher or the head) needs a reason and
  sends it back to draft.
* **Four eyes:** whoever wrote a plan cannot decide it.
* On submission, everyone with `lesson_plan:approve` at or above the school is told; the author is
  told of the decision.
* Every step is an **evidential event** with the SHA-256 of the plan's content at the time.

### Exam candidates were taught the subject
* When a candidate is entered for an external examination (ADR-036), each subject is matched to the
  school's subjects (same code, or the same name once words such as "General" and "Language" are
  set aside: "General Mathematics" is "Mathematics"; "Further Mathematics" is not).
* If the school has the subject, the learner must have been taught it here: a core subject of one
  of their classes, or an elective they registered for. The entry records the offering that taught
  it.
* Otherwise only someone with `curriculum:oversee` (the head) may enter it, **giving the reason**
  (for example, taught at a previous school). The reason and who gave it are kept on the entry.
* Subjects the school does not have at all (aptitude papers, the General Paper) are not checked.

### The head's oversight and sign-off
For each class's subject in a term the head sees the teachers, whether the curriculum lists it, the
topics due by this week, the topics taught at registers, the due topics not yet taught, the
registers taken, cover lessons, registers with no topic, lessons taught on a topic with no approved
plan, the plans by status, and the last register. Each problem is a **finding**:

| Finding | When |
|---|---|
| not in the class's curriculum | the curriculum does not list the subject for the year |
| no scheme of work | listed, but no topics for the term |
| no teacher assigned | nobody assigned during the term |
| behind the scheme | two or more due topics not taught |
| topics skipped | a due topic not taught while a later one was |
| lessons without an approved plan | a register names a topic with no approved plan |
| lessons with no topic | registers that do not name a topic, where a scheme exists |
| cover | lessons taken by someone other than the teacher |
| quiet | no register for 14 days, a fortnight or more into the term |

Plans waiting more than 3 days for a decision and exam entries in untaught subjects are findings
too. The head **signs off** a term with a statement; the findings at that moment are kept with it
as a snapshot, never edited. A term cannot be signed off while plans wait for a decision.

### Permissions
| Permission | Who |
|---|---|
| `scheme:manage` (internal) | curriculum authority, State officers, institution administrators |
| `lesson_plan:write` (internal) | teachers (their assigned subjects only), heads |
| `lesson_plan:approve` (internal) | heads, institution administrators |
| `curriculum:oversee` (confidential) | heads, institution administrators, State officers, inspectors |

## Consequences
* What was taught, by whom and against which approved plan is on record for every lesson, and the
  head sees the gaps without asking.
* Candidates can no longer be entered quietly for subjects the school did not teach them.
* Lesson notes for students, the lesson library and heads of department build on the plans.
