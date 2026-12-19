"""School set-up (ADR-068, SMIS-PLT-006): a school's own fields and words, and saved lists.

* **Custom fields.** A school adds fields to its learner or staff records: text, a number, a
  date, yes or no, or one of a list of choices. A field can be required, and sensitive (seen and
  changed only by the office and the head, not every teacher). Fields are never deleted, only
  switched off, so values already recorded keep their meaning; a choice still in use cannot be
  taken away.
* **Terminology.** The school's own word for a fixed set of the platform's terms ("Form" for
  class, "Principal" for head). The screens show the school's word.
* **Saved lists.** A list of learners kept for reuse, picked by hand or kept as a filter (years,
  classes, sex, a custom field's value) that is worked out again each time it is opened, so it
  follows the roll. A list belongs to whoever made it; shared lists are seen by the school's
  staff who may see learners, and changed only by their owner.

Every function takes the institution as reached in the caller's own scope, so a school outside
it is not found; routers check the permission at the school's scope first.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.institutions import api as institutions
from syntegra.institutions.api import InstitutionView
from syntegra.learners import api as lrn
from syntegra.schoolsetup.models import (
    ENTITIES,
    KINDS,
    CustomField,
    CustomValue,
    SavedList,
    SavedListMember,
    Terminology,
)

MAX_FIELDS = 40  # active fields per kind of record
MAX_CHOICES = 30
MAX_LISTS = 100  # lists one person keeps at a school
MAX_STATIC = 2000  # learners in a hand-picked list
TERMS: dict[str, str] = {
    "learner": "Learner",
    "guardian": "Parent or guardian",
    "class": "Class",
    "year": "Year",
    "term": "Term",
    "session": "Session",
    "house": "House",
    "head": "Head teacher",
    "class_teacher": "Class teacher",
    "subject": "Subject",
    "register": "Register",
    "staff": "Staff",
}
SEXES = ("M", "F")


async def _school(session: AsyncSession, institution_id: uuid.UUID) -> InstitutionView:
    return await institutions.get_institution(session, institution_id)


# --------------------------------------------------------------------------- custom fields


@dataclass(frozen=True, slots=True)
class FieldView:
    id: uuid.UUID
    entity: str
    code: str
    label: str
    kind: str
    choices: list[str]
    required: bool
    sensitive: bool
    position: int
    active: bool
    used: int  # how many records have a value


@dataclass(frozen=True, slots=True)
class FieldIn:
    entity: str
    label: str
    kind: str
    choices: list[str] = field(default_factory=list)
    required: bool = False
    sensitive: bool = False


@dataclass(frozen=True, slots=True)
class FieldChange:
    label: str | None = None
    choices: list[str] | None = None
    required: bool | None = None
    sensitive: bool | None = None
    position: int | None = None
    active: bool | None = None


def _label(text: str, what: str, top: int) -> str:
    v = " ".join(text.split())
    if not 2 <= len(v) <= top:
        raise ValidationFailed(f"the {what} must be 2 to {top} characters")
    return v


def _choices(values: list[str]) -> list[str]:
    out: list[str] = []
    for c in values:
        v = " ".join(c.split())
        if not v:
            continue
        if len(v) > 60:
            raise ValidationFailed("each choice is at most 60 characters")
        if v.casefold() in {x.casefold() for x in out}:
            raise ValidationFailed(f"the choice {v!r} is listed twice")
        out.append(v)
    if not 2 <= len(out) <= MAX_CHOICES:
        raise ValidationFailed(f"a list of choices has 2 to {MAX_CHOICES} choices")
    return out


def _code(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")[:32] or "field"
    code, n = base, 2
    while code in taken:
        code, n = f"{base}_{n}", n + 1
    return code


async def _usage(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = await session.execute(
        select(CustomValue.field_id, func.count())
        .where(CustomValue.field_id.in_(ids))
        .group_by(CustomValue.field_id)
    )
    return {fid: int(n) for fid, n in rows}


def _fview(f: CustomField, used: int) -> FieldView:
    return FieldView(
        f.id,
        f.entity,
        f.code,
        f.label,
        f.kind,
        list(f.choices or []),
        f.required,
        f.sensitive,
        f.position,
        f.active,
        used,
    )


async def _fields(
    session: AsyncSession, institution_id: uuid.UUID, entity: str, *, active_only: bool
) -> list[CustomField]:
    stmt = select(CustomField).where(
        CustomField.institution_id == institution_id, CustomField.entity == entity
    )
    if active_only:
        stmt = stmt.where(CustomField.active.is_(True))
    return list(
        (await session.execute(stmt.order_by(CustomField.position, CustomField.label))).scalars()
    )


def _entity(entity: str) -> str:
    if entity not in ENTITIES:
        raise ValidationFailed("custom fields are on learner or staff records")
    return entity


async def fields(
    session: AsyncSession, institution_id: uuid.UUID, entity: str, *, active_only: bool = False
) -> list[FieldView]:
    school = await _school(session, institution_id)
    rows = await _fields(session, school.id, _entity(entity), active_only=active_only)
    used = await _usage(session, [f.id for f in rows])
    return [_fview(f, used.get(f.id, 0)) for f in rows]


async def add_field(session: AsyncSession, institution_id: uuid.UUID, data: FieldIn) -> FieldView:
    school = await _school(session, institution_id)
    entity = _entity(data.entity)
    if data.kind not in KINDS:
        raise ValidationFailed("a field is text, a number, a date, yes or no, or a choice")
    label = _label(data.label, "field's name", 80)
    rows = await _fields(session, school.id, entity, active_only=False)
    if sum(1 for f in rows if f.active) >= MAX_FIELDS:
        raise Conflict(f"a school has at most {MAX_FIELDS} fields on its {entity} records")
    if any(f.label.casefold() == label.casefold() for f in rows):
        raise Conflict(f"there is already a field called {label!r}")
    f = CustomField(
        scope_node_id=school.scope_node_id,
        institution_id=school.id,
        entity=entity,
        code=_code(label, {f.code for f in rows}),
        label=label,
        kind=data.kind,
        choices=_choices(data.choices) if data.kind == "choice" else None,
        required=data.required,
        sensitive=data.sensitive,
        position=max((f.position for f in rows), default=0) + 1,
        active=True,
    )
    session.add(f)
    await session.flush()
    return _fview(f, 0)


async def _field(session: AsyncSession, field_id: uuid.UUID) -> CustomField:
    f = (
        await session.execute(select(CustomField).where(CustomField.id == field_id))
    ).scalar_one_or_none()
    if f is None:
        raise NotFound("field not found")
    return f


async def field_school(session: AsyncSession, field_id: uuid.UUID) -> uuid.UUID:
    """The institution a field belongs to (for the router's permission check)."""
    return (await _field(session, field_id)).institution_id


async def change_field(session: AsyncSession, field_id: uuid.UUID, c: FieldChange) -> FieldView:
    f = await _field(session, field_id)
    if c.label is not None:
        label = _label(c.label, "field's name", 80)
        others = await _fields(session, f.institution_id, f.entity, active_only=False)
        if any(o.id != f.id and o.label.casefold() == label.casefold() for o in others):
            raise Conflict(f"there is already a field called {label!r}")
        f.label = label
    if c.choices is not None:
        if f.kind != "choice":
            raise ValidationFailed("only a list of choices has choices")
        new = _choices(c.choices)
        in_use = set(
            (
                await session.execute(
                    select(CustomValue.value).where(CustomValue.field_id == f.id).distinct()
                )
            ).scalars()
        )
        gone = sorted(in_use - set(new))
        if gone:
            raise Conflict(
                f"{', '.join(gone)} is still recorded for some records",
                next_action="Change those records first, or keep the choice.",
            )
        f.choices = new
    if c.active is True and not f.active:
        others = await _fields(session, f.institution_id, f.entity, active_only=True)
        if len(others) >= MAX_FIELDS:
            raise Conflict(f"a school has at most {MAX_FIELDS} fields on its {f.entity} records")
    for name in ("required", "sensitive", "position", "active"):
        v = getattr(c, name)
        if v is not None:
            setattr(f, name, v)
    await session.flush()
    return _fview(f, (await _usage(session, [f.id])).get(f.id, 0))


# --------------------------------------------------------------------------- values


@dataclass(frozen=True, slots=True)
class ValueView:
    field_id: uuid.UUID
    code: str
    label: str
    kind: str
    choices: list[str]
    required: bool
    sensitive: bool
    value: str | None


def normalise(f: CustomField | FieldView, raw: str) -> str:
    """A value in the field's fixed form, or ValidationFailed saying what is wrong."""
    v = " ".join(str(raw).split())
    if f.kind == "text":
        if len(v) > 500:
            raise ValidationFailed(f"{f.label}: at most 500 characters")
        return v
    if f.kind == "number":
        try:
            n = Decimal(v.replace(",", ""))
        except InvalidOperation:
            raise ValidationFailed(f"{f.label}: write a number") from None
        if not n.is_finite() or abs(n) >= Decimal(10) ** 12:
            raise ValidationFailed(f"{f.label}: write a number")
        return format(n.normalize(), "f")
    if f.kind == "date":
        try:
            return date.fromisoformat(v).isoformat()
        except ValueError:
            raise ValidationFailed(f"{f.label}: write the date as YYYY-MM-DD") from None
    if f.kind == "yesno":
        low = v.casefold()
        if low in ("yes", "y", "true", "1"):
            return "yes"
        if low in ("no", "n", "false", "0"):
            return "no"
        raise ValidationFailed(f"{f.label}: yes or no")
    choices = list(f.choices or [])
    match = next((c for c in choices if c.casefold() == v.casefold()), None)
    if match is None:
        raise ValidationFailed(f"{f.label}: choose one of {', '.join(choices)}")
    return match


async def values(
    session: AsyncSession,
    institution_id: uuid.UUID,
    entity: str,
    subject_id: uuid.UUID,
    *,
    see_sensitive: bool,
) -> list[ValueView]:
    """The record's custom fields with their values; sensitive ones only for those who may."""
    rows = [
        f
        for f in await _fields(session, institution_id, _entity(entity), active_only=True)
        if see_sensitive or not f.sensitive
    ]
    have = {
        v.field_id: v.value
        for v in (
            await session.execute(
                select(CustomValue).where(
                    CustomValue.subject_id == subject_id,
                    CustomValue.field_id.in_([f.id for f in rows] or [uuid.UUID(int=0)]),
                )
            )
        ).scalars()
    }
    return [
        ValueView(
            f.id,
            f.code,
            f.label,
            f.kind,
            list(f.choices or []),
            f.required,
            f.sensitive,
            have.get(f.id),
        )
        for f in rows
    ]


async def set_values(
    session: AsyncSession,
    institution_id: uuid.UUID,
    entity: str,
    subject_id: uuid.UUID,
    changes: dict[uuid.UUID, str | None],
    *,
    see_sensitive: bool,
) -> list[ValueView]:
    """Record values (None or blank clears one). Refused as a whole if any value is wrong."""
    school = await _school(session, institution_id)
    by_id = {f.id: f for f in await _fields(session, school.id, _entity(entity), active_only=True)}
    clean: dict[uuid.UUID, str | None] = {}
    for fid, raw in changes.items():
        f = by_id.get(fid)
        if f is None:
            raise NotFound("field not found")
        if f.sensitive and not see_sensitive:
            raise Forbidden(f"{f.label} is kept by the office and the head")
        if raw is None or not str(raw).strip():
            if f.required:
                raise ValidationFailed(f"{f.label} is required")
            clean[fid] = None
        else:
            clean[fid] = normalise(f, raw)
    existing = {
        v.field_id: v
        for v in (
            await session.execute(
                select(CustomValue).where(
                    CustomValue.subject_id == subject_id,
                    CustomValue.field_id.in_(list(clean) or [uuid.UUID(int=0)]),
                )
            )
        ).scalars()
    }
    for fid, v in clean.items():
        row = existing.get(fid)
        if v is None:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(
                CustomValue(
                    scope_node_id=school.scope_node_id, field_id=fid, subject_id=subject_id, value=v
                )
            )
        else:
            row.value = v
    await session.flush()
    return await values(session, school.id, entity, subject_id, see_sensitive=see_sensitive)


# --------------------------------------------------------------------------- terminology


@dataclass(frozen=True, slots=True)
class TermView:
    term: str
    label: str
    default: str
    changed: bool


async def terminology(session: AsyncSession, institution_id: uuid.UUID) -> list[TermView]:
    school = await _school(session, institution_id)
    own = {
        t.term: t.label
        for t in (
            await session.execute(
                select(Terminology).where(Terminology.institution_id == school.id)
            )
        ).scalars()
    }
    return [TermView(k, own.get(k, d), d, k in own and own[k] != d) for k, d in TERMS.items()]


async def set_terminology(
    session: AsyncSession, institution_id: uuid.UUID, changes: dict[str, str | None]
) -> list[TermView]:
    """The school's words; a blank (or the platform's own word) goes back to the default."""
    school = await _school(session, institution_id)
    unknown = sorted(set(changes) - set(TERMS))
    if unknown:
        raise ValidationFailed(f"there is no term {unknown[0]!r} to rename")
    rows = {
        t.term: t
        for t in (
            await session.execute(
                select(Terminology).where(Terminology.institution_id == school.id)
            )
        ).scalars()
    }
    for term, raw in changes.items():
        v = " ".join((raw or "").split())
        if len(v) > 40:
            raise ValidationFailed(f"{TERMS[term]}: at most 40 characters")
        row = rows.get(term)
        if not v or v == TERMS[term]:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(
                Terminology(
                    scope_node_id=school.scope_node_id, institution_id=school.id, term=term, label=v
                )
            )
        else:
            row.label = v
    await session.flush()
    return await terminology(session, school.id)


# --------------------------------------------------------------------------- saved lists


@dataclass(frozen=True, slots=True)
class ListView:
    id: uuid.UUID
    name: str
    kind: str
    criteria: dict[str, Any] | None
    shared: bool
    mine: bool
    owner_user_id: uuid.UUID
    size: int


@dataclass(frozen=True, slots=True)
class ListIn:
    name: str
    kind: str
    criteria: dict[str, Any] | None = None
    learner_ids: list[uuid.UUID] = field(default_factory=list)
    shared: bool = False


@dataclass(frozen=True, slots=True)
class ListChange:
    name: str | None = None
    shared: bool | None = None
    criteria: dict[str, Any] | None = None
    add: list[uuid.UUID] = field(default_factory=list)
    remove: list[uuid.UUID] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ListResult:
    saved: ListView
    learners: list[lrn.RollLine]


def _me() -> uuid.UUID:
    user = current_context().user_id
    if user is None:
        raise Forbidden("lists belong to a signed-in member of staff")
    return user


async def _criteria(
    session: AsyncSession, institution_id: uuid.UUID, raw: dict[str, Any] | None
) -> dict[str, Any]:
    """A filter in its stored form: years, classes, sex and one custom field's value."""
    raw = raw or {}
    allowed = {"year_codes", "class_ids", "sex", "field_id", "field_value"}
    if set(raw) - allowed:
        raise ValidationFailed(f"a filter has {', '.join(sorted(allowed))}")
    out: dict[str, Any] = {}
    years = [str(y).strip() for y in raw.get("year_codes") or [] if str(y).strip()]
    if years:
        out["year_codes"] = sorted(set(years))
    classes = raw.get("class_ids") or []
    if classes:
        try:
            out["class_ids"] = sorted({str(uuid.UUID(str(c))) for c in classes})
        except ValueError:
            raise ValidationFailed("a class in the filter is not one of the school's") from None
    if raw.get("sex"):
        if raw["sex"] not in SEXES:
            raise ValidationFailed("sex is M or F")
        out["sex"] = raw["sex"]
    if raw.get("field_id"):
        try:
            fid = uuid.UUID(str(raw["field_id"]))
        except ValueError:
            raise ValidationFailed("the filter's field is not one of the school's") from None
        f = await _field(session, fid)
        if f.institution_id != institution_id or f.entity != "learner" or not f.active:
            raise ValidationFailed("the filter's field is not one of the school's learner fields")
        if f.sensitive:
            raise ValidationFailed("lists cannot filter on a sensitive field")
        out["field_id"] = str(f.id)
        out["field_value"] = normalise(f, str(raw.get("field_value") or ""))
    if not out:
        raise ValidationFailed("choose at least one thing to filter on")
    return out


async def _list(session: AsyncSession, list_id: uuid.UUID) -> SavedList:
    sl = (
        await session.execute(select(SavedList).where(SavedList.id == list_id))
    ).scalar_one_or_none()
    if sl is None or (not sl.shared and sl.owner_user_id != _me()):
        raise NotFound("list not found")
    return sl


async def list_school(session: AsyncSession, list_id: uuid.UUID) -> uuid.UUID:
    return (await _list(session, list_id)).institution_id


def _owner(sl: SavedList) -> None:
    if sl.owner_user_id != _me():
        raise Forbidden("only the list's owner changes it", next_action="Copy it to your own list.")


Only = set[uuid.UUID] | None  # a teacher limited to their own classes sees only those


async def roll(
    session: AsyncSession, institution_id: uuid.UUID, only: Only = None
) -> list[lrn.RollLine]:
    """The school's roll, or just the learners in ``only`` classes."""
    school = await _school(session, institution_id)
    lines = await lrn.school_roll(session, school.id)
    return lines if only is None else [r for r in lines if r.class_id in only]


async def _resolve(session: AsyncSession, sl: SavedList, only: Only = None) -> list[lrn.RollLine]:
    roll_ = await roll(session, sl.institution_id, only)
    if sl.kind == "static":
        ids = set(
            (
                await session.execute(
                    select(SavedListMember.learner_id).where(SavedListMember.list_id == sl.id)
                )
            ).scalars()
        )
        return [r for r in roll_ if r.learner_id in ids]
    c = sl.criteria or {}
    out = roll_
    if c.get("year_codes"):
        out = [r for r in out if r.year_code in c["year_codes"]]
    if c.get("class_ids"):
        out = [r for r in out if r.class_id and str(r.class_id) in c["class_ids"]]
    if c.get("sex"):
        out = [r for r in out if r.sex == c["sex"]]
    if c.get("field_id"):
        f = await _field(session, uuid.UUID(c["field_id"]))
        hits = set(
            (
                await session.execute(
                    select(CustomValue.subject_id).where(
                        CustomValue.field_id == f.id, CustomValue.value == c["field_value"]
                    )
                )
            ).scalars()
        )
        out = [r for r in out if r.learner_id in hits]
    return out


async def _view(session: AsyncSession, sl: SavedList, only: Only = None) -> ListView:
    return ListView(
        sl.id,
        sl.name,
        sl.kind,
        sl.criteria,
        sl.shared,
        sl.owner_user_id == _me(),
        sl.owner_user_id,
        len(await _resolve(session, sl, only)),
    )


async def lists(
    session: AsyncSession, institution_id: uuid.UUID, only: Only = None
) -> list[ListView]:
    school = await _school(session, institution_id)
    me = _me()
    rows = (
        await session.execute(
            select(SavedList).where(SavedList.institution_id == school.id).order_by(SavedList.name)
        )
    ).scalars()
    return [await _view(session, sl, only) for sl in rows if sl.shared or sl.owner_user_id == me]


async def _check_learners(
    session: AsyncSession, institution_id: uuid.UUID, ids: list[uuid.UUID], only: Only = None
) -> set[uuid.UUID]:
    on_roll = {r.learner_id for r in await roll(session, institution_id, only)}
    stray = [i for i in ids if i not in on_roll]
    if stray:
        raise ValidationFailed("a learner in the list is not on the school's roll")
    return set(ids)


async def create_list(
    session: AsyncSession, institution_id: uuid.UUID, data: ListIn, only: Only = None
) -> ListView:
    school = await _school(session, institution_id)
    me = _me()
    name = _label(data.name, "list's name", 80)
    if data.kind not in ("static", "filter"):
        raise ValidationFailed("a list is picked by hand or kept as a filter")
    mine = (
        await session.execute(
            select(func.count()).where(
                SavedList.institution_id == school.id, SavedList.owner_user_id == me
            )
        )
    ).scalar_one()
    if mine >= MAX_LISTS:
        raise Conflict(f"you keep at most {MAX_LISTS} lists at a school")
    criteria = await _criteria(session, school.id, data.criteria) if data.kind == "filter" else None
    members: set[uuid.UUID] = set()
    if data.kind == "static":
        if len(data.learner_ids) > MAX_STATIC:
            raise ValidationFailed(f"a list holds at most {MAX_STATIC} learners")
        members = await _check_learners(session, school.id, data.learner_ids, only)
    sl = SavedList(
        scope_node_id=school.scope_node_id,
        institution_id=school.id,
        owner_user_id=me,
        name=name,
        kind=data.kind,
        criteria=criteria,
        shared=data.shared,
    )
    session.add(sl)
    await session.flush()
    for lid in sorted(members):
        session.add(
            SavedListMember(scope_node_id=school.scope_node_id, list_id=sl.id, learner_id=lid)
        )
    await session.flush()
    return await _view(session, sl, only)


async def open_list(session: AsyncSession, list_id: uuid.UUID, only: Only = None) -> ListResult:
    sl = await _list(session, list_id)
    learners = await _resolve(session, sl, only)
    return ListResult(await _view(session, sl, only), learners)


async def change_list(
    session: AsyncSession, list_id: uuid.UUID, c: ListChange, only: Only = None
) -> ListView:
    sl = await _list(session, list_id)
    _owner(sl)
    if c.name is not None:
        sl.name = _label(c.name, "list's name", 80)
    if c.shared is not None:
        sl.shared = c.shared
    if c.criteria is not None:
        if sl.kind != "filter":
            raise ValidationFailed("a hand-picked list has learners, not a filter")
        sl.criteria = await _criteria(session, sl.institution_id, c.criteria)
    if c.add or c.remove:
        if sl.kind != "static":
            raise ValidationFailed("a filter list follows the roll; learners are not added by hand")
        have = set(
            (
                await session.execute(
                    select(SavedListMember.learner_id).where(SavedListMember.list_id == sl.id)
                )
            ).scalars()
        )
        new = await _check_learners(session, sl.institution_id, c.add, only) - have
        if len(have) + len(new) > MAX_STATIC:
            raise ValidationFailed(f"a list holds at most {MAX_STATIC} learners")
        for lid in sorted(new):
            session.add(
                SavedListMember(scope_node_id=sl.scope_node_id, list_id=sl.id, learner_id=lid)
            )
        if c.remove:
            await session.execute(
                delete(SavedListMember).where(
                    SavedListMember.list_id == sl.id, SavedListMember.learner_id.in_(c.remove)
                )
            )
    await session.flush()
    return await _view(session, sl, only)


async def delete_list(session: AsyncSession, list_id: uuid.UUID) -> None:
    sl = await _list(session, list_id)
    _owner(sl)
    await session.execute(delete(SavedListMember).where(SavedListMember.list_id == sl.id))
    await session.delete(sl)
    await session.flush()
