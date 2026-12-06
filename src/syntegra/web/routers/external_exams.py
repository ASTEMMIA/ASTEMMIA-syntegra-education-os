"""External examinations: series, candidate entries and results (ADR-036)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from syntegra.assessment import external as ext
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump, may_view_learner, require_any
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["external examinations"])
MANAGE = "exam_entry:manage"


async def _view(uow: UowDep) -> None:
    await require_any(uow, MANAGE, "results:approve")


@router.get(
    "/institutions/{institution_id}/exam-options",
    summary="Examinations an institution can hold a series for",
)
async def exam_options(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _view(uow)
    return JSONResponse(dump(await ext.options(uow.session, institution_id)))


class SeriesBody(Model):
    institution_id: uuid.UUID
    body_code: str = Field(min_length=2, max_length=24)
    exam_code: str = Field(min_length=2, max_length=24)
    year: int = Field(ge=2000, le=2100)
    sitting: str = Field(min_length=2, max_length=40)
    entries_close: date | None = None
    note: str | None = Field(default=None, max_length=255)


@router.post("/exam-series", status_code=201, summary="Open an examination series")
async def create_series(body: SeriesBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    v = await ext.create_series(
        uow.session,
        ext.SeriesIn(
            body.institution_id,
            body.body_code,
            body.exam_code,
            body.year,
            body.sitting,
            body.entries_close,
            body.note,
        ),
    )
    return JSONResponse(dump(v), status_code=201)


@router.get("/exam-series", summary="Examination series")
async def list_series(
    uow: UowDep, institution_id: uuid.UUID | None = None, year: int | None = None
) -> JSONResponse:
    await _view(uow)
    return JSONResponse(
        dump(await ext.list_series(uow.session, institution_id=institution_id, year=year))
    )


@router.get("/exam-series/{series_id}", summary="A series with its candidates and results")
async def get_series(series_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _view(uow)
    return JSONResponse(dump(await ext.get_series(uow.session, series_id)))


class SubjectBody(Model):
    code: str | None = Field(default=None, max_length=16)
    name: str | None = Field(default=None, max_length=120)
    untaught_reason: str | None = Field(default=None, max_length=200)  # the head only (ADR-037)


class EntryBody(Model):
    learner_id: uuid.UUID
    subjects: list[SubjectBody] = Field(min_length=1, max_length=20)
    candidate_number: str | None = Field(default=None, max_length=60)


@router.put(
    "/exam-series/{series_id}/entries",
    summary="Enter a candidate, or change their subjects, while entries are open",
)
async def enter_candidate(series_id: uuid.UUID, body: EntryBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    override = False
    if any(x.untaught_reason for x in body.subjects):
        await uow.require("curriculum:oversee")
        override = True
    v = await ext.enter_candidate(
        uow.session,
        series_id,
        body.learner_id,
        [ext.SubjectIn(x.code, x.name, x.untaught_reason) for x in body.subjects],
        candidate_number=body.candidate_number,
        may_override=override,
    )
    return JSONResponse(dump(v))


@router.post("/exam-entries/{entry_id}/withdraw", summary="Withdraw a candidate")
async def withdraw(entry_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse(dump(await ext.withdraw_entry(uow.session, entry_id)))


@router.post("/exam-series/{series_id}/close", summary="Close the entries")
async def close_entries(series_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse(dump(await ext.close_entries(uow.session, series_id)))


@router.get(
    "/exam-series/{series_id}/entries.csv",
    response_class=PlainTextResponse,
    summary="The entry list for the examination body",
)
async def entries_csv(series_id: uuid.UUID, uow: UowDep) -> PlainTextResponse:
    await _view(uow)
    return PlainTextResponse(
        await ext.entries_csv(uow.session, series_id),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="entries.csv"'},
    )


@router.get(
    "/exam-results/template",
    response_class=PlainTextResponse,
    summary="The layout of a results file",
)
async def results_template() -> PlainTextResponse:
    return PlainTextResponse(ext.results_template(), media_type="text/csv")


class ResultsBody(Model):
    csv: str = Field(min_length=1, max_length=5_000_000)


@router.post("/exam-series/{series_id}/results", summary="Import the body's results file")
async def import_results(series_id: uuid.UUID, body: ResultsBody, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    return JSONResponse(dump(await ext.import_results(uow.session, series_id, body.csv)))


@router.post(
    "/exam-series/{series_id}/fetch-results",
    summary="Fetch results from the body's exchange, where one is connected",
)
async def fetch_results(series_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    await uow.require(MANAGE)
    v = await ext.fetch_results(uow.session, request.app.state.exam_exchange, series_id)
    return JSONResponse(dump(v))


@router.get(
    "/learners/{learner_id}/external-exams",
    summary="A learner's external examinations and released results",
)
async def learner_exams(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await may_view_learner(uow, learner_id)
    return JSONResponse(dump(await ext.learner_results(uow.session, learner_id)))
