# ADR-043: SEND and inclusion

**Status:** Accepted 2026-12-06. Built:
* `syntegra.inclusion` (schema `send`): SEND profiles, support plans, plan reviews, classroom
  adjustments, exam access arrangements, specialist involvement, the profile access log and
  profile handovers; migration 0031.
* A separate SEND key (`SYNTEGRA_SEND_KEK_B64`), required outside development and test, for the
  profile background and the staff notes of reviews.
* A "Special educational needs" notification category.
* The SEND register, the profile page, the head's plans to approve, the teacher's Adjustments
  page, and the parent's Support page.
* The monitoring dashboard's SEND counts, with small numbers suppressed.

**Open:**
* **Statutory assessment.** A statutory plan is recorded as a plan of that kind, approved by the
  head. The State's own assessment and its timescales are not built.
* **Exam boards.** Access arrangements are recorded with their evidence. Sending them to WAEC,
  NECO or NABTEB with the candidate entries (ADR-036) is not built.
* **Parents' agreement.** Parents are told when a plan is approved, and their views are recorded
  at reviews. Asking them to agree to a plan in the portal is not built.
* **Learners' own view.** Learners with accounts do not see their profile.

## Context
CEDA §23.2 asks for a SEND register, individual plans with outcomes and provision, termly reviews,
classroom adjustments that teachers can act on, exam access arrangements, and the professionals
involved. §13 treats SEND information as special category data: read for a purpose, logged, and
shown to the State only as counts with cells under five suppressed. Safeguarding (ADR-041) and
behaviour (ADR-042) are separate.

## Decision

### Who sees what
| Who | Right | Sees |
|---|---|---|
| SENCO | `send:manage` | The register and every profile at the school, and manages them |
| Head, DSL | `send_profile:view` (partial) | A full profile, only after giving a reason of at least ten characters |
| Head | `send_plan:approve` | A plan sent for approval, with its profile |
| Teacher | `send_adjustments:view` (own classes) | Adjustments and access arrangements for the learners they teach; never the needs |
| Pastoral lead, DSL, SENCO, head | `send_adjustments:view` (whole school) | The same, for the whole school |
| Parent | `send_profile:view` (partial, own child) | Needs, the active plan, reviews' progress, adjustments and specialists; not staff notes |
| State | `send_profile:view` (aggregate) | Counts on the dashboard |

A parent's partial right never opens the staff profile: a reading for a reason must come through
a staff grant. The register lists learners, stages and plan status, not their needs.

### Every reading is logged
Each reading of a profile is written to the access log with how it was opened: by the SENCO, for
a reason, to decide a plan, at handover, or by a parent. The SENCO sees the log on the profile.

### Support plans
* The SENCO writes a plan (an individual education plan, an individual support plan, or a
  statutory plan) with one to eight outcomes and the provision, and a review date, twelve weeks on
  unless set.
* The SENCO sends it to the head, who approves it or returns it with a note. Whoever wrote a plan
  cannot decide it. On approval it replaces the plan before it, and the parents and the writer are
  told; on return the writer is told.
* A digest of each plan's content is kept, so an approved plan cannot change unseen.
* A review records progress against every outcome, the parents' and the learner's views, staff
  notes (encrypted), and the next review date. Reviews are never changed. The register shows
  overdue reviews.

### Adjustments and access arrangements
* An adjustment is written for the teacher: what to do, not the need. The class teacher is told.
* An access arrangement (extra time of 5% to 100%, a reader, a scribe and so on) is recorded with
  its evidence. Teachers see the arrangement, not the evidence.
* Both are ended with a reason, never deleted.

### Handover
When a learner has transferred (ADR-039), the SENCO sends the profile to the new school, with a
note; a SENCO there accepts it and the profile, its plans and adjustments move. The sending school
may withdraw a handover not yet accepted.

### Dashboard
Counts only: learners on the register and the identification rate, by stage and by need, active
plans, overdue reviews, adjustments and access arrangements in place. A count from one to four is
shown as "fewer than 5".

## Consequences
* SEND information has its own key, separate from safeguarding's and the general field key.
* The head can always read a profile, but never without a reason that the SENCO can see.
* Teachers act on adjustments without learning a child's diagnosis.
