"""Army education (ADR-049): register the Army's schools and institutions with their military
profile, open a new school's classes from a plan, and see the Army's education estate by body and
formation.

A school is registered by the body it belongs to (the Directorate of Command Schools Services for
Command Schools, the Education Corps for its colleges, the Ministry of Defence's Education
Services Department for the academies), below the formation it serves, with its real local
government area and state.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as acad
from syntegra.academic.domain import YEARS, class_name
from syntegra.academic.models import ClassGroup
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.defence.domain import (
    BOARDING,
    EMPHASES,
    GENDERS,
    PLANS,
    PROVIDERS,
    SCHOOL_TYPES,
    VERIFICATION,
    state_name,
)
from syntegra.defence.models import MilitarySchool
from syntegra.governance import api as governance
from syntegra.governance.domain import GovernanceLevel
from syntegra.institutions import api as institutions
from syntegra.institutions.domain import LEVEL_LABEL, Level, compose_address
from syntegra.institutions.models import Institution
from syntegra.learners.models import Enrolment


@dataclass(frozen=True, slots=True)
class SchoolIn:
    name: str
    school_type: str
    formation: str | None  # a formation of the registering body; None: directly below it
    lga: str
    state: str
    address_line1: str
    town: str
    postcode: str | None = None
    barracks: str | None = None
    levels: list[str] | None = None  # default: every level the school type offers
    provider: str = "army"
    boarding: str = "day"
    gender: str = "mixed"
    emphasis: str = "general"
    model_school: bool = False
    phone: str | None = None
    email: str | None = None
    verification: str = "confirmed"  # or to_confirm: not yet checked against an official source
    verification_note: str | None = None
    sources: list[str] | None = None


@dataclass(frozen=True, slots=True)
class SchoolView:
    institution_id: uuid.UUID
    institution_code: str
    name: str
    school_type: str
    school_type_name: str
    body: str
    provider: str
    formation: str
    barracks: str | None
    state: str
    lga: str
    address: str
    levels: list[str]
    boarding: str
    gender: str
    emphasis: str
    model_school: bool
    classes: int
    learners: int
    verification: str
    verification_note: str | None
    sources: list[str]


@dataclass(frozen=True, slots=True)
class FormationLine:
    scope_node_id: uuid.UUID
    name: str
    schools: int
    by_type: dict[str, int]


@dataclass(frozen=True, slots=True)
class BodyLine:
    code: str
    name: str
    scope_node_id: uuid.UUID
    schools: int
    formations: list[FormationLine] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Overview:
    service: str
    bodies: list[BodyLine]
    schools: list[SchoolView]
    by_type: dict[str, int]
    by_state: dict[str, int]
    by_verification: dict[str, int]
    classes: int
    learners: int


def _choice(value: str, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise ValidationFailed(f"{what} must be one of: {', '.join(allowed)}")
    return value


async def register_school(session: AsyncSession, data: SchoolIn) -> SchoolView:
    """Register an Army school or institution at the caller's body, below one of its formations.
    The caller works in the body (DCSS, NAEC or MOD-ESD); the router checks institution:edit."""
    ctx = current_context()
    body = await governance.get_scope_node(session, ctx.scope_node_id)
    t = SCHOOL_TYPES.get(data.school_type)
    if t is None:
        raise ValidationFailed(f"school type must be one of: {', '.join(SCHOOL_TYPES)}")
    if body.code != t.body:
        raise ValidationFailed(
            f"a {t.name} is registered by {t.body}",
            next_action=f"Switch to {t.body} and register it there.",
        )
    state = state_name(data.state)
    if state is None:
        raise ValidationFailed(f"'{data.state}' is not a state of Nigeria")
    for value, allowed, what in (
        (data.provider, PROVIDERS, "provider"),
        (data.boarding, BOARDING, "boarding"),
        (data.gender, GENDERS, "gender"),
        (data.emphasis, EMPHASES, "emphasis"),
        (data.verification, VERIFICATION, "verification"),
    ):
        _choice(value, allowed, what)
    try:
        levels = [Level(v) for v in data.levels] if data.levels else sorted(t.levels)
    except ValueError as exc:
        raise ValidationFailed(f"unknown level: {exc}") from exc
    extra = set(levels) - t.levels
    if extra:
        names = ", ".join(LEVEL_LABEL[x] for x in sorted(extra))
        raise ValidationFailed(f"a {t.name} does not offer {names}")
    parent, formation = ctx.scope_node_id, body.name
    if data.formation:
        found = None
        for n in await governance.list_children(session, ctx.scope_node_id, after=None, limit=200):
            if n.level < GovernanceLevel.INSTITUTION and n.name.casefold() == (
                data.formation.strip().casefold()
            ):
                found = n
        if found is None:
            raise ValidationFailed(f"'{data.formation}' is not a formation of {body.code}")
        parent, formation = found.id, found.name
    raw = {
        "name": data.name,
        "type": t.institution_type.value,
        "lga": data.lga,
        "levels": ", ".join(LEVEL_LABEL[x] for x in levels),
        "address_line1": data.address_line1,
        "town": data.town,
        "postcode": data.postcode or "",
        "phone": data.phone or "",
        "email": data.email or "",
    }
    inst = await institutions.register_under(
        session, raw, parent_scope_id=parent, managing_body=body.code
    )
    session.add(
        MilitarySchool(
            tenant_id=ctx.tenant_id,
            scope_node_id=inst.scope_node_id,
            institution_id=inst.id,
            school_type=t.code,
            provider=data.provider,
            formation=formation,
            barracks=(data.barracks or "").strip() or None,
            state=state,
            lga=inst.location,
            boarding=data.boarding,
            gender=data.gender,
            emphasis=data.emphasis,
            model_school=data.model_school,
            verification=data.verification,
            verification_note=(data.verification_note or "").strip()[:500] or None,
            sources="\n".join(u.strip() for u in data.sources or [] if u.strip()) or None,
        )
    )
    await session.flush()
    return await school(session, inst.id)


async def _views(
    session: AsyncSession, rows: list[tuple[MilitarySchool, Institution]]
) -> list[SchoolView]:
    ids = [i.id for _, i in rows]
    classes = dict(
        (
            await session.execute(
                select(ClassGroup.institution_id, func.count())
                .where(ClassGroup.institution_id.in_(ids), ClassGroup.status == "active")
                .group_by(ClassGroup.institution_id)
            )
        ).all()
    )
    learners = dict(
        (
            await session.execute(
                select(Enrolment.institution_id, func.count())
                .where(Enrolment.institution_id.in_(ids), Enrolment.status == "active")
                .group_by(Enrolment.institution_id)
            )
        ).all()
    )
    levels: dict[uuid.UUID, list[str]] = {}
    for v in await institutions.views_of(session, [i for _, i in rows]):
        levels[v.id] = v.levels
    return [
        SchoolView(
            institution_id=i.id,
            institution_code=i.institution_code,
            name=i.name,
            school_type=m.school_type,
            school_type_name=SCHOOL_TYPES[m.school_type].name,
            body=SCHOOL_TYPES[m.school_type].body,
            provider=m.provider,
            formation=m.formation,
            barracks=m.barracks,
            state=m.state,
            lga=m.lga,
            address=compose_address(
                line1=i.address_line1,
                line2=i.address_line2,
                town=i.town,
                location=m.lga,
                postcode=i.postcode,
                state=f"{m.state} State" if m.state != "Federal Capital Territory" else m.state,
                country="Nigeria",
            ),
            levels=levels[i.id],
            boarding=m.boarding,
            gender=m.gender,
            emphasis=m.emphasis,
            model_school=m.model_school,
            classes=classes.get(i.id, 0),
            learners=learners.get(i.id, 0),
            verification=m.verification,
            verification_note=m.verification_note,
            sources=(m.sources or "").split("\n") if m.sources else [],
        )
        for m, i in rows
    ]


async def school(session: AsyncSession, institution_id: uuid.UUID) -> SchoolView:
    row = (
        await session.execute(
            select(MilitarySchool, Institution)
            .join(Institution, Institution.id == MilitarySchool.institution_id)
            .where(MilitarySchool.institution_id == institution_id)
        )
    ).first()
    if row is None:
        raise NotFound("Army school not found")
    return (await _views(session, [(row[0], row[1])]))[0]


async def schools(session: AsyncSession) -> list[SchoolView]:
    rows = (
        await session.execute(
            select(MilitarySchool, Institution)
            .join(Institution, Institution.id == MilitarySchool.institution_id)
            .order_by(MilitarySchool.formation, Institution.name)
        )
    ).all()
    return await _views(session, [(m, i) for m, i in rows])


async def overview(session: AsyncSession) -> Overview:
    """The Army's education estate as the caller may see it: each body, its formations and the
    schools below them, with counts by school type and state."""
    ctx = current_context()
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    tenant = await governance.get_scope_node(session, root)
    items = await schools(session)
    by_parent: dict[str, list[SchoolView]] = {}
    for s in items:
        by_parent.setdefault(s.formation, []).append(s)
    bodies: list[BodyLine] = []
    for b in await governance.list_children(session, root, after=None, limit=200):
        if b.level >= GovernanceLevel.INSTITUTION:
            continue  # pragma: no cover - a service places institutions below its bodies
        formations = [
            FormationLine(
                n.id,
                n.name,
                len(by_parent.get(n.name, [])),
                dict(Counter(s.school_type for s in by_parent.get(n.name, []))),
            )
            for n in await governance.list_children(session, b.id, after=None, limit=200)
            if n.level < GovernanceLevel.INSTITUTION
        ]
        own = sum(1 for s in items if s.body == b.code)
        bodies.append(BodyLine(b.code, b.name, b.id, own, formations))
    return Overview(
        service=tenant.name,
        bodies=bodies,
        schools=items,
        by_type=dict(Counter(s.school_type for s in items)),
        by_state=dict(Counter(s.state for s in items)),
        by_verification=dict(Counter(s.verification for s in items)),
        classes=sum(s.classes for s in items),
        learners=sum(s.learners for s in items),
    )


@dataclass(frozen=True, slots=True)
class OpenedClasses:
    institution_id: uuid.UUID
    plan: str
    opened: list[str]
    already_open: list[str]


async def open_classes(
    session: AsyncSession, institution_id: uuid.UUID, session_id: uuid.UUID, plan: str
) -> OpenedClasses:
    """Open a school's classes for a session from a plan (for a nursery and primary school: one
    class each from Creche to Kindergarten 1, three arms of Primary 1 to 5). Classes already
    open are left as they are, so it can be run again."""
    lines = PLANS.get(plan)
    if lines is None:
        raise ValidationFailed(f"plan must be one of: {', '.join(PLANS)}")
    await school(session, institution_id)
    existing = {
        (y, a)
        for y, a in (
            await session.execute(
                select(ClassGroup.year_code, ClassGroup.arm).where(
                    ClassGroup.institution_id == institution_id,
                    ClassGroup.session_id == session_id,
                )
            )
        ).all()
    }
    opened: list[str] = []
    kept: list[str] = []
    for line in lines:
        for arm in line.arms:
            label = class_name(YEARS[line.year_code], arm)
            if (line.year_code, arm) in existing:
                kept.append(label)
                continue
            v = await acad.create_class(
                session,
                institution_id,
                acad.ClassIn(session_id, line.year_code, arm, line.capacity),
            )
            opened.append(v.name)
    return OpenedClasses(institution_id, plan, opened, kept)


# --------------------------------------------------------------------------- set-up

ESTATE = Path(__file__).with_name("data") / "army-estate.json"
TERM_DATES = (
    (date(2026, 9, 14), date(2026, 12, 18)),
    (date(2027, 1, 11), date(2027, 4, 9)),
    (date(2027, 4, 26), date(2027, 7, 23)),
)


def _system(tenant_id: uuid.UUID, scope_id: uuid.UUID) -> RequestContext:
    return RequestContext(tenant_id, scope_id, None, system=True, purpose="army-estate")


async def load_estate(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    bodies: dict[str, uuid.UUID],
    estate: dict[str, Any] | None = None,
) -> list[str]:
    """Register the Army's schools, colleges and training institutions from the estate file
    (each marked confirmed or to confirm, with its sources), adopt the Command
    Schools curriculum and open each new school's classes for the session. Safe to run again:
    a school already registered (by name) is left as it is, and its classes are only added."""
    doc = estate or json.loads(ESTATE.read_text(encoding="utf-8"))
    root = await governance.tenant_root_scope(session, tenant_id)
    done: list[str] = []
    with use_context(_system(tenant_id, root)):
        version = await acad.seed_national_curriculum(session, doc["curriculum"])
        if not any(c.version_id == version and c.adoptions for c in await acad.curricula(session)):
            await acad.adopt(session, version, years=None, from_session=doc["session"])
            done.append("curriculum adopted")
    for raw in doc["schools"]:
        body_id = bodies[raw["body"]]
        with use_context(_system(tenant_id, body_id)):
            known = (
                await session.execute(
                    select(Institution.id)
                    .join(MilitarySchool, MilitarySchool.institution_id == Institution.id)
                    .where(Institution.name == raw["name"])
                )
            ).scalar_one_or_none()
            if known is None:
                fields = {k: v for k, v in raw.items() if k not in ("body", "plan")}
                v = await register_school(session, SchoolIn(**{"formation": None, **fields}))
                known = v.institution_id
                done.append(raw["name"])
            if "plan" not in raw:
                continue
            sess = next((s for s in await acad.sessions(session) if s.name == doc["session"]), None)
            if sess is None:
                sess = await acad.create_session(
                    session, acad.SessionIn(doc["session"], list(TERM_DATES))
                )
            inst = await institutions.get_institution(session, known)
        with use_context(_system(tenant_id, inst.scope_node_id)):
            opened = await open_classes(session, known, sess.id, raw["plan"])
        if opened.opened:
            done.append(f"{raw['name']}: {len(opened.opened)} classes opened")
    return done
