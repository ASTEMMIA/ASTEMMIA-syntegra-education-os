# ADR-038: The Daybook: school task management

**Status:** Accepted 2026-12-05. Built: `syntegra.daybook` (tasks, assignees, audit trail,
templates and repeats), the `daybook:use`, `daybook:announce` and `daybook:supervise` rights,
the `daybook` worker in `syntegra.cli`, migration 0026, and the Daybook screen.

**Open:**
* **Stock requests routed to a storekeeper role.** Today a stock request is a task sent to the
  person or group who keeps the store; a stores module with stock levels is not built.
* **Tasks across schools** (a proprietor's or a State's task to many schools). The Daybook works
  inside one school; group allocation is to staff of that school only.
* **Email and text for urgent tasks.** Tasks notify in the app (ADR-034 categories `message` and
  `announcement`); channel rules per priority are not set.

## Context
Staff in a school pass work to each other on paper, by word of mouth and in chat groups: "please
see this learner's parents", "visit this family", "the store needs chalk", "staff meeting on
Friday". Nothing records who was asked, whether they accepted, what they did, or whether the
person who asked was told. The owner asked for one screen on which staff create, allocate,
track and complete tasks, for one person or a group, with:
* a yellow reminder box;
* task types for a learner, personal tasks, announcements, and notifications made by the Daybook;
* priorities and a full audit trail;
* copying history from a learner's record into a task;
* visits that staff accept, act on and complete, with the sender told;
* repeat tasks kept as templates (for example a weekly stock check or a termly re-authorisation).

## Decision

### Tasks
* A task has a **type**: *learner* (about one learner, who must be named), *personal* (for
  yourself only), *announcement* (read, not accepted) or *notification* (made by the Daybook, never
  by a person). A **priority**: low, normal, high or urgent. A subject, details, an optional due
  date and an optional reminder date (not after the due date; a new task cannot be due in the past).
* A task is **allocated** to named staff, to a **group** (all staff, teachers, or leadership: the
  head and the institution administrators) or both. Only staff with a live grant at the school can
  be chosen; parents and learners never can.
* A task may **need acceptance**: each person accepts it before completing it. Announcements cannot.
* Each person's part is new, accepted, declined (with a reason of 5 to 500 characters) or done
  (with an optional note). When everyone has finished, the task closes by itself.
* When someone completes or declines a task, the sender receives a **notification task**, "Completed
  by …" or "Declined by …", with the note, and a bell notification. When someone accepts a task
  that needed acceptance, the sender is told by bell.
* The sender, or a supervisor, can allocate a task to more people or cancel it with a reason.

### Learner tasks and history
* A learner task follows the learner record's own rule (ADR-029): a teacher may write about, and
  find, only the learners of their own classes.
* The writer chooses items from the learner's last 120 days (enrolments, absent, late and excused
  marks, absence requests). The server rebuilds the copied text from the chosen items, headed
  "Copied from the learner's record on {date} by {name}", so a task cannot carry altered history.

### Visibility and audit
* A person sees the tasks they sent and the tasks allocated to them. A supervisor (head and
  institution administrator, `daybook:supervise`) also sees every task at the school.
* Every change is an immutable event (created, allocated, accepted, declined, completed, read,
  seen, note, cancelled, closed) with who and when, shown as the task's audit trail.

### Reminders
* The yellow box lists the person's open tasks that are overdue, due today, or whose reminder date
  has come. "Remind me to … on …" creates a personal task with that reminder date.

### Templates and repeats
* Any task can be kept as a **template**, used now, or set to **repeat every 1 to 366 days** from a
  first date, with "due within" days. A template is checked by trying the task it would make.
* The `daybook` worker (`python -m syntegra.cli daybook`, every five minutes) issues due repeats
  as the template's author. If the author has lost the right (for example to announce), or a
  person allocated has left, the template stops and its author is told.

### Rights
* `daybook:use` for school staff roles (teacher, pastoral, safeguarding lead, SENCO, registrar,
  finance officer, institution administrator, head, records officer, HR officer); `daybook:announce`
  and `daybook:supervise` for the head and institution administrator.

## Consequences
* The Daybook tables live in the `msg` schema with explicit `tenant_id`, like messaging (ADR-030),
  because visibility is by person, not by scope.
* Announcements in the Daybook complement broadcasts (ADR-034): a Daybook announcement is to staff
  and is ticked as read; a broadcast reaches parents and has four-eyes approval.
