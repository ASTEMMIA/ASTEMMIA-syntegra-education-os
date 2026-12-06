# ADR-041: Safeguarding concerns, cases, break-glass and handover

**Status:** Accepted 2026-12-06. Built:
* `syntegra.safeguarding` (schema `sg`): concerns, cases, team, chronology, referrals,
  disclosure decisions, the access log, break-glass and handovers.
* A separate safeguarding key (`SYNTEGRA_SAFEGUARDING_KEK_B64`) and migration 0029.
* The Report a concern form, the Safeguarding page and the case page.
* The monitoring dashboard's safeguarding counts.

**Open:**
* **Disposal.** Closing sets the date a record may be disposed of. Destroying it on that date is
  left to the records disposal process of ADR-027, which does not yet read `sg`.
* **Concerns raised by parents and learners.** Only staff raise concerns. A parent or learner
  route (through the portal of ADR-039) is not built.
* **Referral by message.** A referral is recorded once it has been made. Sending it to an agency
  from the platform needs each agency's channel.
* **Handover beyond the State.** A case follows a child only between schools of the same State
  (tenant). Moving it to another State needs an agreement between the two.

## Context
CEDA §8.5 asks for the protection of children: any member of staff must be able to pass on a
worry about a child quickly, and the school's designated safeguarding leads (DSLs) must keep a
confidential record of what was seen, decided and done. That record is the most sensitive the
platform holds. It must stay closed to everyone outside the team, show who opened it, and follow
the child when they change school. The baseline already had `safeguarding_concern:record` for
staff and `safeguarding_case:view` (DSL, and partially the head and the State), but nothing
behind them.

## Decision

### Concerns
* A member of staff picks the child (a teacher from the classes they teach), says what kind of
  concern it is, what they saw or were told, and whether the child may be in immediate danger.
  The school, time and class are filled in.
* The reporter gets a receipt and never sees the concern again.
* The school's DSLs are notified at once, without any detail. Immediate danger is sent as an
  emergency notification (ADR-034), which ignores quiet hours.

### Triage and cases
* A DSL (`safeguarding_case:manage`, a new right held only by the DSL role) decides each concern:
  * open a case, with a risk (low, medium, high or critical), and become its lead;
  * add it to the child's open case at the same school; or
  * record no further action, with a reason.
* Nothing is deleted. A case has a reference (`SG-YYYY-NNNN`) and a status: open, referred,
  monitoring or closed. A change of status or risk needs a reason and is written into the
  chronology.

### Who sees a case
| Access | Who | What they see |
|---|---|---|
| Manage | The school's DSLs | Everything, the access log and break-glass openings to review |
| Team | Deputies the DSLs add (they must hold `safeguarding_case:view`) | The case; they may add to the chronology |
| Exists | Others holding `safeguarding_case:view` (the head, the State) | The reference, status and school, not the child |
| Break-glass | Someone with *exists* access, after giving a reason | The case, read-only, for four hours |

Every opening of a case is logged. A break-glass opening needs a reason of at least 20
characters, notifies the DSLs, and is reviewed by a DSL other than the person who opened it. One
not reviewed within 24 hours is shown as overdue, on the case and on the dashboard.

### The chronology
* Entries are notes, actions, meetings, contacts and decisions, with the time they happened.
  The platform adds entries for concerns, referrals, disclosures, status changes and handovers.
* Each entry is encrypted with the safeguarding key, a key separate from the one for other
  personal data, so access to the main key does not open safeguarding records.
* Each entry is hashed (SHA-256) when written. Every read checks the hash; an entry that no
  longer matches is flagged on screen.
* An entry is never changed. A correction is a new entry naming the one it corrects.
* A closed case takes no new entries.

### Referrals, disclosure and closure
* A referral records the agency (police, social welfare, health, NAPTIP, court, NGO or other),
  the date it was made and the agency's reference, and later the outcome.
* Parents and others see nothing of a case. A DSL records each decision to release, or withhold,
  part of it, to whom, and why.
* Closing needs a reason. It sets the date the record may be disposed of: the child's 25th
  birthday, or 25 years from closure when the birth date is not known (never before the
  closure). A legal hold, with a reason, stops disposal until lifted.

### Handover
* When the child has transferred (ADR-039) and the case is open, the case page says where the
  child went. The lead sends a handover; the receiving school's DSLs are notified.
* A DSL there accepts it. The case, its chronology, referrals and break-glass records move to the
  receiving school. The sending school's team is taken off it and loses access.
* A handover can be withdrawn before it is accepted. A case with a handover waiting cannot be
  closed.
* Both schools' rows change together, so the handover works at the office above both schools,
  for that purpose only, after the caller's right has been checked. A learner transfer works
  the same way.

### Dashboard
The monitoring dashboard shows counts only: open cases, concerns in the last 30 days and those
not yet triaged, referrals waiting for an outcome, handovers waiting, and break-glass openings to
review. No child, reporter or content is shown.

### Rights
| Right | Roles |
|---|---|
| `safeguarding_concern:record` | Staff at the school (unchanged) |
| `safeguarding_case:manage` | DSL (new) |
| `safeguarding_case:view` | DSL; head and State partially (unchanged) |

## Consequences
* The safeguarding key must be set outside development and test: without it the platform
  refuses to start.
* The hash detects a change made directly in the database. It does not stop one: the audit log
  and database access controls still matter.
* A head who needs to see a case always can, but never quietly: the DSLs are told and review it.
* Records stay with the child, not with the school they were written at.
