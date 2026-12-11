"""Entrance examinations from Primary to JSS 1 (CEDA §24.4, ADR-045).

* **Who.** The State (``entrance:manage`` at the State's root) runs the State placement
  examination and records the National Common Entrance Examination that NECO conducts; a school
  (``entrance:manage`` at the school) runs its own entrance test. Registrars
  (``entrance:register``) register candidates; examiners (``entrance:mark``) mark theory answers;
  the head or the State (``entrance:approve``) approves the allocation of places, and whoever
  proposed it cannot approve it.
* **Lifecycle.** draft → open (registration) → sitting → marking → published → placed. Opening
  locks the items; the end of the sitting submits every open attempt and marks absentees;
  publication scores everyone; approval turns each place into an admission application.
* **CBT.** A candidate signs in at the kiosk with the examination number and the PIN on the
  slip, and gets a token for that sitting. The server keeps each section's deadline and submits
  at timeout. Items and options are shuffled per candidate, from a seed, and answers are kept
  in canonical order. OMR answer sheets are imported as CSV in canonical order.
* **Selection.** Qualifying candidates (at or above the cut-off) are ranked by the weighted
  total. Each school's places are split by the examination's shares: merit first, then the
  state-of-origin share round-robin across states, then catchment (the candidate lives in the
  school's local government area); places left over go back to merit.
"""

from __future__ import annotations

import csv
import hashlib
import io
import random
import secrets
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.entrance.models import (
    AREAS,
    DOCUMENTS,
    KINDS,
    LEVELS,
    THEORY_AREAS,
    Attempt,
    Candidate,
    EntranceExam,
    Item,
    Places,
    Response,
    Result,
    Section,
)
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.learners import api as learners
from syntegra.learners.models import Learner
from syntegra.notifications import api as notifications
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
MANAGE, REGISTER, MARK, APPROVE = (
    "entrance:manage",
    "entrance:register",
    "entrance:mark",
    "entrance:approve",
)

KIND_NAMES = {
    "ncee": "National Common Entrance Examination (NECO)",
    "state_placement": "State placement examination",
    "school_entrance": "School entrance examination",
}
PREFIX = {"ncee": "NCE", "state_placement": "PLC", "school_entrance": "ENT"}
# Shares of each school's places (merit, state of origin, catchment). The Federal and State
# figures are for the State to confirm; a school's own test is on merit alone.
DEFAULT_SHARES = {
    "ncee": (45, 35, 20),
    "state_placement": (60, 0, 40),
    "school_entrance": (100, 0, 0),
}
AREA_NAMES = {
    "mathematics": "Mathematics",
    "english": "English Language",
    "basic_science": "Basic Science and Technology",
    "social_studies": "Social Studies and National Values",
    "quantitative": "Quantitative Reasoning",
    "verbal": "Verbal Reasoning",
    "composition": "Composition",
    "maths_workings": "Mathematics workings",
}
PAPER = {a: 2 if a in ("quantitative", "verbal") else 1 for a in AREAS}
# English, Mathematics and the two reasoning papers carry the most weight.
WEIGHTS = {
    "mathematics": 3,
    "english": 3,
    "quantitative": 2,
    "verbal": 2,
    "basic_science": 1,
    "social_studies": 1,
    "composition": 2,
    "maths_workings": 2,
}
# The Primary 4-6 syllabus the items are written against.
SYLLABUS: dict[str, tuple[str, ...]] = {
    "mathematics": (
        "whole_numbers",
        "roman_numerals",
        "fractions",
        "decimals",
        "percentages",
        "ratio",
        "basic_algebra",
        "geometry",
        "measurement",
        "time",
        "money",
        "word_problems",
    ),
    "english": (
        "comprehension",
        "vocabulary",
        "grammar",
        "spelling",
        "punctuation",
        "composition",
        "letter_writing",
    ),
    "basic_science": ("living_things", "health", "materials", "energy", "technology"),
    "social_studies": ("family", "culture", "civic_education", "national_values", "environment"),
    "quantitative": ("sequences", "coded_arithmetic", "symbols", "analogies", "puzzles"),
    "verbal": (
        "word_relations",
        "analogies",
        "odd_one_out",
        "letter_sequences",
        "anagrams",
        "codes",
        "alphabetical_order",
    ),
    "composition": ("narrative", "descriptive", "letter_writing"),
    "maths_workings": ("word_problems", "fractions", "measurement", "money"),
}
STATES = (
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno",
    "Cross River", "Delta", "Ebonyi", "Edo", "Ekiti", "Enugu", "FCT", "Gombe", "Imo", "Jigawa",
    "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi", "Kwara", "Lagos", "Nasarawa", "Niger", "Ogun",
    "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba", "Yobe", "Zamfara",
)  # fmt: skip
MAX_CHOICES = 3
MIN_ITEMS, MAX_ITEMS = 5, 100
PIN_TRIES = 5
TOKEN_HOURS = 6
GRACE = timedelta(seconds=30)  # a save in flight at the deadline still counts
COMPOSITION_WORDS = (100, 150)
OFFER_NOTE = "Placed through the {exam} ({route}); score {total}."


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class SectionView:
    id: uuid.UUID
    paper: int
    area: str
    name: str
    minutes: int
    weight: int
    theory: bool
    items: int


@dataclass(frozen=True, slots=True)
class PlacesView:
    institution_id: uuid.UUID
    school: str
    lga: str
    places: int


@dataclass(frozen=True, slots=True)
class ExamView:
    id: uuid.UUID
    kind: str
    kind_name: str
    name: str
    year: int
    provider: str
    institution_id: uuid.UUID | None
    session_id: uuid.UUID
    status: str
    registration_opens: date
    registration_closes: date
    exam_on: date
    venue: str | None
    min_age: int
    age_on: date
    allow_primary5: bool
    cut_off: int
    interview: bool
    shares: dict[str, int]
    sections: list[SectionView]
    places: list[PlacesView]
    candidates: int
    proposed_by: str | None
    approved_by: str | None
    can_manage: bool
    can_register: bool
    can_mark: bool
    can_approve: bool


@dataclass(frozen=True, slots=True)
class ItemView:
    id: uuid.UUID
    area: str
    topic: str
    level: str
    stem: str
    options: list[str]
    answer_key: int | None
    max_marks: int
    status: str
    locked: bool


@dataclass(frozen=True, slots=True)
class CandidateView:
    id: uuid.UUID
    number: str
    name: str
    date_of_birth: date
    sex: str
    year_code: str
    primary_school: str
    state_of_origin: str
    lga: str
    choices: list[str]
    documents: list[str]
    status: str
    locked: bool
    pin: str | None = None  # only when the PIN is issued, for the slip


@dataclass(frozen=True, slots=True)
class Slip:
    exam: str
    number: str
    name: str
    exam_on: date
    venue: str | None
    pin: str
    sections: list[str]


@dataclass(frozen=True, slots=True)
class ResultRow:
    candidate_id: uuid.UUID
    number: str
    name: str
    sections: dict[str, Any]
    total: Decimal
    rank: int | None
    outcome: str
    placed_at: str | None
    route: str | None
    application: str | None


@dataclass(frozen=True, slots=True)
class ItemStat:
    item_id: uuid.UUID
    position: int
    topic: str
    stem: str
    answered: int
    p: float | None
    d: float | None
    choices: list[int]
    key: int
    flags: list[str]


@dataclass(frozen=True, slots=True)
class SectionStats:
    area: str
    name: str
    sat: int
    mean: float | None
    items: list[ItemStat]


@dataclass(frozen=True, slots=True)
class ToMark:
    response_id: uuid.UUID
    section: str
    stem: str
    max_marks: int
    text: str
    words: int
    marks: int | None


# Candidate-facing (the kiosk): no keys, no other candidates.


@dataclass(frozen=True, slots=True)
class KioskSection:
    id: uuid.UUID
    name: str
    paper: int
    minutes: int
    items: int
    state: str  # not_started, in_progress, submitted


@dataclass(frozen=True, slots=True)
class KioskStart:
    token: str
    name: str
    number: str
    exam: str
    sections: list[KioskSection]


@dataclass(frozen=True, slots=True)
class KioskItem:
    id: uuid.UUID
    number: int
    stem: str
    options: list[str]
    theory: bool
    max_marks: int
    choice: int | None  # in display order
    text: str | None
    flagged: bool


@dataclass(frozen=True, slots=True)
class KioskPaper:
    section_id: uuid.UUID
    name: str
    minutes: int
    deadline: datetime
    seconds_left: int
    submitted: bool
    auto_submitted: bool
    answered: int
    items: list[KioskItem] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class FamilyResult:
    exam: str
    number: str
    name: str
    status: str
    published: bool
    total: Decimal | None
    outcome: str | None
    placed_at: str | None
    interview: bool
    application: str | None


# --------------------------------------------------------------------------- helpers


def _words(text: str, field_name: str, limit: int, *, minimum: int = 1) -> str:
    t = " ".join((text or "").split())
    if len(t) < minimum or len(t) > limit:
        raise ValidationFailed(f"{field_name} is {minimum}-{limit} characters")
    return t


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    user = current_context().user_id
    if user is None:
        return False
    d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)
    return d.allowed


async def _require(session: AsyncSession, permission: str, scope_id: uuid.UUID, who: str) -> None:
    if not await _holds(session, permission, scope_id):
        raise Forbidden(f"only {who} can do this")


async def _exam(session: AsyncSession, exam_id: uuid.UUID) -> EntranceExam:
    """Any examination in the tenant: registrars at primary schools read the State's."""
    e = (
        await session.execute(
            select(EntranceExam)
            .where(
                EntranceExam.id == exam_id,
                EntranceExam.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if e is None:
        raise NotFound("entrance examination not found")
    return e


async def _managed(session: AsyncSession, exam_id: uuid.UUID) -> EntranceExam:
    e = await _exam(session, exam_id)
    await _require(session, MANAGE, e.scope_node_id, "the examination's organisers")
    return e


def _status(e: EntranceExam, *allowed: str, doing: str) -> None:
    if e.status not in allowed:
        raise Conflict(f"the examination is {e.status}; {doing} is not possible now")


async def _sections(session: AsyncSession, exam_id: uuid.UUID) -> list[Section]:
    rows = (
        await session.execute(
            select(Section).where(Section.exam_id == exam_id).execution_options(**BYPASS)
        )
    ).scalars()
    # Paper I, then Paper II, then any theory section.
    return sorted(rows, key=lambda s: (s.area in THEORY_AREAS, s.paper, AREAS.index(s.area)))


async def _schools(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Any]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = await session.execute(
        select(Institution).where(Institution.id.in_(wanted)).execution_options(**BYPASS)
    )
    return {i.id: i for i in rows.scalars() if i.tenant_id == current_context().tenant_id}


async def _places(session: AsyncSession, exam_id: uuid.UUID) -> list[Places]:
    return list(
        (
            await session.execute(
                select(Places).where(Places.exam_id == exam_id).execution_options(**BYPASS)
            )
        ).scalars()
    )


async def _logins(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    return await iam.user_names(
        session, current_context().tenant_id, sorted({i for i in ids if i}, key=str)
    )


def _name(c: Candidate) -> str:
    return " ".join(x for x in (c.given_name, c.other_names, c.family_name) if x)


def _section_view(s: Section) -> SectionView:
    return SectionView(
        s.id,
        s.paper,
        s.area,
        AREA_NAMES[s.area],
        s.minutes,
        s.weight,
        s.area in THEORY_AREAS,
        len(s.items),
    )


async def _view(session: AsyncSession, e: EntranceExam) -> ExamView:
    places = await _places(session, e.id)
    schools = await _schools(session, [p.institution_id for p in places])
    count = len(
        (
            await session.execute(
                select(Candidate.id)
                .where(Candidate.exam_id == e.id, Candidate.status != "withdrawn")
                .execution_options(**BYPASS)
            )
        ).all()
    )
    names = await _logins(session, [e.proposed_by, e.approved_by])
    provider = (
        (await _schools(session, [e.institution_id]))[e.institution_id].name
        if e.institution_id
        else "The State"
    )
    scope = e.scope_node_id
    return ExamView(
        e.id,
        e.kind,
        KIND_NAMES[e.kind],
        e.name,
        e.year,
        provider,
        e.institution_id,
        e.session_id,
        e.status,
        e.registration_opens,
        e.registration_closes,
        e.exam_on,
        e.venue,
        e.min_age,
        e.age_on,
        e.allow_primary5,
        e.cut_off,
        e.interview,
        {"merit": e.merit_share, "state": e.state_share, "catchment": e.catchment_share},
        [_section_view(s) for s in await _sections(session, e.id)],
        sorted(
            (
                PlacesView(
                    p.institution_id,
                    schools[p.institution_id].name,
                    schools[p.institution_id].location,
                    p.places,
                )
                for p in places
            ),
            key=lambda v: v.school,
        ),
        count,
        names.get(e.proposed_by) if e.proposed_by else None,
        names.get(e.approved_by) if e.approved_by else None,
        await _holds(session, MANAGE, scope),
        await _holds(session, REGISTER, current_context().scope_node_id),
        await _holds(session, MARK, scope),
        # Whoever proposed the allocation cannot approve it (two people decide places).
        e.proposed_by != current_context().user_id and await _holds(session, APPROVE, scope),
    )


# --------------------------------------------------------------------------- examinations


@dataclass(frozen=True, slots=True)
class ExamIn:
    kind: str
    name: str
    year: int
    session_id: uuid.UUID
    registration_opens: date
    registration_closes: date
    exam_on: date
    age_on: date
    venue: str | None = None
    min_age: int = 10
    allow_primary5: bool = False
    cut_off: int = 50
    interview: bool = False
    shares: tuple[int, int, int] | None = None


def _check_exam(data: ExamIn, institution: bool) -> tuple[int, int, int]:
    if data.kind not in KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(KINDS)}")
    if (data.kind == "school_entrance") != institution:
        raise ValidationFailed(
            "a school sets a school entrance examination; the State sets NCEE and placement"
        )
    if not 2020 <= data.year <= 2100:
        raise ValidationFailed("the year is 2020-2100")
    if not data.registration_opens <= data.registration_closes <= data.exam_on:
        raise ValidationFailed("registration opens, then closes, before the examination")
    if not 8 <= data.min_age <= 14:
        raise ValidationFailed("the minimum age is 8-14")
    if not 0 <= data.cut_off <= 100:
        raise ValidationFailed("the cut-off is 0-100")
    shares = data.shares or DEFAULT_SHARES[data.kind]
    if len(shares) != 3 or min(shares) < 0 or sum(shares) != 100:
        raise ValidationFailed("the merit, state and catchment shares add up to 100")
    if data.kind == "school_entrance" and shares != (100, 0, 0):
        raise ValidationFailed("a school's own examination places on merit alone")
    return shares


async def create_exam(
    session: AsyncSession, data: ExamIn, *, institution_id: uuid.UUID | None = None
) -> ExamView:
    """The State (at its root) or a school (at its own scope) sets up an examination, with the
    standard sections of both papers and the default weights."""
    ctx = current_context()
    shares = _check_exam(data, institution_id is not None)
    if institution_id is not None:
        inst = await academic.institution(session, institution_id)
        scope = inst.scope_node_id
        if "jss" not in await academic.institution_levels(session, inst.id):
            raise ValidationFailed(f"{inst.name} has no junior secondary to admit into")
    else:
        scope = await governance.tenant_root_scope(session, ctx.tenant_id)
    await _require(session, MANAGE, scope, "the State's or the school's examination officers")
    await academic.get_session(session, data.session_id)
    clash = (
        await session.execute(
            select(EntranceExam.id)
            .where(
                EntranceExam.tenant_id == ctx.tenant_id,
                EntranceExam.scope_node_id == scope,
                EntranceExam.kind == data.kind,
                EntranceExam.year == data.year,
            )
            .execution_options(**BYPASS)
        )
    ).first()
    if clash:
        raise Conflict(f"there is already a {KIND_NAMES[data.kind]} for {data.year}")
    e = EntranceExam(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope,
        kind=data.kind,
        institution_id=institution_id,
        name=_words(data.name, "the name", 160, minimum=5),
        year=data.year,
        session_id=data.session_id,
        status="draft",
        registration_opens=data.registration_opens,
        registration_closes=data.registration_closes,
        exam_on=data.exam_on,
        venue=(data.venue or "").strip()[:200] or None,
        min_age=data.min_age,
        age_on=data.age_on,
        allow_primary5=data.allow_primary5,
        cut_off=data.cut_off,
        interview=data.interview,
        merit_share=shares[0],
        state_share=shares[1],
        catchment_share=shares[2],
    )
    session.add(e)
    await session.flush()
    for area in AREAS:
        if area not in THEORY_AREAS:
            session.add(
                Section(
                    tenant_id=e.tenant_id,
                    scope_node_id=scope,
                    exam_id=e.id,
                    paper=PAPER[area],
                    area=area,
                    minutes=60 if PAPER[area] == 1 else 45,
                    weight=WEIGHTS[area],
                    items=[],
                )
            )
    await session.flush()
    return await _view(session, e)


async def exams(session: AsyncSession) -> list[ExamView]:
    """The examinations this person can see: those of the State and of their own schools."""
    ctx = current_context()
    rows = (
        await session.execute(
            select(EntranceExam)
            .where(EntranceExam.tenant_id == ctx.tenant_id)
            .order_by(EntranceExam.year.desc(), EntranceExam.name)
            .execution_options(**BYPASS)
        )
    ).scalars()
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    out = []
    for e in rows:
        if await governance.is_within(session, ctx.scope_node_id, e.scope_node_id) or (
            e.scope_node_id == root and e.status != "draft"
        ):
            out.append(await _view(session, e))
    return out


async def get_exam(session: AsyncSession, exam_id: uuid.UUID) -> ExamView:
    e = await _exam(session, exam_id)
    if e.status == "draft" and not await _holds(session, MANAGE, e.scope_node_id):
        raise NotFound("entrance examination not found")
    return await _view(session, e)


async def update_section(
    session: AsyncSession,
    exam_id: uuid.UUID,
    area: str,
    *,
    minutes: int | None = None,
    weight: int | None = None,
    items: Sequence[uuid.UUID] | None = None,
    remove: bool = False,
) -> ExamView:
    """Set a section's time, weight and items, or add or remove a theory section (a school's
    own test only). Only while the examination is a draft."""
    e = await _managed(session, exam_id)
    _status(e, "draft", doing="changing a section")
    if area not in AREAS:
        raise ValidationFailed(f"the area is one of {', '.join(AREAS)}")
    by_area = {s.area: s for s in await _sections(session, e.id)}
    s = by_area.get(area)
    if area in THEORY_AREAS and e.kind != "school_entrance":
        raise ValidationFailed("only a school's own examination has a theory section")
    if remove:
        if s is None:
            raise NotFound("there is no such section")
        if len(by_area) == 1:
            raise Conflict("an examination keeps at least one section")
        await session.delete(s)
        await session.flush()
        return await _view(session, e)
    if s is None:
        s = Section(
            tenant_id=e.tenant_id,
            scope_node_id=e.scope_node_id,
            exam_id=e.id,
            paper=PAPER[area],
            area=area,
            minutes=45,
            weight=WEIGHTS[area],
            items=[],
        )
        session.add(s)
    if minutes is not None:
        if not 45 <= minutes <= 60:
            raise ValidationFailed("a section lasts 45-60 minutes")
        s.minutes = minutes
    if weight is not None:
        if not 1 <= weight <= 5:
            raise ValidationFailed("the weight is 1-5")
        s.weight = weight
    if items is not None:
        chosen = list(dict.fromkeys(items))
        if len(chosen) > MAX_ITEMS:
            raise ValidationFailed(f"a section has at most {MAX_ITEMS} items")
        bank = {i.id: i for i in await _bank(session, e.scope_node_id, area)}
        for i in chosen:
            if i not in bank:
                raise ValidationFailed(
                    f"every item is a ready {AREA_NAMES[area]} item in the examination's bank"
                )
        s.items = [str(i) for i in chosen]
    await session.flush()
    return await _view(session, e)


async def set_places(
    session: AsyncSession, exam_id: uuid.UUID, institution_id: uuid.UUID, places: int
) -> ExamView:
    """A receiving school's JSS 1 places (0 removes it). Before results are published."""
    e = await _managed(session, exam_id)
    _status(e, "draft", "open", "sitting", "marking", doing="changing places")
    if e.institution_id and institution_id != e.institution_id:
        raise ValidationFailed("a school's own examination fills only its own places")
    inst = (await _schools(session, [institution_id])).get(institution_id)
    if inst is None:
        raise NotFound("institution not found")
    if "jss" not in await academic.institution_levels(session, inst.id):
        raise ValidationFailed(f"{inst.name} has no junior secondary to admit into")
    if not 0 <= places <= 2000:
        raise ValidationFailed("places are 0-2000")
    row = next((p for p in await _places(session, e.id) if p.institution_id == inst.id), None)
    if places == 0:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(
            Places(
                tenant_id=e.tenant_id,
                scope_node_id=e.scope_node_id,
                exam_id=e.id,
                institution_id=inst.id,
                places=places,
            )
        )
    else:
        row.places = places
    await session.flush()
    return await _view(session, e)


async def _lock_items(session: AsyncSession, sections: list[Section]) -> None:
    ids = [uuid.UUID(i) for s in sections for i in s.items]
    for item in (
        await session.execute(select(Item).where(Item.id.in_(ids)).execution_options(**BYPASS))
    ).scalars():
        item.locked = True


async def advance(session: AsyncSession, exam_id: uuid.UUID, action: str) -> ExamView:
    """Move the examination on: open registration, start the sitting, end it, publish."""
    e = await _managed(session, exam_id)
    sections = await _sections(session, e.id)
    if action == "open":
        _status(e, "draft", doing="opening registration")
        for s in sections:
            if len(s.items) < MIN_ITEMS:
                raise Conflict(
                    f"{AREA_NAMES[s.area]} has {len(s.items)} items; it needs {MIN_ITEMS} or more"
                )
        if not await _places(session, e.id):
            raise Conflict("say which schools offer places, and how many")
        await _lock_items(session, sections)
        e.status = "open"
    elif action == "start":
        _status(e, "open", doing="starting the sitting")
        e.status = "sitting"
    elif action == "end":
        _status(e, "sitting", doing="ending the sitting")
        await _end_sitting(session, e)
        e.status = "marking"
    elif action == "publish":
        _status(e, "marking", doing="publishing results")
        waiting = await _unmarked(session, e, sections)
        if waiting:
            raise Conflict(f"{waiting} theory answers are still to be marked")
        await _score(session, e, sections)
        e.status = "published"
        await _tell_families(session, e, "Entrance examination results", "/my-entrance")
    else:
        raise ValidationFailed("the action is open, start, end or publish")
    await session.flush()
    return await _view(session, e)


# --------------------------------------------------------------------------- item bank


@dataclass(frozen=True, slots=True)
class ItemIn:
    area: str
    topic: str
    level: str
    stem: str
    options: Sequence[str] = ()
    answer_key: int | None = None
    max_marks: int = 1


def _check_item(data: ItemIn) -> tuple[str, list[str], int | None, int]:
    if data.area not in AREAS:
        raise ValidationFailed(f"the area is one of {', '.join(AREAS)}")
    if data.topic not in SYLLABUS[data.area]:
        raise ValidationFailed(
            f"the topic is one of {', '.join(SYLLABUS[data.area])} for {AREA_NAMES[data.area]}"
        )
    if data.level not in LEVELS:
        raise ValidationFailed("the level is P4, P5 or P6")
    stem = _words(data.stem, "the question", 1000, minimum=5)
    if data.area in THEORY_AREAS:
        if data.options or data.answer_key is not None:
            raise ValidationFailed("a theory question has no options or key")
        if not 2 <= data.max_marks <= 50:
            raise ValidationFailed("a theory question carries 2-50 marks")
        return stem, [], None, data.max_marks
    options = [" ".join(o.split()) for o in data.options]
    if not 4 <= len(options) <= 5 or any(not o or len(o) > 200 for o in options):
        raise ValidationFailed("a multiple-choice question has 4 or 5 options of 1-200 characters")
    if len({o.casefold() for o in options}) != len(options):
        raise ValidationFailed("the options are all different")
    if data.answer_key is None or not 0 <= data.answer_key < len(options):
        raise ValidationFailed("give the key: the number of the correct option")
    return stem, options, data.answer_key, 1


def _item_view(i: Item) -> ItemView:
    return ItemView(
        i.id,
        i.area,
        i.topic,
        i.level,
        i.stem,
        list(i.options),
        i.answer_key,
        i.max_marks,
        i.status,
        i.locked,
    )


async def _bank_scope(session: AsyncSession) -> uuid.UUID:
    scope = current_context().scope_node_id
    await _require(session, MANAGE, scope, "the examination's organisers")
    return scope


async def add_item(session: AsyncSession, data: ItemIn) -> ItemView:
    """Write a question into the bank of the person's own scope (the State's, or the school's)."""
    scope = await _bank_scope(session)
    stem, options, key, marks = _check_item(data)
    i = Item(
        scope_node_id=scope,
        area=data.area,
        topic=data.topic,
        level=data.level,
        stem=stem,
        options=options,
        answer_key=key,
        max_marks=marks,
        status="ready",
        locked=False,
    )
    session.add(i)
    await session.flush()
    return _item_view(i)


async def _item(session: AsyncSession, item_id: uuid.UUID) -> Item:
    await _bank_scope(session)
    i = (await session.execute(select(Item).where(Item.id == item_id))).scalar_one_or_none()
    if i is None:
        raise NotFound("item not found")
    return i


async def update_item(session: AsyncSession, item_id: uuid.UUID, data: ItemIn) -> ItemView:
    i = await _item(session, item_id)
    if i.locked:
        raise Conflict(
            "this item has been used in an examination and cannot change",
            next_action="Retire it and write a new item.",
        )
    if data.area != i.area:
        raise ValidationFailed("an item keeps its area")
    i.stem, i.options, i.answer_key, i.max_marks = _check_item(data)
    i.topic, i.level = data.topic, data.level
    await session.flush()
    return _item_view(i)


async def retire_item(session: AsyncSession, item_id: uuid.UUID) -> ItemView:
    i = await _item(session, item_id)
    i.status = "retired"
    await session.flush()
    return _item_view(i)


async def _bank(session: AsyncSession, scope: uuid.UUID, area: str | None) -> list[Item]:
    q = select(Item).where(
        Item.tenant_id == current_context().tenant_id,
        Item.scope_node_id == scope,
        Item.status == "ready",
    )
    if area:
        q = q.where(Item.area == area)
    return list((await session.execute(q.execution_options(**BYPASS))).scalars())


async def items(session: AsyncSession, *, area: str | None = None) -> list[ItemView]:
    scope = await _bank_scope(session)
    rows = await _bank(session, scope, area)
    return [_item_view(i) for i in sorted(rows, key=lambda i: (i.area, i.topic, i.created_at))]


# --------------------------------------------------------------------------- candidates


@dataclass(frozen=True, slots=True)
class CandidateIn:
    given_name: str
    family_name: str
    date_of_birth: date
    sex: str
    year_code: str
    primary_school: str
    state_of_origin: str
    lga: str
    guardian_name: str
    guardian_phone: str
    guardian_relationship: str
    documents: Sequence[str] = ()
    choices: Sequence[uuid.UUID] = ()
    other_names: str | None = None
    guardian_email: str | None = None
    learner_id: uuid.UUID | None = None


def _age(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def eligibility(e: EntranceExam, data: CandidateIn, final: str = "P6") -> list[str]:
    """Why a pupil cannot sit this examination; empty when they can. ``final`` is the last
    primary year where the school stands: Primary 5 in Army and Command Schools (ADR-049)."""
    reasons = []
    if final == "P5":
        if data.year_code != "P5":
            reasons.append("only Primary 5 pupils may sit")
        records = "Primary 4 and 5"
    else:
        years = ("P5", "P6") if e.allow_primary5 else ("P6",)
        if data.year_code not in years:
            reasons.append(
                "only Primary 6 pupils"
                + (" and advanced Primary 5 pupils" if e.allow_primary5 else "")
                + " may sit"
            )
        records = "Primary 5 and 6"
    if _age(data.date_of_birth, e.age_on) < e.min_age:
        reasons.append(f"the pupil must be {e.min_age} or older on {e.age_on:%d %B %Y}")
    docs = set(data.documents)
    if not docs & {"birth_certificate", "age_declaration"}:
        reasons.append("see a birth certificate or a sworn declaration of age")
    if "ca_records" not in docs:
        reasons.append(f"see the {records} continuous assessment records")
    return reasons


def _pin_hash(candidate_id: uuid.UUID, pin: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), candidate_id.bytes, 20_000)


def _new_pin(c: Candidate) -> str:
    pin = f"{secrets.randbelow(10**6):06d}"
    c.pin_hash, c.pin_failures = _pin_hash(c.id, pin), 0
    c.token_hash = c.token_expires = None
    return pin


async def _candidate_view(
    session: AsyncSession, c: Candidate, pin: str | None = None
) -> CandidateView:
    schools = await _schools(session, [uuid.UUID(x) for x in c.choices])
    return CandidateView(
        c.id,
        c.number,
        _name(c),
        c.date_of_birth,
        c.sex,
        c.year_code,
        c.primary_school,
        c.state_of_origin,
        c.lga,
        [schools[uuid.UUID(x)].name for x in c.choices],
        list(c.documents),
        c.status,
        c.pin_failures >= PIN_TRIES,
        pin,
    )


async def register(session: AsyncSession, exam_id: uuid.UUID, data: CandidateIn) -> CandidateView:
    """A registrar registers a pupil, after checking eligibility. The PIN is shown once, for the
    slip; it is kept only as a hash."""
    e = await _exam(session, exam_id)
    ctx = current_context()
    await _require(session, REGISTER, ctx.scope_node_id, "registrars")
    if e.institution_id is None and e.status == "draft":
        raise NotFound("entrance examination not found")
    if e.institution_id is not None and e.scope_node_id != ctx.scope_node_id:
        raise Forbidden("only the school's own registrars register for its examination")
    _status(e, "open", doing="registration")
    if not e.registration_opens <= today() <= e.registration_closes:
        raise Conflict(
            f"registration is open {e.registration_opens:%d %B} to {e.registration_closes:%d %B %Y}"
        )
    applicant = learners.check_applicant(
        learners.ApplicationIn(
            session_id=e.session_id,
            year_code="JSS1",
            given_name=data.given_name,
            family_name=data.family_name,
            other_names=data.other_names,
            date_of_birth=data.date_of_birth,
            sex=data.sex,
            guardian_name=data.guardian_name,
            guardian_phone=data.guardian_phone,
            guardian_email=data.guardian_email,
            guardian_relationship=data.guardian_relationship,
        )
    )
    unknown = set(data.documents) - set(DOCUMENTS)
    if unknown:
        raise ValidationFailed(f"documents are among {', '.join(DOCUMENTS)}")
    jss1 = await academic.get_session(session, e.session_id)
    final = await academic.last_primary_year(session, e.scope_node_id, jss1.name)
    reasons = eligibility(e, data, final.code)
    if reasons:
        raise ValidationFailed("not eligible: " + "; ".join(reasons))
    if data.state_of_origin not in STATES:
        raise ValidationFailed("give the state of origin")
    lga = _words(data.lga, "the local government area", 64)
    school = _words(data.primary_school, "the primary school", 200)
    offered = {p.institution_id for p in await _places(session, e.id)}
    choices = list(dict.fromkeys(data.choices)) or ([e.institution_id] if e.institution_id else [])
    if not 1 <= len(choices) <= MAX_CHOICES:
        raise ValidationFailed(f"choose 1-{MAX_CHOICES} schools, in order")
    if not set(choices) <= offered:
        raise ValidationFailed("each choice is a school offering places through this examination")
    if data.learner_id is not None:
        found = (
            await session.execute(select(Learner.id).where(Learner.id == data.learner_id))
        ).first()
        if found is None:
            raise NotFound("learner not found")
        twice = (
            await session.execute(
                select(Candidate.id)
                .where(Candidate.exam_id == e.id, Candidate.learner_id == data.learner_id)
                .execution_options(**BYPASS)
            )
        ).first()
        if twice:
            raise Conflict("this pupil is already registered")
    seq = await next_value(session, ctx.tenant_id, f"ent.{e.id.hex[:24]}")
    c = Candidate(
        id=uuid7(),
        exam_id=e.id,
        number=f"{PREFIX[e.kind]}{e.year % 100:02d}{seq:05d}",
        learner_id=data.learner_id,
        given_name=applicant.given_name,
        family_name=applicant.family_name,
        other_names=applicant.other_names,
        date_of_birth=applicant.date_of_birth,
        sex=applicant.sex,
        year_code=data.year_code,
        primary_school=school,
        state_of_origin=data.state_of_origin,
        lga=lga,
        choices=[str(i) for i in choices],
        documents=sorted(set(data.documents)),
        guardian_name=applicant.guardian_name,
        guardian_phone=applicant.guardian_phone,
        guardian_email=applicant.guardian_email,
        guardian_relationship=applicant.guardian_relationship,
        status="registered",
        registered_by=ctx.user_id,
        pin_hash=b"",
    )
    pin = _new_pin(c)
    session.add(c)
    await session.flush()
    return await _candidate_view(session, c, pin)


async def _candidate(session: AsyncSession, candidate_id: uuid.UUID) -> Candidate:
    c = (
        await session.execute(select(Candidate).where(Candidate.id == candidate_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("candidate not found")
    return c


async def _registrar_or_manager(session: AsyncSession, c: Candidate, e: EntranceExam) -> None:
    if not (
        await _holds(session, REGISTER, c.scope_node_id)
        or await _holds(session, MANAGE, e.scope_node_id)
    ):
        raise Forbidden("only registrars and the examination's organisers can do this")


async def candidates(session: AsyncSession, exam_id: uuid.UUID) -> list[CandidateView]:
    """The candidates this person registered (their school's) or, for organisers, all."""
    e = await _exam(session, exam_id)
    q = select(Candidate).where(Candidate.exam_id == e.id).order_by(Candidate.number)
    if await _holds(session, MANAGE, e.scope_node_id):
        q = q.execution_options(**BYPASS)
    elif not await _holds(session, REGISTER, current_context().scope_node_id):
        raise Forbidden("only registrars and the examination's organisers can see candidates")
    return [await _candidate_view(session, c) for c in (await session.execute(q)).scalars()]


async def reissue_pin(session: AsyncSession, candidate_id: uuid.UUID) -> Slip:
    """A new PIN for a lost slip or a locked sign-in; the old one stops working."""
    c = await _candidate(session, candidate_id)
    e = await _exam(session, c.exam_id)
    await _registrar_or_manager(session, c, e)
    _status(e, "open", "sitting", doing="reissuing a PIN")
    pin = _new_pin(c)
    await session.flush()
    return Slip(
        e.name,
        c.number,
        _name(c),
        e.exam_on,
        e.venue,
        pin,
        [
            f"Paper {'I' if s.paper == 1 else 'II'}: {AREA_NAMES[s.area]}, {s.minutes} minutes"
            for s in await _sections(session, e.id)
        ],
    )


async def withdraw(session: AsyncSession, candidate_id: uuid.UUID) -> CandidateView:
    c = await _candidate(session, candidate_id)
    e = await _exam(session, c.exam_id)
    await _registrar_or_manager(session, c, e)
    _status(e, "open", doing="withdrawing a candidate")
    c.status, c.token_hash = "withdrawn", None
    await session.flush()
    return await _candidate_view(session, c)


# --------------------------------------------------------------------------- the CBT kiosk


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class Kiosk:
    """The kiosk acts for the tenant named by its code, with no signed-in user."""

    def __init__(self, session: AsyncSession, tenant_code: str) -> None:
        self._session, self._code = session, tenant_code
        self._open: list[Any] = []

    async def __aenter__(self) -> None:
        tenant, root = await _tenant(self._session, self._code)
        cm = use_context(RequestContext(tenant, root, None, system=True))
        cm.__enter__()
        self._open.append(cm)

    async def __aexit__(self, *exc: Any) -> None:
        self._open.pop().__exit__(*exc)


async def _tenant(session: AsyncSession, tenant_code: str) -> tuple[uuid.UUID, uuid.UUID]:
    t = await governance.tenant_by_code(session, tenant_code.strip().upper())
    if t is None:
        raise Forbidden("the examination number or PIN is not right")
    return t.id, t.root_scope_node_id


async def _attempts(session: AsyncSession, candidate_id: uuid.UUID) -> dict[uuid.UUID, Attempt]:
    rows = await session.execute(
        select(Attempt).where(Attempt.candidate_id == candidate_id).execution_options(**BYPASS)
    )
    return {a.section_id: a for a in rows.scalars()}


async def _by_number(session: AsyncSession, number: str) -> Candidate | None:
    return (
        await session.execute(
            select(Candidate)
            .where(
                Candidate.tenant_id == current_context().tenant_id,
                Candidate.number == number.strip().upper(),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def _check_pin(session: AsyncSession, number: str, pin: str) -> Candidate:
    """The candidate with this number and PIN; five wrong PINs lock the sign-in until a
    registrar reissues the PIN. Failures are counted in the caller's transaction."""
    c = await _by_number(session, number)
    wrong = Forbidden("the examination number or PIN is not right")
    if c is None or c.status == "withdrawn":
        raise wrong
    if c.pin_failures >= PIN_TRIES:
        raise Forbidden(
            "this sign-in is locked after too many wrong PINs",
            next_action="Ask the invigilator for a new PIN.",
        )
    if not secrets.compare_digest(_pin_hash(c.id, pin.strip()), c.pin_hash):
        c.pin_failures += 1
        await session.flush()
        raise wrong
    return c


async def kiosk_start(
    session: AsyncSession, *, tenant_code: str, number: str, pin: str
) -> KioskStart | Forbidden:
    """Sign in at the kiosk. A wrong PIN is returned (not raised) so that the count of wrong
    PINs is committed."""
    async with Kiosk(session, tenant_code):
        try:
            c = await _check_pin(session, number, pin)
        except Forbidden as exc:
            return exc
        e = await _exam(session, c.exam_id)
        if e.status != "sitting":
            raise Conflict("the examination is not being sat now")
        token = secrets.token_urlsafe(32)
        c.token_hash, c.token_expires = _token_hash(token), utcnow() + timedelta(hours=TOKEN_HOURS)
        await session.flush()
        done = await _attempts(session, c.id)
        return KioskStart(
            token,
            _name(c),
            c.number,
            e.name,
            [
                KioskSection(
                    s.id,
                    AREA_NAMES[s.area],
                    s.paper,
                    s.minutes,
                    len(s.items),
                    _state(done.get(s.id)),
                )
                for s in await _sections(session, e.id)
            ],
        )


def _state(a: Attempt | None) -> str:
    if a is None:
        return "not_started"
    return "submitted" if a.submitted_at else "in_progress"


async def _by_token(session: AsyncSession, token: str) -> tuple[Candidate, EntranceExam]:
    c = (
        await session.execute(
            select(Candidate)
            .where(
                Candidate.tenant_id == current_context().tenant_id,
                Candidate.token_hash == _token_hash(token),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None or c.token_expires is None or c.token_expires < utcnow():
        raise Forbidden("sign in again with your examination number and PIN")
    # Tokens are given only while the examination is sat and cleared when it ends.
    return c, await _exam(session, c.exam_id)


def _seed(attempt_id: uuid.UUID) -> random.Random:
    seed = int.from_bytes(hashlib.sha256(attempt_id.bytes).digest()[:8], "big")
    return random.Random(seed)  # noqa: S311 - a reproducible shuffle, not a secret


def _submit(a: Attempt, *, auto: bool) -> None:
    if a.submitted_at is None:
        a.submitted_at, a.auto_submitted = min(utcnow(), a.deadline), auto


async def _responses(session: AsyncSession, attempt_id: uuid.UUID) -> dict[uuid.UUID, Response]:
    rows = await session.execute(
        select(Response).where(Response.attempt_id == attempt_id).execution_options(**BYPASS)
    )
    return {r.item_id: r for r in rows.scalars()}


async def _items_of(session: AsyncSession, ids: Iterable[str]) -> dict[uuid.UUID, Item]:
    wanted = [uuid.UUID(i) for i in ids]
    rows = await session.execute(
        select(Item).where(Item.id.in_(wanted)).execution_options(**BYPASS)
    )
    return {i.id: i for i in rows.scalars()}


async def _paper(session: AsyncSession, s: Section, a: Attempt) -> KioskPaper:
    if a.submitted_at is None and utcnow() > a.deadline + GRACE:
        _submit(a, auto=True)
        await session.flush()
    answers = await _responses(session, a.id)
    bank = await _items_of(session, a.order)
    out = []
    for n, raw in enumerate(a.order, start=1):
        item = bank[uuid.UUID(raw)]
        order = a.option_order.get(raw, [])
        r = answers.get(item.id)
        out.append(
            KioskItem(
                item.id,
                n,
                item.stem,
                [item.options[i] for i in order],
                item.answer_key is None,
                item.max_marks,
                order.index(r.choice) if r and r.choice is not None else None,
                r.text if r else None,
                bool(r and r.flagged),
            )
        )
    left = max(0, int((a.deadline - utcnow()).total_seconds()))
    return KioskPaper(
        s.id,
        AREA_NAMES[s.area],
        s.minutes,
        a.deadline,
        0 if a.submitted_at else left,
        a.submitted_at is not None,
        a.auto_submitted,
        sum(1 for r in answers.values() if r.choice is not None or r.text),
        [] if a.submitted_at else out,
    )


async def _kiosk_section(
    session: AsyncSession, token: str, section_id: uuid.UUID
) -> tuple[Candidate, Section, Attempt | None]:
    c, e = await _by_token(session, token)
    s = next((x for x in await _sections(session, e.id) if x.id == section_id), None)
    if s is None:
        raise NotFound("section not found")
    return c, s, (await _attempts(session, c.id)).get(s.id)


async def open_section(session: AsyncSession, token: str, section_id: uuid.UUID) -> KioskPaper:
    """Start a section (the clock starts now) or come back to it. Items and options are in the
    candidate's own order."""
    c, s, a = await _kiosk_section(session, token, section_id)
    if a is None:
        now = utcnow()
        a = Attempt(
            id=uuid7(),
            tenant_id=c.tenant_id,
            scope_node_id=c.scope_node_id,
            candidate_id=c.id,
            section_id=s.id,
            mode="cbt",
            started_at=now,
            deadline=now + timedelta(minutes=s.minutes),
        )
        rng = _seed(a.id)
        order = list(s.items)
        rng.shuffle(order)
        bank = await _items_of(session, order)
        options = {}
        for raw in order:
            idx = list(range(len(bank[uuid.UUID(raw)].options)))
            rng.shuffle(idx)
            options[raw] = idx
        a.order, a.option_order = order, options
        session.add(a)
        c.status = "sat"
        await session.flush()
    return await _paper(session, s, a)


async def save_answer(
    session: AsyncSession,
    token: str,
    section_id: uuid.UUID,
    item_id: uuid.UUID,
    *,
    choice: int | None = None,
    text: str | None = None,
    flagged: bool = False,
) -> KioskPaper:
    """Keep one answer as the candidate goes. ``choice`` is the option's place on the screen."""
    _, s, a = await _kiosk_section(session, token, section_id)
    if a is None:
        raise Conflict("start the section first")
    late = utcnow() > a.deadline + GRACE
    if late or a.submitted_at:
        if late:
            _submit(a, auto=True)
            await session.flush()
        raise Conflict("time is up: this section has been handed in")
    raw = str(item_id)
    if raw not in a.order:
        raise NotFound("item not found")
    item = (await _items_of(session, [raw]))[item_id]
    canonical: int | None = None
    if item.answer_key is None:
        if choice is not None:
            raise ValidationFailed("write the answer")
        text = (text or "").strip()[:4000] or None
    else:
        if text:
            raise ValidationFailed("choose an option")
        if choice is not None:
            order = a.option_order[raw]
            if not 0 <= choice < len(order):
                raise ValidationFailed("choose one of the options")
            canonical = order[choice]
    r = (await _responses(session, a.id)).get(item_id)
    if r is None:
        r = Response(
            tenant_id=a.tenant_id,
            scope_node_id=a.scope_node_id,
            attempt_id=a.id,
            item_id=item_id,
        )
        session.add(r)
    r.choice, r.text, r.flagged, r.saved_at = canonical, text, flagged, utcnow()
    await session.flush()
    return await _paper(session, s, a)


async def hand_in(session: AsyncSession, token: str, section_id: uuid.UUID) -> KioskPaper:
    _, s, a = await _kiosk_section(session, token, section_id)
    if a is None:
        raise Conflict("start the section first")
    _submit(a, auto=utcnow() > a.deadline + GRACE)
    await session.flush()
    return await _paper(session, s, a)


async def kiosk_result(
    session: AsyncSession, *, tenant_code: str, number: str, pin: str
) -> FamilyResult | Forbidden:
    """A family checks the result with the slip, once results are published."""
    async with Kiosk(session, tenant_code):
        try:
            c = await _check_pin(session, number, pin)
        except Forbidden as exc:
            return exc
        return (await _family_results(session, [c]))[0]


# --------------------------------------------------------------------------- OMR and the end


async def import_omr(session: AsyncSession, exam_id: uuid.UUID, text: str) -> dict[str, Any]:
    """Answer sheets read by the OMR scanner, as CSV: ``number,area,answers``, where answers are
    the letters chosen in the section's canonical order (``-`` for none). A sheet already
    imported or sat on the CBT is skipped and reported."""
    e = await _managed(session, exam_id)
    _status(e, "sitting", "marking", doing="importing answer sheets")
    sections = {s.area: s for s in await _sections(session, e.id)}
    reader = csv.DictReader(io.StringIO(text))
    if set(reader.fieldnames or ()) != {"number", "area", "answers"}:
        raise ValidationFailed("the columns are number, area, answers")
    imported, problems = 0, []
    for n, row in enumerate(reader, start=2):
        c = await _by_number(session, row["number"] or "")
        s = sections.get((row["area"] or "").strip())
        answers = (row["answers"] or "").strip().upper()
        if c is None or c.exam_id != e.id or c.status == "withdrawn":
            problems.append(f"line {n}: no such candidate")
            continue
        if s is None or s.area in THEORY_AREAS:
            problems.append(f"line {n}: no such multiple-choice section")
            continue
        if len(answers) != len(s.items) or not set(answers) <= set("ABCDE-"):
            problems.append(f"line {n}: {len(s.items)} answers, each A-E or -")
            continue
        if s.id in await _attempts(session, c.id):
            problems.append(f"line {n}: already recorded")
            continue
        now = utcnow()
        a = Attempt(
            tenant_id=c.tenant_id,
            scope_node_id=c.scope_node_id,
            candidate_id=c.id,
            section_id=s.id,
            mode="omr",
            started_at=now,
            deadline=now,
            submitted_at=now,
            order=list(s.items),
            option_order={},
        )
        session.add(a)
        await session.flush()
        for raw, letter in zip(s.items, answers, strict=True):
            if letter != "-":
                session.add(
                    Response(
                        tenant_id=a.tenant_id,
                        scope_node_id=a.scope_node_id,
                        attempt_id=a.id,
                        item_id=uuid.UUID(raw),
                        choice="ABCDE".index(letter),
                        saved_at=now,
                    )
                )
        c.status = "sat"
        imported += 1
    await session.flush()
    return {"imported": imported, "problems": problems}


async def _all_candidates(session: AsyncSession, exam_id: uuid.UUID) -> list[Candidate]:
    rows = await session.execute(
        select(Candidate)
        .where(Candidate.exam_id == exam_id, Candidate.status != "withdrawn")
        .order_by(Candidate.number)
        .execution_options(**BYPASS)
    )
    return list(rows.scalars())


async def _end_sitting(session: AsyncSession, e: EntranceExam) -> None:
    for c in await _all_candidates(session, e.id):
        c.token_hash = c.token_expires = None
        done = await _attempts(session, c.id)
        for a in done.values():
            _submit(a, auto=True)
        if not done:
            c.status = "absent"


# --------------------------------------------------------------------------- marking


async def _theory_responses(
    session: AsyncSession, e: EntranceExam, sections: list[Section]
) -> list[tuple[Section, Response, Item]]:
    out = []
    for s in sections:
        if s.area not in THEORY_AREAS:
            continue
        bank = await _items_of(session, s.items)
        rows = await session.execute(
            select(Response)
            .join(Attempt, Attempt.id == Response.attempt_id)
            .where(Attempt.section_id == s.id)
            .order_by(Response.saved_at, Response.id)
            .execution_options(**BYPASS)
        )
        out += [(s, r, bank[r.item_id]) for r in rows.scalars() if r.text]
    return out


async def _unmarked(session: AsyncSession, e: EntranceExam, sections: list[Section]) -> int:
    return sum(1 for _, r, _ in await _theory_responses(session, e, sections) if r.marks is None)


async def to_mark(session: AsyncSession, exam_id: uuid.UUID) -> list[ToMark]:
    """Theory answers, without the candidate's name or number: marking is blind."""
    e = await _exam(session, exam_id)
    await _require(session, MARK, e.scope_node_id, "examiners")
    _status(e, "marking", doing="marking")
    return [
        ToMark(
            r.id,
            AREA_NAMES[s.area],
            item.stem,
            item.max_marks,
            r.text or "",
            len((r.text or "").split()),
            r.marks,
        )
        for s, r, item in await _theory_responses(session, e, await _sections(session, e.id))
    ]


async def mark(
    session: AsyncSession, exam_id: uuid.UUID, response_id: uuid.UUID, marks: int
) -> list[ToMark]:
    e = await _exam(session, exam_id)
    await _require(session, MARK, e.scope_node_id, "examiners")
    _status(e, "marking", doing="marking")
    found = next(
        (
            (r, item)
            for _, r, item in await _theory_responses(session, e, await _sections(session, e.id))
            if r.id == response_id
        ),
        None,
    )
    if found is None:
        raise NotFound("answer not found")
    r, item = found
    if not 0 <= marks <= item.max_marks:
        raise ValidationFailed(f"the marks are 0-{item.max_marks}")
    r.marks, r.marked_by = marks, current_context().user_id
    await session.flush()
    return await to_mark(session, exam_id)


# --------------------------------------------------------------------------- results


def _pct(got: int, out_of: int) -> Decimal:
    return (Decimal(100) * got / out_of).quantize(Decimal("0.01"), ROUND_HALF_UP)


async def _section_score(session: AsyncSession, s: Section, a: Attempt | None) -> Decimal:
    bank = await _items_of(session, s.items)
    out_of = sum(i.max_marks for i in bank.values())
    if a is None:
        return Decimal(0)
    got = 0
    for r in (await _responses(session, a.id)).values():
        item = bank[r.item_id]
        if item.answer_key is None:
            got += r.marks or 0
        elif r.choice == item.answer_key:
            got += 1
    return _pct(got, out_of)


async def _score(session: AsyncSession, e: EntranceExam, sections: list[Section]) -> None:
    weight = sum(s.weight for s in sections)
    scored = []
    for c in await _all_candidates(session, e.id):
        done = await _attempts(session, c.id)
        marks = {s.area: await _section_score(session, s, done.get(s.id)) for s in sections}
        weighted = sum((marks[s.area] * s.weight for s in sections), Decimal(0))
        total = (weighted / weight).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if c.status == "absent":
            outcome = "absent"
        else:
            outcome = "qualified" if total >= e.cut_off else "below_cut_off"
        core = marks.get("english", Decimal(0)) + marks.get("mathematics", Decimal(0))
        scored.append((c, marks, total, outcome, core))
    scored.sort(key=lambda x: (-x[2], -x[4], x[0].number))
    for rank, (c, marks, total, outcome, _) in enumerate(scored, start=1):
        session.add(
            Result(
                tenant_id=c.tenant_id,
                scope_node_id=c.scope_node_id,
                exam_id=e.id,
                candidate_id=c.id,
                sections={k: str(v) for k, v in marks.items()},
                total=total,
                rank=rank if outcome != "absent" else None,
                outcome=outcome,
            )
        )
    await session.flush()


async def _results(session: AsyncSession, exam_id: uuid.UUID) -> list[Result]:
    rows = await session.execute(
        select(Result).where(Result.exam_id == exam_id).execution_options(**BYPASS)
    )
    return sorted(rows.scalars(), key=lambda r: (r.rank is None, r.rank or 0))


async def results(session: AsyncSession, exam_id: uuid.UUID) -> list[ResultRow]:
    """The ranked results, for the organisers; a registrar sees their own school's pupils."""
    e = await _exam(session, exam_id)
    _status(e, "published", "placed", doing="reading results")
    manager = await _holds(session, MANAGE, e.scope_node_id) or await _holds(
        session, APPROVE, e.scope_node_id
    )
    if not manager and not await _holds(session, REGISTER, current_context().scope_node_id):
        raise Forbidden("only registrars and the examination's organisers can see results")
    mine = (
        None
        if manager
        else set(
            (await session.execute(select(Candidate.id).where(Candidate.exam_id == e.id))).scalars()
        )
    )
    rows = [r for r in await _results(session, e.id) if mine is None or r.candidate_id in mine]
    cands = {c.id: c for c in await _all_candidates(session, e.id)}
    schools = await _schools(session, [r.placed_at for r in rows if r.placed_at])
    refs = await learners.application_references(
        session, [r.application_id for r in rows if r.application_id]
    )
    return [
        ResultRow(
            r.candidate_id,
            cands[r.candidate_id].number,
            _name(cands[r.candidate_id]),
            dict(r.sections),
            r.total,
            r.rank,
            r.outcome,
            schools[r.placed_at].name if r.placed_at else None,
            r.route,
            refs.get(r.application_id) if r.application_id else None,
        )
        for r in rows
    ]


async def results_csv(session: AsyncSession, exam_id: uuid.UUID) -> str:
    rows = await results(session, exam_id)
    areas = [s.area for s in await _sections(session, exam_id)]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["rank", "number", "name", *areas, "total", "outcome", "placed_at", "route"])
    for r in rows:
        w.writerow(
            [
                r.rank or "",
                r.number,
                r.name,
                *(r.sections.get(a, "") for a in areas),
                r.total,
                r.outcome,
                r.placed_at or "",
                r.route or "",
            ]
        )
    return out.getvalue()


def _flags(p: float, d: float | None, choices: list[int], key: int) -> list[str]:
    flags = []
    if p < 0.2:
        flags.append("too hard")
    if p > 0.9:
        flags.append("too easy")
    if d is not None and d < 0.2:
        flags.append("does not discriminate")
    if any(n == 0 for i, n in enumerate(choices) if i != key):
        flags.append("a distractor nobody chose")
    return flags


async def item_analysis(session: AsyncSession, exam_id: uuid.UUID) -> list[SectionStats]:
    """For each multiple-choice item: the facility (p, the share answering correctly), the
    discrimination (D, upper 27% less lower 27% by total score), how often each option was
    chosen, and flags for items to review."""
    e = await _managed(session, exam_id)
    _status(e, "published", "placed", doing="item analysis")
    totals = {r.candidate_id: r.total for r in await _results(session, e.id)}
    out = []
    for s in await _sections(session, e.id):
        if s.area in THEORY_AREAS:
            continue
        bank = await _items_of(session, s.items)
        attempts = list(
            (
                await session.execute(
                    select(Attempt).where(Attempt.section_id == s.id).execution_options(**BYPASS)
                )
            ).scalars()
        )
        ranked = sorted(attempts, key=lambda a: totals.get(a.candidate_id, Decimal(0)))
        k = round(len(ranked) * 0.27)
        lower = {a.id for a in ranked[:k]}
        upper = {a.id for a in ranked[len(ranked) - k :]} if k else set()
        answers = {a.id: await _responses(session, a.id) for a in attempts}
        scores = [await _section_score(session, s, a) for a in attempts]
        stats = []
        for pos, raw in enumerate(s.items, start=1):
            item = bank[uuid.UUID(raw)]
            key = item.answer_key or 0
            choices = [0] * len(item.options)
            right = {"all": 0, "upper": 0, "lower": 0}
            for a in attempts:
                r = answers[a.id].get(item.id)
                if r is None or r.choice is None:
                    continue
                choices[r.choice] += 1
                if r.choice == key:
                    right["all"] += 1
                    right["upper"] += a.id in upper
                    right["lower"] += a.id in lower
            p = right["all"] / len(attempts) if attempts else None
            d = (right["upper"] - right["lower"]) / k if k else None
            stats.append(
                ItemStat(
                    item.id,
                    pos,
                    item.topic,
                    item.stem,
                    sum(choices),
                    None if p is None else round(p, 2),
                    None if d is None else round(d, 2),
                    choices,
                    key,
                    [] if p is None else _flags(p, d, choices, key),
                )
            )
        out.append(
            SectionStats(
                s.area,
                AREA_NAMES[s.area],
                len(attempts),
                round(float(sum(scores)) / len(scores), 1) if scores else None,
                stats,
            )
        )
    return out


# --------------------------------------------------------------------------- selection


def allocate(
    ranked: Sequence[tuple[uuid.UUID, list[uuid.UUID], str, str]],
    places: dict[uuid.UUID, tuple[int, str]],
    shares: tuple[int, int, int],
) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
    """Place candidates in schools. ``ranked`` is (candidate, choices, state of origin, LGA) in
    merit order; ``places`` is each school's (places, LGA). Each school's places are split by
    the shares: merit first, then state of origin round-robin, then catchment; whatever is
    left goes back to merit. A candidate takes the first of their choices with a place."""
    seats: dict[uuid.UUID, dict[str, int]] = {}
    for school, (n, _) in places.items():
        merit = n * shares[0] // 100
        state = n * shares[1] // 100
        seats[school] = {"merit": merit, "state": state, "catchment": n - merit - state}
    placed: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}

    def take(cand: uuid.UUID, school: uuid.UUID, route: str) -> None:
        seats[school][route] -= 1
        placed[cand] = (school, route)

    def first(choices: list[uuid.UUID], route: str, lga: str | None = None) -> uuid.UUID | None:
        return next(
            (
                s
                for s in choices
                if seats.get(s, {}).get(route, 0) > 0 and (lga is None or places[s][1] == lga)
            ),
            None,
        )

    for cand, choices, _, _ in ranked:  # merit
        found = first(choices, "merit")
        if found:
            take(cand, found, "merit")
    for school in places:  # state of origin, one state at a time
        by_state: dict[str, list[uuid.UUID]] = defaultdict(list)
        for cand, choices, origin, _ in ranked:
            if cand not in placed and school in choices:
                by_state[origin].append(cand)
        queues = [by_state[k] for k in sorted(by_state)]
        while seats[school]["state"] > 0 and any(queues):
            for q in queues:
                if q and seats[school]["state"] > 0:
                    take(q.pop(0), school, "state")
    for cand, choices, _, lga in ranked:  # catchment
        if cand in placed:
            continue
        found = first(choices, "catchment", lga)
        if found:
            take(cand, found, "catchment")
    for s in seats.values():  # what is left goes to merit
        s["merit"] += s["state"] + s["catchment"]
        s["state"] = s["catchment"] = 0
    for cand, choices, _, _ in ranked:
        if cand not in placed:
            found = first(choices, "merit")
            if found:
                take(cand, found, "merit")
    return placed


async def propose(session: AsyncSession, exam_id: uuid.UUID) -> list[ResultRow]:
    """Run the selection and propose the allocation. It can be run again until approved."""
    e = await _managed(session, exam_id)
    _status(e, "published", doing="proposing the allocation")
    results_ = await _results(session, e.id)
    cands = {c.id: c for c in await _all_candidates(session, e.id)}
    plc = await _places(session, e.id)
    schools = await _schools(session, [p.institution_id for p in plc])
    ranked = [
        (
            r.candidate_id,
            [uuid.UUID(x) for x in cands[r.candidate_id].choices],
            cands[r.candidate_id].state_of_origin,
            cands[r.candidate_id].lga.casefold(),
        )
        for r in results_
        if r.outcome == "qualified"
    ]
    placed = allocate(
        ranked,
        {p.institution_id: (p.places, schools[p.institution_id].location.casefold()) for p in plc},
        (e.merit_share, e.state_share, e.catchment_share),
    )
    for r in results_:
        r.placed_at, r.route = placed.get(r.candidate_id, (None, None))
    e.proposed_by, e.proposed_at = current_context().user_id, utcnow()
    await session.flush()
    return await results(session, exam_id)


async def approve(session: AsyncSession, exam_id: uuid.UUID) -> ExamView:
    """Approve the proposed allocation: each place becomes an admission application at the
    receiving school, offered (or waiting for the interview), and the families are told."""
    e = await _exam(session, exam_id)
    await _require(session, APPROVE, e.scope_node_id, "the head or the State")
    _status(e, "published", doing="approving the allocation")
    if e.proposed_at is None:
        raise Conflict("propose the allocation first")
    if e.proposed_by == current_context().user_id:
        raise Forbidden("whoever proposed the allocation cannot approve it")
    cands = {c.id: c for c in await _all_candidates(session, e.id)}
    for r in await _results(session, e.id):
        if r.placed_at is None:
            continue
        c = cands[r.candidate_id]
        app = await learners.offer_place(
            session,
            r.placed_at,
            learners.ApplicationIn(
                session_id=e.session_id,
                year_code="JSS1",
                given_name=c.given_name,
                family_name=c.family_name,
                other_names=c.other_names,
                date_of_birth=c.date_of_birth,
                sex=c.sex,
                guardian_name=c.guardian_name,
                guardian_phone=c.guardian_phone,
                guardian_email=c.guardian_email,
                guardian_relationship=c.guardian_relationship,
                previous_school=c.primary_school,
            ),
            score=r.total,
            note=OFFER_NOTE.format(exam=e.name, route=r.route, total=r.total),
            interview=e.interview,
        )
        r.application_id = app.id
    e.status, e.approved_by, e.approved_at = "placed", current_context().user_id, utcnow()
    await session.flush()
    await _tell_families(session, e, "JSS 1 places", "/my-entrance")
    return await _view(session, e)


# --------------------------------------------------------------------------- families


async def _tell_families(session: AsyncSession, e: EntranceExam, title: str, link: str) -> None:
    learner_ids = {c.learner_id for c in await _all_candidates(session, e.id) if c.learner_id}
    users = await notifications.guardian_users(session, learner_ids)
    await notifications.notify(
        session,
        {u for us in users.values() for u in us},
        category="results",
        title=title,
        body=f"{e.name}: see your child's result.",
        link=link,
    )


async def _family_results(session: AsyncSession, cands: list[Candidate]) -> list[FamilyResult]:
    out = []
    for c in cands:
        e = await _exam(session, c.exam_id)
        published = e.status in ("published", "placed")
        r = (
            await session.execute(
                select(Result).where(Result.candidate_id == c.id).execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
        show = published and r is not None
        at = r.placed_at if r is not None and e.status == "placed" else None
        school = (await _schools(session, [at]))[at].name if at else None
        refs = await learners.application_references(
            session, [r.application_id] if at and r and r.application_id else []
        )
        out.append(
            FamilyResult(
                e.name,
                c.number,
                _name(c),
                c.status,
                published,
                r.total if show and r else None,
                r.outcome if show and r else None,
                school,
                e.interview,
                refs.get(r.application_id) if r and r.application_id else None,
            )
        )
    return out


async def family_entrance(
    session: AsyncSession, learner_ids: Sequence[uuid.UUID]
) -> list[FamilyResult]:
    """A parent's view: each child's registrations, results once published, and places."""
    if not learner_ids:
        return []
    rows = await session.execute(
        select(Candidate)
        .where(
            Candidate.tenant_id == current_context().tenant_id,
            Candidate.learner_id.in_(list(learner_ids)),
            Candidate.status != "withdrawn",
        )
        .order_by(Candidate.created_at.desc())
        .execution_options(**BYPASS)
    )
    return await _family_results(session, list(rows.scalars()))
