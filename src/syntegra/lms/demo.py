"""Demonstration lectures (ADR-031, ADR-050) for schools whose learners are demonstration data.

For each subject given, the course is opened and a lecture is held on each of the last school
days: in the classroom, online or hybrid, with a classroom register and online joins drawn at
random, and most online lectures recorded. One lecture per subject is scheduled for the next
school day. The recordings point at ``RECORDINGS``, a placeholder, never a real video. Nothing
is written for a subject whose course already has lectures, so it is safe to run again.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.lms.api import BYPASS, _members, _offering, _subject_and_class
from syntegra.lms.lectures import ROOM_BASE
from syntegra.lms.models import Course, Lecture, LectureAttendance

RECORDINGS = "https://recordings.example/demo/"
SLOTS = (time(8, 0), time(9, 0), time(10, 30), time(11, 30), time(13, 0))  # UTC
MIX = (("classroom", 0.5), ("hybrid", 0.3), ("online", 0.2))


@dataclass
class DemoLectures:
    courses: int = 0
    delivered: int = 0
    scheduled: int = 0
    attendance: int = 0


def _school_days(today: date, days: int) -> list[date]:
    out: list[date] = []
    d = today
    while len(out) < days:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return sorted(out)


def _next_school_day(today: date) -> date:
    d = today + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _delivery(r: random.Random) -> str:
    x, acc = r.random(), 0.0
    for kind, share in MIX:
        acc += share
        if x < acc:
            return kind
    return MIX[-1][0]  # pragma: no cover - the shares add up to 1


async def _course(session: AsyncSession, offering_id: uuid.UUID, out: DemoLectures) -> Course:
    c = (
        await session.execute(
            select(Course).where(Course.offering_id == offering_id).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is not None:
        return c
    o = await _offering(session, offering_id)
    inst = await academic.institution(session, o.institution_id)
    subject, cls = await _subject_and_class(session, o)
    c = Course(
        tenant_id=o.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=o.institution_id,
        offering_id=o.id,
        title=f"{subject}, {cls}" if cls else subject,
        description="Demonstration course: lessons, resources and lectures for the class.",
        status="active",
    )
    session.add(c)
    await session.flush()
    out.courses += 1
    return c


async def load_lectures(
    session: AsyncSession,
    offering_ids: list[uuid.UUID],
    *,
    today: date,
    days: int,
    seed: int,
) -> DemoLectures:
    """Courses and lectures for ``offering_ids`` over the last ``days`` school days (see above).
    Runs under the caller's (system) context."""
    r = random.Random(seed)  # noqa: S311 - demonstration data, not security
    out = DemoLectures()
    past = _school_days(today, days)
    for i, oid in enumerate(offering_ids):
        c = await _course(session, oid, out)
        held = (
            await session.execute(
                select(Lecture.id).where(Lecture.course_id == c.id).execution_options(**BYPASS)
            )
        ).first()
        if held:
            continue
        o = await _offering(session, oid)
        _subject, cls = await _subject_and_class(session, o)
        room = f"{cls} classroom" if cls else "Lecture hall"
        members = [lid for lid, _ in await _members(session, o)]
        slot = SLOTS[i % len(SLOTS)]
        for n, d in enumerate([*past, _next_school_day(today)]):
            delivery = _delivery(r)
            start = datetime.combine(d, slot)
            x = Lecture(
                tenant_id=c.tenant_id,
                scope_node_id=c.scope_node_id,
                course_id=c.id,
                institution_id=c.institution_id,
                title=f"{c.title.split(',')[0]}: lesson {n + 1}",
                delivery=delivery,
                starts_at=start,
                ends_at=start + timedelta(minutes=40),
                room=None if delivery == "online" else room,
                provider=None if delivery == "classroom" else "platform",
                join_url=None
                if delivery == "classroom"
                else f"{ROOM_BASE}Syntegra-demo-{uuid.uuid4().hex}",
                status="scheduled",
            )
            if d < today:
                x.status, x.started_at, x.ended_at = "ended", start, x.ends_at
                if delivery != "classroom" and r.random() < 0.75:
                    x.recording_url = f"{RECORDINGS}{uuid.uuid4().hex}"
                out.delivered += 1
            else:
                out.scheduled += 1
            session.add(x)
            await session.flush()
            if x.status != "ended":
                continue
            for lid in members:
                if r.random() >= (0.95 if delivery == "classroom" else 0.88):
                    continue
                online = delivery == "online" or (delivery == "hybrid" and r.random() < 0.35)
                joined = start + timedelta(minutes=r.randint(0, 6) if online else 0)
                session.add(
                    LectureAttendance(
                        tenant_id=x.tenant_id,
                        scope_node_id=x.scope_node_id,
                        lecture_id=x.id,
                        learner_id=lid,
                        mode="online" if online else "in_room",
                        joined_at=joined,
                        left_at=x.ends_at - timedelta(minutes=r.randint(0, 5)) if online else None,
                    )
                )
                out.attendance += 1
        await session.flush()
    return out
