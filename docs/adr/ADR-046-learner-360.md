# ADR-046: Learner 360, one integrated learner record, and how the portal finds a student's own

**Status:** Accepted 2026-12-06. Built:
* `syntegra.portal.learner360`: `find_my_record` (the lookup chain, step by step) and
  `learner_record` (the whole record for a staff member, a parent or the learner).
* `GET /v1/me/record` (the chain and, when it ends in a record, the record) and
  `GET /v1/learners/{id}/record` (the record, for whoever may see the learner).
* Screens: **Learner 360 record** from the learner page (staff), **Whole record** for each child
  on My children (parents), and **My record** for a student, with "How we found your record".

**Open:**
* **P2-F's learner profile** (CEDA 24.3) joined as the Learning profile section with ADR-052,
  read from `syntegra.compliance`, not a copy. Competencies and a portfolio remain open.
* **Certificates** (P2-D) joined as a section with ADR-047. The **LMS** (P2-E) becomes a
  section when it is built.
* **Export.** The record is a screen. A printable or signed copy of it is the transfer record
  (ADR-039) or a transcript (ADR-032); Learner 360 does not issue documents.

## Context
A learner's information is held across the platform: identity, guardians and enrolments
(learners), attendance and results (attendance, assessment), external examinations, lessons,
behaviour, SEND, fees, entrance examinations, transfer records and the Daybook. Each module has
its own screens and its own rules about who may read it. Staff, parents and students asked for
one place that shows everything about a learner, and students asked how the portal knows which
record is theirs.

## Decision

### How the portal finds a student's own record
1. **The signed-in account** (`iam.app_user`).
2. **Its role.** The account must hold only the Student role (STU). A staff or parent account
   never opens a learner record as "mine".
3. **The person it belongs to.** `app_user.person_id`, set when the school gives the learner a
   student account (`give_student_account`, ADR-039). The account is created *for* the
   learner's person; it is never matched by name or email.
4. **The learner record of that person.** The one `learner` row whose `person_id` is that
   person, in the same tenant.
5. **Where the learner is enrolled now** (school, year, class), for the student to check.

`find_my_record` returns each step with what it found. When the chain stops, the student sees
which step failed and why ("the account is not linked to a person; ask the school", "no learner
record belongs to that person; ask the school"). Parents reach their children the same way, by
guardianship of their person (`assessment.children_of`); staff by `learner:view` at the
learner's school, teachers only for their own classes.

### Composition, not copying
The record has no table. Each section is read, when the record is opened, from the module that
owns it, through that module's own functions and rules. If the module refuses (Forbidden or
NotFound), the section is shown as **restricted** with the reason. Each section names its
source (module and ADR), so anyone can see where a fact lives and correct it there.

| Section | Source | Staff | Parent | Learner |
|---|---|---|---|---|
| Who, guardians | Learners (ADR-029) | All, with phones and the student's login | All, with phones | Guardians without phones |
| Schools and classes | Learners (ADR-029) | Yes | Yes | Yes |
| This term (attendance, subjects, report cards, external exams) | Portal, attendance, assessment | Yes | Yes | Yes |
| Transcripts | Assessment (ADR-032) | Yes | Yes | Yes |
| Certificates | Certificate 360 (ADR-047) | Yes | Yes | Yes |
| Entrance examinations | Entrance (ADR-045) | Yes | Yes | Yes |
| Transfer records | Learners (ADR-039) | Yes | Yes | Yes |
| Lessons published | Curriculum delivery (ADR-037) | No | Yes | Yes |
| Behaviour | Wellbeing (ADR-042) | Staff who record behaviour at the school | Family view | Family view |
| SEND | Inclusion (ADR-043, ADR-044) | **Never here**: open SEND and give a reason | Family view | Learner view |
| Fees | Billing (ADR-033) | Holders of `invoice:view_pay` | Yes | No |
| Recent activity | Daybook (ADR-038) | Holders of `daybook:use` | No | No |
| Safeguarding | Safeguarding (ADR-041) | **Never** | **Never** | **Never** |

SEND is special category information: reading it is logged with a purpose in SEND, so the
integrated record does not open it for staff. Safeguarding records are never shown in any
record; concerns are raised from Report a concern and kept by the designated safeguarding lead.

### Is the record complete?
Staff see what the school still has to record, each with the action: date of birth, a guardian
with parental responsibility, a guardian's phone, a parent account (so the family sees the
record), enrolment in a class, and, from JSS 1, the learner's own account.

## Consequences
* There is one record to look at and still one place to keep each fact; nothing can go stale.
* A new module joins the record by adding one section that calls its own read function.
* Opening the record reads a dozen modules; that is acceptable for one learner at a time. Lists
  and dashboards do not use it.
* `portal` composes the other modules and nothing imports it, so the import-linter contracts
  that keep modules independent hold.
