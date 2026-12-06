"""The learner portal (ADR-039).

A student from JSS 1 up signs in to see their own learning; a parent sees their children's. Both
see the same things: attendance this term, subjects and teachers, the lessons published from plans
the head approved, the school's examination timetable for their subjects, report cards, and
external examinations. The caller has already checked who may see the learner.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.assessment import api as assessment
from syntegra.assessment import external
from syntegra.attendance import api as att
from syntegra.core.context import current_context
from syntegra.curriculum import api as curriculum
from syntegra.learners import api as lrn
from syntegra.learners.models import Learner
from syntegra.platform.session import PLATFORM_BYPASS

__all__ = ["LessonsView", "MyLearning", "learner_of", "lessons", "my_learning"]


async def learner_of(session: AsyncSession, person_id: uuid.UUID | None) -> uuid.UUID | None:
    """The learner record of a signed-in student (their own person)."""
    if person_id is None:
        return None
    return (
        await session.execute(
            select(Learner.id)
            .where(
                Learner.person_id == person_id,
                Learner.tenant_id == current_context().tenant_id,
            )
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalar_one_or_none()


async def _offerings(session: AsyncSession, cur: lrn.EnrolmentView) -> list[academic.OfferingView]:
    """The subjects the learner takes now: the class's core and optional subjects, the electives
    they registered for, and (tertiary) their registered courses."""
    registered = await lrn.registered_subjects(session, cur.id)
    chosen = {o.id for o in registered}
    out = []
    if cur.class_id:
        for o in await academic.class_offerings(session, cur.class_id):
            if o.active and (o.kind != "elective" or o.id in chosen):
                out.append(o)
    seen = {o.id for o in out}
    out += [o for o in registered if o.id not in seen]
    return sorted(out, key=lambda o: o.subject.name)


@dataclass(frozen=True, slots=True)
class LessonsView:
    term_id: uuid.UUID | None
    term: str | None
    items: list[curriculum.LessonNote]


async def lessons(session: AsyncSession, learner_id: uuid.UUID, on: date) -> LessonsView:
    v = await lrn.get_learner(session, learner_id)
    cur = v.current
    term = await att.term_on(session, cur.session_id, on) if cur else None
    if cur is None or term is None:
        return LessonsView(None, None, [])
    ids = [o.id for o in await _offerings(session, cur)]
    return LessonsView(
        term.id, term.name, await curriculum.published_lessons(session, ids, term.id)
    )


@dataclass(frozen=True, slots=True)
class SubjectLine:
    offering_id: uuid.UUID
    code: str
    name: str
    kind: str
    teachers: list[str]


@dataclass(frozen=True, slots=True)
class CardLine:
    id: uuid.UUID
    term: str
    session: str
    published_at: datetime


@dataclass(frozen=True, slots=True)
class MyLearning:
    learner_id: uuid.UUID
    name: str
    learner_number: str
    school: str | None
    class_name: str | None
    year: str | None
    term: str | None
    attendance: dict[str, Any] | None
    subjects: list[SubjectLine]
    exam_timetable: list[assessment.PaperView]
    report_cards: list[CardLine]
    external_exams: list[external.LearnerExam]


async def my_learning(session: AsyncSession, learner_id: uuid.UUID, on: date) -> MyLearning:
    v = await lrn.get_learner(session, learner_id)
    cur = v.current
    term = await att.term_on(session, cur.session_id, on) if cur else None
    offerings = await _offerings(session, cur) if cur else []
    mine = {o.id for o in offerings}
    papers = (
        [
            p
            for p in await assessment.timetable(session, cur.institution_id, term.id)
            if p.offering_id in mine
        ]
        if cur and term
        else []
    )
    return MyLearning(
        v.id,
        f"{v.first_name} {v.surname}",
        v.learner_number,
        cur.institution_name if cur else None,
        (cur.class_name or cur.year_name) if cur else None,
        cur.year_name if cur else None,
        term.name if term else None,
        (await att.learner_summary(session, v.id, term.id)).as_dict() if term else None,
        [
            SubjectLine(
                o.id,
                o.subject.code,
                o.subject.name,
                o.kind,
                [a.staff_name for a in o.teachers if a.staff_name],
            )
            for o in offerings
        ],
        papers,
        [
            CardLine(c.id, c.content["term"]["name"], c.content["session"], c.published_at)
            for c in await assessment.report_cards(session, v.id)
        ],
        await external.learner_results(session, v.id),
    )
