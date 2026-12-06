"""The learner portal and transfer records (ADR-039)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from syntegra.academic import api as acad
from syntegra.attendance import api as att
from syntegra.core.errors import NotFound
from syntegra.learners import api as lrn
from syntegra.learners import record
from syntegra.portal import api as portal
from syntegra.portal import learner360
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import (
    dump,
    is_parent_only,
    is_student_only,
    may_view_learner,
    my_learner_id,
)

router = APIRouter(prefix="/v1", tags=["portal"])


async def _may_see(uow: UowDep, learner_id: uuid.UUID) -> None:
    """The learner rule, and the learner within the caller's scope: transfer records are kept
    outside the scoped tables, so the scope is checked here."""
    await may_view_learner(uow, learner_id)
    await lrn.get_learner(uow.session, learner_id)


@router.get("/me/learning", summary="A student's own learning: attendance, subjects, results")
async def my_learning(uow: UowDep) -> JSONResponse:
    learner_id = await my_learner_id(uow)
    if learner_id is None:
        raise NotFound("no learner record is linked to your account")
    return JSONResponse(
        dump(await portal.my_learning(uow.session, learner_id, att.local_now().date()))
    )


@router.get("/me/record", summary="A student's own Learner 360 record, and how it was found")
async def my_record(uow: UowDep) -> JSONResponse:
    link = await learner360.find_my_record(uow.session, uow.principal.user_id)
    rec = None
    if link.learner_id is not None:
        rec = await learner360.learner_record(
            uow.session, link.learner_id, "learner", att.local_now().date()
        )
    return JSONResponse(dump({"link": link, "record": rec}))


@router.get(
    "/learners/{learner_id}/record", summary="Learner 360: the whole record, as you may see it"
)
async def learner_record(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    if await is_parent_only(uow):
        viewer = "parent"
    elif await is_student_only(uow):
        viewer = "learner"
    else:
        viewer = "staff"
    return JSONResponse(
        dump(
            await learner360.learner_record(uow.session, learner_id, viewer, att.local_now().date())
        )
    )


@router.get("/learners/{learner_id}/lesson-notes", summary="Lessons published this term")
async def lessons(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    return JSONResponse(dump(await portal.lessons(uow.session, learner_id, att.local_now().date())))


@router.get("/learners/{learner_id}/transfer-records", summary="The learner's transfer records")
async def transfer_records(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _may_see(uow, learner_id)
    return JSONResponse({"items": dump(await record.records_for(uow.session, learner_id))})


@router.get(
    "/transfers/{transfer_id}/record", summary="The record sealed when a transfer was accepted"
)
async def transfer_record(transfer_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    """Whoever may see the learner now, or the sending school's registrar afterwards."""
    r = await record.record_of_transfer(uow.session, transfer_id)
    try:
        await _may_see(uow, r.learner_id)
    except NotFound:
        await uow.require("learner:register")
        await acad.institution(uow.session, r.from_institution_id)  # the sending school's own
    return JSONResponse(dump(r))
