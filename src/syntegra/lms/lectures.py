"""Lecture delivery from the classroom to online (ADR-050).

A **lecture** is one teaching session of a course (ADR-048), held in a classroom, online or
both at once (hybrid). The rules follow the course's:

* **The subject's teacher** schedules it (title, start and end, classroom, online provider and
  join link), starts it, marks who is in the room, ends it and adds the recording. Learners and
  their families are told when a lecture is scheduled, goes live and is cancelled.
* **A learner** who takes the subject joins an online or hybrid lecture through the platform
  from ``JOIN_EARLY`` before its start until it ends; joining records their online attendance,
  and only then is the join link given. A parent sees their child's lectures and attendance but
  cannot join for them.
* **The school's head** reads every lecture and register of the school.

The platform does not run the video call. ``provider`` "platform" gives each lecture its own
unguessable room on the configured video service (``ROOM_BASE``); Zoom, Teams and Meet links are
checked to belong to that service. Every link must be ``https``.

:func:`delivery` gives, for each school, how many lectures were delivered, how they were
delivered, whether they were recorded and how many of the learners expected attended: the Army
performance dashboard (ADR-049) reads it.
"""

from __future__ import annotations

import secrets
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.lms.api import (
    BYPASS,
    Access,
    _course,
    _members,
    _name,
    _offering,
    _staff,
    _teacher,
    _users_of,
    my_courses,
)
from syntegra.lms.models import (
    LECTURE_DELIVERY,
    LECTURE_PROVIDERS,
    Course,
    Lecture,
    LectureAttendance,
)
from syntegra.mdm.models import Person
from syntegra.notifications import api as notifications

ROOM_BASE = "https://meet.jit.si/"
JOIN_EARLY = timedelta(minutes=15)
START_EARLY = timedelta(minutes=30)
MAX_LENGTH = timedelta(hours=6)
PROVIDER_HOSTS = {
    "zoom": ("zoom.us",),
    "teams": ("teams.microsoft.com", "teams.live.com"),
    "meet": ("meet.google.com",),
}


@dataclass(frozen=True, slots=True)
class LectureIn:
    title: str
    starts_at: datetime  # naive UTC
    ends_at: datetime
    delivery: str = "classroom"
    room: str | None = None
    provider: str | None = None
    join_url: str | None = None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class LectureView:
    id: uuid.UUID
    course_id: uuid.UUID
    course_title: str
    title: str
    note: str | None
    delivery: str
    starts_at: datetime
    ends_at: datetime
    room: str | None
    provider: str | None
    join_url: str | None  # staff always; learners once they have joined
    status: str
    started_at: datetime | None
    ended_at: datetime | None
    recording_url: str | None
    cancel_reason: str | None
    role: str
    can_join: bool
    expected: int
    attended: int
    online: int
    mine: list[dict[str, Any]] = field(default_factory=list)  # families: each child's attendance
    register: list[dict[str, Any]] = field(default_factory=list)  # staff, in get_lecture


@dataclass(frozen=True, slots=True)
class LectureStat:
    scheduled: int = 0
    delivered: int = 0
    cancelled: int = 0
    classroom: int = 0
    online: int = 0
    hybrid: int = 0
    recorded: int = 0
    expected: int = 0  # learner places at delivered lectures
    attended: int = 0
    attended_online: int = 0

    @property
    def attendance_rate(self) -> float | None:
        return round(self.attended / self.expected, 4) if self.expected else None

    @property
    def online_share(self) -> float | None:
        if not self.delivered:
            return None
        return round((self.online + self.hybrid) / self.delivered, 4)


# --------------------------------------------------------------------------- checks


def _url(raw: str | None, what: str) -> str:
    url = (raw or "").strip()
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or len(url) > 500:
        raise ValidationFailed(f"the {what} must be an https link of up to 500 characters")
    return url


def _join_url(provider: str, raw: str | None) -> str:
    if provider == "platform":
        return f"{ROOM_BASE}Syntegra-{secrets.token_urlsafe(18)}"
    url = _url(raw, "join link")
    hosts = PROVIDER_HOSTS.get(provider)
    host = urlsplit(url).hostname or ""
    if hosts and not any(host == h or host.endswith(f".{h}") for h in hosts):
        raise ValidationFailed(f"a {provider} join link must be on {' or '.join(hosts)}")
    return url


def _check(data: LectureIn) -> tuple[str, str | None, str | None, str | None]:
    """The title, room, provider and join link to store."""
    title = data.title.strip()
    if not 3 <= len(title) <= 200:
        raise ValidationFailed("give the lecture a title of 3 to 200 characters")
    if data.delivery not in LECTURE_DELIVERY:
        raise ValidationFailed("delivery is classroom, online or hybrid")
    if data.ends_at <= data.starts_at:
        raise ValidationFailed("the lecture must end after it starts")
    if data.ends_at - data.starts_at > MAX_LENGTH:
        raise ValidationFailed("a lecture lasts at most 6 hours")
    if data.ends_at <= utcnow():
        raise ValidationFailed("the lecture has already ended")
    room = (data.room or "").strip()[:120] or None
    if data.delivery == "classroom":
        if data.provider or data.join_url:
            raise ValidationFailed("a classroom lecture has no online room")
        return title, room, None, None
    if data.provider not in LECTURE_PROVIDERS:
        raise ValidationFailed("choose the online provider: platform, zoom, teams, meet or other")
    if data.delivery == "hybrid" and room is None:
        raise ValidationFailed("a hybrid lecture needs its classroom")
    return title, room, data.provider, _join_url(data.provider, data.join_url)


async def _lecture(session: AsyncSession, lecture_id: uuid.UUID) -> tuple[Lecture, Course, Access]:
    x = (
        await session.execute(
            select(Lecture)
            .where(Lecture.id == lecture_id, Lecture.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if x is None:
        raise NotFound("lecture not found")
    c, _o, a = await _course(session, x.course_id)
    return x, c, a


def _joinable(x: Lecture, now: datetime) -> bool:
    if x.delivery == "classroom" or x.status in ("ended", "cancelled"):
        return False
    return x.status == "live" or x.starts_at - JOIN_EARLY <= now < x.ends_at


async def _tell(session: AsyncSession, c: Course, x: Lecture, title: str, body: str) -> None:
    learners = {lid for lid, _ in await _members(session, await _offering(session, c.offering_id))}
    await notifications.notify(
        session,
        await _users_of(session, learners),
        category="announcement",
        title=title,
        body=body,
        link=f"/courses/{c.id}/lectures/{x.id}",
    )


# --------------------------------------------------------------------------- reading


async def _attendance(
    session: AsyncSession, lecture_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[LectureAttendance]]:
    out: dict[uuid.UUID, list[LectureAttendance]] = defaultdict(list)
    if not lecture_ids:
        return out
    rows = (
        await session.execute(
            select(LectureAttendance)
            .where(LectureAttendance.lecture_id.in_(lecture_ids))
            .execution_options(**BYPASS)
        )
    ).scalars()
    for r in rows:
        out[r.lecture_id].append(r)
    return out


def _minutes(r: LectureAttendance, x: Lecture) -> int | None:
    end = r.left_at or x.ended_at
    return None if end is None else max(0, int((end - r.joined_at).total_seconds() // 60))


def _view(
    x: Lecture,
    c: Course,
    a: Access,
    marks: list[LectureAttendance],
    members: list[tuple[uuid.UUID, Person]],
    *,
    register: bool,
) -> LectureView:
    staff = _staff(a)
    by = {r.learner_id: r for r in marks}
    names = {lid: _name(p) for lid, p in members}
    now = utcnow()
    joined = a.role == "learner" and any(lid in by for lid in a.learners)
    mine = []
    if not staff:
        for lid in sorted(a.learners):
            r = by.get(lid)
            mine.append(
                {
                    "learner_id": lid,
                    "name": names.get(lid, ""),
                    "attended": r is not None,
                    "mode": r.mode if r else None,
                }
            )
    lines = []
    if staff and register:
        for lid, name in sorted(names.items(), key=lambda kv: kv[1]):
            r = by.get(lid)
            lines.append(
                {
                    "learner_id": lid,
                    "name": name,
                    "mode": r.mode if r else None,
                    "joined_at": r.joined_at if r else None,
                    "left_at": r.left_at if r else None,
                    "minutes": _minutes(r, x) if r else None,
                }
            )
    show_link = staff or (joined and _joinable(x, now))
    return LectureView(
        x.id,
        c.id,
        c.title,
        x.title,
        x.note,
        x.delivery,
        x.starts_at,
        x.ends_at,
        x.room,
        x.provider,
        x.join_url if show_link else None,
        x.status,
        x.started_at,
        x.ended_at,
        x.recording_url if x.status == "ended" else None,
        x.cancel_reason,
        a.role,
        a.role == "learner" and _joinable(x, now),
        len(members),
        len(marks),
        sum(1 for r in marks if r.mode == "online"),
        mine,
        lines,
    )


async def lectures(session: AsyncSession, course_id: uuid.UUID) -> list[LectureView]:
    """A course's lectures, soonest last-started first."""
    c, o, a = await _course(session, course_id)
    rows = list(
        (
            await session.execute(
                select(Lecture)
                .where(Lecture.course_id == c.id)
                .order_by(Lecture.starts_at.desc())
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    marks = await _attendance(session, [x.id for x in rows])
    members = await _members(session, o)
    return [_view(x, c, a, marks[x.id], members, register=False) for x in rows]


async def get_lecture(session: AsyncSession, lecture_id: uuid.UUID) -> LectureView:
    x, c, a = await _lecture(session, lecture_id)
    members = await _members(session, await _offering(session, c.offering_id))
    marks = await _attendance(session, [x.id])
    return _view(x, c, a, marks[x.id], members, register=True)


async def my_lectures(session: AsyncSession, days: int = 7) -> list[LectureView]:
    """The signed-in user's lectures from now (and any live) to ``days`` ahead, across courses."""
    now = utcnow()
    out: list[LectureView] = []
    for card in await my_courses(session):
        if card.course_id is None:
            continue
        for v in await lectures(session, card.course_id):
            live = v.status == "live"
            soon = v.status == "scheduled" and now - MAX_LENGTH < v.starts_at <= now + timedelta(
                days=days
            )
            if live or soon:
                out.append(v)
    return sorted(out, key=lambda v: v.starts_at)


# --------------------------------------------------------------------------- the teacher


async def schedule_lecture(
    session: AsyncSession, course_id: uuid.UUID, data: LectureIn
) -> LectureView:
    c, _o, a = await _course(session, course_id)
    _teacher(a)
    if c.status != "active":
        raise Conflict("the course is archived")
    title, room, provider, join_url = _check(data)
    x = Lecture(
        tenant_id=c.tenant_id,
        scope_node_id=c.scope_node_id,
        course_id=c.id,
        institution_id=c.institution_id,
        title=title,
        note=(data.note or "").strip()[:1000] or None,
        delivery=data.delivery,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        room=room,
        provider=provider,
        join_url=join_url,
        status="scheduled",
    )
    session.add(x)
    await session.flush()
    where = {"classroom": room or "in class", "online": "online", "hybrid": f"{room} and online"}
    await _tell(
        session,
        c,
        x,
        f"Lecture scheduled: {x.title}",
        f"{c.title}. {x.starts_at:%d %b %Y %H:%M} UTC, {where[x.delivery]}.",
    )
    return await get_lecture(session, x.id)


async def start_lecture(session: AsyncSession, lecture_id: uuid.UUID) -> LectureView:
    x, c, a = await _lecture(session, lecture_id)
    _teacher(a)
    if x.status != "scheduled":
        raise Conflict(f"the lecture is {x.status}")
    now = utcnow()
    if now < x.starts_at - START_EARLY:
        raise Conflict("a lecture can be started from 30 minutes before its time")
    if now >= x.ends_at:
        raise Conflict("the lecture's time has passed: cancel it or schedule another")
    x.status, x.started_at = "live", now
    if x.delivery != "classroom":
        await _tell(session, c, x, f"Live now: {x.title}", f"{c.title}. Join from the course page.")
    await session.flush()
    return await get_lecture(session, x.id)


async def mark_in_room(
    session: AsyncSession, lecture_id: uuid.UUID, learner_ids: list[uuid.UUID]
) -> LectureView:
    """The teacher's register of who is in the classroom. Adds to it; online joins stay."""
    x, c, a = await _lecture(session, lecture_id)
    _teacher(a)
    if x.delivery == "online":
        raise Conflict("an online lecture has no classroom register")
    if x.status not in ("live", "ended"):
        raise Conflict("mark the register once the lecture has started")
    members = {lid for lid, _ in await _members(session, await _offering(session, c.offering_id))}
    strangers = set(learner_ids) - members
    if strangers:
        raise ValidationFailed("only learners who take the subject can be marked")
    have = {r.learner_id for r in (await _attendance(session, [x.id]))[x.id]}
    now = utcnow()
    for lid in sorted(set(learner_ids) - have):
        session.add(
            LectureAttendance(
                tenant_id=x.tenant_id,
                scope_node_id=x.scope_node_id,
                lecture_id=x.id,
                learner_id=lid,
                mode="in_room",
                joined_at=x.started_at or now,
                recorded_by=current_context().user_id,
            )
        )
    await session.flush()
    return await get_lecture(session, x.id)


async def end_lecture(
    session: AsyncSession, lecture_id: uuid.UUID, recording_url: str | None = None
) -> LectureView:
    x, _c, a = await _lecture(session, lecture_id)
    _teacher(a)
    if x.status != "live":
        raise Conflict("only a live lecture can be ended")
    recording = _url(recording_url, "recording link") if recording_url else None
    now = utcnow()
    x.status, x.ended_at, x.recording_url = "ended", now, recording
    for r in (await _attendance(session, [x.id]))[x.id]:
        if r.mode == "online" and r.left_at is None:
            r.left_at = now
    await session.flush()
    return await get_lecture(session, x.id)


async def add_recording(session: AsyncSession, lecture_id: uuid.UUID, url: str) -> LectureView:
    x, _c, a = await _lecture(session, lecture_id)
    _teacher(a)
    if x.status != "ended":
        raise Conflict("add the recording once the lecture has ended")
    x.recording_url = _url(url, "recording link")
    await session.flush()
    return await get_lecture(session, x.id)


async def cancel_lecture(session: AsyncSession, lecture_id: uuid.UUID, reason: str) -> LectureView:
    x, c, a = await _lecture(session, lecture_id)
    _teacher(a)
    if x.status != "scheduled":
        raise Conflict("only a scheduled lecture can be cancelled")
    why = reason.strip()
    if not why:
        raise ValidationFailed("say why the lecture is cancelled")
    x.status, x.cancel_reason = "cancelled", why[:500]
    await _tell(session, c, x, f"Lecture cancelled: {x.title}", f"{c.title}. {x.cancel_reason}")
    await session.flush()
    return await get_lecture(session, x.id)


# --------------------------------------------------------------------------- the learner


async def join_lecture(session: AsyncSession, lecture_id: uuid.UUID) -> LectureView:
    """Record the learner's online attendance and give them the join link."""
    x, _c, a = await _lecture(session, lecture_id)
    if a.role != "learner":
        raise Forbidden("only a learner who takes the subject can join")
    if x.delivery == "classroom":
        raise Conflict("this lecture is in the classroom only")
    if not _joinable(x, utcnow()):
        raise Conflict(
            f"the lecture is {x.status}"
            if x.status in ("ended", "cancelled")
            else "the lecture opens 15 minutes before it starts"
        )
    [lid] = a.learners
    mine = next(
        (r for r in (await _attendance(session, [x.id]))[x.id] if r.learner_id == lid), None
    )
    if mine is None:
        session.add(
            LectureAttendance(
                tenant_id=x.tenant_id,
                scope_node_id=x.scope_node_id,
                lecture_id=x.id,
                learner_id=lid,
                mode="online",
                joined_at=utcnow(),
                recorded_by=current_context().user_id,
            )
        )
    elif mine.mode == "online":
        mine.left_at = None  # back in after a dropped connection
    await session.flush()
    return await get_lecture(session, x.id)


async def leave_lecture(session: AsyncSession, lecture_id: uuid.UUID) -> LectureView:
    x, _c, a = await _lecture(session, lecture_id)
    if a.role != "learner":
        raise Forbidden("only a learner who joined can leave")
    [lid] = a.learners
    mine = next(
        (r for r in (await _attendance(session, [x.id]))[x.id] if r.learner_id == lid), None
    )
    if mine is None or mine.mode != "online":
        raise Conflict("you have not joined this lecture online")
    if mine.left_at is None:
        mine.left_at = utcnow()
    await session.flush()
    return await get_lecture(session, x.id)


# --------------------------------------------------------------------------- figures


async def delivery(
    session: AsyncSession, since: datetime, until: datetime | None = None
) -> dict[uuid.UUID, LectureStat]:
    """Lectures by school between ``since`` and ``until`` (now): read under the caller's scope
    rules, so a viewer sees the schools they may see."""
    until = until or utcnow()
    rows = list(
        (
            await session.execute(
                select(Lecture).where(Lecture.starts_at >= since, Lecture.starts_at < until)
            )
        ).scalars()
    )
    if not rows:
        return {}
    courses = {
        c.id: c
        for c in (
            await session.execute(
                select(Course)
                .where(Course.id.in_({x.course_id for x in rows}))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    places: dict[uuid.UUID, int] = {}
    marks = await _attendance(session, [x.id for x in rows if x.status == "ended"])
    acc: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for x in rows:
        s = acc[x.institution_id]
        if x.status == "cancelled":
            s["cancelled"] += 1
            continue
        if x.status != "ended":
            s["scheduled"] += 1
            continue
        s["delivered"] += 1
        s[x.delivery] += 1
        s["recorded"] += 1 if x.recording_url else 0
        c = courses[x.course_id]
        if c.offering_id not in places:
            places[c.offering_id] = len(
                await _members(session, await _offering(session, c.offering_id))
            )
        s["expected"] += places[c.offering_id]
        s["attended"] += len(marks[x.id])
        s["attended_online"] += sum(1 for r in marks[x.id] if r.mode == "online")
    return {k: LectureStat(**v) for k, v in acc.items()}
