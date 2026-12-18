"""Attendance, complete (ADR-063, SMIS-ATT): the school day, codes, lateness, early leavers,
follow-up, persistent absence, missing registers, the fire roll, analytics, the State's return,
off-site registers and the family's view.

* **The school day** is the school's own: the morning and afternoon registration sessions with
  the time each register closes, numbered lesson periods and breaks, with times. A school with
  no plan uses the default (``DEFAULT_PLAN``).
* **Codes** are the school's own ("I" illness, "M" medical appointment, "B" educated off site),
  each with a meaning: present, off site, late, authorised or unauthorised absence. A mark keeps
  its code and is recorded as one of the four marks every report counts (ADR-032). A school
  that has none gets ``DEFAULT_CODES`` the first time it looks.
* **Lateness:** a late mark can carry the arrival time. The minutes late are counted from the
  session's start, and arriving after the register closed is an unauthorised absence ("U").
* **Early leavers** are signed out with the time, the reason and who collected them, and back
  in if they return. The fire roll leaves them out.
* **Follow-up:** each absence with no reason (absent, no code or "N") becomes a follow-up. The
  office records each contact and resolves it with a code, which corrects the mark with an
  evidential correction. Follow-ups are made by a daily run, or on demand.
* **Persistent absence:** a learner below the school's threshold (90% unless set) over at least
  the minimum number of registers. Interventions (a letter, a meeting, an attendance plan, a home
  visit, a referral) are opened with the rate they start from and reviewed against it.
* **Missing registers:** classes with no register once the session's register has closed. Class
  teachers are reminded.
* **The fire roll:** who should be on site now, by class: present or late at the latest
  session, less early leavers not back and learners off site; staff signed in and not out.
* **Analytics and the return:** rates by class, weekday, week and code, and minutes late. The
  State's return gives, per school beneath the caller's office, possible sessions, attended,
  authorised and unauthorised absence, the rate and persistent absentees.
"""

from __future__ import annotations

import itertools
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.models import AcademicPeriod, ClassGroup
from syntegra.attendance import api as att
from syntegra.attendance.models import (
    CODE_MEANINGS,
    INTERVENTION_KINDS,
    MEANING_STATUS,
    AbsenceFollowUp,
    AttendanceCode,
    AttendanceCorrection,
    AttendanceIntervention,
    DayPeriod,
    EarlyLeave,
    LearnerMark,
    OffsiteMark,
    OffsiteRegister,
    Register,
    StaffAttendance,
)
from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.hr.models import Staff
from syntegra.institutions.models import Institution
from syntegra.learners.models import ClassMembership, Learner
from syntegra.mdm.api import is_demo
from syntegra.mdm.models import Person

BYPASS = att.BYPASS
PA_THRESHOLD_KEY = "attendance.pa_threshold"
PA_MIN_KEY = "attendance.pa_min_sessions"
DEFAULT_PA_THRESHOLD = 90
FOLLOWUP_DAYS_BACK = 5

# (kind, code, label, starts, ends, register closes)
DEFAULT_PLAN: tuple[tuple[str, str, str, str, str, str | None], ...] = (
    ("session", "am", "Morning registration", "08:00", "12:00", "08:30"),
    ("lesson", "P1", "Period 1", "08:10", "08:50", None),
    ("lesson", "P2", "Period 2", "08:50", "09:30", None),
    ("lesson", "P3", "Period 3", "09:30", "10:10", None),
    ("break", "B1", "Short break", "10:10", "10:40", None),
    ("lesson", "P4", "Period 4", "10:40", "11:20", None),
    ("lesson", "P5", "Period 5", "11:20", "12:00", None),
    ("break", "B2", "Long break", "12:00", "12:30", None),
    ("session", "pm", "Afternoon registration", "12:30", "14:30", "12:45"),
    ("lesson", "P6", "Period 6", "12:40", "13:20", None),
    ("lesson", "P7", "Period 7", "13:20", "14:00", None),
)
DEFAULT_CODES: tuple[tuple[str, str, str], ...] = (
    ("/", "Present", "present"),
    ("L", "Late, before the register closed", "late"),
    ("U", "Late, after the register closed", "unauthorised"),
    ("B", "Educated off site (trip, sport, approved activity)", "off_site"),
    ("I", "Illness", "authorised"),
    ("M", "Medical or dental appointment", "authorised"),
    ("R", "Religious observance", "authorised"),
    ("E", "Excluded or suspended", "authorised"),
    ("C", "Other authorised circumstances", "authorised"),
    ("O", "Unauthorised absence", "unauthorised"),
    ("G", "Holiday not agreed by the school", "unauthorised"),
    ("N", "No reason yet", "unauthorised"),
)
NO_REASON = ("N",)


def _t(v: str) -> time:
    return time.fromisoformat(v)


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


async def _school(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    return await att._institution(session, institution_id)


# --------------------------------------------------------------------------- the school day


@dataclass(frozen=True, slots=True)
class PeriodView:
    kind: str
    code: str
    label: str
    starts_at: time
    ends_at: time
    register_closes_at: time | None


@dataclass(frozen=True, slots=True)
class DayPlan:
    institution_id: uuid.UUID
    default: bool
    periods: list[PeriodView]

    def session(self, code: str) -> PeriodView | None:
        return next((p for p in self.periods if p.kind == "session" and p.code == code), None)


def _default_plan(institution_id: uuid.UUID) -> DayPlan:
    return DayPlan(
        institution_id,
        True,
        [
            PeriodView(k, c, label, _t(a), _t(b), _t(x) if x else None)
            for k, c, label, a, b, x in DEFAULT_PLAN
        ],
    )


async def day_plan(session: AsyncSession, institution_id: uuid.UUID) -> DayPlan:
    inst = await _school(session, institution_id)
    rows = list(
        (
            await session.execute(
                select(DayPeriod)
                .where(DayPeriod.institution_id == inst.id)
                .order_by(DayPeriod.position)
            )
        ).scalars()
    )
    if not rows:
        return _default_plan(inst.id)
    return DayPlan(
        inst.id,
        False,
        [
            PeriodView(r.kind, r.code, r.label, r.starts_at, r.ends_at, r.register_closes_at)
            for r in rows
        ],
    )


async def set_day_plan(
    session: AsyncSession, institution_id: uuid.UUID, periods: list[PeriodView]
) -> DayPlan:
    """Replace the school's day. It needs a morning and an afternoon session (``am``, ``pm``),
    each with the time its register closes; lessons do not overlap one another."""
    inst = await _school(session, institution_id)
    if not 2 <= len(periods) <= 40:
        raise ValidationFailed("a day has 2 to 40 blocks")
    codes = [p.code for p in periods]
    if len(set(codes)) != len(codes):
        raise ValidationFailed("each block has its own code")
    for p in periods:
        if p.kind not in ("session", "lesson", "break", "registration"):
            raise ValidationFailed("a block is a session, a lesson, a break or registration")
        if p.ends_at <= p.starts_at:
            raise ValidationFailed(f"{p.label} ends after it starts")
        if not p.label.strip() or len(p.label) > 60 or not 1 <= len(p.code) <= 8:
            raise ValidationFailed("give each block a label and a short code")
        if p.kind == "session":
            if p.code not in ("am", "pm"):
                raise ValidationFailed("the sessions are am and pm")
            if p.register_closes_at is None or not (
                p.starts_at <= p.register_closes_at < p.ends_at
            ):
                raise ValidationFailed(f"{p.label}: the register closes during the session")
    sessions = {p.code for p in periods if p.kind == "session"}
    if sessions != {"am", "pm"}:
        raise ValidationFailed("the day has a morning (am) and an afternoon (pm) session")
    lessons = sorted((p for p in periods if p.kind == "lesson"), key=lambda p: p.starts_at)
    for a, b in itertools.pairwise(lessons):
        if b.starts_at < a.ends_at:
            raise ValidationFailed(f"{a.label} and {b.label} overlap")
    await session.execute(delete(DayPeriod).where(DayPeriod.institution_id == inst.id))
    for i, p in enumerate(sorted(periods, key=lambda p: (p.starts_at, p.kind != "session"))):
        session.add(
            DayPeriod(
                tenant_id=inst.tenant_id,
                scope_node_id=inst.scope_node_id,
                institution_id=inst.id,
                kind=p.kind,
                code=p.code,
                label=p.label.strip(),
                starts_at=p.starts_at,
                ends_at=p.ends_at,
                register_closes_at=p.register_closes_at if p.kind == "session" else None,
                position=i,
            )
        )
    await session.flush()
    return await day_plan(session, inst.id)


# --------------------------------------------------------------------------- codes


@dataclass(frozen=True, slots=True)
class CodeView:
    code: str
    label: str
    meaning: str
    status: str
    active: bool


def _cview(c: AttendanceCode) -> CodeView:
    return CodeView(c.code, c.label, c.meaning, MEANING_STATUS[c.meaning], c.active)


async def codes(session: AsyncSession, institution_id: uuid.UUID) -> list[CodeView]:
    """The school's codes; the defaults are added the first time a school looks."""
    inst = await _school(session, institution_id)
    rows = list(
        (
            await session.execute(
                select(AttendanceCode).where(AttendanceCode.institution_id == inst.id)
            )
        ).scalars()
    )
    if not rows:
        for code, label, meaning in DEFAULT_CODES:
            row = AttendanceCode(
                tenant_id=inst.tenant_id,
                scope_node_id=inst.scope_node_id,
                institution_id=inst.id,
                code=code,
                label=label,
                meaning=meaning,
                active=True,
            )
            session.add(row)
            rows.append(row)
        await session.flush()
    order = [c for c, _, _ in DEFAULT_CODES]
    rows.sort(key=lambda r: (order.index(r.code) if r.code in order else 99, r.code))
    return [_cview(r) for r in rows]


async def set_code(
    session: AsyncSession,
    institution_id: uuid.UUID,
    code: str,
    label: str,
    meaning: str,
    *,
    active: bool = True,
) -> CodeView:
    inst = await _school(session, institution_id)
    c = code.strip().upper()
    if not 1 <= len(c) <= 2 or not all(ch.isalnum() or ch in "/#-" for ch in c):
        raise ValidationFailed("a code is one or two letters, digits or / # -")
    if meaning not in CODE_MEANINGS:
        raise ValidationFailed(f"the meaning is one of {', '.join(CODE_MEANINGS)}")
    lab = " ".join(label.split())
    if not lab or len(lab) > 60:
        raise ValidationFailed("describe the code in at most 60 characters")
    await codes(session, inst.id)
    row = await session.scalar(
        select(AttendanceCode).where(
            AttendanceCode.institution_id == inst.id, AttendanceCode.code == c
        )
    )
    if row is None:
        row = AttendanceCode(
            tenant_id=inst.tenant_id,
            scope_node_id=inst.scope_node_id,
            institution_id=inst.id,
            code=c,
        )
        session.add(row)
    elif c in ("/", "N") and (meaning != row.meaning or not active):
        raise Conflict(f"the code {c} is fixed: the platform relies on it")
    row.label, row.meaning, row.active = lab, meaning, active
    await session.flush()
    return _cview(row)


async def code_map(session: AsyncSession, institution_id: uuid.UUID) -> dict[str, CodeView]:
    return {c.code: c for c in await codes(session, institution_id)}


# --------------------------------------------------------------------------- marks with codes


@dataclass(frozen=True, slots=True)
class Coded:
    status: str
    reason: str | None
    code: str | None
    arrived_at: time | None
    minutes_late: int | None


async def resolve_mark(
    session: AsyncSession,
    institution_id: uuid.UUID,
    sess: str,
    status: str,
    reason: str | None,
    code: str | None,
    arrived_at: time | None,
) -> Coded:
    """What a mark is recorded as: the code's meaning gives the status (and the reason for an
    authorised absence); a late arrival's minutes come from the session's start, and arriving
    after the register closed is an unauthorised absence ("U")."""
    c = (code or "").strip().upper() or None
    if c is not None:
        cm = await code_map(session, institution_id)
        if c not in cm or not cm[c].active:
            raise ValidationFailed(f"{c} is not one of the school's codes")
        status = cm[c].status
        if cm[c].meaning == "authorised" and not (reason or "").strip():
            reason = cm[c].label
    minutes: int | None = None
    if arrived_at is not None:
        if status not in ("late", "present"):
            raise ValidationFailed("an arrival time goes with a late mark")
        plan = await day_plan(session, institution_id)
        s = plan.session(sess)
        if s is not None:
            minutes = max(0, _minutes(arrived_at) - _minutes(s.starts_at))
            closes = s.register_closes_at
            if closes is not None and arrived_at > closes:
                return Coded(
                    "absent",
                    f"Arrived {arrived_at:%H:%M}, after the register closed",
                    "U",
                    arrived_at,
                    minutes,
                )
        status = "late" if minutes else status
        c = c or ("L" if status == "late" else None)
    return Coded(status, reason, c, arrived_at, minutes)


# --------------------------------------------------------------------------- early leavers


@dataclass(frozen=True, slots=True)
class LeaveView:
    id: uuid.UUID
    learner_id: uuid.UUID
    name: str
    class_name: str | None
    on_date: date
    left_at: time
    reason: str
    collected_by: str | None
    returned_at: time | None
    demo: bool


async def _learner_at(
    session: AsyncSession, learner_id: uuid.UUID, on: date
) -> tuple[Learner, Person, ClassGroup]:
    from syntegra.attendance import absence

    c = await absence.class_on(session, learner_id, on)
    if c is None:
        raise NotFound("learner not found in a class on that day")
    await att._class(session, c.id)  # the class is within the caller's scope
    ln = await session.get(Learner, learner_id)
    p = await session.get(Person, ln.person_id) if ln else None
    if ln is None or p is None:
        raise NotFound("learner not found")
    return ln, p, c


async def _lview(session: AsyncSession, e: EarlyLeave) -> LeaveView:
    from syntegra.attendance import absence

    ln = await session.get(Learner, e.learner_id)
    p = await session.get(Person, ln.person_id) if ln else None
    c = await absence.class_on(session, e.learner_id, e.on_date)
    return LeaveView(
        e.id,
        e.learner_id,
        att._name(p) if p else "",
        c.name if c else None,
        e.on_date,
        e.left_at,
        e.reason,
        e.collected_by,
        e.returned_at,
        is_demo(p.source_system) if p else False,
    )


async def sign_out(
    session: AsyncSession,
    learner_id: uuid.UUID,
    *,
    left_at: time,
    reason: str,
    collected_by: str | None,
    on: date | None = None,
) -> LeaveView:
    day = on or att.local_now().date()
    _ln, _p, c = await _learner_at(session, learner_id, day)
    why = " ".join(reason.split())
    if len(why) < 3:
        raise ValidationFailed("give the reason for leaving")
    open_ = await session.scalar(
        select(EarlyLeave.id).where(
            EarlyLeave.learner_id == learner_id,
            EarlyLeave.on_date == day,
            EarlyLeave.returned_at.is_(None),
        )
    )
    if open_:
        raise Conflict("this learner is already signed out")
    e = EarlyLeave(
        tenant_id=c.tenant_id,
        scope_node_id=c.scope_node_id,
        institution_id=c.institution_id,
        learner_id=learner_id,
        on_date=day,
        left_at=left_at,
        reason=why[:200],
        collected_by=" ".join((collected_by or "").split())[:200] or None,
        recorded_by=current_context().user_id,
    )
    session.add(e)
    await session.flush()
    return await _lview(session, e)


async def sign_back(session: AsyncSession, leave_id: uuid.UUID, at: time) -> LeaveView:
    e = await session.get(EarlyLeave, leave_id)
    if e is None:
        raise NotFound("not found")
    await _school(session, e.institution_id)
    if e.returned_at is not None:
        raise Conflict("already signed back in")
    if at < e.left_at:
        raise ValidationFailed("the learner came back after leaving")
    e.returned_at = at
    await session.flush()
    return await _lview(session, e)


async def early_leavers(
    session: AsyncSession, institution_id: uuid.UUID, on: date
) -> list[LeaveView]:
    inst = await _school(session, institution_id)
    rows = (
        await session.execute(
            select(EarlyLeave)
            .where(EarlyLeave.institution_id == inst.id, EarlyLeave.on_date == on)
            .order_by(EarlyLeave.left_at)
        )
    ).scalars()
    return [await _lview(session, e) for e in rows]


# --------------------------------------------------------------------------- follow-up


@dataclass(frozen=True, slots=True)
class FollowUpView:
    id: uuid.UUID
    learner_id: uuid.UUID
    name: str
    class_name: str
    on_date: date
    session: str
    status: str
    attempts: int
    resolution_code: str | None
    note: str | None
    guardian: str | None
    guardian_phone: str | None
    demo: bool
    history: list[dict[str, Any]] = field(default_factory=list)


async def _main_guardian(
    session: AsyncSession, learner_id: uuid.UUID
) -> tuple[str | None, str | None]:
    from syntegra.learners import api as lrn

    try:
        v = await lrn.get_learner(session, learner_id)
    except NotFound:
        return None, None
    g = v.guardians[0] if v.guardians else None
    return (g.name, g.phone) if g else (None, None)


async def _fview(session: AsyncSession, f: AbsenceFollowUp) -> FollowUpView:
    m = await session.get(LearnerMark, f.mark_id)
    reg = await session.get(Register, m.register_id) if m else None
    c = await session.get(ClassGroup, reg.class_group_id) if reg else None
    ln = await session.get(Learner, f.learner_id)
    p = await session.get(Person, ln.person_id) if ln else None
    gname, gphone = await _main_guardian(session, f.learner_id)
    return FollowUpView(
        f.id,
        f.learner_id,
        att._name(p) if p else "",
        c.name if c else "",
        f.on_date,
        reg.session if reg else "",
        f.status,
        f.attempts,
        f.resolution_code,
        f.note,
        gname,
        gphone,
        is_demo(p.source_system) if p else False,
        list(f.history or []),
    )


def _log(f: AbsenceFollowUp, status: str, note: str | None) -> None:
    ctx = current_context()
    f.history = [
        *(f.history or []),
        {
            "at": utcnow().isoformat(timespec="seconds"),
            "status": status,
            "by": str(ctx.user_id) if ctx.user_id else None,
            "note": note,
        },
    ]


async def chase(
    session: AsyncSession, institution_id: uuid.UUID, *, since: date | None = None
) -> int:
    """Open a follow-up for every absence with no reason since ``since`` (the last five school
    days unless given). Run daily; safe to run again."""
    inst = await _school(session, institution_id)
    today = att.local_now().date()
    start = since or att.school_days_back(today, FOLLOWUP_DAYS_BACK)[0]
    rows = (
        await session.execute(
            select(LearnerMark, Register.on_date)
            .join(Register, Register.id == LearnerMark.register_id)
            .outerjoin(AbsenceFollowUp, AbsenceFollowUp.mark_id == LearnerMark.id)
            .where(
                Register.institution_id == inst.id,
                Register.on_date >= start,
                Register.on_date <= today,
                LearnerMark.status == "absent",
                (LearnerMark.code.is_(None)) | (LearnerMark.code.in_(NO_REASON)),
                LearnerMark.reason.is_(None),
                AbsenceFollowUp.id.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).all()
    for m, on in rows:
        f = AbsenceFollowUp(
            tenant_id=inst.tenant_id,
            scope_node_id=inst.scope_node_id,
            institution_id=inst.id,
            learner_id=m.learner_id,
            mark_id=m.id,
            on_date=on,
            status="open",
            attempts=0,
            history=[],
        )
        _log(f, "open", "no reason given for the absence")
        session.add(f)
    await session.flush()
    return len(rows)


async def followups(
    session: AsyncSession, institution_id: uuid.UUID, *, status: str | None = "live"
) -> list[FollowUpView]:
    inst = await _school(session, institution_id)
    q = select(AbsenceFollowUp).where(AbsenceFollowUp.institution_id == inst.id)
    if status == "live":
        q = q.where(AbsenceFollowUp.status.in_(("open", "contacted")))
    elif status:
        q = q.where(AbsenceFollowUp.status == status)
    q = q.order_by(AbsenceFollowUp.on_date.desc()).limit(500)
    return [await _fview(session, f) for f in (await session.execute(q)).scalars()]


async def _followup(session: AsyncSession, followup_id: uuid.UUID) -> AbsenceFollowUp:
    f = await session.get(AbsenceFollowUp, followup_id)
    if f is None:
        raise NotFound("follow-up not found")
    await _school(session, f.institution_id)
    return f


async def contact(session: AsyncSession, followup_id: uuid.UUID, note: str) -> FollowUpView:
    f = await _followup(session, followup_id)
    if f.status not in ("open", "contacted"):
        raise Conflict(f"this follow-up is {f.status}")
    text = " ".join(note.split())[:500]
    if len(text) < 3:
        raise ValidationFailed("say how the family was contacted and what happened")
    f.attempts += 1
    f.status = "contacted"
    _log(f, "contacted", text)
    await session.flush()
    return await _fview(session, f)


async def resolve(
    session: AsyncSession,
    followup_id: uuid.UUID,
    *,
    code: str,
    note: str | None,
    close: bool = False,
) -> FollowUpView:
    """The reason arrived: the mark takes the code (corrected with an evidential record). Or,
    with ``close``, no reason came: the mark becomes an unauthorised absence ("O")."""
    f = await _followup(session, followup_id)
    if f.status not in ("open", "contacted"):
        raise Conflict(f"this follow-up is {f.status}")
    m = await session.get(LearnerMark, f.mark_id)
    if m is None:
        raise NotFound("mark not found")
    c = "O" if close else code.strip().upper()
    cm = await code_map(session, f.institution_id)
    if c not in cm or not cm[c].active:
        raise ValidationFailed(f"{c} is not one of the school's codes")
    if c in NO_REASON:
        raise ValidationFailed("choose the reason the family gave")
    text = " ".join((note or "").split())[:200] or None
    new_status = cm[c].status
    reason = (text or cm[c].label)[:200]
    if (m.status, m.code) != (new_status, c):
        session.add(
            AttendanceCorrection(
                tenant_id=m.tenant_id,
                mark_id=m.id,
                old_status=m.status,
                new_status=new_status,
                reason=f"follow-up: {cm[c].label}"[:200],
                by_user=current_context().user_id,
            )
        )
    m.status, m.code, m.reason = new_status, c, reason
    f.status = "closed" if close else "resolved"
    f.resolution_code, f.note = c, text
    _log(f, f.status, f"{c}: {cm[c].label}" + (f" ({text})" if text else ""))
    await session.flush()
    return await _fview(session, f)


# --------------------------------------------------------------------------- persistent absence


@dataclass(frozen=True, slots=True)
class Policy:
    threshold: int  # percent
    min_sessions: int


async def policy(session: AsyncSession, institution_id: uuid.UUID) -> Policy:
    inst = await _school(session, institution_id)
    t = await governance.resolve_config(session, inst.scope_node_id, PA_THRESHOLD_KEY)
    n = await governance.resolve_config(session, inst.scope_node_id, PA_MIN_KEY)
    return Policy(
        int(t) if isinstance(t, int | str) and str(t).isdigit() else DEFAULT_PA_THRESHOLD,
        int(n) if isinstance(n, int | str) and str(n).isdigit() else att.PERSISTENT_MIN_REGISTERS,
    )


async def set_policy(
    session: AsyncSession, institution_id: uuid.UUID, threshold: int, min_sessions: int
) -> Policy:
    inst = await _school(session, institution_id)
    if not 50 <= threshold <= 100:
        raise ValidationFailed("the threshold is 50-100%")
    if not 1 <= min_sessions <= 400:
        raise ValidationFailed("the minimum is 1-400 registers")
    await governance.set_config(
        session,
        scope_node_id=inst.scope_node_id,
        key=PA_THRESHOLD_KEY,
        value=threshold,
        replace_same_day=True,
    )
    await governance.set_config(
        session,
        scope_node_id=inst.scope_node_id,
        key=PA_MIN_KEY,
        value=min_sessions,
        replace_same_day=True,
    )
    return await policy(session, inst.id)


@dataclass(frozen=True, slots=True)
class InterventionView:
    id: uuid.UUID
    learner_id: uuid.UUID
    name: str
    kind: str
    status: str
    opened_on: date
    review_on: date
    review_due: bool
    rate_at_start: Any
    rate_at_review: Any
    plan: str
    outcome: str | None


@dataclass(frozen=True, slots=True)
class AbsenteeLine:
    learner_id: uuid.UUID
    name: str
    class_name: str
    registers: int
    rate: float
    unauthorised: int
    open_intervention: InterventionView | None
    demo: bool


async def _iview(session: AsyncSession, i: AttendanceIntervention) -> InterventionView:
    ln = await session.get(Learner, i.learner_id)
    p = await session.get(Person, ln.person_id) if ln else None
    return InterventionView(
        i.id,
        i.learner_id,
        att._name(p) if p else "",
        i.kind,
        i.status,
        i.opened_on,
        i.review_on,
        i.status == "open" and i.review_on <= att.local_now().date(),
        i.rate_at_start,
        i.rate_at_review,
        i.plan,
        i.outcome,
    )


def _pct(rate: float | None) -> Decimal | None:
    return None if rate is None else Decimal(str(rate * 100)).quantize(Decimal("0.01"))


async def persistent_absentees(
    session: AsyncSession, institution_id: uuid.UUID, start: date, end: date
) -> list[AbsenteeLine]:
    """Learners below the school's threshold over at least its minimum number of registers."""
    inst = await _school(session, institution_id)
    pol = await policy(session, inst.id)
    rows = await session.execute(
        select(
            LearnerMark.learner_id,
            Register.class_group_id,
            LearnerMark.status,
            func.count(LearnerMark.id),
        )
        .join(Register, Register.id == LearnerMark.register_id)
        .where(
            Register.institution_id == inst.id,
            Register.on_date >= start,
            Register.on_date <= end,
        )
        .group_by(LearnerMark.learner_id, Register.class_group_id, LearnerMark.status)
        .execution_options(**BYPASS)
    )
    sums: dict[uuid.UUID, att.Summary] = defaultdict(att.Summary)
    classes: dict[uuid.UUID, uuid.UUID] = {}
    for lid, cid, status, n in rows:
        sums[lid].add(status, n)
        classes[lid] = cid
    out: list[AbsenteeLine] = []
    for lid, s in sums.items():
        if s.rate is None or s.opened < pol.min_sessions or s.rate * 100 >= pol.threshold:
            continue
        ln = await session.get(Learner, lid)
        p = await session.get(Person, ln.person_id) if ln else None
        c = await session.get(ClassGroup, classes[lid])
        iv = await session.scalar(
            select(AttendanceIntervention)
            .where(
                AttendanceIntervention.learner_id == lid,
                AttendanceIntervention.institution_id == inst.id,
                AttendanceIntervention.status == "open",
            )
            .order_by(AttendanceIntervention.opened_on.desc())
            .limit(1)
        )
        out.append(
            AbsenteeLine(
                lid,
                att._name(p) if p else "",
                c.name if c else "",
                s.opened,
                round(s.rate, 4),
                s.absent,
                await _iview(session, iv) if iv else None,
                is_demo(p.source_system) if p else False,
            )
        )
    return sorted(out, key=lambda x: (x.rate, x.name))


async def open_intervention(
    session: AsyncSession,
    learner_id: uuid.UUID,
    *,
    kind: str,
    plan: str,
    review_on: date,
    owner_user_id: uuid.UUID | None = None,
) -> InterventionView:
    today = att.local_now().date()
    _ln, _p, c = await _learner_at(session, learner_id, today)
    if kind not in INTERVENTION_KINDS:
        raise ValidationFailed(f"the kind is one of {', '.join(INTERVENTION_KINDS)}")
    text = " ".join(plan.split())[:1000]
    if len(text) < 10:
        raise ValidationFailed("write the plan: what will happen, who does it, by when")
    if not today < review_on <= today + timedelta(days=120):
        raise ValidationFailed("review within 120 days")
    rate = await att.learner_rate(session, learner_id, today - timedelta(days=90), today)
    i = AttendanceIntervention(
        tenant_id=c.tenant_id,
        scope_node_id=c.scope_node_id,
        institution_id=c.institution_id,
        learner_id=learner_id,
        kind=kind,
        status="open",
        opened_on=today,
        review_on=review_on,
        rate_at_start=_pct(rate),
        plan=text,
        owner_user_id=owner_user_id or current_context().user_id,
    )
    session.add(i)
    await session.flush()
    return await _iview(session, i)


async def review_intervention(
    session: AsyncSession,
    intervention_id: uuid.UUID,
    *,
    outcome: str,
    close: bool,
    next_review_on: date | None = None,
) -> InterventionView:
    """The review: the rate since the intervention began, against the rate it started from."""
    i = await session.get(AttendanceIntervention, intervention_id)
    if i is None:
        raise NotFound("intervention not found")
    await _school(session, i.institution_id)
    if i.status != "open":
        raise Conflict("this intervention is closed")
    text = " ".join(outcome.split())[:1000]
    if len(text) < 5:
        raise ValidationFailed("record what happened")
    today = att.local_now().date()
    i.rate_at_review = _pct(await att.learner_rate(session, i.learner_id, i.opened_on, today))
    i.outcome = text
    if close:
        i.status = "closed"
    else:
        if next_review_on is None or not today < next_review_on <= today + timedelta(days=120):
            raise ValidationFailed("set the next review within 120 days, or close it")
        i.review_on = next_review_on
    await session.flush()
    return await _iview(session, i)


async def interventions(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    learner_id: uuid.UUID | None = None,
    status: str | None = "open",
) -> list[InterventionView]:
    inst = await _school(session, institution_id)
    q = select(AttendanceIntervention).where(AttendanceIntervention.institution_id == inst.id)
    if learner_id:
        q = q.where(AttendanceIntervention.learner_id == learner_id)
    if status:
        q = q.where(AttendanceIntervention.status == status)
    q = q.order_by(AttendanceIntervention.review_on)
    return [await _iview(session, i) for i in (await session.execute(q)).scalars()]


# --------------------------------------------------------------------------- missing registers


@dataclass(frozen=True, slots=True)
class MissingLine:
    class_id: uuid.UUID
    class_name: str
    session: str
    teacher: str | None
    teacher_staff_id: uuid.UUID | None


async def _active_classes(
    session: AsyncSession, institution_id: uuid.UUID, on: date
) -> list[ClassGroup]:
    rows = (
        await session.execute(
            select(ClassGroup)
            .join(ClassMembership, ClassMembership.class_group_id == ClassGroup.id)
            .where(
                ClassGroup.institution_id == institution_id,
                ClassGroup.status == "active",
                ClassMembership.valid_from <= on,
                (ClassMembership.valid_to.is_(None)) | (ClassMembership.valid_to >= on),
            )
            .distinct()
            .order_by(ClassGroup.name)
        )
    ).scalars()
    return list(rows)


async def missing_registers(
    session: AsyncSession, institution_id: uuid.UUID, on: date, *, now: time | None = None
) -> list[MissingLine]:
    """Classes with no register once the session's register has closed (for today, by now)."""
    inst = await _school(session, institution_id)
    plan = await day_plan(session, inst.id)
    today = att.local_now().date()
    clock = now or att.local_now().time()
    due = [
        s
        for s in ("am", "pm")
        if on < today
        or (
            on == today
            and (p := plan.session(s)) is not None
            and p.register_closes_at is not None
            and clock >= p.register_closes_at
        )
    ]
    if not due or on > today:
        return []
    taken = {
        (cid, s)
        for cid, s in (
            await session.execute(
                select(Register.class_group_id, Register.session).where(
                    Register.institution_id == inst.id, Register.on_date == on
                )
            )
        ).all()
    }
    out = []
    for c in await _active_classes(session, inst.id, on):
        why, _ = await att.not_a_school_day(session, c, on)
        if why:
            continue
        from syntegra.academic import api as academic

        teacher = (await academic.class_view(session, c)).class_teacher_name
        for s in due:
            if (c.id, s) not in taken:
                out.append(MissingLine(c.id, c.name, s, teacher, c.class_teacher_staff_id))
    return out


async def remind_missing(session: AsyncSession, institution_id: uuid.UUID, on: date) -> int:
    """Tell each class teacher whose register is missing (one notification per teacher)."""
    from syntegra.attendance import absence
    from syntegra.notifications import api as ntf

    lines = await missing_registers(session, institution_id, on)
    by_staff: dict[uuid.UUID, list[MissingLine]] = defaultdict(list)
    for m in lines:
        if m.teacher_staff_id:
            by_staff[m.teacher_staff_id].append(m)
    sent = 0
    for staff_id, ms in by_staff.items():
        users = await absence.staff_users(session, [staff_id])
        if not users:
            continue
        names = ", ".join(f"{m.class_name} ({m.session.upper()})" for m in ms)
        await ntf.notify(
            session,
            users,
            category="attendance",
            title="Register not taken",
            body=f"{on:%a %d %b}: {names}. Take it now, or ask the office to record it.",
            link="/attendance",
        )
        sent += 1
    return sent


# --------------------------------------------------------------------------- fire roll


@dataclass(frozen=True, slots=True)
class RollLine:
    learner_id: uuid.UUID
    name: str
    status: str  # on site, late, left, off site, unknown
    note: str | None
    demo: bool


@dataclass(frozen=True, slots=True)
class RollClass:
    class_id: uuid.UUID
    class_name: str
    register_taken: bool
    on_site: int
    learners: list[RollLine]


@dataclass(frozen=True, slots=True)
class FireRoll:
    institution_id: uuid.UUID
    school_name: str
    at: datetime
    session: str
    on_site: int
    classes: list[RollClass]
    staff: list[dict[str, Any]]


async def fire_roll(session: AsyncSession, institution_id: uuid.UUID) -> FireRoll:
    """Who should be on site now: by class from the latest register today, less early leavers
    not back and learners off site; staff signed in and not out."""
    inst = await _school(session, institution_id)
    now = att.local_now()
    today = now.date()
    plan = await day_plan(session, inst.id)
    pm = plan.session("pm")
    sess = "pm" if pm is not None and now.time() >= pm.starts_at else "am"
    left = {
        e.learner_id: e
        for e in (
            await session.execute(
                select(EarlyLeave).where(
                    EarlyLeave.institution_id == inst.id,
                    EarlyLeave.on_date == today,
                    EarlyLeave.returned_at.is_(None),
                )
            )
        ).scalars()
    }
    away = set(
        (
            await session.execute(
                select(OffsiteMark.learner_id)
                .join(OffsiteRegister, OffsiteRegister.id == OffsiteMark.register_id)
                .where(
                    OffsiteRegister.institution_id == inst.id,
                    OffsiteRegister.on_date == today,
                    OffsiteMark.status.in_(("expected", "present")),
                )
            )
        ).scalars()
    )
    classes: list[RollClass] = []
    total = 0
    for c in await _active_classes(session, inst.id, today):
        regs = {
            r.session: r
            for r in (
                await session.execute(
                    select(Register).where(
                        Register.class_group_id == c.id, Register.on_date == today
                    )
                )
            ).scalars()
        }
        reg = regs.get(sess) or regs.get("am")
        marks = {}
        if reg is not None:
            marks = {
                m.learner_id: m
                for m in (
                    await session.execute(
                        select(LearnerMark)
                        .where(LearnerMark.register_id == reg.id)
                        .execution_options(**BYPASS)
                    )
                ).scalars()
            }
        lines = []
        for lid, _eid, p in await att.members_on(session, c.id, today):
            m = marks.get(lid)
            if lid in left:
                st, note = "left", f"left at {left[lid].left_at:%H:%M}: {left[lid].reason}"
            elif lid in away:
                st, note = "off site", None
            elif m is None:
                st, note = "unknown", "register not taken"
            elif m.status in ("present", "late") and m.code != "B":
                st, note = "on site", None
            else:
                continue  # absent today: not on site
            lines.append(RollLine(lid, att._name(p), st, note, is_demo(p.source_system)))
        n = sum(1 for x in lines if x.status in ("on site", "unknown"))
        total += n
        classes.append(RollClass(c.id, c.name, reg is not None, n, lines))
    staff = []
    for sa, p in (
        await session.execute(
            select(StaffAttendance, Person)
            .join(Staff, Staff.id == StaffAttendance.staff_id)
            .join(Person, Person.id == Staff.person_id)
            .where(
                StaffAttendance.institution_id == inst.id,
                StaffAttendance.on_date == today,
                StaffAttendance.status.in_(("present", "late")),
                StaffAttendance.time_out.is_(None),
            )
            .execution_options(**BYPASS)
        )
    ).all():
        staff.append(
            {
                "name": f"{p.given_name} {p.family_name}",
                "since": sa.time_in.strftime("%H:%M") if sa.time_in else None,
            }
        )
    return FireRoll(inst.id, inst.name, utcnow(), sess, total, classes, staff)


# --------------------------------------------------------------------------- analytics


@dataclass(frozen=True, slots=True)
class Analytics:
    institution_id: uuid.UUID
    start: date
    end: date
    registers: int
    rate: float | None
    counts: dict[str, int]
    by_class: list[dict[str, Any]]
    by_weekday: list[dict[str, Any]]
    by_week: list[dict[str, Any]]
    by_code: list[dict[str, Any]]
    late_marks: int
    average_minutes_late: float | None
    persistent_absentees: int
    unexplained_open: int
    demo: bool


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")


def _rate(present: int, total: int) -> float | None:
    return round(present / total, 4) if total else None


async def analytics(
    session: AsyncSession, institution_id: uuid.UUID, start: date, end: date
) -> Analytics:
    inst = await _school(session, institution_id)
    if end < start or (end - start).days > 400:
        raise ValidationFailed("choose a period of at most 400 days")
    rows = (
        await session.execute(
            select(
                Register.on_date,
                Register.class_group_id,
                LearnerMark.status,
                LearnerMark.code,
                LearnerMark.minutes_late,
            )
            .join(Register, Register.id == LearnerMark.register_id)
            .where(
                Register.institution_id == inst.id,
                Register.on_date >= start,
                Register.on_date <= end,
            )
            .execution_options(**BYPASS)
        )
    ).all()
    counts: Counter[str] = Counter()
    cls: dict[uuid.UUID, Counter[str]] = defaultdict(Counter)
    wd: dict[int, Counter[str]] = defaultdict(Counter)
    wk: dict[date, Counter[str]] = defaultdict(Counter)
    code_n: Counter[str] = Counter()
    late_minutes: list[int] = []
    for on, cid, status, code, mins in rows:
        counts[status] += 1
        ok = "ok" if status in ("present", "late") else "no"
        for bucket in (cls[cid], wd[on.weekday()], wk[on - timedelta(days=on.weekday())]):
            bucket[ok] += 1
        code_n[code or {"present": "/", "late": "L", "absent": "N", "excused": "C"}[status]] += 1
        if status == "late" and mins is not None:
            late_minutes.append(mins)
    names = {
        c.id: c.name
        for c in (
            await session.execute(
                select(ClassGroup).where(ClassGroup.id.in_(list(cls) or [uuid.UUID(int=0)]))
            )
        ).scalars()
    }
    labels = {c.code: c.label for c in await codes(session, inst.id)}
    regs = int(
        await session.scalar(
            select(func.count(Register.id)).where(
                Register.institution_id == inst.id,
                Register.on_date >= start,
                Register.on_date <= end,
            )
        )
        or 0
    )
    total = sum(counts.values())
    present = counts["present"] + counts["late"]
    pa = await persistent_absentees(session, inst.id, start, end)
    open_fu = int(
        await session.scalar(
            select(func.count(AbsenceFollowUp.id)).where(
                AbsenceFollowUp.institution_id == inst.id,
                AbsenceFollowUp.status.in_(("open", "contacted")),
            )
        )
        or 0
    )
    demo = any(x.demo for x in pa) or bool(
        await session.scalar(
            select(func.count(Learner.id))
            .join(Person, Person.id == Learner.person_id)
            .join(ClassMembership, ClassMembership.learner_id == Learner.id)
            .join(ClassGroup, ClassGroup.id == ClassMembership.class_group_id)
            .where(ClassGroup.institution_id == inst.id, Person.source_system == "demo")
            .execution_options(**BYPASS)
        )
    )
    return Analytics(
        inst.id,
        start,
        end,
        regs,
        _rate(present, total),
        dict(counts),
        sorted(
            (
                {
                    "class_id": str(cid),
                    "class_name": names.get(cid, ""),
                    "marks": c["ok"] + c["no"],
                    "rate": _rate(c["ok"], c["ok"] + c["no"]),
                }
                for cid, c in cls.items()
            ),
            key=lambda x: (x["rate"] if x["rate"] is not None else 2, x["class_name"]),
        ),
        [
            {"day": WEEKDAYS[d], "rate": _rate(wd[d]["ok"], wd[d]["ok"] + wd[d]["no"])}
            for d in range(5)
        ],
        [
            {"week_of": w.isoformat(), "rate": _rate(c["ok"], c["ok"] + c["no"])}
            for w, c in sorted(wk.items())
        ],
        [
            {"code": k, "label": labels.get(k, k), "marks": n}
            for k, n in sorted(code_n.items(), key=lambda kv: -kv[1])
        ],
        counts["late"],
        round(sum(late_minutes) / len(late_minutes), 1) if late_minutes else None,
        len(pa),
        open_fu,
        demo,
    )


# --------------------------------------------------------------------------- the State's return


@dataclass(frozen=True, slots=True)
class ReturnLine:
    institution_id: uuid.UUID
    institution: str
    lga: str | None
    registers: int
    possible: int  # learner sessions
    attended: int
    authorised: int
    unauthorised: int
    rate: float | None
    persistent_absentees: int


async def attendance_return(session: AsyncSession, start: date, end: date) -> list[ReturnLine]:
    """Per school beneath the caller's office: the statutory-style attendance return."""
    ctx = current_context()
    if end < start or (end - start).days > 400:
        raise ValidationFailed("choose a period of at most 400 days")
    insts = list(
        (
            await session.execute(
                select(Institution)
                .where(Institution.scope_node_id.in_(governance.subtree_of(ctx.scope_node_id)))
                .order_by(Institution.name)
            )
        ).scalars()
    )
    if not insts:
        return []
    ids = [i.id for i in insts]
    agg: dict[uuid.UUID, Counter[str]] = defaultdict(Counter)
    for iid, status, n in (
        await session.execute(
            select(Register.institution_id, LearnerMark.status, func.count(LearnerMark.id))
            .join(Register, Register.id == LearnerMark.register_id)
            .where(
                Register.institution_id.in_(ids),
                Register.on_date >= start,
                Register.on_date <= end,
            )
            .group_by(Register.institution_id, LearnerMark.status)
            .execution_options(**BYPASS)
        )
    ).all():
        agg[iid][status] += int(n)
    regs = dict(
        (
            await session.execute(
                select(Register.institution_id, func.count(Register.id))
                .where(
                    Register.institution_id.in_(ids),
                    Register.on_date >= start,
                    Register.on_date <= end,
                )
                .group_by(Register.institution_id)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    out = []
    for i in insts:
        c = agg.get(i.id, Counter())
        possible = sum(c.values())
        attended = c["present"] + c["late"]
        pa = len(await persistent_absentees(session, i.id, start, end)) if possible else 0
        out.append(
            ReturnLine(
                i.id,
                i.name,
                getattr(i, "location", None),
                int(regs.get(i.id, 0)),
                possible,
                attended,
                c["excused"],
                c["absent"],
                _rate(attended, possible),
                pa,
            )
        )
    return out


# --------------------------------------------------------------------------- off-site registers


@dataclass(frozen=True, slots=True)
class OffsiteView:
    id: uuid.UUID
    kind: str
    title: str
    on_date: date
    location: str
    taken: bool
    learners: list[dict[str, Any]]


async def _oview(session: AsyncSession, r: OffsiteRegister) -> OffsiteView:
    out = []
    for m, p in (
        await session.execute(
            select(OffsiteMark, Person)
            .join(Learner, Learner.id == OffsiteMark.learner_id)
            .join(Person, Person.id == Learner.person_id)
            .where(OffsiteMark.register_id == r.id)
            .order_by(Person.family_name, Person.given_name)
            .execution_options(**BYPASS)
        )
    ).all():
        out.append(
            {
                "learner_id": str(m.learner_id),
                "name": att._name(p),
                "status": m.status,
                "demo": is_demo(p.source_system),
            }
        )
    return OffsiteView(r.id, r.kind, r.title, r.on_date, r.location, r.taken_at is not None, out)


async def create_offsite(
    session: AsyncSession,
    institution_id: uuid.UUID,
    *,
    kind: str,
    title: str,
    on: date,
    location: str,
    learner_ids: list[uuid.UUID],
) -> OffsiteView:
    inst = await _school(session, institution_id)
    if kind not in ("trip", "sport", "event", "other"):
        raise ValidationFailed("the kind is trip, sport, event or other")
    t, loc = " ".join(title.split())[:150], " ".join(location.split())[:200]
    if len(t) < 3 or len(loc) < 2:
        raise ValidationFailed("give the activity a title and a place")
    if not 1 <= len(set(learner_ids)) <= 500:
        raise ValidationFailed("choose 1-500 learners")
    for lid in set(learner_ids):
        _ln, _p, c = await _learner_at(session, lid, on)
        if c.institution_id != inst.id:
            raise ValidationFailed("every learner is at this school")
    r = OffsiteRegister(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        kind=kind,
        title=t,
        on_date=on,
        location=loc,
    )
    session.add(r)
    await session.flush()
    for lid in set(learner_ids):
        session.add(
            OffsiteMark(
                tenant_id=inst.tenant_id,
                scope_node_id=inst.scope_node_id,
                register_id=r.id,
                learner_id=lid,
                status="expected",
            )
        )
    await session.flush()
    return await _oview(session, r)


async def take_offsite(
    session: AsyncSession, register_id: uuid.UUID, present: set[uuid.UUID]
) -> OffsiteView:
    r = await session.get(OffsiteRegister, register_id)
    if r is None:
        raise NotFound("register not found")
    await _school(session, r.institution_id)
    marks = list(
        (
            await session.execute(select(OffsiteMark).where(OffsiteMark.register_id == r.id))
        ).scalars()
    )
    unknown = present - {m.learner_id for m in marks}
    if unknown:
        raise ValidationFailed("mark only the learners on this activity")
    for m in marks:
        m.status = "present" if m.learner_id in present else "absent"
    r.taken_by, r.taken_at = current_context().user_id, utcnow()
    await session.flush()
    return await _oview(session, r)


async def offsite_registers(
    session: AsyncSession, institution_id: uuid.UUID, start: date, end: date
) -> list[OffsiteView]:
    inst = await _school(session, institution_id)
    rows = (
        await session.execute(
            select(OffsiteRegister)
            .where(
                OffsiteRegister.institution_id == inst.id,
                OffsiteRegister.on_date >= start,
                OffsiteRegister.on_date <= end,
            )
            .order_by(OffsiteRegister.on_date.desc())
        )
    ).scalars()
    return [await _oview(session, r) for r in rows]


# --------------------------------------------------------------------------- family view


@dataclass(frozen=True, slots=True)
class LearnerOverview:
    learner_id: uuid.UUID
    start: date
    end: date
    registers: int
    rate: float | None
    counts: dict[str, int]
    by_week: list[dict[str, Any]]
    recent: list[dict[str, Any]]  # the latest absences and late arrivals
    late_minutes: int
    early_leaves: int


async def learner_overview(
    session: AsyncSession, learner_id: uuid.UUID, start: date, end: date
) -> LearnerOverview:
    """A learner's attendance for their family or themselves: the rate, the marks by kind, the
    weekly trend and the latest absences (with the reason recorded)."""
    rows = (
        await session.execute(
            select(Register.on_date, Register.session, LearnerMark)
            .join(Register, Register.id == LearnerMark.register_id)
            .where(
                LearnerMark.learner_id == learner_id,
                Register.on_date >= start,
                Register.on_date <= end,
            )
            .order_by(Register.on_date.desc(), Register.session.desc())
            .execution_options(**BYPASS)
        )
    ).all()
    counts: Counter[str] = Counter()
    wk: dict[date, Counter[str]] = defaultdict(Counter)
    recent: list[dict[str, Any]] = []
    minutes = 0
    for on, sess, m in rows:
        counts[m.status] += 1
        wk[on - timedelta(days=on.weekday())][
            "ok" if m.status in ("present", "late") else "no"
        ] += 1
        minutes += m.minutes_late or 0
        if m.status != "present" and len(recent) < 12:
            recent.append(
                {
                    "on_date": on.isoformat(),
                    "session": sess,
                    "status": m.status,
                    "reason": m.reason,
                    "minutes_late": m.minutes_late,
                }
            )
    leaves = int(
        await session.scalar(
            select(func.count(EarlyLeave.id))
            .where(
                EarlyLeave.learner_id == learner_id,
                EarlyLeave.on_date >= start,
                EarlyLeave.on_date <= end,
            )
            .execution_options(**BYPASS)
        )
        or 0
    )
    total = sum(counts.values())
    return LearnerOverview(
        learner_id,
        start,
        end,
        total,
        _rate(counts["present"] + counts["late"], total),
        dict(counts),
        [
            {"week_of": w.isoformat(), "rate": _rate(c["ok"], c["ok"] + c["no"])}
            for w, c in sorted(wk.items())
        ],
        recent,
        minutes,
        leaves,
    )


async def term_bounds(session: AsyncSession, institution_id: uuid.UUID) -> tuple[date, date]:
    """The current term in the school's own calendar (set at the school or by the board above
    it), to today; the last 90 days when there is none."""
    inst = await _school(session, institution_id)
    today = att.local_now().date()
    chain = await governance.ancestor_ids(session, inst.scope_node_id) | {inst.scope_node_id}
    term = await session.scalar(
        select(AcademicPeriod)
        .where(
            AcademicPeriod.tenant_id == inst.tenant_id,
            AcademicPeriod.scope_node_id.in_(chain),
            AcademicPeriod.kind.in_(("term", "semester")),
            AcademicPeriod.starts_on <= today,
            AcademicPeriod.ends_on >= today,
        )
        .limit(1)
        .execution_options(**BYPASS)
    )
    if term is None:
        return today - timedelta(days=90), today
    return term.starts_on, min(term.ends_on, today)
