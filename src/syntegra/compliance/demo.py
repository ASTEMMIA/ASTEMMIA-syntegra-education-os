"""Demonstration curriculum delivery (ADR-031, ADR-052) for schools whose learners are
demonstration data, so the compliance screens and dashboards have something to show.

For each subject given, in the term running today:

* where the subject's scheme of work has no topics for the term, **demonstration topics** are
  added, one every other week, each titled "Demonstration topic" and saying in its outcomes that
  it is demonstration data, so it is never mistaken for the curriculum authority's scheme;
* a **lesson register** is taken on each of the last school days, naming a topic due by that day
  (some subjects keep up, some fall behind), with the class's learners mostly present.

Every register and mark is marked as demonstration data (``source_system = "demo"``). Nothing is
written for a subject that already has a register naming a topic this term, so it is safe to run
again. Never loaded in production (the commands that call it refuse).
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import scheme
from syntegra.academic.models import Offering, SchemeTopic, Subject
from syntegra.assessment import api as assessment
from syntegra.attendance.models import LessonMark, LessonRegister
from syntegra.compliance.api import BYPASS, term_for
from syntegra.core.context import RequestContext, use_context
from syntegra.mdm.api import DEMO_SOURCE

TOPIC = "Demonstration topic"
OUTCOMES = "Demonstration data (ADR-031): replace with the curriculum authority's scheme of work."


@dataclass
class DemoDelivery:
    topics: int = 0
    registers: int = 0
    marks: int = 0


def _school_days(today: date, days: int) -> list[date]:
    out: list[date] = []
    d = today
    while len(out) < days:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return sorted(out)


async def _topics(
    session: AsyncSession, o: Offering, term_no: int, weeks: int, subject: str, out: DemoDelivery
) -> list[uuid.UUID]:
    """The subject's topics for the term, adding demonstration topics where there are none."""
    entry = await scheme.entry_for_offering(session, o)
    if entry is None:
        return []
    have = await scheme.topics(session, entry.id, term_no)
    if have:
        return [t.id for t in have]
    ids = []
    with use_context(RequestContext(o.tenant_id, entry.scope_node_id, None, system=True)):
        for n, week in enumerate(range(1, weeks + 1, 2), start=1):
            t = SchemeTopic(
                tenant_id=o.tenant_id,
                scope_node_id=entry.scope_node_id,
                entry_id=entry.id,
                term_no=term_no,
                week_no=week,
                position=1,
                title=f"{TOPIC} {n}: {subject}",
                outcomes=OUTCOMES,
                source_system=DEMO_SOURCE,
            )
            session.add(t)
            await session.flush()
            ids.append(t.id)
            out.topics += 1
    return ids


async def load_delivery(
    session: AsyncSession,
    offering_ids: list[uuid.UUID],
    *,
    today: date,
    days: int,
    seed: int,
) -> DemoDelivery:
    """Topics and lesson registers for ``offering_ids`` (see above). Runs under the caller's
    (system) context at the school."""
    r = random.Random(seed)  # noqa: S311 - demonstration data, not security
    out = DemoDelivery()
    for i, oid in enumerate(offering_ids):
        o = (
            await session.execute(
                select(Offering).where(Offering.id == oid).execution_options(**BYPASS)
            )
        ).scalar_one()
        term = await term_for(session, o.period_id, today)
        n = scheme.term_no(term) if term else None
        if term is None or n is None or o.class_group_id is None:
            continue  # a course of a semester, or before the first term
        taught = (
            await session.execute(
                select(LessonRegister.id)
                .where(
                    LessonRegister.offering_id == o.id,
                    LessonRegister.term_id == term.id,
                    LessonRegister.topic_id.is_not(None),
                )
                .execution_options(**BYPASS)
            )
        ).first()
        if taught:
            continue
        subject = (
            await session.execute(
                select(Subject.name).where(Subject.id == o.subject_id).execution_options(**BYPASS)
            )
        ).scalar_one()
        ids = await _topics(session, o, n, scheme.weeks_in(term), subject, out)
        if not ids:
            continue
        rows = {
            t.id: t.week_no
            for t in (
                await session.execute(
                    select(SchemeTopic).where(SchemeTopic.id.in_(ids)).execution_options(**BYPASS)
                )
            ).scalars()
        }
        members = await assessment.class_members(session, o.class_group_id, term)
        pace = r.uniform(0.5, 1.0)  # some subjects keep up, some fall behind
        for day in _school_days(today, days):
            week = scheme.week_of(term, day)
            if week is None or day > term.ends_on:
                continue
            due = [tid for tid in ids if rows[tid] <= week] or ids[:1]
            reg = LessonRegister(
                tenant_id=o.tenant_id,
                scope_node_id=o.scope_node_id,
                institution_id=o.institution_id,
                offering_id=o.id,
                term_id=term.id,
                on_date=day,
                period_no=i % 8 + 1,
                topic_id=due[max(int(len(due) * pace) - 1, 0)],
                source_system=DEMO_SOURCE,
            )
            session.add(reg)
            await session.flush()
            out.registers += 1
            for lid, eid, _p in members:
                session.add(
                    LessonMark(
                        tenant_id=o.tenant_id,
                        scope_node_id=o.scope_node_id,
                        lesson_register_id=reg.id,
                        learner_id=lid,
                        enrolment_id=eid,
                        status="present" if r.random() < 0.93 else "absent",
                        source_system=DEMO_SOURCE,
                    )
                )
                out.marks += 1
            await session.flush()
    return out
