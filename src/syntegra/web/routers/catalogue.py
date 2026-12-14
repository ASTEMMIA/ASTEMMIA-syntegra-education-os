"""The curriculum catalogue (ADR-059): frameworks from early childhood to university and the
military institutions, their sources and licences, topic templates, and loading topics."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.academic import api as acad
from syntegra.academic import catalogue as cat
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump, require_any
from syntegra.web.routers.curriculum import VIEW
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["curriculum catalogue"])
READ = (*VIEW, "class:manage")


@router.get("/curriculum-catalogue", summary="Every curriculum framework, Creche to doctorate")
async def frameworks(uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse({"items": [f.summary() for f in cat.catalogue().frameworks.values()]})


@router.get(
    "/curriculum-catalogue/coverage",
    summary="Each year, the frameworks that cover it, and whether their content can be loaded",
)
async def coverage(uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse(cat.coverage())


@router.get("/curriculum-catalogue/sources", summary="The source register, with licences")
async def sources(uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse({"items": dump(list(cat.catalogue().sources.values()))})


@router.get("/curriculum-catalogue/{framework_id}", summary="A framework's subjects")
async def framework(framework_id: str, uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    f = cat.framework(framework_id)
    return JSONResponse(
        f.summary() | {"groups": list(f.groups), "institutions": list(f.institutions)}
    )


@router.get("/curriculum-catalogue/{framework_id}/programmes", summary="Find programmes")
async def programmes(
    framework_id: str, uow: UowDep, q: str = Query(default="", max_length=100)
) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse({"items": cat.find_programmes(framework_id, q)})


@router.get(
    "/curriculum-catalogue/{framework_id}/programmes/{code}",
    summary="A programme's course structure",
)
async def programme(framework_id: str, code: str, uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse(cat.programme(framework_id, code))


@router.get(
    "/curriculum-catalogue/{framework_id}/template",
    summary="A CSV to fill in with topics, one row per subject or course and year",
)
async def template(
    framework_id: str,
    uow: UowDep,
    years: str = Query(default="", max_length=200),
    programme: str | None = Query(default=None, max_length=60),
) -> Response:
    await require_any(uow, *READ)
    wanted = [y.strip().upper() for y in years.split(",") if y.strip()] or None
    text = cat.topic_template(framework_id, years=wanted, programme_code=programme)
    name = f"{framework_id}{'-' + programme if programme else ''}-topics.csv"
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="{name}"'},
    )


@router.get("/curriculum-loads", summary="What content has been loaded, and from where")
async def loads(uow: UowDep) -> JSONResponse:
    await require_any(uow, *READ)
    return JSONResponse(
        {
            "versions": await cat.loaded(uow.session),
            "loads": dump(await cat.loads(uow.session)),
        }
    )


@router.post(
    "/curricula/{version_id}/topic-loads",
    status_code=201,
    summary="Load topics from a filled-in template (all or nothing)",
)
async def load_topics(
    version_id: uuid.UUID,
    uow: UowDep,
    file: Annotated[UploadFile, File()],
    source_id: Annotated[str, Form(min_length=3, max_length=60)],
    permission_ref: Annotated[str | None, Form(max_length=200)] = None,
) -> JSONResponse:
    v = await acad._version(uow.session, version_id)
    await uow.require("scheme:manage", v.scope_node_id)
    data = await file.read(cat.MAX_FILE + 1)
    out = await cat.import_topics(
        uow.session,
        version_id,
        source_id=source_id,
        data=data,
        file_name=file.filename or "topics.csv",
        permission_ref=permission_ref,
    )
    return JSONResponse(dump(out), status_code=201)


class ProgrammeBody(Model):
    framework: str = Field(min_length=3, max_length=60)
    programme: str = Field(min_length=3, max_length=60)


@router.post(
    "/institutions/{institution_id}/catalogue-programmes",
    status_code=201,
    summary="Add a catalogue programme's courses to a university",
)
async def add_programme(
    institution_id: uuid.UUID, body: ProgrammeBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"i": str(institution_id)} | body.model_dump()
    )
    if replayed:
        return replayed
    await uow.require("class:manage")
    out = await cat.add_programme(uow.session, institution_id, body.framework, body.programme)
    return remember(uow, key, digest, 201, out)
