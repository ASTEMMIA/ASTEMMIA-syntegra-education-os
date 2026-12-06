# ADR-042: Behaviour, wellbeing checks and interventions

**Status:** Accepted 2026-12-06. Built:
* `syntegra.wellbeing` (schema `well`): behaviour events, sanctions, wellbeing checks,
  interventions and their notes; migration 0030.
* A "Behaviour and wellbeing" notification category, which parents can set like any other.
* The Behaviour page, a learner's behaviour page, the Wellbeing page, the intervention page, and
  the Behaviour page for parents and learners, with the learner's daily check-in.
* The monitoring dashboard's behaviour and wellbeing counts.

**Open:**
* **Rules a school sets.** The thresholds (three incidents in seven days, every 50 reward points)
  are the same for every school. Letting a school or State change them is not built.
* **Seating plans.** CEDA lists `seating_plan` with behaviour. It is not built.
* **Interventions shown to parents.** Parents do not see interventions; the lead tells them in
  person. Sharing a plan with parents through the portal is not built.
* **Moving with the learner.** Behaviour, checks and interventions stay with the school they were
  recorded at. The transfer record (ADR-039) does not yet carry a summary.

## Context
CEDA §8.6 asks schools to record behaviour, rewards and sanctions, to tell parents of detentions,
to check on learners' wellbeing, and to run interventions in the order "Alert → Assign → Plan with
baseline → Deliver → Measure → Close with outcome", reviewed every six weeks. It also says the
platform makes no automated consequential decisions: sanctions and exclusions are decided by
people. Safeguarding (ADR-041) is separate: a worry about a child's safety goes there, not here.

## Decision

### Behaviour
* Staff at the learner's school (`behaviour:record`) record a **reward** or an **incident**, with
  what it was for and 1 to 5 points. The class is filled in.
* An event is never deleted. One recorded in error is **withdrawn with a reason**, by the person
  who recorded it or the head. It stays on the record, marked withdrawn, and no longer counts.

### Sanctions
| Sanction | Who decides | Parents told |
|---|---|---|
| Warning | Staff at the school | No |
| Detention (10 to 180 minutes) | Staff at the school | Yes |
| Internal exclusion | The head (`behaviour:exclude`) | Yes |
| Suspension (1 to 20 school days) | The head | Yes |

A sanction may name the incident it follows. It is marked served or missed on or after its day, or
cancelled by the person who set it or the head. A missed or cancelled sanction needs a note.

### Telling people (no decision is taken automatically)
* Parents are told of every detention, exclusion and suspension, with the reason, and each time
  their child's reward points pass a multiple of 50.
* When a learner has three incidents in seven days, and no intervention is open, the class teacher
  and the school's intervention leads are told. A person decides what happens next. The Behaviour
  page lists these learners.

### Wellbeing checks
* A learner with an account gives their mood (1 to 5) once a day, and may say they would like to
  talk. Staff (`wellbeing:record`) may record a check for any learner at their school.
* A mood of 1 or 2, or a wish to talk, is **flagged**. Pastoral staff (`wellbeing:follow_up`) are
  told, and record what they did. A safeguarding worry goes to Report a concern (ADR-041).
* The learner sees their own moods, not what staff wrote. Parents do not see checks.

### Interventions
* A pastoral lead (`intervention:manage`) starts an intervention for a learner: the area, why, the
  plan, a lead, and a measure with an aim. The measure is attendance, points against, or average
  mood over the six weeks before; or nothing.
* The platform takes the **baseline** when it starts, sets a **review** six weeks on, records the
  measure at each review and moves the next review on, and shows overdue reviews first.
* Sessions, reviews and notes are never changed. Closing records the outcome (met, partly met,
  not met, stopped), what came of it, and the measure that day.

### Rights
| Right | Roles |
|---|---|
| `behaviour:record` | Teacher, pastoral lead, DSL, SENCO, school administrator, head |
| `behaviour:exclude` | Head |
| `wellbeing:record` | As `behaviour:record` |
| `wellbeing:follow_up` | Pastoral lead, DSL, SENCO, head |
| `intervention:manage` | Pastoral lead, DSL, SENCO, school administrator, head |

### Dashboard
Counts only: reward points and points against, detentions and suspensions in 30 days; checks in
30 days and those not yet followed up; open interventions and overdue reviews; interventions
closed in 90 days and how many met their aim.

## Consequences
* Every alert goes to a person; the platform never sets a sanction or starts an intervention.
* Withdrawn events stay visible to staff, so a record cannot be quietly cleaned.
* Learner notes in checks are kept as written, behind `wellbeing:follow_up`; they are not
  encrypted with a separate key, because anything about a child's safety belongs in safeguarding.
