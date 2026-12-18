"""Demonstration attendance, complete (ADR-062, ADR-031): for a school whose demonstration
registers already exist (pilot activity), the school's codes on absences, arrival times on late
marks, an early leaver, a trip, the follow-ups and an intervention for the lowest attender.
Only demonstration learners are touched; every new row is marked ``source_system = "demo"``.
Never loaded in production."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.attendance import api as att
from syntegra.attendance import smis
from syntegra.attendance.models import (
    AbsenceFollowUp,
    AttendanceIntervention,
    EarlyLeave,
    LearnerMark,
    OffsiteRegister,
    Register,
)
from syntegra.learners.models import Learner
from syntegra.mdm.api import DEMO_SOURCE
from syntegra.mdm.models import Person

AUTHORISED = ("I", "I", "M", "R", "C")
UNAUTHORISED = ("N", "N", "O", "G")


@dataclass(frozen=True, slots=True)
class DemoAttendance:
    coded: int
    late: int
    followups: int
    interventions: int


async def load_demo(session: AsyncSession, institution_id: uuid.UUID) -> DemoAttendance:
    inst = await smis._school(session, institution_id)
    rnd = random.Random(f"att:{inst.name}")  # noqa: S311 - demonstration data, not security
    await smis.codes(session, inst.id)
    rows = (
        await session.execute(
            select(LearnerMark, Register.session)
            .join(Register, Register.id == LearnerMark.register_id)
            .join(Learner, Learner.id == LearnerMark.learner_id)
            .join(Person, Person.id == Learner.person_id)
            .where(
                Register.institution_id == inst.id,
                Person.source_system == DEMO_SOURCE,
                LearnerMark.code.is_(None),
            )
            .order_by(Register.on_date, LearnerMark.id)
            .execution_options(**att.BYPASS)
        )
    ).all()
    coded = late = 0
    for m, sess in rows:
        if m.status == "absent":
            m.code = rnd.choice(UNAUTHORISED + AUTHORISED)
            if m.code in AUTHORISED:
                m.status = "excused"
                m.reason = {"I": "Illness", "M": "Medical appointment", "R": "Religious observance",
                            "C": "Family circumstances"}[m.code]  # fmt: skip
            elif m.code == "N":
                m.reason = None
            coded += 1
        elif m.status == "late":
            begins = 8 * 60 if sess == "am" else 12 * 60 + 30
            mins = rnd.choice((5, 10, 15, 20, 25))
            m.code, m.minutes_late = "L", mins
            m.arrived_at = time((begins + mins) // 60, (begins + mins) % 60)
            late += 1
        elif m.status == "present":
            m.code = "/"
    await session.flush()
    today = att.local_now().date()
    first_demo = (
        (
            await session.execute(
                select(LearnerMark.learner_id)
                .join(Register, Register.id == LearnerMark.register_id)
                .join(Learner, Learner.id == LearnerMark.learner_id)
                .join(Person, Person.id == Learner.person_id)
                .where(Register.institution_id == inst.id, Person.source_system == DEMO_SOURCE)
                .order_by(Register.on_date.desc(), LearnerMark.learner_id)
                .limit(3)
                .execution_options(**att.BYPASS)
            )
        )
        .scalars()
        .all()
    )
    if first_demo:
        session.add(
            EarlyLeave(
                tenant_id=inst.tenant_id,
                scope_node_id=inst.scope_node_id,
                institution_id=inst.id,
                learner_id=first_demo[0],
                on_date=today,
                left_at=time(11, 10),
                reason="Dental appointment",
                collected_by="DEMO parent",
                source_system=DEMO_SOURCE,
            )
        )
        trip = OffsiteRegister(
            tenant_id=inst.tenant_id,
            scope_node_id=inst.scope_node_id,
            institution_id=inst.id,
            kind="sport",
            title="DEMO Inter-school football, Umuahia",
            on_date=today + timedelta(days=3),
            location="Umuahia Township Stadium",
            source_system=DEMO_SOURCE,
        )
        session.add(trip)
        await session.flush()
        from syntegra.attendance.models import OffsiteMark

        for lid in first_demo[1:]:
            session.add(
                OffsiteMark(
                    tenant_id=inst.tenant_id,
                    scope_node_id=inst.scope_node_id,
                    register_id=trip.id,
                    learner_id=lid,
                    status="expected",
                )
            )
    await session.flush()
    opened = await smis.chase(session, inst.id, since=today - timedelta(days=21))
    for f in (
        await session.execute(
            select(AbsenceFollowUp).where(AbsenceFollowUp.institution_id == inst.id)
        )
    ).scalars():
        f.source_system = DEMO_SOURCE
    n_iv = 0
    start = today - timedelta(days=60)
    for pa in (await smis.persistent_absentees(session, inst.id, start, today))[:2]:
        if not pa.demo:
            continue
        iv = await smis.open_intervention(
            session,
            pa.learner_id,
            kind="attendance_plan",
            plan="DEMO: daily check-in with the class teacher; the office calls home by 9:00 "
            "on any absence; review with the family in two weeks.",
            review_on=today + timedelta(days=14),
        )
        row = await session.get(AttendanceIntervention, iv.id)
        if row is not None:
            row.source_system = DEMO_SOURCE
        n_iv += 1
    await session.flush()
    return DemoAttendance(coded, late, opened, n_iv)
