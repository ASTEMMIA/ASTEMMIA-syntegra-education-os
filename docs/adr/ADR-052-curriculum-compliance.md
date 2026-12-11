# ADR-052: Curriculum compliance, rolled up to the State, and the learner learning profile

**Status:** Accepted 2026-12-11. Built (Phase 2 slice P2-F, CEDA §24.3):
* `syntegra.compliance.domain`: the rules (gaps, severities, score, status, roll-up sums, the
  learner's decision-support flags), free of any framework.
* `syntegra.compliance.api`: measuring a class or a school now, snapshots (`run`, `scheduled`),
  the roll-up and trends, the dashboards' figures, and `learner_profile`.
* Tables in `acad` (migration 0041): `compliance_run`, `compliance_class`, `compliance_gap`,
  `compliance_rollup`; and a `(tenant_id, id)` unique key on `academic_period`, `class_group`,
  `subject` and `institution`, so every foreign key of the new tables carries the tenant.
* `GET /v1/compliance/classes/{id}`, `GET /v1/compliance/institutions/{id}`,
  `GET /v1/compliance/rollup`, `GET /v1/compliance/runs`, `GET /v1/compliance/runs/{id}/classes`,
  `POST /v1/compliance/runs` (Idempotency-Key), `GET /v1/learners/{id}/learning-profile`.
* `syntegra compliance [--tenant NG-AB] [--on YYYY-MM-DD]`: the nightly snapshot.
* Screens: **Curriculum compliance** (a school's classes, a class with its subjects and gaps, the
  roll-up for offices with drill-down and trend), the **Learning profile** section of Learner 360
  (staff, parents and students), compliance figures on the **monitoring dashboard** and the
  **Army performance dashboard**.
* Demonstration delivery for the Army's demonstration schools (`syntegra.compliance.demo`).

**Open:**
* **The timetable** (ADR-035, ADR-037): lessons due are counted from the periods a week the
  curriculum asks for; with a timetable they can be counted from the lessons actually scheduled.
* **Learning outcomes as their own records** (CEDA §24.3 "Outcome 4.2 not delivered"): topics carry
  their outcomes as text today; gaps are reported per topic.
* **Interventions** (ADR-042) in the learner profile: they keep their own rules and screen; the
  profile links decisions to them only once the wellbeing module offers a family-safe summary.
* **Weights and thresholds** (score weights 40/20/20/20, on track from 80, off track below 60) are
  defaults for the State to confirm; they live in `compliance.domain`.

## Context
CEDA §24.3 asks for a curriculum compliance engine: coverage gaps per class against the adopted
curriculum, rolled up to department, institution and State for the curriculum authority, and a
learner learning profile that combines coursework, assessment, attendance and learning gaps as
decision support. ADR-037 gave the head a view of one school's teaching against its schemes of
work; nobody above the school could see whether classes across an LGEA, a board, the State or the
Army were keeping up with the curriculum, and families could not see what their child had missed.

## Decision

### What a class is measured against
A class follows one curriculum version: the version set on the class, or the version adopted
nearest above its school for its year and session (`resolve_curriculum`, ADR-029). It is measured
in the term running on the day, or, between terms, the last term that has started. Every figure is
read from the module that owns it:

| Measure | Source |
|---|---|
| Subjects required vs offered; periods a week required vs timetabled | Curriculum entries and the class's offerings (ADR-029) |
| Topics due by this week vs taught; skipped; no approved plan; no topic; no teacher; no scheme; no register for 14 days | The head's oversight (ADR-037), reused, not copied |
| Lessons registered vs the lessons the periods a week make due | Lesson registers (ADR-035, ADR-037) |
| Assessed this term | Scores on the result sheet (ADR-032) or coursework set in the course (ADR-048) |

### Gaps, score and status
Each shortfall is a **gap** with a kind, a severity and a reason in plain words:

| Gap | Severity |
|---|---|
| no curriculum resolved; required subject not offered; no teacher | high |
| behind the scheme | high with 4 or more due topics untaught or 2 weeks or less left, else medium |
| no assessment by half-way through the term | high with 2 weeks or less left, else medium |
| no scheme for the term; topics skipped; no register for a fortnight; periods short; fewer than half the lessons due registered | medium |
| subject not in the curriculum; lessons with no approved plan; lessons naming no topic | low |

The **score** (0 to 100) weighs topic coverage 40, subjects offered 20, subjects assessed 20 and
lessons delivered 20; a part with nothing to measure yet is left out and the rest scaled up. A
class is **on track** from 80 with no high gap, **off track** below 60, otherwise **at risk**.

### Snapshots and roll-up
Measuring is live on the class and school screens. A **snapshot** (`run`) measures every class
beneath the caller's scope and keeps each class with its gaps, and the sums for every scope node
from each school up to the caller's scope: the LGEA, the board, the State, or a formation, a body
and the Army. Sums are of figures (topics, subjects, gaps), never averages of averages; the node's
score is the mean of its classes' scores. Rows are immutable (P7) and carry the scope they
describe, so each office reads its own figures and those beneath it, through the ordinary scope
filter; nobody reads an office above their own. Trends are read across snapshots. Snapshots are
taken on demand (`compliance:run`) or by the nightly job, at each tenant's root, by the system.
A class whose learners are all demonstration data (ADR-031) is marked, and roll-ups count such
classes, so a dashboard never passes demonstration delivery off as real.

### The learner learning profile
For one learner, from their current class and term: each subject's topics due and taught to the
class, the topics taught at lessons the learner missed (absent or excused at that lesson register,
never taught again while present), results by term and part from **published** report cards,
coursework set, missing and the released grades' average, and attendance this term. Flags are
decision support, each with its reason: declining performance (10 points or more between two
terms), repeated failure (below the pass mark twice running), missing coursework (two or more past
due), low attendance (below 90%), and a learning gap (two or more topics missed, or two or more due
topics the class has not been taught). It is read for staff, parents and students under the
Learner 360 rule (staff with `learner:view`, teachers for their own classes; a parent of the child;
the learner) and joins Learner 360 as the **Learning profile** section. It holds nothing about SEND
or safeguarding; those rules are unchanged.

### Permissions
| Permission | Who |
|---|---|
| `compliance:view` (internal) | heads, institution administrators, the curriculum authority, State officers, inspectors, federal officers |
| `compliance:run` (internal) | heads, institution administrators, the curriculum authority, State officers |

### Dashboards
The monitoring dashboard (ADR-031) shows the office's latest snapshot and each school's score,
status and topic coverage. The Army performance dashboard (ADR-049) shows each school's latest
score and coverage, class-weighted by body, by school type and for the Army, and lists a reporting
school whose compliance is off track among those needing attention.

## Consequences
* Every office from the school to the State and the Army sees, from the same figures, which classes
  are behind the curriculum and why; the head's oversight remains the source of truth for topics.
* Families see what their child was taught, what they missed and where they need support, without
  any SEND or safeguarding information.
* Snapshots grow with classes × gaps per run; one nightly run per tenant is the expected cadence.
