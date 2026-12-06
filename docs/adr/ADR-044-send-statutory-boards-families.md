# ADR-044: SEND open items: statutory assessment, exam boards, parents' agreement, learners' view

**Status:** Accepted 2026-12-06. Built:
* A **State SEND officer** role (`SSEN`) with `send_statutory:decide`, granted at the State.
* `send.statutory_request` and `send.statutory_advice`: the SENCO's request, with the reason
  (encrypted with the SEND key), the evidence and the date the parents consented; the State's
  decision; the professionals' advice (summary encrypted); the statutory plan issued.
* `send.arrangement_application`: an access arrangement applied for in an exam series
  (ADR-036), the list for the board and the board's decision.
* `send.plan_response`: a parent agrees or disagrees with the active plan.
* The learner's own view on the portal, logged as a reading by the learner.
* Migration 0032; the access log's modes gain `state` and `learner`.
* Screens: Statutory SEND (the State's queue and request page), the SENCO's request form and
  Exam access arrangements page, the parent's agree/disagree, and the learner's My support.

Closes the four items ADR-043 left open.

**Open:**
* **The State's timescales.** Six weeks to decide and twenty to issue are defaults until the
  State confirms its own; they are constants, not configuration.
* **Sending to the boards.** The list is a CSV the SENCO sends; WAEC, NECO and NABTEB publish no
  interface for access arrangements. The board's decision is recorded by hand.
* **Appeals.** A parent's disagreement is recorded and the SENCO is told. A formal appeal against
  a refusal to assess or against the plan is not built.

## Context
ADR-043 built the school's SEND register. Four things were left: the State's statutory
assessment, exam access arrangements reaching the exam boards, parents agreeing to a plan, and
learners seeing their own support. CEDA §13 treats every reading of a profile as special
category access, logged with its purpose.

## Decision

### Statutory assessment
1. **The SENCO asks** (`send:manage`): why school support is not enough (20 to 4,000
   characters, encrypted), one to ten pieces of evidence, and the date the parents consented
   (not in the future). One open request per learner, and none once the learner has an active
   statutory plan. The State SEND officers over the school are told.
2. **The State decides** (`send_statutory:decide`) whether to assess, by the decision date. A
   refusal needs a reason; the SENCO and the parents are told either way. Reading a request opens
   the profile and is logged as a State reading.
3. **Advice** from professionals is recorded while the State assesses: the agency, the
   professional, the date and a summary (encrypted). Advice is never changed.
4. **The State issues the plan** only after at least one piece of advice. It becomes the active
   plan (kind `statutory`), replacing the school's plan; drafts are left alone; the stage
   becomes statutory; the SENCO and the parents are told. The State's issue is the decision, so
   the head does not approve it.
5. The SENCO can withdraw a request that is still open, with a reason.
6. A request not decided in six weeks, or not issued in twenty, shows as overdue in the State's
   queue, at the top.

### Exam boards
The SENCO applies for an arrangement in an **open** series at the learner's school that the
learner is entered for. One live application per arrangement and series. The SENCO downloads
the list for the board (centre number, candidate number, name, arrangement, extra time, evidence,
status, reference) and records the board's decision: approved with its reference, or refused
with the reason. An application can be withdrawn with a reason, and applied for again.

### Parents and learners
* A parent with an account answers the active plan: **agree**, or **disagree** with a comment of
  at least five characters. Every answer is kept; the newest is the parent's view. The SENCO is
  told, and the profile shows each response.
* A learner with a student account reads their own support on **My support**: needs, the active
  plan, adjustments, arrangements and specialists, without staff notes or names, as a parent
  does. The reading is logged with the mode `learner`. Learners do not answer the plan; their
  views are taken at reviews (ADR-043).

## Consequences
* The register now spans the school and the State. A State officer reads only through a
  request, and only profiles of schools under the officer's grant.
* The board's decision is what the learner will have in the examination; the school's own
  arrangement stays the record of what the learner needs.
