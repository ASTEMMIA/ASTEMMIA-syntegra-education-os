"""School set-up and integrations (ADR-068): custom fields and values, the school's terminology,
saved lists, the user's language, read-only API keys, and the integration API those keys use."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound
from syntegra.hr import api as hr
from syntegra.iam.domain import Decision
from syntegra.institutions import api as institutions
from syntegra.integrations import api as integ
from syntegra.integrations.models import SCOPES
from syntegra.learners import api as lrn
from syntegra.schoolsetup import api as setup
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.ratelimit import limit
from syntegra.web.routers.auth import NO_STORE
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["school set-up"])
integration = APIRouter(prefix="/v1/integration", tags=["integration API (API keys)"])

LOCALES = ("en", "ha", "yo", "ig", "fr")
# Who sees and changes custom values, by kind of record. Sensitive fields: the office and head.
# The head (school_setup:manage) keeps the school's own fields on its staff records too.
VIEW = {
    "learner": ("learner:view", "learner:register"),
    "staff": ("staff:view", "staff:edit", "school_setup:manage"),
}
EDIT = {"learner": ("learner:register",), "staff": ("staff:edit", "school_setup:manage")}
SENSITIVE = {"learner": ("learner:register",), "staff": ("staff:edit", "school_setup:manage")}


async def _holds(uow: UowDep, scope: uuid.UUID, *perms: str) -> Decision | None:
    for p in perms:
        try:
            return await uow.require(p, scope)
        except Forbidden:
            continue
    return None


async def _need(uow: UowDep, scope: uuid.UUID, *perms: str) -> Decision:
    d = await _holds(uow, scope, *perms)
    if d is None:
        raise Forbidden(
            f"you need one of {', '.join(perms)} at this school",
            next_action="Ask your administrator for a role at this school.",
        )
    return d


async def _school_scope(uow: UowDep, institution_id: uuid.UUID) -> uuid.UUID:
    """The school, reached through the caller's own scope (another school's is 404)."""
    return (await institutions.get_institution(uow.session, institution_id)).scope_node_id


async def _only(uow: UowDep, scope: uuid.UUID) -> set[uuid.UUID] | None:
    """None for the office and the head; a teacher limited to their own classes (learner:view
    with the own-classes condition) gets the classes they teach, and sees only those learners."""
    if await _holds(uow, scope, "learner:register") is not None:
        return None
    d = await _need(uow, scope, "learner:view")
    if d.condition != "own_classes_only":
        return None
    from syntegra.web.routers.learners import _my_class_ids

    return await _my_class_ids(uow)


def _ok(v: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(v), status_code=status, headers=NO_STORE)


# --------------------------------------------------------------------------- custom fields


class FieldBody(Model):
    entity: Literal["learner", "staff"]
    label: str = Field(min_length=2, max_length=80)
    kind: Literal["text", "number", "date", "yesno", "choice"]
    choices: list[str] = Field(default_factory=list, max_length=30)
    required: bool = False
    sensitive: bool = False


class FieldChangeBody(Model):
    label: str | None = Field(default=None, min_length=2, max_length=80)
    choices: list[str] | None = Field(default=None, max_length=30)
    required: bool | None = None
    sensitive: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    active: bool | None = None


@router.get("/institutions/{institution_id}/custom-fields", summary="The school's custom fields")
async def custom_fields(
    institution_id: uuid.UUID, uow: UowDep, entity: Literal["learner", "staff"] = "learner"
) -> JSONResponse:
    scope = await _school_scope(uow, institution_id)
    await _need(uow, scope, "school_setup:manage", *VIEW[entity])
    return _ok({"items": await setup.fields(uow.session, institution_id, entity)})


@router.post(
    "/institutions/{institution_id}/custom-fields",
    status_code=201,
    summary="Add a field to the school's learner or staff records",
)
async def add_custom_field(
    institution_id: uuid.UUID, body: FieldBody, request: Request, uow: UowDep
) -> JSONResponse:
    body_key = {"i": str(institution_id)} | body.model_dump()
    key, digest, replayed = await replay(uow, request, body_key)
    if replayed:
        return replayed
    await _need(uow, await _school_scope(uow, institution_id), "school_setup:manage")
    v = await setup.add_field(uow.session, institution_id, setup.FieldIn(**body.model_dump()))
    return remember(uow, key, digest, 201, dump(v))


@router.patch("/custom-fields/{field_id}", summary="Rename, reorder, switch off or change choices")
async def change_custom_field(
    field_id: uuid.UUID, body: FieldChangeBody, uow: UowDep
) -> JSONResponse:
    school = await setup.field_school(uow.session, field_id)
    await _need(uow, await _school_scope(uow, school), "school_setup:manage")
    v = await setup.change_field(uow.session, field_id, setup.FieldChange(**body.model_dump()))
    return _ok(v)


class ValuesBody(Model):
    values: dict[uuid.UUID, str | None] = Field(max_length=100)


async def _record(uow: UowDep, entity: str, subject_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    """The record's school and that school's scope; a record outside the caller's scope is 404."""
    if entity == "learner":
        await lrn.learner_scope(uow.session, subject_id)
        school = await lrn.current_institution(uow.session, subject_id)
    else:
        school = await hr.current_institution(uow.session, subject_id)
    if school is None:
        raise Conflict(f"this {entity} is not at a school now, so has no school fields")
    return school, await _school_scope(uow, school)


async def _get_values(entity: str, subject_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    school, scope = await _record(uow, entity, subject_id)
    await _need(uow, scope, *VIEW[entity])
    if entity == "learner":
        only = await _only(uow, scope)
        if only is not None and subject_id not in {
            r.learner_id for r in await setup.roll(uow.session, school, only)
        }:
            raise NotFound("learner not found in your classes")
    sensitive = await _holds(uow, scope, *SENSITIVE[entity]) is not None
    items = await setup.values(uow.session, school, entity, subject_id, see_sensitive=sensitive)
    return _ok({"items": items, "can_edit": await _holds(uow, scope, *EDIT[entity]) is not None})


async def _put_values(
    entity: str, subject_id: uuid.UUID, body: ValuesBody, uow: UowDep
) -> JSONResponse:
    school, scope = await _record(uow, entity, subject_id)
    await _need(uow, scope, *EDIT[entity])
    sensitive = await _holds(uow, scope, *SENSITIVE[entity]) is not None
    items = await setup.set_values(
        uow.session, school, entity, subject_id, dict(body.values), see_sensitive=sensitive
    )
    return _ok({"items": items, "can_edit": True})


@router.get("/learners/{learner_id}/custom-values", summary="A learner's school fields")
async def learner_values(learner_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return await _get_values("learner", learner_id, uow)


@router.put("/learners/{learner_id}/custom-values", summary="Record a learner's school fields")
async def put_learner_values(learner_id: uuid.UUID, body: ValuesBody, uow: UowDep) -> JSONResponse:
    return await _put_values("learner", learner_id, body, uow)


@router.get("/staff/{staff_id}/custom-values", summary="A member of staff's school fields")
async def staff_values(staff_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return await _get_values("staff", staff_id, uow)


@router.put("/staff/{staff_id}/custom-values", summary="Record a member of staff's school fields")
async def put_staff_values(staff_id: uuid.UUID, body: ValuesBody, uow: UowDep) -> JSONResponse:
    return await _put_values("staff", staff_id, body, uow)


# --------------------------------------------------------------------------- terminology


class TermsBody(Model):
    terms: dict[str, str | None] = Field(max_length=40)


@router.get("/institutions/{institution_id}/terminology", summary="The school's own words")
async def terminology(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _school_scope(uow, institution_id)  # anyone who can reach the school
    return _ok({"items": await setup.terminology(uow.session, institution_id)})


@router.put("/institutions/{institution_id}/terminology", summary="Set the school's own words")
async def set_terminology(institution_id: uuid.UUID, body: TermsBody, uow: UowDep) -> JSONResponse:
    await _need(uow, await _school_scope(uow, institution_id), "school_setup:manage")
    items = await setup.set_terminology(uow.session, institution_id, dict(body.terms))
    return _ok({"items": items})


# --------------------------------------------------------------------------- saved lists


class Criteria(Model):
    year_codes: list[str] = Field(default_factory=list, max_length=30)
    class_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    sex: Literal["M", "F"] | None = None
    field_id: uuid.UUID | None = None
    field_value: str | None = Field(default=None, max_length=500)


class ListBody(Model):
    name: str = Field(min_length=2, max_length=80)
    kind: Literal["static", "filter"]
    criteria: Criteria | None = None
    learner_ids: list[uuid.UUID] = Field(default_factory=list, max_length=2000)
    shared: bool = False


class ListChangeBody(Model):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    shared: bool | None = None
    criteria: Criteria | None = None
    add: list[uuid.UUID] = Field(default_factory=list, max_length=2000)
    remove: list[uuid.UUID] = Field(default_factory=list, max_length=2000)


def _crit(c: Criteria | None) -> dict[str, Any] | None:
    if c is None:
        return None
    return {k: v for k, v in c.model_dump(mode="json").items() if v not in (None, [])}


LIST_VIEW = ("learner:view", "learner:register")


@router.get("/institutions/{institution_id}/roll", summary="The school's roll, to pick a list from")
async def roll(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    scope = await _school_scope(uow, institution_id)
    await _need(uow, scope, *LIST_VIEW)
    only = await _only(uow, scope)
    return _ok({"items": await setup.roll(uow.session, institution_id, only)})


@router.get("/institutions/{institution_id}/lists", summary="Your lists and the school's shared")
async def lists(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    scope = await _school_scope(uow, institution_id)
    await _need(uow, scope, *LIST_VIEW)
    return _ok({"items": await setup.lists(uow.session, institution_id, await _only(uow, scope))})


@router.post("/institutions/{institution_id}/lists", status_code=201, summary="Save a list")
async def create_list(
    institution_id: uuid.UUID, body: ListBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"i": str(institution_id)} | body.model_dump(mode="json")
    )
    if replayed:
        return replayed
    scope = await _school_scope(uow, institution_id)
    await _need(uow, scope, *LIST_VIEW)
    data = setup.ListIn(
        body.name, body.kind, _crit(body.criteria), list(body.learner_ids), body.shared
    )
    v = await setup.create_list(uow.session, institution_id, data, await _only(uow, scope))
    return remember(uow, key, digest, 201, dump(v))


async def _list_access(uow: UowDep, list_id: uuid.UUID) -> set[uuid.UUID] | None:
    school = await setup.list_school(uow.session, list_id)
    scope = await _school_scope(uow, school)
    await _need(uow, scope, *LIST_VIEW)
    return await _only(uow, scope)


def _csv(rows: list[dict[str, Any]], name: str) -> Response:
    """CSV for spreadsheets; cells that a spreadsheet would run as a formula are quoted."""
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: _cell(v) for k, v in r.items()})
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'} | NO_STORE,
    )


def _cell(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


@router.get("/lists/{list_id}", summary="A list and the learners in it now")
async def open_list(
    list_id: uuid.UUID, uow: UowDep, format: Literal["json", "csv"] = "json"
) -> Response:
    only = await _list_access(uow, list_id)
    r = await setup.open_list(uow.session, list_id, only)
    if format == "csv":
        rows = [
            {
                "learner_number": x.learner_number,
                "admission_number": x.admission_number,
                "surname": x.surname,
                "first_name": x.first_name,
                "sex": x.sex,
                "year": x.year_code,
                "class": x.class_name,
            }
            for x in r.learners
        ]
        return _csv(rows, "list")
    return _ok(r)


@router.patch("/lists/{list_id}", summary="Rename, share, refilter, add or remove (the owner)")
async def change_list(list_id: uuid.UUID, body: ListChangeBody, uow: UowDep) -> JSONResponse:
    only = await _list_access(uow, list_id)
    c = setup.ListChange(
        body.name, body.shared, _crit(body.criteria), list(body.add), list(body.remove)
    )
    return _ok(await setup.change_list(uow.session, list_id, c, only))


@router.delete("/lists/{list_id}", status_code=204, summary="Delete a list (the owner)")
async def delete_list(list_id: uuid.UUID, uow: UowDep) -> Response:
    await _list_access(uow, list_id)
    await setup.delete_list(uow.session, list_id)
    return Response(status_code=204)


# --------------------------------------------------------------------------- language


class LocaleBody(Model):
    locale: Literal["en", "ha", "yo", "ig", "fr"]


@router.put("/me/locale", summary="The language the screens are shown in")
async def set_locale(body: LocaleBody, uow: UowDep) -> JSONResponse:
    from syntegra.iam import api as iam

    await iam.set_locale(uow.session, uow.principal.user_id, body.locale)
    return _ok({"locale": body.locale})


# --------------------------------------------------------------------------- API keys


class KeyBody(Model):
    name: str = Field(min_length=3, max_length=80)
    scopes: list[Literal["learners:read", "staff:read", "attendance:read", "results:read"]] = Field(
        min_length=1, max_length=len(SCOPES)
    )
    days: int = Field(default=365, ge=1, le=366)


@router.get("/institutions/{institution_id}/api-keys", summary="The school's API keys")
async def api_keys(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await _need(uow, await _school_scope(uow, institution_id), "integration:manage")
    return _ok({"items": await integ.keys(uow.session, institution_id)})


@router.post(
    "/institutions/{institution_id}/api-keys",
    status_code=201,
    summary="Issue a read-only API key (shown once)",
)
async def issue_api_key(institution_id: uuid.UUID, body: KeyBody, uow: UowDep) -> JSONResponse:
    # Not replayable: the key is shown once and never stored, so a retry issues a new one.
    await _need(uow, await _school_scope(uow, institution_id), "integration:manage")
    v = await integ.issue(
        uow.session, institution_id, integ.KeyIn(body.name, list(body.scopes), body.days)
    )
    return _ok(v, 201)


@router.post("/api-keys/{key_id}/revoke", summary="Revoke an API key at once")
async def revoke_api_key(key_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    school = await integ.key_school(uow.session, key_id)
    await _need(uow, await _school_scope(uow, school), "integration:manage")
    return _ok(await integ.revoke(uow.session, key_id, uow.principal.user_id))


# --------------------------------------------------------------------------- the integration API

KeyHeader = Annotated[str | None, Header(alias="X-Api-Key")]


async def _serve(request: Request, presented: str | None, fn: Any, name: str) -> Response:
    limit(request, "integration-key", per_minute=120)
    async with request.app.state.sessionmaker() as session, session.begin():
        caller = await integ.authenticate(session, presented)
        limiter = request.app.state.rate_limiter
        limiter.hit("integration-key-id", caller.prefix, limit=60, window=60)
        ctx = RequestContext(
            caller.tenant_id, caller.scope_node_id, None, purpose=f"integration:{caller.prefix}"
        )
        with use_context(ctx):
            rows = await fn(session, caller)
            await integ.record_use(session, caller)
    if request.query_params.get("format") == "csv":
        return _csv(rows, name)
    return JSONResponse({"items": rows, "count": len(rows)}, headers=NO_STORE)


@integration.get("/learners", summary="The school's roll (learners:read)")
async def integration_learners(request: Request, x_api_key: KeyHeader = None) -> Response:
    return await _serve(request, x_api_key, integ.learners, "learners")


@integration.get("/staff", summary="The school's staff (staff:read)")
async def integration_staff(request: Request, x_api_key: KeyHeader = None) -> Response:
    return await _serve(request, x_api_key, integ.staff, "staff")


@integration.get("/attendance", summary="A day's register marks (attendance:read)")
async def integration_attendance(
    request: Request, on: date, x_api_key: KeyHeader = None
) -> Response:
    async def fn(session: Any, caller: integ.Caller) -> list[dict[str, Any]]:
        return await integ.attendance_day(session, caller, on)

    return await _serve(request, x_api_key, fn, f"attendance-{on.isoformat()}")


@integration.get("/results", summary="A term's approved results (results:read)")
async def integration_results(
    request: Request, term_id: uuid.UUID, x_api_key: KeyHeader = None
) -> Response:
    async def fn(session: Any, caller: integ.Caller) -> list[dict[str, Any]]:
        return await integ.results(session, caller, term_id)

    return await _serve(request, x_api_key, fn, "results")
