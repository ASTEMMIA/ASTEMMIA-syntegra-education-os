"""The scheme of work (CEDA §24, ADR-037).

Each subject in each year of a curriculum version (a **curriculum entry**) has a scheme of work:
the topics taught in each term and week, with what learners should achieve. The curriculum
authority writes it at the scope that owns the curriculum (the State for the state curriculum;
a tertiary institution for its own courses).

A class's subject (an **offering**) finds its scheme through the class's curriculum version, or
the version adopted above the school. Lesson plans and lesson registers name a topic from it, so
what is taught can be measured against what the curriculum asks for.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as acad
from syntegra.academic.models import (
    AcademicPeriod,
    ClassGroup,
    CurriculumEntry,
    CurriculumVersion,
    Offering,
    SchemeTopic,
    Subject,
)
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
MAX_TERM, MAX_WEEK = 3, 16


@dataclass(frozen=True, slots=True)
class TopicView:
    id: uuid.UUID
    entry_id: uuid.UUID
    term_no: int
    week_no: int
    position: int
    title: str
    outcomes: str | None


@dataclass(frozen=True, slots=True)
class EntryScheme:
    entry_id: uuid.UUID
    subject_code: str
    subject: str
    year_code: str
    kind: str
    topics_by_term: list[int]  # topics in the first, second and third term


@dataclass(frozen=True, slots=True)
class OfferingScheme:
    """An offering's scheme for one term: the topics, and the week the term is in today."""

    entry_id: uuid.UUID | None  # None: the subject is not in the class's curriculum
    term_id: uuid.UUID
    term_no: int | None
    week_now: int | None  # None before the term starts; the last week once it has ended
    weeks: int
    topics: list[TopicView]


def _view(t: SchemeTopic) -> TopicView:
    return TopicView(t.id, t.entry_id, t.term_no, t.week_no, t.position, t.title, t.outcomes)


def weeks_in(term: AcademicPeriod) -> int:
    return min(MAX_WEEK, (term.ends_on - term.starts_on).days // 7 + 1)


def week_of(term: AcademicPeriod, on: date) -> int | None:
    """The week of the term a day falls in (1 = the week the term starts)."""
    if on < term.starts_on:
        return None
    return min((min(on, term.ends_on) - term.starts_on).days // 7 + 1, weeks_in(term))


def term_no(term: AcademicPeriod) -> int | None:
    """First, second or third term (or semester); None for anything else."""
    return term.seq if 1 <= term.seq <= MAX_TERM else None


async def _entry(session: AsyncSession, entry_id: uuid.UUID) -> CurriculumEntry:
    e = (
        await session.execute(
            select(CurriculumEntry)
            .where(
                CurriculumEntry.id == entry_id,
                CurriculumEntry.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if e is None:
        raise NotFound("that subject is not in a curriculum")
    return e


async def entry_scope(session: AsyncSession, entry_id: uuid.UUID) -> uuid.UUID:
    """Where a subject's curriculum is owned: scheme writers need a role there."""
    return (await _entry(session, entry_id)).scope_node_id


async def entry_for_offering(session: AsyncSession, o: Offering) -> CurriculumEntry | None:
    """The curriculum entry a class's subject is taught under, if the curriculum lists it."""
    version_id: uuid.UUID | None = None
    if o.class_group_id:
        version_id = (
            await session.execute(
                select(ClassGroup.curriculum_version_id)
                .where(ClassGroup.id == o.class_group_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
    if version_id is None:
        period = (
            await session.execute(
                select(AcademicPeriod)
                .where(AcademicPeriod.id == o.period_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        if period.kind != "session" and period.parent_id:
            period = (
                await session.execute(
                    select(AcademicPeriod)
                    .where(AcademicPeriod.id == period.parent_id)
                    .execution_options(**BYPASS)
                )
            ).scalar_one()
        v = await acad.resolve_curriculum(session, o.scope_node_id, o.year_code, period.name)
        version_id = v.id if v else None
    if version_id is None:
        return None
    return (
        await session.execute(
            select(CurriculumEntry)
            .where(
                CurriculumEntry.version_id == version_id,
                CurriculumEntry.year_code == o.year_code,
                CurriculumEntry.subject_id == o.subject_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def topics(
    session: AsyncSession, entry_id: uuid.UUID, term: int | None = None
) -> list[TopicView]:
    stmt = select(SchemeTopic).where(SchemeTopic.entry_id == entry_id)
    if term is not None:
        stmt = stmt.where(SchemeTopic.term_no == term)
    rows = await session.execute(
        stmt.order_by(
            SchemeTopic.term_no, SchemeTopic.week_no, SchemeTopic.position
        ).execution_options(**BYPASS)
    )
    return [_view(t) for t in rows.scalars()]


async def get_topic(session: AsyncSession, topic_id: uuid.UUID) -> TopicView:
    t = (
        await session.execute(
            select(SchemeTopic)
            .where(
                SchemeTopic.id == topic_id,
                SchemeTopic.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if t is None:
        raise NotFound("topic not found")
    return _view(t)


def _check(term: int, week: int, title: str) -> str:
    if not 1 <= term <= MAX_TERM:
        raise ValidationFailed(f"the term is 1 to {MAX_TERM}")
    if not 1 <= week <= MAX_WEEK:
        raise ValidationFailed(f"the week is 1 to {MAX_WEEK}")
    t = " ".join(title.split())
    if not 3 <= len(t) <= 200:
        raise ValidationFailed("give the topic a title of 3 to 200 characters")
    return t


def _outcomes(text: str | None) -> str | None:
    o = (text or "").strip()
    if len(o) > 1000:
        raise ValidationFailed("the learning outcomes are at most 1,000 characters")
    return o or None


async def add_topic(
    session: AsyncSession,
    entry_id: uuid.UUID,
    term: int,
    week: int,
    title: str,
    outcomes: str | None = None,
) -> TopicView:
    """Add a topic to a subject's scheme of work, after any already in that week."""
    clean = _check(term, week, title)
    e = await _entry(session, entry_id)
    last = (
        await session.execute(
            select(func.max(SchemeTopic.position))
            .where(
                SchemeTopic.entry_id == e.id,
                SchemeTopic.term_no == term,
                SchemeTopic.week_no == week,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    t = SchemeTopic(
        tenant_id=e.tenant_id,
        scope_node_id=e.scope_node_id,
        entry_id=e.id,
        term_no=term,
        week_no=week,
        position=(last or 0) + 1,
        title=clean,
        outcomes=_outcomes(outcomes),
    )
    session.add(t)
    await session.flush()
    return _view(t)


async def _topic_row(session: AsyncSession, topic_id: uuid.UUID) -> SchemeTopic:
    t = (
        await session.execute(select(SchemeTopic).where(SchemeTopic.id == topic_id))
    ).scalar_one_or_none()
    if t is None:
        raise NotFound("topic not found in your scope")
    return t


async def edit_topic(
    session: AsyncSession,
    topic_id: uuid.UUID,
    *,
    week: int,
    title: str,
    outcomes: str | None = None,
) -> TopicView:
    """Retitle a topic, restate its outcomes or move it to another week of the same term."""
    t = await _topic_row(session, topic_id)
    clean = _check(t.term_no, week, title)
    if week != t.week_no:
        last = (
            await session.execute(
                select(func.max(SchemeTopic.position)).where(
                    SchemeTopic.entry_id == t.entry_id,
                    SchemeTopic.term_no == t.term_no,
                    SchemeTopic.week_no == week,
                )
            )
        ).scalar_one_or_none()
        t.week_no, t.position = week, (last or 0) + 1
    t.title, t.outcomes = clean, _outcomes(outcomes)
    await session.flush()
    return _view(t)


async def remove_topic(session: AsyncSession, topic_id: uuid.UUID) -> None:
    """Remove a topic nobody has planned or taught yet."""
    from syntegra.attendance.models import LessonRegister
    from syntegra.curriculum.models import LessonPlan

    t = await _topic_row(session, topic_id)
    for model in (LessonPlan, LessonRegister):
        used = (
            await session.execute(
                select(func.count())
                .select_from(model)
                .where(model.topic_id == t.id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        if used:
            raise Conflict(
                "this topic has been planned or taught, so it stays in the scheme",
                next_action="Retitle it or move it to another week instead.",
            )
    await session.delete(t)
    await session.flush()


async def entries(
    session: AsyncSession, version_id: uuid.UUID, year_code: str
) -> list[EntryScheme]:
    """The subjects of a year in a curriculum version, and how many topics each term has."""
    v = (
        await session.execute(
            select(CurriculumVersion)
            .where(
                CurriculumVersion.id == version_id,
                CurriculumVersion.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if v is None:
        raise NotFound("curriculum version not found")
    rows = (
        await session.execute(
            select(CurriculumEntry, Subject)
            .join(Subject, Subject.id == CurriculumEntry.subject_id)
            .where(CurriculumEntry.version_id == v.id, CurriculumEntry.year_code == year_code)
            .order_by(Subject.name)
            .execution_options(**BYPASS)
        )
    ).all()
    counts: dict[uuid.UUID, list[int]] = {e.id: [0] * MAX_TERM for e, _ in rows}
    if counts:
        for eid, term, n in (
            await session.execute(
                select(SchemeTopic.entry_id, SchemeTopic.term_no, func.count())
                .where(SchemeTopic.entry_id.in_(counts))
                .group_by(SchemeTopic.entry_id, SchemeTopic.term_no)
                .execution_options(**BYPASS)
            )
        ).all():
            counts[eid][term - 1] = n
    return [EntryScheme(e.id, s.code, s.name, e.year_code, e.kind, counts[e.id]) for e, s in rows]


async def offering_scheme(
    session: AsyncSession, o: Offering, term: AcademicPeriod, today: date
) -> OfferingScheme:
    """The topics a class's subject should cover in a term, and where the term is today."""
    n = term_no(term)
    entry = await entry_for_offering(session, o)
    items = await topics(session, entry.id, n) if entry and n else []
    return OfferingScheme(
        entry.id if entry else None,
        term.id,
        n,
        week_of(term, today),
        weeks_in(term),
        items,
    )
