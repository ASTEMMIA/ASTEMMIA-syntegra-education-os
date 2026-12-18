# ADR-061: School expenses and bank reconciliation, demonstration bursars and teachers, and the head's dashboard

**Status:** Accepted 2026-12-18. Extends ADR-033 and ADR-055 (fees and payments), ADR-048 (the
LMS), ADR-031 (demonstration data) and ADR-057 (staff access). Built:
* `syntegra.billing.expenses`: spending recorded by the bursar and approved by a second officer,
  posted to the ledger; the monthly bank reconciliation; the school's finance summary.
* Ledger entries dated when the money moved (`billing.api._post(at=…)`): a payment on its
  receipt date, an expense on the day spent.
* New permissions `expense:record` and `finance:reconcile` (FINO, IADM) and `expense:approve`
  (HEAD, IADM); FINO is shown as "Bursar / finance officer".
* `lms.teaching_summary`: a school's assignments, from setting to the result sheet.
* Web API: `GET /v1/finance/categories`; `GET|POST /v1/institutions/{id}/expenses`;
  `POST /v1/expenses/{id}/decision`; `GET /v1/institutions/{id}/books?month=`;
  `GET|POST /v1/institutions/{id}/reconciliations`; `GET /v1/institutions/{id}/finance-summary`;
  `GET /v1/lms/institutions/{id}/teaching-summary`.
* Screens: **Finance** (summary, spending to approve, record spending, reconcile a month, the
  spending list); on the monitoring dashboard at a school, **School finances** and **Teaching
  and assignments**; **Attendance** in the menu, read-only, for officers who oversee schools.
* Demonstration data: `demo-finance` (`billing.demo`), `demo-teaching` (`pilot.teaching_demo`),
  `pilot-demo --only-new`; `bursar@<domain>` in `demo-logins`; an EXAMPLE State University in
  the example pilot file.
* Migration 0049 (expand-only): `fin.expense`, `fin.bank_reconciliation`.

## Context
The owner asked for bursar accounts at the Abia demonstration school and the Army Depot school,
and three teacher accounts: "one for primary school, one for secondary school and last one for
University lecturer", with "responsibility from lecture subjects, assignment to students,
marking of the assignments, recording the marking of assignment, update the students records
with the assignment results", reflected on the dashboard; and "the bursar must ensure all the
school fees are up to date and must reconcile all the expenses: the results must reflect on the
head teacher or principal dashboard". Also: "Attendance is missing on the modules menu".

Fees, invoices and payments existed (ADR-033, ADR-055), and the LMS already ran assignments to
the result sheet (ADR-048). Nothing recorded what a school spends, nothing reconciled the books
with the bank, the head's dashboard showed neither money nor assignments, and the ledger dated
every entry when it was typed in. The Attendance menu item needed `attendance:mark`, so State,
LGEA and Army officers, who hold `monitoring:view`, had no screen for registers.

## Decision
**Spending.** The bursar records date, category (twelve, from salaries to security and
cleaning), payee, purpose, amount in kobo, how it was paid and, for a transfer or cheque, its
reference. It waits for the head or the institution administrator; **nobody decides on spending
they recorded**, and a rejection needs a reason. On approval the expense is posted: the
category's expense account debited, bank and cash credited, dated the day it was spent. Approvers
are notified when spending is recorded; the recorder when it is decided. Limits: more than ₦0,
at most ₦1 billion, not in the future, not more than a year old.

**Reconciliation.** For a finished month the bursar enters the bank statement's closing
balance; the books' balance (every bank and cash entry up to the month's end), money in and
money out are computed. They agree, or the difference is explained (at least ten characters).
A later reconciliation of the month supersedes the earlier one; both are kept.

**When money moved.** Journals now carry the date the money moved, so a deposit received on 28
November and recorded on 2 December is November's. Nothing already in the ledger is changed.

**The head's dashboard.** At a school, the dashboard adds **School finances** (fees collected
against billed, outstanding and overdue, spending this month and this year by category, spending
waiting, months still to reconcile and the last result) for those who see the school's fees or
spending, and **Teaching and assignments** (courses, teachers, assignments set and open, work
handed in, marked, waiting to be marked, released, posted to the result sheet, average released
mark) for heads and those who oversee the school. Counts only: no learner is named.

**Attendance for officers.** The menu shows Attendance to anyone with `monitoring:view`; they
pick a school and a class and read the term's attendance and the day's registers. The register
sheet is hidden: only the school marks or corrects a register.

**Demonstration bursars.** `demo-finance` runs the real workflows for one school: the school's
term levies where the State charges no tuition (PTA ₦3,000, development ₦2,000, examinations
₦1,500), the term billed by the bursar and approved by the head, fee payments over the term
(most in the first five weeks), the term's spending to EXAMPLE payees (two items left waiting),
and every finished month reconciled except the latest, left for the bursar. The test server
loads Abia's EXAMPLE Girls Secondary School (`bursar@abia.example`, `head@abia.example`), the
Depot Nigerian Army Nursery and Primary School (`bursar.depot@army.example`,
`head.depot@army.example`) and the Army head's school (`bursar@army.example`).

**Demonstration teachers.** `demo-teaching` gives three demonstration staff members a sign-in
linked to their staff record, as teachers at their institution:
* `teacher.primary@abia.example`: the class teacher of a Primary class (Primary 4 first) at the
  EXAMPLE primary school, leading its Mathematics and English;
* `teacher.secondary@abia.example`: the class teacher of a junior secondary class (JSS 2 first)
  at the EXAMPLE secondary school, leading Mathematics there and in the next class;
* `lecturer@abia.example`: a lecturer at the EXAMPLE State University, whose B.Sc. Computer
  Science courses come from the NUC catalogue (ADR-059); the semester's 100 Level courses run
  within the 15 to 24 unit limit, the 100 Level students are registered, and the lecturer leads
  two.

For the first subject of each, the course is opened; assignment 1 is set, every learner's work
is handed in (written answers marked "(Demonstration)"), marked, closed, released to learners
and families, and posted to the term's result sheet (the second test, CA2, at school; continuous
assessment at university); assignment 2 is open with some work handed in and half of that
marked. The EXAMPLE State University is added to the example pilot file; `pilot-demo --only-new`
fills only institutions without learners, so a server loaded before gets the university without
anything else twice.

## Consequences
* A head sees, on one screen, whether fees are coming in, what was spent, whether the books agree
  with the bank, and whether assignments are being set, marked and recorded.
* Spending and reconciliation are separated between two people, and every step is in the audit
  trail.
* The demonstration data shows every step without inventing real suppliers: payees and
  institutions are named EXAMPLE, learners and staff are flagged as demonstration data.
* Open: receipts attached to spending; budgets per category; statement import from the bank;
  approval limits by amount (the head for small sums, the board above them).
