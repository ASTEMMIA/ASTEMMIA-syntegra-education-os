"""The Army performance dashboard (ADR-049): every Army school, college and training institution
from attendance to examinations, for the Army's decision makers.

Learner and staff attendance over the last 30 days, lectures delivered in the classroom and
online with their attendance (ADR-050), the approved results (average and pass rate), learners,
teachers and the learner-teacher ratio, and curriculum compliance from each school's latest snapshot
(ADR-052), rolled up by body, by school type and for the whole Army, with the schools that need
attention flagged. A school with no learners on
the platform yet is shown as not yet reporting rather than as zero.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.assessment import api as assessment
from syntegra.attendance import api as attendance
from syntegra.compliance import api as compliance
from syntegra.core.clock import utcnow
from syntegra.defence import api as defence
from syntegra.lms import lectures
from syntegra.monitoring import api as monitoring

DAYS = 30
ATTENDANCE_FLOOR = 0.9  # below this, learner or staff attendance needs attention
PASS_FLOOR = 0.5  # below this, the pass rate needs attention


@dataclass(frozen=True, slots=True)
class SchoolLine:
    institution_id: uuid.UUID
    name: str
    school_type: str
    school_type_name: str
    body: str
    formation: str
    state: str
    verification: str
    reporting: bool  # learners on the platform
    demo: bool  # its learners are demonstration data
    learners: int
    teachers: int
    learners_per_teacher: float | None
    attendance_rate: float | None
    staff_attendance_rate: float | None
    lectures: int  # delivered in the last DAYS days
    online_lectures: int  # online or hybrid
    recorded_lectures: int
    lecture_attendance_rate: float | None
    results: int
    average_score: str | None
    pass_rate: float | None
    attention: list[str]
    compliance_score: int | None = None  # the latest snapshot (ADR-052)
    compliance_status: str | None = None
    topic_coverage: float | None = None


@dataclass(slots=True)
class GroupLine:
    code: str
    name: str
    schools: int = 0
    reporting: int = 0
    learners: int = 0
    teachers: int = 0
    attendance_rate: float | None = None
    staff_attendance_rate: float | None = None
    lectures: int = 0
    online_lectures: int = 0
    recorded_lectures: int = 0
    lecture_attendance_rate: float | None = None
    results: int = 0
    average_score: str | None = None
    pass_rate: float | None = None
    attention: int = 0
    compliance_score: int | None = None  # class-weighted, from the schools' latest snapshots
    topic_coverage: float | None = None


@dataclass(frozen=True, slots=True)
class Performance:
    as_of: datetime
    service: str
    days: int
    total: GroupLine
    by_body: list[GroupLine]
    by_type: list[GroupLine]
    schools: list[SchoolLine]
    attention: list[SchoolLine] = field(default_factory=list)


def _rate(ok: int, n: int) -> float | None:
    return round(ok / n, 3) if n else None


class _Sum:
    """Weighted sums behind a group's rates: marks, staff days and results, not averages of
    averages."""

    def __init__(self) -> None:
        self.marks = self.present = self.staff = self.staff_ok = self.results = self.passed = 0
        self.points = Decimal(0)
        self.lec = lectures.LectureStat()
        self.classes = self.score_points = self.due = self.taught = 0

    def fill(self, g: GroupLine) -> GroupLine:
        g.attendance_rate = _rate(self.present, self.marks)
        g.staff_attendance_rate = _rate(self.staff_ok, self.staff)
        g.lectures, g.recorded_lectures = self.lec.delivered, self.lec.recorded
        g.online_lectures = self.lec.online + self.lec.hybrid
        g.lecture_attendance_rate = _rate(self.lec.attended, self.lec.expected)
        g.results = self.results
        g.average_score = str(round(self.points / self.results, 2)) if self.results else None
        g.pass_rate = _rate(self.passed, self.results)
        g.compliance_score = round(self.score_points / self.classes) if self.classes else None
        g.topic_coverage = _rate(self.taught, self.due)
        return g

    def comply(self, cf: compliance.InstitutionFigure | None) -> None:
        if cf is None:
            return
        if cf.score is not None:
            self.classes += cf.classes
            self.score_points += cf.score * cf.classes
        self.due += cf.due
        self.taught += cf.taught_due


async def performance(session: AsyncSession) -> Performance:
    """Every Army school below the caller's scope, from attendance to examinations."""
    o = await defence.overview(session)
    mon = {s.id: s for s in (await monitoring.overview(session)).schools}
    ids = [s.institution_id for s in o.schools]
    today = attendance.local_now().date()
    rates = await attendance.rates(session, ids, today - timedelta(days=DAYS), today)
    perf = await assessment.performance(session, ids)
    now = utcnow()
    lec = await lectures.delivery(session, now - timedelta(days=DAYS), now)
    comp = await compliance.latest_by_institution(session, ids)
    names = {b.code: b.name for b in o.bodies}

    total = _Sum()
    by_body: defaultdict[str, _Sum] = defaultdict(_Sum)
    by_type: defaultdict[str, _Sum] = defaultdict(_Sum)
    groups: dict[tuple[str, str], GroupLine] = {}
    lines: list[SchoolLine] = []
    for s in o.schools:
        m = mon.get(s.institution_id)
        marks, present = rates.by_institution.get(s.institution_id, (0, 0))
        staff, staff_ok = rates.staff_by_institution.get(s.institution_id, (0, 0))
        n, ok, pts = perf.by_institution.get(s.institution_id, (0, 0, Decimal(0)))
        teachers = m.teachers if m else 0
        ls = lec.get(s.institution_id, lectures.LectureStat())
        cf = comp.get(s.institution_id)
        line = SchoolLine(
            institution_id=s.institution_id,
            name=s.name,
            school_type=s.school_type,
            school_type_name=s.school_type_name,
            body=s.body,
            formation=s.formation,
            state=s.state,
            verification=s.verification,
            reporting=s.learners > 0,
            demo=bool(m and m.learners and m.demo_learners == m.learners),
            learners=s.learners,
            teachers=teachers,
            learners_per_teacher=round(s.learners / teachers, 1) if teachers else None,
            attendance_rate=_rate(present, marks),
            staff_attendance_rate=_rate(staff_ok, staff),
            lectures=ls.delivered,
            online_lectures=ls.online + ls.hybrid,
            recorded_lectures=ls.recorded,
            lecture_attendance_rate=_rate(ls.attended, ls.expected),
            results=n,
            average_score=str(round(pts / n, 2)) if n else None,
            pass_rate=_rate(ok, n),
            attention=_attention(s.learners, marks, present, staff, staff_ok, n, ok)
            + (
                ["Curriculum compliance off track"]
                if s.learners and cf and cf.status == "off_track"
                else []
            ),
            compliance_score=cf.score if cf else None,
            compliance_status=cf.status if cf else None,
            topic_coverage=cf.coverage if cf else None,
        )
        lines.append(line)
        keys = (("body", s.body, names[s.body]), ("type", s.school_type, s.school_type_name))
        for acc, (kind, code, name) in zip((by_body, by_type), keys, strict=True):
            g = groups.setdefault((kind, code), GroupLine(code, name))
            g.schools += 1
            g.reporting += int(line.reporting)
            g.learners += s.learners
            g.teachers += teachers
            g.attention += int(bool(line.attention))
            _add(acc[code], marks, present, staff, staff_ok, n, ok, pts, ls)
            acc[code].comply(cf)
        _add(total, marks, present, staff, staff_ok, n, ok, pts, ls)
        total.comply(cf)

    t = GroupLine(
        "ARMY",
        o.service,
        schools=len(lines),
        reporting=sum(x.reporting for x in lines),
        learners=sum(x.learners for x in lines),
        teachers=sum(x.teachers for x in lines),
        attention=sum(1 for x in lines if x.attention),
    )
    order = {b.code: i for i, b in enumerate(o.bodies)}
    lines.sort(key=lambda x: (not x.reporting, -(x.attendance_rate or 0), x.name))
    return Performance(
        as_of=now,
        service=o.service,
        days=DAYS,
        total=total.fill(t),
        by_body=sorted(
            (by_body[k].fill(g) for (kind, k), g in groups.items() if kind == "body"),
            key=lambda g: order[g.code],
        ),
        by_type=sorted(
            (by_type[k].fill(g) for (kind, k), g in groups.items() if kind == "type"),
            key=lambda g: (-g.learners, g.name),
        ),
        schools=lines,
        attention=[x for x in lines if x.attention],
    )


def _add(
    acc: _Sum,
    marks: int,
    present: int,
    staff: int,
    staff_ok: int,
    n: int,
    ok: int,
    pts: Decimal,
    ls: lectures.LectureStat,
) -> None:
    a = acc.lec
    acc.lec = lectures.LectureStat(
        **{k: getattr(a, k) + getattr(ls, k) for k in lectures.LectureStat.__dataclass_fields__}
    )
    acc.marks += marks
    acc.present += present
    acc.staff += staff
    acc.staff_ok += staff_ok
    acc.results += n
    acc.passed += ok
    acc.points += pts


def _attention(
    learners: int, marks: int, present: int, staff: int, staff_ok: int, n: int, ok: int
) -> list[str]:
    """Why a reporting school needs the Directorate's attention, in plain words."""
    if not learners:
        return []
    out: list[str] = []
    if not marks:
        out.append(f"No class registers in the last {DAYS} days")
    elif present / marks < ATTENDANCE_FLOOR:
        out.append(f"Learner attendance below {ATTENDANCE_FLOOR:.0%}")
    if staff and staff_ok / staff < ATTENDANCE_FLOOR:
        out.append(f"Staff attendance below {ATTENDANCE_FLOOR:.0%}")
    if n and ok / n < PASS_FLOOR:
        out.append(f"Pass rate below {PASS_FLOOR:.0%}")
    return out
