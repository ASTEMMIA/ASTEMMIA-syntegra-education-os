"""Army education for the Army's own people (ADR-051): service personnel, their wards, fee
concessions and transfers driven by a posting.

* **Service personnel** are kept by the body that records them (the Directorate, the Corps or a
  school), by Army number. A parent's own record can be linked, so a parent sees their wards.
* A **ward** is recorded by the school's registrar or head, or by the Army, and verified by an
  Education Corps officer who did not record it. The registrar and head of the learner's school
  and the Army authorities above it see it; a parent sees only their own children's.
* **Concession rules** are set by the Directorate and become active when a second officer
  approves them. A verified ward's concession is proposed, then approved by a second officer:
  it then becomes the learner's funding award in the fees module (source ``employer``), so
  billing runs price it by the fees module's own rules. Every step is in the trail.
* A **posting order** moves a serving sponsor to a new formation. Transfers are started from it,
  for each verified ward, through the learners module's own transfer flow; the receiving school
  sees the posting order and its reason with the transfer.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.domain import year
from syntegra.billing import api as billing
from syntegra.billing.domain import CHARGES
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.defence import rules as dom
from syntegra.defence.domain import state_name
from syntegra.defence.models import (
    ArmyEvent,
    ArmyWard,
    Concession,
    ConcessionRule,
    MilitarySchool,
    PostingOrder,
    PostingTransfer,
    ServicePerson,
)
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution, InstitutionLevel
from syntegra.learners import api as lrn
from syntegra.learners.models import Enrolment, Learner, LearnerGuardian, LearnerTransfer
from syntegra.mdm.models import Person
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS = {PLATFORM_BYPASS: True}


def _clean(text: str | None, limit: int) -> str | None:
    v = " ".join((text or "").split())
    return v[:limit] or None


def _one_of(value: str, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise ValidationFailed(f"{what} must be one of: {', '.join(allowed)}")
    return value


async def _event(
    session: AsyncSession,
    entity: str,
    entity_id: uuid.UUID,
    action: str,
    scope_id: uuid.UUID,
    note: str | None = None,
) -> None:
    ctx = current_context()
    with use_context(replace(ctx, system=True)):
        session.add(
            ArmyEvent(
                tenant_id=ctx.tenant_id,
                scope_node_id=scope_id,
                entity=entity,
                entity_id=entity_id,
                action=action,
                at=utcnow(),
                by=ctx.user_id,
                note=_clean(note, 500),
            )
        )
        await session.flush()


@dataclass(frozen=True, slots=True)
class EventView:
    action: str
    at: datetime
    by: str | None
    note: str | None


async def trail(session: AsyncSession, entity: str, entity_id: uuid.UUID) -> list[EventView]:
    """The trail of one record. The caller has already been shown the record itself."""
    ctx = current_context()
    rows = list(
        (
            await session.execute(
                select(ArmyEvent)
                .where(
                    ArmyEvent.tenant_id == ctx.tenant_id,
                    ArmyEvent.entity == entity,
                    ArmyEvent.entity_id == entity_id,
                )
                .order_by(ArmyEvent.at, ArmyEvent.id)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    names = await iam.user_names(session, ctx.tenant_id, [e.by for e in rows if e.by])
    return [EventView(e.action, e.at, names.get(e.by) if e.by else None, e.note) for e in rows]


# --------------------------------------------------------------------------- personnel


@dataclass(frozen=True, slots=True)
class PersonIn:
    army_number: str
    rank_code: str
    name: str
    unit: str
    formation: str
    service_status: str = "serving"
    killed_in_service: bool = False
    person_id: uuid.UUID | None = None  # the parent or guardian record, where there is one
    demo: bool = False


@dataclass(frozen=True, slots=True)
class PersonView:
    id: uuid.UUID
    army_number: str
    rank_code: str
    rank_name: str
    rank_group: str
    name: str
    unit: str
    formation: str
    service_status: str
    killed_in_service: bool
    linked_to_parent: bool
    demo: bool


def _pview(p: ServicePerson) -> PersonView:
    r = dom.rank(p.rank_code)
    return PersonView(
        p.id,
        p.army_number,
        p.rank_code,
        r.name if r else p.rank_code,
        p.rank_group,
        p.name,
        p.unit,
        p.formation,
        p.service_status,
        p.killed_in_service,
        p.person_id is not None,
        p.demo,
    )


def _check_status(status: str, killed: bool) -> None:
    _one_of(status, dom.SERVICE_STATUSES, "service status")
    if killed and status != "deceased":
        raise ValidationFailed("a member killed in service is recorded as deceased")


async def record_person(session: AsyncSession, data: PersonIn) -> PersonView:
    """Record a member of the Army at the caller's level (the router checks army_ward:record)."""
    ctx = current_context()
    number = dom.army_number(data.army_number)
    if number is None:
        raise ValidationFailed("an Army number is 3 to 20 letters, digits, '/' or '-'")
    r = dom.rank(data.rank_code.strip().upper())
    if r is None:
        raise ValidationFailed(f"rank must be one of: {', '.join(dom.ranks())}")
    _check_status(data.service_status, data.killed_in_service)
    name, unit = _clean(data.name, 160), _clean(data.unit, 120)
    formation = _clean(data.formation, 80)
    if not name or len(name) < 3 or not unit or not formation:
        raise ValidationFailed("give the name, unit and formation")
    if await _by_number(session, number):
        raise Conflict(f"{number} is already recorded")
    if data.person_id is not None:
        exists = (
            await session.execute(
                select(Person.id)
                .where(Person.id == data.person_id, Person.tenant_id == ctx.tenant_id)
                .execution_options(**BYPASS)
            )
        ).first()
        if exists is None:
            raise NotFound("the parent or guardian record was not found")
    p = ServicePerson(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        army_number=number,
        rank_code=r.code,
        rank_group=r.group,
        name=name,
        unit=unit,
        formation=formation,
        service_status=data.service_status,
        killed_in_service=data.killed_in_service,
        person_id=data.person_id,
        demo=data.demo,
    )
    session.add(p)
    await session.flush()
    await _event(session, "person", p.id, "recorded", p.scope_node_id)
    return _pview(p)


async def _by_number(session: AsyncSession, number: str) -> ServicePerson | None:
    ctx = current_context()
    return (
        await session.execute(
            select(ServicePerson)
            .where(ServicePerson.tenant_id == ctx.tenant_id, ServicePerson.army_number == number)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def _sponsor(session: AsyncSession, person_id: uuid.UUID) -> ServicePerson:
    """A member of the Army by id, anywhere in the service: a school records a ward of a
    sponsor the Directorate keeps."""
    ctx = current_context()
    p = (
        await session.execute(
            select(ServicePerson)
            .where(ServicePerson.id == person_id, ServicePerson.tenant_id == ctx.tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("member of the Army not found")
    return p


async def find_person(session: AsyncSession, army_number: str) -> PersonView:
    number = dom.army_number(army_number)
    p = await _by_number(session, number) if number else None
    if p is None:
        raise NotFound("no member of the Army with that number is recorded")
    return _pview(p)


async def people(session: AsyncSession) -> list[PersonView]:
    """Members of the Army recorded at the caller's level and below."""
    rows = (await session.execute(select(ServicePerson).order_by(ServicePerson.name))).scalars()
    return [_pview(p) for p in rows]


async def set_status(
    session: AsyncSession,
    person_id: uuid.UUID,
    service_status: str,
    *,
    killed_in_service: bool = False,
    note: str | None = None,
) -> PersonView:
    """A member retires, is discharged or dies (in service or not): their wards' concessions
    are proposed again against the new status by the Directorate."""
    p = (
        await session.execute(select(ServicePerson).where(ServicePerson.id == person_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("member of the Army not found at your level")
    _check_status(service_status, killed_in_service)
    p.service_status, p.killed_in_service = service_status, killed_in_service
    await session.flush()
    await _event(
        session,
        "person",
        p.id,
        "killed_in_service" if killed_in_service else service_status,
        p.scope_node_id,
        note,
    )
    return _pview(p)


# --------------------------------------------------------------------------- wards


@dataclass(frozen=True, slots=True)
class ConcessionView:
    id: uuid.UUID
    rule_id: uuid.UUID
    rule_name: str
    percent_bp: int | None
    amount_minor: int | None
    starts_on: date
    status: str
    award_id: uuid.UUID | None
    note: str | None


@dataclass(frozen=True, slots=True)
class WardView:
    id: uuid.UUID
    learner_id: uuid.UUID
    learner_name: str
    learner_number: str
    institution_id: uuid.UUID | None
    institution_name: str | None
    year_name: str | None
    sponsor: PersonView
    relationship: str
    status: str
    verified_by: str | None
    verified_at: datetime | None
    note: str | None
    demo: bool
    concessions: list[ConcessionView] = field(default_factory=list)
    trail: list[EventView] = field(default_factory=list)


async def _follow_learners(session: AsyncSession) -> None:
    """A ward's record follows the learner to the new school after a transfer (ADR-051)."""
    ctx = current_context()
    rows = (
        await session.execute(
            select(ArmyWard, Learner.scope_node_id)
            .join(Learner, Learner.id == ArmyWard.learner_id)
            .where(
                ArmyWard.tenant_id == ctx.tenant_id,
                ArmyWard.scope_node_id != Learner.scope_node_id,
            )
            .execution_options(**BYPASS)
        )
    ).all()
    if not rows:
        return
    with use_context(replace(ctx, system=True, purpose="ward-follows-learner")):
        for w, scope in rows:
            w.scope_node_id = scope
        await session.flush()


async def _views(
    session: AsyncSession, wards: list[ArmyWard], *, detail: bool = False
) -> list[WardView]:
    if not wards:
        return []
    ctx = current_context()
    ids = [w.learner_id for w in wards]
    people_ = {
        ln.id: (ln, p)
        for ln, p in (
            await session.execute(
                select(Learner, Person)
                .join(Person, Person.id == Learner.person_id)
                .where(Learner.id.in_(ids))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    current = {
        e.learner_id: (e, i)
        for e, i in (
            await session.execute(
                select(Enrolment, Institution)
                .join(Institution, Institution.id == Enrolment.institution_id)
                .where(Enrolment.learner_id.in_(ids), Enrolment.status == "active")
                .execution_options(**BYPASS)
            )
        ).all()
    }
    sponsors = {
        p.id: p
        for p in (
            await session.execute(
                select(ServicePerson)
                .where(ServicePerson.id.in_({w.sponsor_id for w in wards}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    conc: dict[uuid.UUID, list[ConcessionView]] = {}
    for c, r in (
        await session.execute(
            select(Concession, ConcessionRule)
            .join(ConcessionRule, ConcessionRule.id == Concession.rule_id)
            .where(Concession.ward_id.in_([w.id for w in wards]))
            .order_by(Concession.created_at)
            .execution_options(**BYPASS)
        )
    ).all():
        conc.setdefault(c.ward_id, []).append(
            ConcessionView(
                c.id, r.id, r.name, r.percent_bp, r.amount_minor, c.starts_on, c.status,
                c.award_id, c.note,
            )
        )  # fmt: skip
    names = await iam.user_names(
        session, ctx.tenant_id, [w.verified_by for w in wards if w.verified_by]
    )
    out = []
    for w in sorted(wards, key=lambda w: people_[w.learner_id][1].family_name or ""):
        ln, p = people_[w.learner_id]
        cur = current.get(w.learner_id)
        out.append(
            WardView(
                w.id,
                ln.id,
                " ".join(x for x in (p.given_name, p.other_names, p.family_name) if x),
                ln.learner_number,
                cur[1].id if cur else None,
                cur[1].name if cur else None,
                year(cur[0].year_code).name if cur else None,
                _pview(sponsors[w.sponsor_id]),
                w.relationship,
                w.status,
                names.get(w.verified_by) if w.verified_by else None,
                w.verified_at,
                w.note,
                bool(sponsors[w.sponsor_id].demo),
                conc.get(w.id, []),
                await trail(session, "ward", w.id) if detail else [],
            )
        )
    return out


async def record_ward(
    session: AsyncSession,
    learner_id: uuid.UUID,
    sponsor_id: uuid.UUID,
    relationship: str = "child",
    note: str | None = None,
) -> WardView:
    """Record that a learner in the caller's scope is the ward of a member of the Army."""
    ctx = current_context()
    learner = (
        await session.execute(select(Learner).where(Learner.id == learner_id))
    ).scalar_one_or_none()
    if learner is None:
        raise NotFound("learner not found in your scope")
    sponsor = await _sponsor(session, sponsor_id)
    _one_of(relationship, dom.WARD_RELATIONSHIPS, "relationship")
    dup = (
        await session.execute(
            select(ArmyWard.id)
            .where(ArmyWard.learner_id == learner.id, ArmyWard.sponsor_id == sponsor.id)
            .execution_options(**BYPASS)
        )
    ).first()
    if dup:
        raise Conflict("this learner is already recorded as that member's ward")
    w = ArmyWard(
        tenant_id=ctx.tenant_id,
        scope_node_id=learner.scope_node_id,
        learner_id=learner.id,
        sponsor_id=sponsor.id,
        relationship=relationship,
        status="pending",
        recorded_by=ctx.user_id,
        note=_clean(note, 500),
    )
    session.add(w)
    await session.flush()
    await _event(session, "ward", w.id, "recorded", w.scope_node_id, note)
    return (await _views(session, [w], detail=True))[0]


async def _ward(session: AsyncSession, ward_id: uuid.UUID) -> ArmyWard:
    await _follow_learners(session)
    w = (await session.execute(select(ArmyWard).where(ArmyWard.id == ward_id))).scalar_one_or_none()
    if w is None:
        raise NotFound("ward not found in your scope")
    return w


async def verify_ward(
    session: AsyncSession, ward_id: uuid.UUID, *, accept: bool, note: str | None = None
) -> WardView:
    """An Education Corps officer confirms (or rejects) a ward against the Army's records. The
    officer who recorded it cannot verify it."""
    ctx = current_context()
    w = await _ward(session, ward_id)
    if w.status != "pending":
        raise Conflict(f"this ward is already {w.status}")
    if ctx.user_id is not None and ctx.user_id == w.recorded_by:
        raise Forbidden("a ward is verified by an officer other than the one who recorded it")
    why = _clean(note, 500)
    if not accept and not why:
        raise ValidationFailed("say why the ward cannot be verified")
    w.status = "verified" if accept else "rejected"
    w.verified_by, w.verified_at = ctx.user_id, utcnow()
    w.note = why or w.note
    await session.flush()
    await _event(session, "ward", w.id, w.status, w.scope_node_id, why)
    return (await _views(session, [w], detail=True))[0]


async def end_ward(session: AsyncSession, ward_id: uuid.UUID, note: str) -> WardView:
    """The ward is no longer the member's (e.g. the learner has left the Army's schools). An
    approved concession ends with it."""
    w = await _ward(session, ward_id)
    why = _clean(note, 500)
    if not why:
        raise ValidationFailed("give the reason")
    if w.status == "ended":
        raise Conflict("this ward is already ended")
    for c in (
        await session.execute(
            select(Concession).where(
                Concession.ward_id == w.id, Concession.status.in_(("proposed", "approved"))
            )
        )
    ).scalars():
        await _end_concession(session, c, today(), why)
    w.status = "ended"
    await session.flush()
    await _event(session, "ward", w.id, "ended", w.scope_node_id, why)
    return (await _views(session, [w], detail=True))[0]


async def wards(
    session: AsyncSession, *, status: str | None = None, institution_id: uuid.UUID | None = None
) -> list[WardView]:
    """Wards in the caller's scope: a school's registrar and head see their school's, the Army
    authorities those of every school below them."""
    await _follow_learners(session)
    q = select(ArmyWard)
    if status:
        q = q.where(ArmyWard.status == _one_of(status, dom.WARD_STATUSES, "status"))
    rows = list((await session.execute(q)).scalars())
    out = await _views(session, rows)
    if institution_id:
        out = [v for v in out if v.institution_id == institution_id]
    return out


async def ward(session: AsyncSession, ward_id: uuid.UUID) -> WardView:
    return (await _views(session, [await _ward(session, ward_id)], detail=True))[0]


async def wards_of_parent(session: AsyncSession, person_id: uuid.UUID | None) -> list[WardView]:
    """A parent's own children who are wards of a member of the Army: parental responsibility
    and no court order against them, as everywhere else."""
    if person_id is None:
        return []
    children = (
        await session.execute(
            select(LearnerGuardian.learner_id)
            .where(
                LearnerGuardian.guardian_person_id == person_id,
                LearnerGuardian.parental_responsibility.is_(True),
                LearnerGuardian.court_order_flag.is_(False),
                LearnerGuardian.valid_to.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).scalars()
    ids = set(children)
    if not ids:
        return []
    rows = list(
        (
            await session.execute(
                select(ArmyWard)
                .where(ArmyWard.learner_id.in_(ids), ArmyWard.status != "rejected")
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    return await _views(session, rows)


# --------------------------------------------------------------------------- concessions


@dataclass(frozen=True, slots=True)
class RuleIn:
    name: str
    basis: str
    percent_bp: int | None = None
    amount_minor: int | None = None
    charges: list[str] | None = None
    verification: str = "confirmed"


@dataclass(frozen=True, slots=True)
class RuleView:
    id: uuid.UUID
    name: str
    basis: str
    percent_bp: int | None
    amount_minor: int | None
    charges: list[str] | None
    status: str
    verification: str
    proposed_by: str | None
    approved_by: str | None
    approved_at: datetime | None
    trail: list[EventView] = field(default_factory=list)


async def _rviews(
    session: AsyncSession, rows: list[ConcessionRule], detail: bool = False
) -> list[RuleView]:
    ctx = current_context()
    who = [x for r in rows for x in (r.proposed_by, r.approved_by) if x]
    names = await iam.user_names(session, ctx.tenant_id, who)
    return [
        RuleView(
            r.id, r.name, r.basis, r.percent_bp, r.amount_minor, r.charges, r.status,
            r.verification,
            names.get(r.proposed_by) if r.proposed_by else None,
            names.get(r.approved_by) if r.approved_by else None,
            r.approved_at,
            await trail(session, "rule", r.id) if detail else [],
        )
        for r in rows
    ]  # fmt: skip


async def propose_rule(session: AsyncSession, data: RuleIn) -> RuleView:
    """The Directorate sets a concession; it is active once a second officer approves it."""
    ctx = current_context()
    problem = dom.check_concession(data.basis, data.percent_bp, data.amount_minor)
    if problem:
        raise ValidationFailed(problem)
    charges = sorted({c.strip().upper() for c in data.charges or [] if c.strip()}) or None
    if charges and set(charges) - set(CHARGES):
        raise ValidationFailed("unknown charge in the concession")
    _one_of(data.verification, dom.VERIFICATION, "verification")
    name = _clean(data.name, 120)
    if not name or len(name) < 3:
        raise ValidationFailed("give the concession a name")
    r = ConcessionRule(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        name=name,
        basis=data.basis,
        percent_bp=data.percent_bp,
        amount_minor=data.amount_minor,
        charges=charges,
        status="proposed",
        verification=data.verification,
        proposed_by=ctx.user_id,
    )
    session.add(r)
    await session.flush()
    await _event(session, "rule", r.id, "proposed", r.scope_node_id)
    return (await _rviews(session, [r], True))[0]


async def _rule(session: AsyncSession, rule_id: uuid.UUID) -> ConcessionRule:
    r = (
        await session.execute(select(ConcessionRule).where(ConcessionRule.id == rule_id))
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("concession rule not found at your level")
    return r


def _four_eyes(proposer: uuid.UUID | None, what: str) -> None:
    ctx = current_context()
    if ctx.user_id is not None and ctx.user_id == proposer:
        raise Forbidden(f"{what} is approved by an officer other than the one who proposed it")


async def decide_rule(
    session: AsyncSession, rule_id: uuid.UUID, *, approve: bool, note: str | None = None
) -> RuleView:
    ctx = current_context()
    r = await _rule(session, rule_id)
    if r.status != "proposed":
        raise Conflict(f"this rule is {r.status}")
    _four_eyes(r.proposed_by, "a concession rule")
    why = _clean(note, 500)
    if not approve and not why:
        raise ValidationFailed("say why the rule is not approved")
    r.status = "active" if approve else "retired"
    r.approved_by, r.approved_at = ctx.user_id, utcnow()
    await session.flush()
    await _event(session, "rule", r.id, "approved" if approve else "rejected", r.scope_node_id, why)
    return (await _rviews(session, [r], True))[0]


async def retire_rule(session: AsyncSession, rule_id: uuid.UUID, note: str) -> RuleView:
    """No new concessions under the rule; those approved run on until they are ended."""
    r = await _rule(session, rule_id)
    if r.status != "active":
        raise Conflict(f"this rule is {r.status}")
    r.status = "retired"
    await session.flush()
    await _event(session, "rule", r.id, "retired", r.scope_node_id, note)
    return (await _rviews(session, [r], True))[0]


async def concession_rules(session: AsyncSession, *, active_only: bool = False) -> list[RuleView]:
    """The Directorate's concession rules, which every school of the service may read."""
    ctx = current_context()
    q = select(ConcessionRule).where(ConcessionRule.tenant_id == ctx.tenant_id)
    if active_only:
        q = q.where(ConcessionRule.status == "active")
    rows = list(
        (
            await session.execute(q.order_by(ConcessionRule.name).execution_options(**BYPASS))
        ).scalars()
    )
    return await _rviews(session, rows)


async def eligible_rules(session: AsyncSession, ward_id: uuid.UUID) -> list[RuleView]:
    """The active rules a verified ward qualifies for, the most generous first."""
    w = await _ward(session, ward_id)
    s = await _sponsor(session, w.sponsor_id)
    active = {r.id: r for r in await concession_rules(session, active_only=True)}
    fit = dom.eligible(
        [dom.Concession(r.id, r.basis, r.percent_bp, r.amount_minor) for r in active.values()],
        s.service_status,
        s.killed_in_service,
    )
    return [active[c.id] for c in fit]  # type: ignore[index]


async def propose_concession(
    session: AsyncSession,
    ward_id: uuid.UUID,
    rule_id: uuid.UUID,
    *,
    starts_on: date | None = None,
    note: str | None = None,
) -> WardView:
    ctx = current_context()
    w = await _ward(session, ward_id)
    if w.status != "verified":
        raise Conflict("only a verified ward has a concession")
    if rule_id not in {r.id for r in await eligible_rules(session, ward_id)}:
        raise ValidationFailed("the ward does not qualify for that concession")
    live = (
        await session.execute(
            select(Concession.id).where(
                Concession.ward_id == w.id, Concession.status.in_(("proposed", "approved"))
            )
        )
    ).first()
    if live:
        raise Conflict("the ward already has a concession; end it first")
    c = Concession(
        tenant_id=ctx.tenant_id,
        scope_node_id=w.scope_node_id,
        ward_id=w.id,
        rule_id=rule_id,
        starts_on=starts_on or today(),
        status="proposed",
        proposed_by=ctx.user_id,
        note=_clean(note, 500),
    )
    session.add(c)
    await session.flush()
    await _event(session, "concession", c.id, "proposed", c.scope_node_id, note)
    await _event(session, "ward", w.id, "concession proposed", w.scope_node_id, note)
    return await ward(session, w.id)


async def _concession(session: AsyncSession, concession_id: uuid.UUID) -> Concession:
    await _follow_learners(session)
    c = (
        await session.execute(select(Concession).where(Concession.id == concession_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("concession not found in your scope")
    return c


async def decide_concession(
    session: AsyncSession, concession_id: uuid.UUID, *, approve: bool, note: str | None = None
) -> WardView:
    """A second officer approves the concession, which becomes the learner's funding award in
    the fees module, or rejects it with the reason."""
    ctx = current_context()
    c = await _concession(session, concession_id)
    if c.status != "proposed":
        raise Conflict(f"this concession is {c.status}")
    _four_eyes(c.proposed_by, "a concession")
    why = _clean(note, 500)
    if not approve and not why:
        raise ValidationFailed("say why the concession is not approved")
    w = await _ward(session, c.ward_id)
    if approve:
        r = (
            await session.execute(
                select(ConcessionRule)
                .where(ConcessionRule.id == c.rule_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        if r.status != "active":
            raise Conflict("the concession rule is no longer active")
        award = await billing.add_award(
            session,
            billing.AwardIn(
                learner_id=w.learner_id,
                source="employer",
                funder=f"Nigerian Army: {r.name}"[:120],
                starts_on=c.starts_on,
                percent_bp=r.percent_bp,
                amount_minor=r.amount_minor,
                charges=r.charges,
            ),
        )
        c.award_id = award.id
    c.status = "approved" if approve else "rejected"
    c.decided_by, c.decided_at = ctx.user_id, utcnow()
    c.note = why or c.note
    await session.flush()
    action = "approved" if approve else "rejected"
    await _event(session, "concession", c.id, action, c.scope_node_id, why)
    await _event(session, "ward", w.id, f"concession {action}", w.scope_node_id, why)
    return await ward(session, w.id)


async def _end_concession(session: AsyncSession, c: Concession, on: date, why: str) -> None:
    if c.award_id is not None:
        await billing.end_award(session, c.award_id, max(on, c.starts_on))
    c.status = "ended"
    await session.flush()
    await _event(session, "concession", c.id, "ended", c.scope_node_id, why)


async def end_concession(
    session: AsyncSession, concession_id: uuid.UUID, *, on: date | None = None, note: str
) -> WardView:
    """End a concession (the sponsor's status changed, or the learner left): its funding award
    ends on the same day, so later billing runs no longer apply it."""
    c = await _concession(session, concession_id)
    if c.status not in ("proposed", "approved"):
        raise Conflict(f"this concession is {c.status}")
    why = _clean(note, 500)
    if not why:
        raise ValidationFailed("give the reason")
    await _end_concession(session, c, on or today(), why)
    w = await _ward(session, c.ward_id)
    await _event(session, "ward", w.id, "concession ended", w.scope_node_id, why)
    return await ward(session, w.id)


async def concession_trail(session: AsyncSession, concession_id: uuid.UUID) -> list[EventView]:
    c = await _concession(session, concession_id)
    return await trail(session, "concession", c.id)


# --------------------------------------------------------------------------- postings


@dataclass(frozen=True, slots=True)
class PostingIn:
    sponsor_id: uuid.UUID
    order_ref: str
    to_formation: str
    to_unit: str
    effective_on: date
    reason: str
    to_state: str | None = None


@dataclass(frozen=True, slots=True)
class SchoolChoice:
    institution_id: uuid.UUID
    name: str
    why: str


@dataclass(frozen=True, slots=True)
class PostingWard:
    ward_id: uuid.UUID
    learner_name: str
    institution_name: str | None
    year_name: str | None
    enrolment_id: uuid.UUID | None
    choices: list[SchoolChoice]
    transfer_id: uuid.UUID | None
    transfer_status: str | None
    to_institution: str | None


@dataclass(frozen=True, slots=True)
class PostingView:
    id: uuid.UUID
    sponsor: PersonView
    order_ref: str
    from_formation: str
    from_unit: str
    to_formation: str
    to_unit: str
    to_state: str | None
    effective_on: date
    reason: str
    status: str
    wards: list[PostingWard] = field(default_factory=list)
    trail: list[EventView] = field(default_factory=list)


async def record_posting(session: AsyncSession, data: PostingIn) -> PostingView:
    """Record a serving member's posting order. The member's unit and formation become the new
    ones; their wards' transfers are started from it (see ``start_transfers``)."""
    ctx = current_context()
    s = await _sponsor(session, data.sponsor_id)
    if s.service_status != "serving":
        raise ValidationFailed("only a serving member is posted")
    ref = _clean(data.order_ref, 60)
    formation, unit = _clean(data.to_formation, 80), _clean(data.to_unit, 120)
    reason = _clean(data.reason, 255)
    if not ref or not formation or not unit or not reason:
        raise ValidationFailed("give the order reference, the new formation and unit, and why")
    state = None
    if data.to_state:
        state = state_name(data.to_state)
        if state is None:
            raise ValidationFailed(f"'{data.to_state}' is not a state of Nigeria")
    dup = (
        await session.execute(
            select(PostingOrder.id)
            .where(PostingOrder.order_ref == ref, PostingOrder.sponsor_id == s.id)
            .execution_options(**BYPASS)
        )
    ).first()
    if dup:
        raise Conflict("this posting order is already recorded")
    p = PostingOrder(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        sponsor_id=s.id,
        order_ref=ref,
        from_formation=s.formation,
        from_unit=s.unit,
        to_formation=formation,
        to_unit=unit,
        to_state=state,
        effective_on=data.effective_on,
        reason=reason,
    )
    session.add(p)
    with use_context(replace(ctx, system=True, purpose="posting-order")):
        s.formation, s.unit = formation, unit
        await session.flush()
    await _event(session, "posting", p.id, "recorded", p.scope_node_id, reason)
    await _event(session, "person", s.id, f"posted to {formation}", s.scope_node_id, ref)
    return await posting(session, p.id)


async def _posting(session: AsyncSession, posting_id: uuid.UUID) -> PostingOrder:
    p = (
        await session.execute(select(PostingOrder).where(PostingOrder.id == posting_id))
    ).scalar_one_or_none()
    if p is None:
        raise NotFound("posting order not found at your level")
    return p


async def _candidates(session: AsyncSession) -> list[dom.Candidate]:
    ctx = current_context()
    rows = (
        await session.execute(
            select(MilitarySchool, Institution)
            .join(Institution, Institution.id == MilitarySchool.institution_id)
            .where(MilitarySchool.tenant_id == ctx.tenant_id, Institution.status == "active")
            .execution_options(**BYPASS)
        )
    ).all()
    levels: dict[uuid.UUID, set[str]] = {}
    for iid, level in (
        await session.execute(
            select(InstitutionLevel.institution_id, InstitutionLevel.level)
            .where(InstitutionLevel.institution_id.in_([i.id for _, i in rows]))
            .execution_options(**BYPASS)
        )
    ).all():
        levels.setdefault(iid, set()).add(str(level))
    return [
        dom.Candidate(i.id, i.name, m.formation, m.state, frozenset(levels.get(i.id, set())))
        for m, i in rows
    ]


async def posting(session: AsyncSession, posting_id: uuid.UUID) -> PostingView:
    """A posting order with each of the sponsor's verified wards: where they are now, the
    schools near the new posting that run their year, and their transfer once started."""
    await _follow_learners(session)
    p = await _posting(session, posting_id)
    s = await _sponsor(session, p.sponsor_id)
    ws = list(
        (
            await session.execute(
                select(ArmyWard)
                .where(ArmyWard.sponsor_id == s.id, ArmyWard.status == "verified")
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    started = {
        pt.ward_id: (pt, t)
        for pt, t in (
            await session.execute(
                select(PostingTransfer, LearnerTransfer)
                .join(LearnerTransfer, LearnerTransfer.id == PostingTransfer.transfer_id)
                .where(PostingTransfer.posting_id == p.id)
                .execution_options(**BYPASS)
            )
        ).all()
    }
    candidates = await _candidates(session)
    by_id = {c.id: c.name for c in candidates}
    views = {v.id: v for v in await _views(session, ws)}
    enrol = {
        e.learner_id: e
        for e in (
            await session.execute(
                select(Enrolment)
                .where(Enrolment.learner_id.in_([w.learner_id for w in ws] or [uuid.uuid4()]),
                       Enrolment.status == "active")
                .execution_options(**BYPASS)
            )
        ).scalars()
    }  # fmt: skip
    out: list[PostingWard] = []
    for w in ws:
        v = views[w.id]
        e = enrol.get(w.learner_id)
        choices = []
        if e is not None:
            choices = [
                SchoolChoice(c.id, c.name, c.why)  # type: ignore[arg-type]
                for c in dom.schools_near(
                    candidates,
                    formation=p.to_formation,
                    state=p.to_state,
                    level=year(e.year_code).level,
                )
                if c.id != e.institution_id
            ]
        pt = started.get(w.id)
        out.append(
            PostingWard(
                w.id,
                v.learner_name,
                v.institution_name,
                v.year_name,
                e.id if e else None,
                choices,
                pt[1].id if pt else None,
                pt[1].status if pt else None,
                by_id.get(pt[0].to_institution_id) if pt else None,
            )
        )
    return PostingView(
        p.id, _pview(s), p.order_ref, p.from_formation, p.from_unit, p.to_formation, p.to_unit,
        p.to_state, p.effective_on, p.reason, p.status, out, await trail(session, "posting", p.id),
    )  # fmt: skip


async def postings(session: AsyncSession) -> list[PostingView]:
    rows = (
        await session.execute(select(PostingOrder).order_by(PostingOrder.effective_on.desc()))
    ).scalars()
    out = []
    for p in rows:
        s = await _sponsor(session, p.sponsor_id)
        out.append(
            PostingView(
                p.id, _pview(s), p.order_ref, p.from_formation, p.from_unit, p.to_formation,
                p.to_unit, p.to_state, p.effective_on, p.reason, p.status,
            )
        )  # fmt: skip
    return out


async def start_transfers(
    session: AsyncSession, posting_id: uuid.UUID, choices: dict[uuid.UUID, uuid.UUID]
) -> PostingView:
    """Start each chosen ward's transfer (ward -> receiving school) from the posting order,
    through the learners module's transfer flow: the receiving school accepts it there, and sees
    the posting order and its reason with it."""
    p = await _posting(session, posting_id)
    if p.status == "cancelled":
        raise Conflict("this posting order is cancelled")
    if not choices:
        raise ValidationFailed("choose the school for at least one ward")
    view = await posting(session, p.id)
    wards_ = {w.ward_id: w for w in view.wards}
    for ward_id, institution_id in choices.items():
        pw = wards_.get(ward_id)
        if pw is None:
            raise NotFound("that ward is not a verified ward of the posted member")
        if pw.transfer_id is not None:
            raise Conflict(f"{pw.learner_name}'s transfer has already been started")
        if pw.enrolment_id is None:
            raise Conflict(f"{pw.learner_name} is not enrolled at a school")
        s = view.sponsor
        t = await lrn.request_transfer(
            session,
            pw.enrolment_id,
            institution_id,
            reason=(
                f"Posting: {s.rank_name} {s.name} posted to {p.to_unit}, {p.to_formation} "
                f"(order {p.order_ref})"
            )[:255],
            effective_on=max(p.effective_on, today()),
            handover_note=(
                f"Army posting order {p.order_ref}, effective {p.effective_on.isoformat()}: "
                f"{p.reason}"
            ),
        )
        ctx = current_context()
        pt = PostingTransfer(
            tenant_id=ctx.tenant_id,
            scope_node_id=(await _ward(session, ward_id)).scope_node_id,
            posting_id=p.id,
            ward_id=ward_id,
            transfer_id=t.id,
            to_institution_id=institution_id,
        )
        session.add(pt)
        await session.flush()
        await _event(session, "posting", p.id, "transfer started", p.scope_node_id,
                     f"{pw.learner_name} to {t.to_institution}")  # fmt: skip
    p.status = "actioned"
    await session.flush()
    return await posting(session, p.id)


async def cancel_posting(session: AsyncSession, posting_id: uuid.UUID, note: str) -> PostingView:
    """A posting order withdrawn before any transfer starts."""
    p = await _posting(session, posting_id)
    if p.status != "recorded":
        raise Conflict("only a posting order with no transfers started can be cancelled")
    why = _clean(note, 500)
    if not why:
        raise ValidationFailed("give the reason")
    p.status = "cancelled"
    s = await _sponsor(session, p.sponsor_id)
    ctx = current_context()
    with use_context(replace(ctx, system=True, purpose="posting-order")):
        s.formation, s.unit = p.from_formation, p.from_unit
        await session.flush()
    await _event(session, "posting", p.id, "cancelled", p.scope_node_id, why)
    return await posting(session, p.id)


@dataclass(frozen=True, slots=True)
class IncomingPosting:
    transfer_id: uuid.UUID
    learner_name: str
    learner_number: str
    from_institution: str
    year_code: str
    effective_on: date
    status: str
    order_ref: str
    sponsor_rank: str
    sponsor_unit: str
    to_formation: str
    posting_reason: str


async def incoming(session: AsyncSession, institution_id: uuid.UUID) -> list[IncomingPosting]:
    """Transfers into a school started from a posting order, with the posting's reason: what
    the receiving school sees beside the transfer itself (ADR-051)."""
    from syntegra.academic import api as academic

    inst = await academic.institution(session, institution_id)  # within the caller's scope
    rows = (
        await session.execute(
            select(PostingTransfer, PostingOrder, ServicePerson)
            .join(PostingOrder, PostingOrder.id == PostingTransfer.posting_id)
            .join(ServicePerson, ServicePerson.id == PostingOrder.sponsor_id)
            .where(PostingTransfer.to_institution_id == inst.id)
            .order_by(PostingOrder.effective_on)
            .execution_options(**BYPASS)
        )
    ).all()
    transfers = {
        t.id: t for t in await lrn.transfers(session, inst.id, direction="incoming", status=None)
    }
    out = []
    for pt, p, s in rows:
        t = transfers[pt.transfer_id]
        r = dom.rank(s.rank_code)
        out.append(
            IncomingPosting(
                t.id, t.learner_name, t.learner_number, t.from_institution, t.year_code,
                t.effective_on, t.status, p.order_ref, r.name if r else s.rank_code, p.to_unit,
                p.to_formation, p.reason,
            )
        )  # fmt: skip
    return out


# --------------------------------------------------------------------------- dashboard


@dataclass(frozen=True, slots=True)
class Dashboard:
    personnel: dict[str, int]
    wards: dict[str, int]
    wards_by_school: dict[str, int]
    rules: dict[str, int]
    concessions: dict[str, int]
    postings: dict[str, int]
    posting_transfers: dict[str, int]
    transfers_by_formation: dict[str, int]


async def dashboard(session: AsyncSession) -> Dashboard:
    """Counts for the Army's decision makers: no names, no Army numbers."""
    await _follow_learners(session)
    ctx = current_context()
    ws = await wards(session)
    status = Counter(
        p.service_status
        for p in (
            await session.execute(
                select(ServicePerson)
                .where(ServicePerson.id.in_({w.sponsor.id for w in ws} or {uuid.uuid4()}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    killed = sum(1 for w in ws if w.sponsor.killed_in_service)
    trans = (
        await session.execute(
            select(LearnerTransfer.status, PostingOrder.to_formation)
            .join(PostingTransfer, PostingTransfer.transfer_id == LearnerTransfer.id)
            .join(PostingOrder, PostingOrder.id == PostingTransfer.posting_id)
            .where(PostingTransfer.ward_id.in_([w.id for w in ws] or [uuid.uuid4()]))
            .execution_options(**BYPASS)
        )
    ).all()
    concs = Counter(c.status for w in ws for c in w.concessions)
    rules_ = Counter(r.status for r in await concession_rules(session))
    posts = Counter(
        p.status
        for p in (
            await session.execute(
                select(PostingOrder).where(PostingOrder.tenant_id == ctx.tenant_id)
            )
        ).scalars()
    )
    return Dashboard(
        personnel={**dict(status), "killed_in_service": killed},
        wards=dict(Counter(w.status for w in ws)),
        wards_by_school=dict(Counter(w.institution_name or "not enrolled" for w in ws)),
        rules=dict(rules_),
        concessions=dict(concs),
        postings=dict(posts),
        posting_transfers=dict(Counter(s for s, _ in trans)),
        transfers_by_formation=dict(Counter(f for _, f in trans)),
    )


def reference() -> dict[str, Any]:
    """Ranks, statuses and the bases a concession may have, for the screens."""
    ref = dom.reference()
    return {
        "ranks": [{"code": r.code, "name": r.name, "group": r.group} for r in dom.ranks().values()],
        "ranks_verification": ref["ranks"]["verification"],
        "ranks_note": ref["ranks"]["note"],
        "service_statuses": list(dom.SERVICE_STATUSES),
        "relationships": list(dom.WARD_RELATIONSHIPS),
        "concession_bases": list(dom.CONCESSION_BASES),
        "charges": dict(CHARGES),
    }
