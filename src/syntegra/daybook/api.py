"""The Daybook: school task management on one screen (ADR-038).

Staff **create** a task, **allocate** it to one or more colleagues or to a group (all staff,
teachers, the head and administrators), **track** it, and **complete** it. Each task has a type:

* **Learner** - about one learner. History can be copied in from the learner's record (enrolments,
  absences, absence requests); the server copies it, so what is quoted is what the record said.
* **Personal** - for oneself: a note, a reminder, something to do.
* **Announcement** - a staff notice to a group (``daybook:announce``); each member marks it read.
* **Notification** - written by the Daybook itself, to tell a sender that a task was accepted,
  declined or completed. Nobody creates these by hand.

A task may ask the people it is allocated to to **accept** it first (a visit, a stock request):
they accept, do it and complete it, and the sender is told at each step. Every step is kept as an
evidential event, so the audit trail of a task cannot be rewritten. Tasks carry a priority (low,
normal, high, urgent), a due date and a reminder date; reminders and overdue tasks show in the
yellow Reminder box. A task can be kept as a **template** and used again, by hand or every so many
days (repeat re-authorisations).

Who sees a task: whoever created it, whoever it is allocated to, and supervisors
(``daybook:supervise``) at the scope it was created at.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.daybook.models import (
    KINDS,
    PRIORITIES,
    DaybookAssignee,
    DaybookEvent,
    DaybookTask,
    DaybookTemplate,
)
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
NOT_STAFF = frozenset({"PAR", "STU"})
GROUPS: dict[str, tuple[str, frozenset[str] | None]] = {
    "all_staff": ("All staff", None),
    "teachers": ("Teachers", frozenset({"TCH"})),
    "leadership": ("Head and administrators", frozenset({"HEAD", "IADM"})),
}
RANK = {p: i for i, p in enumerate(reversed(PRIORITIES))}  # urgent first
HISTORY_DAYS = 120  # how far back absences are offered for copying
OPEN_FOR_ME = ("new", "accepted")


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class StaffMember:
    user_id: uuid.UUID
    name: str
    roles: list[str]


@dataclass(frozen=True, slots=True)
class Group:
    code: str
    label: str
    members: int


@dataclass(frozen=True, slots=True)
class HistoryItem:
    key: str
    on: date
    text: str


@dataclass(frozen=True, slots=True)
class AssigneeView:
    user_id: uuid.UUID
    name: str
    status: str
    note: str | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EventView:
    action: str
    note: str | None
    by: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class TaskView:
    id: uuid.UUID
    kind: str
    priority: str
    subject: str
    body: str | None
    due_on: date | None
    remind_on: date | None
    overdue: bool
    needs_acceptance: bool
    learner_id: uuid.UUID | None
    learner_name: str | None
    history: str | None
    group_label: str | None
    status: str
    created_by: uuid.UUID | None
    created_by_name: str | None
    created_at: datetime
    closed_at: datetime | None
    about_task_id: uuid.UUID | None
    template_id: uuid.UUID | None
    assignees: list[AssigneeView]
    my_status: str | None  # where I am with it, if it is allocated to me
    events: list[EventView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Reminder:
    task_id: uuid.UUID
    subject: str
    priority: str
    why: str  # "reminder", "due today", "overdue"
    on: date


@dataclass(frozen=True, slots=True)
class TaskIn:
    kind: str
    subject: str
    body: str | None = None
    priority: str = "normal"
    due_on: date | None = None
    remind_on: date | None = None
    needs_acceptance: bool = False
    assignee_ids: tuple[uuid.UUID, ...] = ()
    group: str | None = None
    learner_id: uuid.UUID | None = None
    history_keys: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TemplateIn:
    name: str
    kind: str
    subject: str
    body: str | None = None
    priority: str = "normal"
    needs_acceptance: bool = False
    assignee_ids: tuple[uuid.UUID, ...] = ()
    group: str | None = None
    learner_id: uuid.UUID | None = None
    due_in_days: int | None = None
    repeat_days: int | None = None
    start_on: date | None = None


@dataclass(frozen=True, slots=True)
class TemplateView:
    id: uuid.UUID
    name: str
    kind: str
    priority: str
    subject: str
    body: str | None
    needs_acceptance: bool
    learner_id: uuid.UUID | None
    learner_name: str | None
    assignees: list[str]
    assignee_ids: list[uuid.UUID]
    group: str | None
    due_in_days: int | None
    repeat_days: int | None
    next_on: date | None
    active: bool
    created_by_name: str | None


# --------------------------------------------------------------------------- helpers


def _text(value: str | None, what: str, low: int, high: int) -> str:
    t = " ".join((value or "").split()) if high <= 200 else (value or "").strip()
    if not low <= len(t) <= high:
        raise ValidationFailed(f"{what}: {low} to {high:,} characters")
    return t


def _optional(value: str | None, what: str, high: int) -> str | None:
    t = (value or "").strip()
    if len(t) > high:
        raise ValidationFailed(f"{what}: at most {high:,} characters")
    return t or None


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    from syntegra.iam import api as iam

    wanted = [i for i in ids if i]
    return await iam.user_names(session, current_context().tenant_id, wanted) if wanted else {}


async def _learner_names(session: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    from syntegra.learners.models import Learner
    from syntegra.mdm.models import Person

    wanted = [i for i in ids if i]
    if not wanted:
        return {}
    rows = await session.execute(
        select(Learner.id, Person.given_name, Person.family_name)
        .join(Person, Person.id == Learner.person_id)
        .where(Learner.id.in_(wanted))
        .execution_options(**BYPASS)
    )
    return {i: f"{g} {f}" for i, g, f in rows.all()}


def _event(t: DaybookTask, action: str, note: str | None = None) -> DaybookEvent:
    return DaybookEvent(
        tenant_id=t.tenant_id,
        task_id=t.id,
        action=action,
        note=(note or None) and note[:500],
        by_user=current_context().user_id,
    )


# --------------------------------------------------------------------------- staff and groups


async def _staff_roles(session: AsyncSession, scope_id: uuid.UUID) -> dict[uuid.UUID, set[str]]:
    """Active users with a live staff role exactly at this scope (a school's own staff)."""
    from syntegra.iam.models import AccessGrant, AppUser, Role

    ctx = current_context()
    d = today()
    rows = await session.execute(
        select(AccessGrant.user_id, Role.code)
        .join(Role, Role.id == AccessGrant.role_id)
        .join(AppUser, AppUser.id == AccessGrant.user_id)
        .where(
            AccessGrant.tenant_id == ctx.tenant_id,
            AccessGrant.scope_node_id == scope_id,
            AccessGrant.revoked_at.is_(None),
            AccessGrant.valid_from <= d,
            or_(AccessGrant.valid_to.is_(None), AccessGrant.valid_to >= d),
            AppUser.status == "active",
        )
    )
    out: dict[uuid.UUID, set[str]] = defaultdict(set)
    for uid, code in rows.all():
        if code not in NOT_STAFF:
            out[uid].add(code)
    return out


async def directory(session: AsyncSession, scope_id: uuid.UUID) -> list[StaffMember]:
    """The staff a task can be allocated to here."""
    roles = await _staff_roles(session, scope_id)
    names = await _names(session, set(roles))
    people = [StaffMember(u, names.get(u, "Unknown"), sorted(r)) for u, r in roles.items()]
    return sorted(people, key=lambda m: m.name.lower())


async def groups(session: AsyncSession, scope_id: uuid.UUID) -> list[Group]:
    roles = await _staff_roles(session, scope_id)
    return [Group(code, label, len(_members(roles, code))) for code, (label, _) in GROUPS.items()]


def _members(roles: dict[uuid.UUID, set[str]], code: str) -> set[uuid.UUID]:
    _label, wanted = GROUPS[code]
    return {u for u, r in roles.items() if wanted is None or r & wanted}


# --------------------------------------------------------------------------- learner history


async def learner_history(session: AsyncSession, learner_id: uuid.UUID) -> list[HistoryItem]:
    """What can be copied from a learner's record into a task: enrolments and moves, absences
    and late arrivals of the last four months, and absence requests. Newest first."""
    from syntegra.attendance.models import AbsenceRequest, LearnerMark, Register
    from syntegra.learners import api as lrn

    v = await lrn.get_learner(session, learner_id)
    items: list[HistoryItem] = []
    for e in v.history:
        where = f"{e.institution_name}, {e.class_name or e.year_name} ({e.session_name})"
        until = f" until {e.valid_to.isoformat()}" if e.valid_to else ""
        why = f": {e.exit_reason}" if e.exit_reason else ""
        items.append(
            HistoryItem(
                f"enrolment:{e.id}", e.valid_from, f"Enrolled at {where}{until}, {e.status}{why}"
            )
        )
    since = today() - timedelta(days=HISTORY_DAYS)
    marks = await session.execute(
        select(LearnerMark.id, LearnerMark.status, LearnerMark.reason, Register.on_date)
        .join(Register, Register.id == LearnerMark.register_id)
        .where(
            LearnerMark.learner_id == learner_id,
            LearnerMark.status.in_(("absent", "late", "excused")),
            Register.on_date >= since,
        )
    )
    for mid, status, reason, on in marks.all():
        label = {"absent": "Absent", "late": "Late", "excused": "Excused absence"}[status]
        items.append(
            HistoryItem(f"mark:{mid}", on, f"{label} on {on.isoformat()}" + _because(reason))
        )
    requests = await session.execute(
        select(AbsenceRequest).where(AbsenceRequest.learner_id == learner_id)
    )
    for r in requests.scalars():
        span = r.from_date.isoformat()
        if r.to_date != r.from_date:
            span += f" to {r.to_date.isoformat()}"
        items.append(
            HistoryItem(
                f"absence_request:{r.id}",
                r.from_date,
                f"Absence request ({r.category.replace('_', ' ')}) for {span}, {r.status}"
                + _because(r.note),
            )
        )
    return sorted(items, key=lambda i: (i.on, i.key), reverse=True)


def _because(reason: str | None) -> str:
    return f": {reason}" if reason else ""


async def _copy_history(
    session: AsyncSession, learner_id: uuid.UUID, keys: tuple[str, ...]
) -> str | None:
    if not keys:
        return None
    available = {i.key: i for i in await learner_history(session, learner_id)}
    missing = [k for k in keys if k not in available]
    if missing:
        raise ValidationFailed("some of the history chosen is not on the learner's record")
    chosen = sorted((available[k] for k in dict.fromkeys(keys)), key=lambda i: i.on)
    by = (await _names(session, {current_context().user_id})).get(
        current_context().user_id or uuid.UUID(int=0), "staff"
    )
    head = f"Copied from the learner's record on {today().isoformat()} by {by}:"
    return "\n".join([head, *(f"- {i.text}" for i in chosen)])


# --------------------------------------------------------------------------- reading


async def task_row(session: AsyncSession, task_id: uuid.UUID) -> DaybookTask:
    t = (
        await session.execute(
            select(DaybookTask).where(
                DaybookTask.id == task_id, DaybookTask.tenant_id == current_context().tenant_id
            )
        )
    ).scalar_one_or_none()
    if t is None:
        raise NotFound("task not found")
    return t


async def _assignees(
    session: AsyncSession, task_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[DaybookAssignee]]:
    out: dict[uuid.UUID, list[DaybookAssignee]] = defaultdict(list)
    if not task_ids:
        return out
    rows = await session.execute(
        select(DaybookAssignee)
        .where(DaybookAssignee.task_id.in_(task_ids))
        .order_by(DaybookAssignee.id)
    )
    for a in rows.scalars():
        out[a.task_id].append(a)
    return out


def _overdue(t: DaybookTask, on: date) -> bool:
    return t.status == "open" and t.due_on is not None and t.due_on < on


async def _views(
    session: AsyncSession, tasks: list[DaybookTask], *, events: bool = False
) -> list[TaskView]:
    me = current_context().user_id
    allocated = await _assignees(session, [t.id for t in tasks])
    trail: dict[uuid.UUID, list[DaybookEvent]] = defaultdict(list)
    if events and tasks:
        rows = await session.execute(
            select(DaybookEvent)
            .where(DaybookEvent.task_id.in_([t.id for t in tasks]))
            .order_by(DaybookEvent.at, DaybookEvent.id)
        )
        for e in rows.scalars():
            trail[e.task_id].append(e)
    people: set[uuid.UUID | None] = {t.created_by for t in tasks}
    for rows_ in allocated.values():
        people |= {a.user_id for a in rows_}
    for es in trail.values():
        people |= {e.by_user for e in es}
    names = await _names(session, people)
    learners = await _learner_names(session, {t.learner_id for t in tasks})
    on = today()
    out = []
    for t in tasks:
        mine = next((a for a in allocated[t.id] if a.user_id == me), None)
        out.append(
            TaskView(
                id=t.id,
                kind=t.kind,
                priority=t.priority,
                subject=t.subject,
                body=t.body,
                due_on=t.due_on,
                remind_on=t.remind_on,
                overdue=_overdue(t, on),
                needs_acceptance=t.needs_acceptance,
                learner_id=t.learner_id,
                learner_name=learners.get(t.learner_id) if t.learner_id else None,
                history=t.history,
                group_label=t.group_label,
                status=t.status,
                created_by=t.created_by,
                created_by_name=names.get(t.created_by) if t.created_by else None,
                created_at=t.created_at,
                closed_at=t.closed_at,
                about_task_id=t.about_task_id,
                template_id=t.template_id,
                assignees=[
                    AssigneeView(
                        a.user_id, names.get(a.user_id, "Unknown"), a.status, a.note, a.updated_at
                    )
                    for a in allocated[t.id]
                ],
                my_status=mine.status if mine else None,
                events=[
                    EventView(e.action, e.note, names.get(e.by_user) if e.by_user else None, e.at)
                    for e in trail[t.id]
                ],
            )
        )
    return out


def _order(v: TaskView) -> tuple[Any, ...]:
    return (
        not v.overdue,
        RANK[v.priority],
        v.due_on or date.max,
        v.created_at,
    )


async def _visible(session: AsyncSession, t: DaybookTask, may_supervise: bool) -> None:
    me = current_context().user_id
    if may_supervise or t.created_by == me:
        return
    mine = (
        await session.execute(
            select(DaybookAssignee.id).where(
                DaybookAssignee.task_id == t.id, DaybookAssignee.user_id == me
            )
        )
    ).scalar_one_or_none()
    if mine is None:
        raise NotFound("task not found")


async def get_task(session: AsyncSession, task_id: uuid.UUID, *, may_supervise: bool) -> TaskView:
    t = await task_row(session, task_id)
    await _visible(session, t, may_supervise)
    return (await _views(session, [t], events=True))[0]


async def my_tasks(session: AsyncSession) -> list[TaskView]:
    """Open tasks allocated to me that I have not finished: overdue first, then by priority."""
    ctx = current_context()
    rows = await session.execute(
        select(DaybookTask)
        .join(DaybookAssignee, DaybookAssignee.task_id == DaybookTask.id)
        .where(
            DaybookTask.tenant_id == ctx.tenant_id,
            DaybookTask.status == "open",
            DaybookAssignee.user_id == ctx.user_id,
            DaybookAssignee.status.in_(OPEN_FOR_ME),
        )
    )
    return sorted(await _views(session, list(rows.scalars().unique())), key=_order)


async def sent(session: AsyncSession, limit: int = 100) -> list[TaskView]:
    """Tasks I created for others, open ones first."""
    ctx = current_context()
    rows = await session.execute(
        select(DaybookTask)
        .where(
            DaybookTask.tenant_id == ctx.tenant_id,
            DaybookTask.created_by == ctx.user_id,
            DaybookTask.kind != "notification",
        )
        .order_by(DaybookTask.created_at.desc())
        .limit(limit)
    )
    views = await _views(session, list(rows.scalars()))
    return sorted(views, key=lambda v: (v.status != "open", *_order(v)))


async def school(session: AsyncSession, scope_id: uuid.UUID, limit: int = 300) -> list[TaskView]:
    """Every open task created at this scope (supervisors): who has what, and what is late."""
    ctx = current_context()
    rows = await session.execute(
        select(DaybookTask)
        .where(
            DaybookTask.tenant_id == ctx.tenant_id,
            DaybookTask.scope_node_id == scope_id,
            DaybookTask.status == "open",
            DaybookTask.kind != "notification",
        )
        .limit(limit)
    )
    return sorted(await _views(session, list(rows.scalars())), key=_order)


async def reminders(session: AsyncSession, on: date | None = None) -> list[Reminder]:
    """The yellow Reminder box: my open tasks whose reminder date has come, due today, or
    overdue."""
    d = on or today()
    out = []
    for v in await my_tasks(session):
        if v.due_on is not None and v.due_on < d:
            out.append(Reminder(v.id, v.subject, v.priority, "overdue", v.due_on))
        elif v.due_on == d:
            out.append(Reminder(v.id, v.subject, v.priority, "due today", d))
        elif v.remind_on is not None and v.remind_on <= d:
            out.append(Reminder(v.id, v.subject, v.priority, "reminder", v.remind_on))
    return out


# --------------------------------------------------------------------------- creating


async def _targets(
    session: AsyncSession, scope_id: uuid.UUID, ids: tuple[uuid.UUID, ...], group: str | None
) -> tuple[set[uuid.UUID], str | None]:
    roles = await _staff_roles(session, scope_id)
    unknown = set(ids) - set(roles)
    if unknown:
        raise ValidationFailed("a task is allocated only to staff here")
    chosen = set(ids)
    label = None
    if group:
        if group not in GROUPS:
            raise ValidationFailed(f"unknown group {group}")
        chosen |= _members(roles, group)
        label = GROUPS[group][0]
    return chosen, label


async def _tell(
    session: AsyncSession,
    users: Iterable[uuid.UUID | None],
    t: DaybookTask,
    title: str,
    body: str = "",
) -> None:
    from syntegra.notifications import api as ntf

    me = current_context().user_id
    wanted = {u for u in users if u and u != me}
    if wanted:
        await ntf.notify(
            session,
            wanted,
            category="announcement" if t.kind == "announcement" else "message",
            title=title,
            body=body[:500],
            link=f"/daybook?task={t.id}",
            source=("daybook_task", t.id),
        )


async def create_task(
    session: AsyncSession,
    scope_id: uuid.UUID,
    data: TaskIn,
    *,
    may_announce: bool = False,
    template_id: uuid.UUID | None = None,
) -> TaskView:
    ctx = current_context()
    assert ctx.user_id is not None
    if data.kind not in KINDS or data.kind == "notification":
        raise ValidationFailed("the type is learner, personal or announcement")
    if data.priority not in PRIORITIES:
        raise ValidationFailed("the priority is low, normal, high or urgent")
    subject = _text(data.subject, "the subject", 3, 200)
    body = _optional(data.body, "the details", 4000)
    d = today()
    if data.due_on is not None and data.due_on < d and template_id is None:
        raise ValidationFailed("the due date has passed")
    if data.remind_on is not None and data.due_on is not None and data.remind_on > data.due_on:
        raise ValidationFailed("the reminder comes after the due date")
    learner_id = data.learner_id
    history = None
    if data.kind == "learner":
        if learner_id is None:
            raise ValidationFailed("say which learner the task is about")
        history = await _copy_history(session, learner_id, data.history_keys)
    elif learner_id is not None or data.history_keys:
        raise ValidationFailed("only a learner task is about a learner")
    if data.kind == "personal":
        if set(data.assignee_ids) - {ctx.user_id} or data.group:
            raise ValidationFailed("a personal task is for yourself")
        users, label = {ctx.user_id}, None
    else:
        if data.kind == "announcement":
            if not may_announce:
                raise Forbidden(
                    "only the head or an administrator sends staff announcements",
                    next_action="Send it as a task to the people concerned instead.",
                )
            if data.needs_acceptance:
                raise ValidationFailed("an announcement is read, not accepted")
        users, label = await _targets(session, scope_id, data.assignee_ids, data.group)
        if not users:
            raise ValidationFailed("allocate the task to someone, or to a group")
    t = DaybookTask(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_id,
        kind=data.kind,
        priority=data.priority,
        subject=subject,
        body=body,
        due_on=data.due_on,
        remind_on=data.remind_on,
        needs_acceptance=data.needs_acceptance,
        learner_id=learner_id,
        history=history,
        group_label=label,
        template_id=template_id,
        created_by=ctx.user_id,
    )
    session.add(t)
    await session.flush()
    for uid in sorted(users):
        session.add(DaybookAssignee(tenant_id=ctx.tenant_id, task_id=t.id, user_id=uid))
    session.add(_event(t, "created", "from a template" if template_id else None))
    names = await _names(session, set(users))
    who = label or ", ".join(sorted(names.get(u, "Unknown") for u in users))
    session.add(_event(t, "allocated", f"to {who}"))
    await session.flush()
    sender = (await _names(session, {ctx.user_id})).get(ctx.user_id, "A colleague")
    verb = "Announcement" if t.kind == "announcement" else "New task"
    await _tell(session, users, t, f"{verb} from {sender}: {subject}", body or "")
    return (await _views(session, [t], events=True))[0]


# --------------------------------------------------------------------------- working on a task


async def _my_row(session: AsyncSession, t: DaybookTask) -> DaybookAssignee:
    me = current_context().user_id
    a = (
        await session.execute(
            select(DaybookAssignee).where(
                DaybookAssignee.task_id == t.id, DaybookAssignee.user_id == me
            )
        )
    ).scalar_one_or_none()
    if a is None:
        raise Forbidden("this task is not allocated to you")
    return a


def _must_be_open(t: DaybookTask) -> None:
    if t.status != "open":
        raise Conflict(f"this task is {t.status}")


async def _close_if_finished(session: AsyncSession, t: DaybookTask) -> None:
    rows = (await _assignees(session, [t.id]))[t.id]
    if rows and all(a.status in ("done", "declined") for a in rows):
        t.status, t.closed_at, t.closed_by = "done", utcnow(), current_context().user_id
        session.add(_event(t, "closed", "everyone has finished"))


async def _report_back(session: AsyncSession, t: DaybookTask, what: str, note: str | None) -> None:
    """Tell the sender, with a bell and a Daybook notification they tick off."""
    ctx = current_context()
    if t.created_by is None or t.created_by == ctx.user_id or t.kind == "notification":
        return
    me = (await _names(session, {ctx.user_id})).get(ctx.user_id or uuid.UUID(int=0), "A colleague")
    subject = f"{what.capitalize()} by {me}: {t.subject}"[:200]
    n = DaybookTask(
        tenant_id=t.tenant_id,
        scope_node_id=t.scope_node_id,
        kind="notification",
        priority=t.priority if what == "declined" else "normal",
        subject=subject,
        body=note,
        learner_id=t.learner_id,
        about_task_id=t.id,
        created_by=None,
    )
    session.add(n)
    await session.flush()
    session.add(DaybookAssignee(tenant_id=t.tenant_id, task_id=n.id, user_id=t.created_by))
    session.add(
        DaybookEvent(
            tenant_id=t.tenant_id,
            task_id=n.id,
            action="created",
            note=f"the Daybook, after the task was {what}",
            by_user=None,
        )
    )
    await _tell(session, {t.created_by}, n, subject, note or "")


async def accept(session: AsyncSession, task_id: uuid.UUID) -> TaskView:
    """Take on a task that asks to be accepted first (a visit, a request)."""
    t = await task_row(session, task_id)
    _must_be_open(t)
    a = await _my_row(session, t)
    if not t.needs_acceptance:
        raise Conflict("this task does not need accepting; complete it when it is done")
    if a.status != "new":
        raise Conflict(f"you have already {a.status} this task")
    a.status = "accepted"
    session.add(_event(t, "accepted"))
    await session.flush()
    if t.created_by and t.created_by != current_context().user_id:
        me = (await _names(session, {current_context().user_id})).get(
            current_context().user_id or uuid.UUID(int=0), "A colleague"
        )
        await _tell(session, {t.created_by}, t, f"Accepted by {me}: {t.subject}")
    return (await _views(session, [t], events=True))[0]


async def decline(session: AsyncSession, task_id: uuid.UUID, reason: str) -> TaskView:
    t = await task_row(session, task_id)
    _must_be_open(t)
    a = await _my_row(session, t)
    if t.kind in ("personal", "announcement", "notification"):
        raise Conflict(f"a {t.kind} task is not declined")
    if a.status not in OPEN_FOR_ME:
        raise Conflict(f"you have already {a.status} this task")
    why = _text(reason, "the reason", 5, 500)
    a.status, a.note = "declined", why
    session.add(_event(t, "declined", why))
    await session.flush()
    await _close_if_finished(session, t)
    await _report_back(session, t, "declined", why)
    await session.flush()
    return (await _views(session, [t], events=True))[0]


async def complete(session: AsyncSession, task_id: uuid.UUID, note: str | None) -> TaskView:
    """Mark my part done (an announcement: read; a notification: seen)."""
    t = await task_row(session, task_id)
    _must_be_open(t)
    a = await _my_row(session, t)
    if a.status not in OPEN_FOR_ME:
        raise Conflict(f"you have already {a.status} this task")
    if t.needs_acceptance and a.status != "accepted":
        raise Conflict("accept the task first, then complete it when it is done")
    text = _optional(note, "the note", 500)
    a.status, a.note = "done", text
    action = {"announcement": "read", "notification": "seen"}.get(t.kind, "completed")
    session.add(_event(t, action, text))
    await session.flush()
    await _close_if_finished(session, t)
    if action == "completed":
        await _report_back(session, t, "completed", text)
    await session.flush()
    return (await _views(session, [t], events=True))[0]


async def add_note(
    session: AsyncSession, task_id: uuid.UUID, note: str, *, may_supervise: bool
) -> TaskView:
    """Add to the audit trail: progress, a question, an answer."""
    t = await task_row(session, task_id)
    await _visible(session, t, may_supervise)
    if t.kind == "notification":
        raise Conflict("a notification takes no notes")
    text = _text(note, "the note", 2, 500)
    session.add(_event(t, "note", text))
    await session.flush()
    others = {a.user_id for a in (await _assignees(session, [t.id]))[t.id]} | {t.created_by}
    if t.kind != "announcement":
        await _tell(session, others, t, f"Note on: {t.subject}", text)
    return (await _views(session, [t], events=True))[0]


def _may_manage(t: DaybookTask, may_supervise: bool) -> None:
    if not (may_supervise or t.created_by == current_context().user_id):
        raise Forbidden("only whoever created the task, or a supervisor, changes who has it")


async def allocate(
    session: AsyncSession,
    task_id: uuid.UUID,
    user_ids: tuple[uuid.UUID, ...],
    group: str | None,
    *,
    may_supervise: bool,
) -> TaskView:
    """Allocate an open task to more people."""
    t = await task_row(session, task_id)
    _must_be_open(t)
    _may_manage(t, may_supervise)
    if t.kind in ("personal", "notification"):
        raise Conflict(f"a {t.kind} task stays with its owner")
    users, label = await _targets(session, t.scope_node_id, user_ids, group)
    have = {a.user_id for a in (await _assignees(session, [t.id]))[t.id]}
    new = users - have
    if not new:
        raise ValidationFailed("they already have this task")
    for uid in sorted(new):
        session.add(DaybookAssignee(tenant_id=t.tenant_id, task_id=t.id, user_id=uid))
    names = await _names(session, new)
    session.add(_event(t, "allocated", "to " + (label or ", ".join(sorted(names.values())))))
    await session.flush()
    await _tell(session, new, t, f"Task allocated to you: {t.subject}", t.body or "")
    return (await _views(session, [t], events=True))[0]


async def cancel(
    session: AsyncSession, task_id: uuid.UUID, reason: str, *, may_supervise: bool
) -> TaskView:
    t = await task_row(session, task_id)
    _must_be_open(t)
    if t.kind == "notification":
        raise Conflict("a notification is ticked off, not cancelled")
    _may_manage(t, may_supervise)
    why = _text(reason, "the reason", 5, 500)
    t.status, t.closed_at, t.closed_by = "cancelled", utcnow(), current_context().user_id
    session.add(_event(t, "cancelled", why))
    await session.flush()
    pending = {
        a.user_id for a in (await _assignees(session, [t.id]))[t.id] if a.status in OPEN_FOR_ME
    }
    await _tell(session, pending, t, f"Task cancelled: {t.subject}", why)
    return (await _views(session, [t], events=True))[0]


# --------------------------------------------------------------------------- templates


async def _template_row(session: AsyncSession, template_id: uuid.UUID) -> DaybookTemplate:
    t = (
        await session.execute(
            select(DaybookTemplate).where(
                DaybookTemplate.id == template_id,
                DaybookTemplate.tenant_id == current_context().tenant_id,
            )
        )
    ).scalar_one_or_none()
    if t is None:
        raise NotFound("template not found")
    return t


async def _tviews(session: AsyncSession, rows: list[DaybookTemplate]) -> list[TemplateView]:
    ids: dict[uuid.UUID, list[uuid.UUID]] = {
        r.id: [uuid.UUID(x) for x in json.loads(r.assignees)] for r in rows
    }
    people: set[uuid.UUID | None] = {r.created_by for r in rows}
    for v in ids.values():
        people |= set(v)
    names = await _names(session, people)
    learners = await _learner_names(session, {r.learner_id for r in rows})
    return [
        TemplateView(
            id=r.id,
            name=r.name,
            kind=r.kind,
            priority=r.priority,
            subject=r.subject,
            body=r.body,
            needs_acceptance=r.needs_acceptance,
            learner_id=r.learner_id,
            learner_name=learners.get(r.learner_id) if r.learner_id else None,
            assignees=sorted(names.get(u, "Unknown") for u in ids[r.id]),
            assignee_ids=ids[r.id],
            group=r.group_code,
            due_in_days=r.due_in_days,
            repeat_days=r.repeat_days,
            next_on=r.next_on,
            active=r.active,
            created_by_name=names.get(r.created_by) if r.created_by else None,
        )
        for r in rows
    ]


async def save_template(
    session: AsyncSession, scope_id: uuid.UUID, data: TemplateIn, *, may_announce: bool
) -> TemplateView:
    """Keep a task for reuse. It is checked as a task would be, so it can always be used."""
    ctx = current_context()
    name = _text(data.name, "the template's name", 3, 120)
    if data.repeat_days is not None and not 1 <= data.repeat_days <= 366:
        raise ValidationFailed("repeat every 1 to 366 days")
    if data.due_in_days is not None and not 0 <= data.due_in_days <= 366:
        raise ValidationFailed("due within 0 to 366 days")
    if data.repeat_days is not None and data.start_on is None:
        raise ValidationFailed("say when the first repeat is issued")
    if data.start_on is not None and data.start_on < today():
        raise ValidationFailed("the first repeat cannot be in the past")
    probe = TaskIn(
        kind=data.kind,
        subject=data.subject,
        body=data.body,
        priority=data.priority,
        needs_acceptance=data.needs_acceptance,
        assignee_ids=data.assignee_ids,
        group=data.group,
        learner_id=data.learner_id,
    )
    await _check(session, scope_id, probe, may_announce=may_announce)
    row = DaybookTemplate(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_id,
        name=name,
        kind=data.kind,
        priority=data.priority,
        subject=_text(data.subject, "the subject", 3, 200),
        body=_optional(data.body, "the details", 4000),
        needs_acceptance=data.needs_acceptance,
        learner_id=data.learner_id,
        assignees=json.dumps(sorted(str(u) for u in data.assignee_ids)),
        group_code=data.group,
        due_in_days=data.due_in_days,
        repeat_days=data.repeat_days,
        next_on=data.start_on if data.repeat_days else None,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    return (await _tviews(session, [row]))[0]


async def _check(
    session: AsyncSession, scope_id: uuid.UUID, data: TaskIn, *, may_announce: bool
) -> None:
    """Validate a task without creating it (a savepoint, rolled back)."""
    try:
        async with session.begin_nested():
            await create_task(session, scope_id, data, may_announce=may_announce)
            raise _Probe
    except _Probe:
        pass


class _Probe(Exception):
    """Unwinds the savepoint of a trial run."""


async def templates(
    session: AsyncSession, scope_id: uuid.UUID, *, may_supervise: bool
) -> list[TemplateView]:
    ctx = current_context()
    stmt = select(DaybookTemplate).where(
        DaybookTemplate.tenant_id == ctx.tenant_id, DaybookTemplate.scope_node_id == scope_id
    )
    if not may_supervise:
        stmt = stmt.where(DaybookTemplate.created_by == ctx.user_id)
    rows = (await session.execute(stmt.order_by(DaybookTemplate.name))).scalars()
    return await _tviews(session, list(rows))


def _template_task(t: DaybookTemplate, on: date) -> TaskIn:
    return TaskIn(
        kind=t.kind,
        subject=t.subject,
        body=t.body,
        priority=t.priority,
        due_on=on + timedelta(days=t.due_in_days) if t.due_in_days is not None else None,
        needs_acceptance=t.needs_acceptance,
        assignee_ids=tuple(uuid.UUID(x) for x in json.loads(t.assignees)),
        group=t.group_code,
        learner_id=t.learner_id,
    )


def _may_use(t: DaybookTemplate, may_supervise: bool) -> None:
    if not (may_supervise or t.created_by == current_context().user_id):
        raise NotFound("template not found")


async def use_template(
    session: AsyncSession,
    template_id: uuid.UUID,
    *,
    may_supervise: bool,
    may_announce: bool,
) -> TaskView:
    """Issue a task from a template now. A repeating template keeps its schedule."""
    t = await _template_row(session, template_id)
    _may_use(t, may_supervise)
    if not t.active:
        raise Conflict("this template has been stopped")
    return await create_task(
        session,
        t.scope_node_id,
        _template_task(t, today()),
        may_announce=may_announce,
        template_id=t.id,
    )


async def stop_template(
    session: AsyncSession, template_id: uuid.UUID, *, may_supervise: bool
) -> TemplateView:
    t = await _template_row(session, template_id)
    _may_use(t, may_supervise)
    if not t.active:
        raise Conflict("this template has already been stopped")
    t.active, t.next_on = False, None
    await session.flush()
    return (await _tviews(session, [t]))[0]


async def issue_due(
    sessionmaker: async_sessionmaker[AsyncSession], on: date | None = None, batch: int = 100
) -> dict[str, int]:
    """Issue the repeating templates that are due (the Daybook worker). Each is issued as its
    author, as if they had used it by hand. A template whose people have all left, or whose
    author may no longer send it, is stopped and its author told."""
    d = on or today()
    out = {"issued": 0, "stopped": 0}
    async with sessionmaker() as session:
        due = (
            await session.execute(
                select(
                    DaybookTemplate.id,
                    DaybookTemplate.tenant_id,
                    DaybookTemplate.scope_node_id,
                    DaybookTemplate.created_by,
                )
                .where(DaybookTemplate.active.is_(True), DaybookTemplate.next_on <= d)
                .order_by(DaybookTemplate.next_on, DaybookTemplate.id)
                .limit(batch)
                .execution_options(**BYPASS)
            )
        ).all()
    for tid, tenant_id, scope_id, author in due:
        ctx = RequestContext(
            tenant_id=tenant_id, scope_node_id=scope_id, user_id=author, purpose="daybook repeat"
        )
        with use_context(ctx):
            async with sessionmaker() as session, session.begin():
                t = await _template_row(session, tid)
                if not t.active or t.next_on is None or t.next_on > d:  # pragma: no cover
                    continue  # changed by someone else since it was listed (a race)
                announce = await _author_may_announce(session, t)
                try:
                    async with session.begin_nested():
                        await create_task(
                            session,
                            t.scope_node_id,
                            _template_task(t, d),
                            may_announce=announce,
                            template_id=t.id,
                        )
                except (ValidationFailed, Forbidden) as e:
                    t.active, t.next_on = False, None
                    out["stopped"] += 1
                    await _tell_author(session, t, str(e))
                    continue
                assert t.repeat_days is not None
                nxt = t.next_on
                while nxt <= d:
                    nxt += timedelta(days=t.repeat_days)
                t.next_on = nxt
                out["issued"] += 1
    return out


async def _author_may_announce(session: AsyncSession, t: DaybookTemplate) -> bool:
    from syntegra.iam import api as iam

    if t.kind != "announcement":
        return False
    return t.created_by in await iam.users_with(session, "daybook:announce", t.scope_node_id)


async def _tell_author(session: AsyncSession, t: DaybookTemplate, why: str) -> None:
    from syntegra.notifications import api as ntf

    await ntf.notify(
        session,
        [u for u in (t.created_by,) if u],
        category="system",
        title=f"Repeating task stopped: {t.name}",
        body=f"It could not be issued: {why}. Change it and start it again.",
        link="/daybook?tab=templates",
        source=("daybook_template", t.id),
    )
