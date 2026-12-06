"""The Daybook: school task management (ADR-038)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import Field

from syntegra.core.errors import Forbidden, NotFound
from syntegra.daybook import api as db
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["daybook"])

Kind = Literal["learner", "personal", "announcement"]
Priority = Literal["low", "normal", "high", "urgent"]
GroupCode = Literal["all_staff", "teachers", "leadership"]


async def _can(uow: UowDep, permission: str, scope_id: uuid.UUID | None = None) -> bool:
    try:
        await uow.require(permission, scope_id)
    except Forbidden:
        return False
    return True


async def _may_see_learner(uow: UowDep, learner_id: uuid.UUID) -> None:
    """Learner tasks follow the learner record's own rule: a teacher sees their classes only."""
    from syntegra.learners import api as lrn
    from syntegra.web.routers.learners import _my_class_ids

    d = await uow.require("learner:view")
    v = await lrn.get_learner(uow.session, learner_id)
    if d.condition == "own_classes_only":
        mine = await _my_class_ids(uow)
        if not (v.current and v.current.class_id in mine):
            raise NotFound("learner not found in your classes")


async def _supervisor(uow: UowDep, task_id: uuid.UUID) -> bool:
    t = await db.task_row(uow.session, task_id)
    return await _can(uow, "daybook:supervise", t.scope_node_id)


@router.get("/daybook", summary="My Daybook: tasks for me, tasks I sent, or the school's")
async def daybook(
    uow: UowDep, view: Literal["mine", "sent", "school"] = "mine", on: date | None = None
) -> JSONResponse:
    await uow.require("daybook:use")
    if view == "school":
        await uow.require("daybook:supervise")
        items = await db.school(uow.session, uow.ctx.scope_node_id)
    elif view == "sent":
        items = await db.sent(uow.session)
    else:
        items = await db.my_tasks(uow.session)
    return JSONResponse(
        {
            "items": dump(items),
            "reminders": dump(await db.reminders(uow.session, on)),
            "may_announce": await _can(uow, "daybook:announce"),
            "may_supervise": await _can(uow, "daybook:supervise"),
        }
    )


@router.get("/daybook/staff", summary="The staff and groups a task can be allocated to")
async def staff(uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    scope = uow.ctx.scope_node_id
    return JSONResponse(
        {
            "items": dump(await db.directory(uow.session, scope)),
            "groups": dump(await db.groups(uow.session, scope)),
        }
    )


@router.get("/daybook/learners", summary="Find a learner to write a task about")
async def find_learner(uow: UowDep, q: str = Query(min_length=2, max_length=60)) -> JSONResponse:
    """By name, LRN or admission number; a teacher finds the learners of their own classes."""
    from syntegra.learners import api as lrn
    from syntegra.web.routers.learners import _my_class_ids

    await uow.require("daybook:use")
    d = await uow.require("learner:view")
    text = " ".join(q.split()).lower()
    found: list[dict[str, object]] = []
    if d.condition == "own_classes_only":
        for class_id in sorted(await _my_class_ids(uow)):
            for m in await lrn.class_list(uow.session, class_id):
                name = f"{m.first_name} {m.surname}"
                if text in f"{name} {m.learner_number} {m.admission_number or ''}".lower():
                    found.append(
                        {"learner_id": m.learner_id, "name": name, "number": m.learner_number}
                    )
    else:
        for e in await lrn.find_learners(uow.session, text, limit=20):
            label = f"{e.learner_name} ({e.class_name or e.year_name})"
            found.append({"learner_id": e.learner_id, "name": label, "number": e.learner_number})
    return JSONResponse({"items": dump(found[:20])})


@router.get(
    "/learners/{learner_id}/daybook-history",
    summary="What can be copied from a learner's record into a task",
)
async def history(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    await _may_see_learner(uow, learner_id)
    return JSONResponse({"items": dump(await db.learner_history(uow.session, learner_id))})


class TaskBody(Model):
    kind: Kind
    subject: str = Field(min_length=3, max_length=200)
    body: str | None = Field(default=None, max_length=4000)
    priority: Priority = "normal"
    due_on: date | None = None
    remind_on: date | None = None
    needs_acceptance: bool = False
    assignee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    group: GroupCode | None = None
    learner_id: uuid.UUID | None = None
    history_keys: list[str] = Field(default_factory=list, max_length=100)


@router.post("/daybook/tasks", summary="Create and allocate a task", status_code=201)
async def create(body: TaskBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    if body.learner_id:
        await _may_see_learner(uow, body.learner_id)
    v = await db.create_task(
        uow.session,
        uow.ctx.scope_node_id,
        db.TaskIn(
            **body.model_dump(exclude={"assignee_ids", "history_keys"}),
            assignee_ids=tuple(body.assignee_ids),
            history_keys=tuple(body.history_keys),
        ),
        may_announce=await _can(uow, "daybook:announce"),
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/daybook/tasks/{task_id}", summary="A task, who has it, and its audit trail")
async def get(task_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    v = await db.get_task(uow.session, task_id, may_supervise=await _supervisor(uow, task_id))
    return JSONResponse(dump(v))


@router.post("/daybook/tasks/{task_id}/accept", summary="Accept a task (a visit, a request)")
async def accept(task_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    return JSONResponse(dump(await db.accept(uow.session, task_id)))


class ReasonBody(Model):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/daybook/tasks/{task_id}/decline", summary="Decline a task, saying why")
async def decline(task_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    return JSONResponse(dump(await db.decline(uow.session, task_id, body.reason)))


class NoteBody(Model):
    note: str | None = Field(default=None, max_length=500)


@router.post("/daybook/tasks/{task_id}/complete", summary="Complete my part (or mark read)")
async def complete(task_id: uuid.UUID, body: NoteBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    return JSONResponse(dump(await db.complete(uow.session, task_id, body.note)))


class AddNoteBody(Model):
    note: str = Field(min_length=2, max_length=500)


@router.post("/daybook/tasks/{task_id}/notes", summary="Add a note to the audit trail")
async def note(task_id: uuid.UUID, body: AddNoteBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    sup = await _supervisor(uow, task_id)
    return JSONResponse(dump(await db.add_note(uow.session, task_id, body.note, may_supervise=sup)))


class AllocateBody(Model):
    assignee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    group: GroupCode | None = None


@router.post("/daybook/tasks/{task_id}/allocate", summary="Allocate a task to more people")
async def allocate(task_id: uuid.UUID, body: AllocateBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    sup = await _supervisor(uow, task_id)
    v = await db.allocate(
        uow.session, task_id, tuple(body.assignee_ids), body.group, may_supervise=sup
    )
    return JSONResponse(dump(v))


@router.post("/daybook/tasks/{task_id}/cancel", summary="Cancel a task, saying why")
async def cancel(task_id: uuid.UUID, body: ReasonBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    sup = await _supervisor(uow, task_id)
    return JSONResponse(dump(await db.cancel(uow.session, task_id, body.reason, may_supervise=sup)))


# --------------------------------------------------------------------------- templates


@router.get("/daybook/templates", summary="Templates: mine, or every one here for supervisors")
async def templates(uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    sup = await _can(uow, "daybook:supervise")
    items = await db.templates(uow.session, uow.ctx.scope_node_id, may_supervise=sup)
    return JSONResponse({"items": dump(items)})


class TemplateBody(Model):
    name: str = Field(min_length=3, max_length=120)
    kind: Kind
    subject: str = Field(min_length=3, max_length=200)
    body: str | None = Field(default=None, max_length=4000)
    priority: Priority = "normal"
    needs_acceptance: bool = False
    assignee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    group: GroupCode | None = None
    learner_id: uuid.UUID | None = None
    due_in_days: int | None = Field(default=None, ge=0, le=366)
    repeat_days: int | None = Field(default=None, ge=1, le=366)
    start_on: date | None = None


@router.post("/daybook/templates", summary="Keep a task as a template", status_code=201)
async def save_template(body: TemplateBody, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    if body.learner_id:
        await _may_see_learner(uow, body.learner_id)
    v = await db.save_template(
        uow.session,
        uow.ctx.scope_node_id,
        db.TemplateIn(
            **body.model_dump(exclude={"assignee_ids"}), assignee_ids=tuple(body.assignee_ids)
        ),
        may_announce=await _can(uow, "daybook:announce"),
    )
    return JSONResponse(dump(v), status_code=201)


@router.post(
    "/daybook/templates/{template_id}/use", summary="Issue a task from a template", status_code=201
)
async def use_template(template_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    v = await db.use_template(
        uow.session,
        template_id,
        may_supervise=await _can(uow, "daybook:supervise"),
        may_announce=await _can(uow, "daybook:announce"),
    )
    return JSONResponse(dump(v), status_code=201)


@router.post("/daybook/templates/{template_id}/stop", summary="Stop a template and its repeats")
async def stop_template(template_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require("daybook:use")
    sup = await _can(uow, "daybook:supervise")
    return JSONResponse(dump(await db.stop_template(uow.session, template_id, may_supervise=sup)))
