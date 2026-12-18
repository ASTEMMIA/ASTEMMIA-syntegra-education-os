"""The Government Monitoring Dashboard (ADR-031): what the State can see about the institutions
beneath an office, counted from the platform's own records as they stand now.

Figures are counts only: no names, no message text. Curriculum compliance comes from the latest
snapshot of the office and of each school (ADR-052). Demonstration data (ADR-031) is counted
separately, so a figure never passes made-up learners off as real ones. Attendance and results
come from registers and approved result sheets (ADR-032). Infrastructure comes from site surveys,
installations and telemetry; inspection figures from published reports (ADR-040). A figure the
platform has no record for is shown as not recorded, never invented.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.domain import YEARS
from syntegra.academic.models import ClassGroup
from syntegra.assessment.domain import round2
from syntegra.attendance.models import Register
from syntegra.compliance import api as compliance
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.governance import api as governance
from syntegra.hr.models import Staff, StaffPost
from syntegra.inclusion import api as inclusion
from syntegra.infrastructure import api as infra
from syntegra.inspection import api as inspection
from syntegra.institutions.models import Institution, InstitutionLevel
from syntegra.learners.models import AdmissionApplication, Enrolment, Learner, LearnerTransfer
from syntegra.mdm import api as mdm
from syntegra.mdm.models import Person
from syntegra.messaging.models import Conversation, Message
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records.models import Document
from syntegra.safeguarding import api as safeguarding
from syntegra.wellbeing import api as wellbeing

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
SCHOOL_TYPES = {"school"}
LEVEL_NAMES = {
    "eccde": "Early childhood",
    "primary": "Primary",
    "jss": "Junior secondary",
    "sss": "Senior secondary",
    "tvet": "Technical (TVET)",
    "nce": "NCE",
    "nd": "ND",
    "hnd": "HND",
    "degree": "Degree",
    "postgraduate": "Postgraduate",
    "adult": "Adult and non-formal",
}
ATTENDANCE_DAYS = 30


@dataclass
class InstitutionStat:
    id: uuid.UUID
    name: str
    code: str
    lga: str
    institution_type: str
    levels: list[str]
    latitude: float | None
    longitude: float | None
    learners: int = 0
    girls: int = 0
    boys: int = 0
    demo_learners: int = 0
    teachers: int = 0
    demo_teachers: int = 0
    classes: int = 0
    places: int = 0
    pupil_teacher_ratio: float | None = None
    attendance_rate: float | None = None  # learners, last 30 days
    results: int = 0  # learner results on approved sheets
    average_score: str | None = None
    pass_rate: float | None = None
    compliance_score: int | None = None  # latest curriculum compliance snapshot (ADR-052)
    compliance_status: str | None = None
    topic_coverage: float | None = None
    ownership: str = "public"  # government (public) or private (ADR-054)
    # Fees as totals only (ADR-055): nothing about a family or a payment.
    fees_invoiced_minor: int = 0
    fees_collected_minor: int = 0
    fees_outstanding_minor: int = 0


@dataclass
class AreaStat:
    lga: str
    institutions: int = 0
    learners: int = 0
    teachers: int = 0


@dataclass
class Overview:
    as_of: datetime
    scope_name: str
    institutions: int
    institutions_by_type: dict[str, int]
    learners: int
    girls: int
    boys: int
    demo_learners: int
    teachers: int
    demo_teachers: int
    classes: int
    places: int
    pupil_teacher_ratio: float | None
    learners_by_level: dict[str, int]
    admissions_open: int
    admissions_overdue: int
    transfers_waiting: int
    documents: int
    messages_7_days: int
    attendance_rate: float | None  # learners present or late, last 30 days
    staff_attendance_rate: float | None
    registers_today: int  # classes with a morning register today
    classes_today: int
    results: int  # learner results on approved sheets
    average_score: str | None
    pass_rate: float | None
    by_lga: list[AreaStat] = field(default_factory=list)
    schools: list[InstitutionStat] = field(default_factory=list)
    infrastructure: infra.Summary | None = None
    inspection: inspection.Summary | None = None
    # Counts only: no child, reporter or content (ADR-041).
    safeguarding: safeguarding.Summary | None = None
    # Behaviour, wellbeing and interventions: counts only (ADR-042).
    behaviour: wellbeing.Summary | None = None
    # SEND and inclusion: counts only, fewer than five shown as such (ADR-043).
    send: inclusion.Summary | None = None
    # Curriculum compliance: the office's latest snapshot (ADR-052).
    compliance: compliance.NodeLine | None = None
    # Government and private schools side by side (ADR-054): which were counted, and how many.
    ownership: str = "all"
    institutions_by_ownership: dict[str, int] = field(default_factory=dict)
    learners_by_ownership: dict[str, int] = field(default_factory=dict)
    fees_invoiced_minor: int = 0
    fees_collected_minor: int = 0
    fees_outstanding_minor: int = 0


def _ratio(learners: int, teachers: int) -> float | None:
    return round(learners / teachers, 1) if teachers else None


OWNERSHIP = {"government": "public", "private": "private"}


def _fold[T: tuple[Any, ...]](
    by: dict[uuid.UUID, T], key: Callable[[uuid.UUID], uuid.UUID]
) -> dict[uuid.UUID, T]:
    """Figures keyed by a private school's working record, added to its register entry's."""
    out: dict[uuid.UUID, T] = {}
    for inst_id, figures in by.items():
        k = key(inst_id)
        old = out.get(k)
        out[k] = (
            figures
            if old is None
            else type(figures)(a + b for a, b in zip(old, figures, strict=True))
        )
    return out


async def overview(session: AsyncSession, ownership: str = "all") -> Overview:
    """Everything beneath the caller's active scope (an office sees its institutions; a head
    sees their own), government schools, private schools or both.

    A private school keeps its operational data in its own tenant (ADR-014). Its register
    entry, in the state's tenant, links to its working record there (ADR-054); the figures below
    are counted across that link as numbers per school. No learner, teacher or message from a
    private school's tenant is read out, only counted."""
    ctx = current_context()
    node = await governance.get_scope_node(session, ctx.scope_node_id)
    stmt = (
        select(Institution)
        .where(Institution.status == "active")
        .order_by(Institution.location, Institution.name)
    )
    if ownership in OWNERSHIP:
        stmt = stmt.where(Institution.ownership == OWNERSHIP[ownership])
    insts = list((await session.execute(stmt)).scalars())
    # A private school's working record (its own tenant) → its register entry here.
    back = {i.operational_institution_id: i.id for i in insts if i.operational_institution_id}

    def key(inst_id: uuid.UUID) -> uuid.UUID:
        return back.get(inst_id, inst_id)

    ids = [i.id for i in insts] + list(back) or [uuid.UUID(int=0)]
    tenants = {ctx.tenant_id} | {i.own_tenant_id for i in insts if i.own_tenant_id}
    stats = {
        i.id: InstitutionStat(
            i.id,
            i.name,
            i.institution_code,
            i.location,
            i.institution_type,
            [],
            float(i.latitude) if i.latitude is not None else None,
            float(i.longitude) if i.longitude is not None else None,
            ownership=i.ownership,
        )
        for i in insts
    }
    for inst_id, level in await session.execute(
        select(InstitutionLevel.institution_id, InstitutionLevel.level)
        .where(InstitutionLevel.institution_id.in_(ids))
        .execution_options(**BYPASS)
    ):
        if level not in stats[key(inst_id)].levels:
            stats[key(inst_id)].levels.append(level)

    by_level: dict[str, int] = {}
    learner_rows = await session.execute(
        select(
            Enrolment.institution_id,
            Enrolment.year_code,
            Person.sex_at_registration,
            Person.source_system,
            func.count(Enrolment.id),
        )
        .join(Learner, Learner.id == Enrolment.learner_id)
        .join(Person, Person.id == Learner.person_id)
        .where(Enrolment.institution_id.in_(ids), Enrolment.status == "active")
        .group_by(
            Enrolment.institution_id,
            Enrolment.year_code,
            Person.sex_at_registration,
            Person.source_system,
        )
        .execution_options(**BYPASS)
    )
    for inst_id, year_code, sex, source, n in learner_rows:
        s = stats[key(inst_id)]
        s.learners += n
        s.girls += n if sex == "F" else 0
        s.boys += n if sex == "M" else 0
        s.demo_learners += n if mdm.is_demo(source) else 0
        y = YEARS.get(year_code)
        level = LEVEL_NAMES.get(y.level, y.level) if y else year_code
        by_level[level] = by_level.get(level, 0) + n

    on = today()
    teacher_rows = await session.execute(
        select(StaffPost.institution_id, Person.source_system, func.count(func.distinct(Staff.id)))
        .join(Staff, Staff.id == StaffPost.staff_id)
        .join(Person, Person.id == Staff.person_id)
        .where(
            StaffPost.institution_id.in_(ids),
            StaffPost.start_date <= on,
            (StaffPost.end_date.is_(None)) | (StaffPost.end_date >= on),
            Staff.category == "teaching",
            Staff.status == "active",
        )
        .group_by(StaffPost.institution_id, Person.source_system)
        .execution_options(**BYPASS)
    )
    for post_inst, source, n in teacher_rows:
        at = key(post_inst) if post_inst is not None else None
        if at in stats:
            assert at is not None
            stats[at].teachers += n
            stats[at].demo_teachers += n if mdm.is_demo(source) else 0

    for inst_id, n, places in await session.execute(
        select(ClassGroup.institution_id, func.count(ClassGroup.id), func.sum(ClassGroup.capacity))
        .where(ClassGroup.institution_id.in_(ids), ClassGroup.status == "active")
        .group_by(ClassGroup.institution_id)
        .execution_options(**BYPASS)
    ):
        stats[key(inst_id)].classes += n
        stats[key(inst_id)].places += int(places or 0)

    from syntegra.assessment import api as assessment
    from syntegra.attendance import api as attendance

    local_today = attendance.local_now().date()
    rates = await attendance.rates(
        session, ids, local_today - timedelta(days=ATTENDANCE_DAYS), local_today
    )
    perf = await assessment.performance(session, ids)
    marks_by = _fold(rates.by_institution, key)
    perf_by = _fold(perf.by_institution, key)
    from syntegra.billing import channels as fees

    fee_by = _fold(
        {
            i: (t.invoiced_minor, t.collected_minor, t.outstanding_minor)
            for i, t in (await fees.totals(session, ids)).items()
        },
        key,
    )
    for s in stats.values():
        s.pupil_teacher_ratio = _ratio(s.learners, s.teachers)
        marks, present = marks_by.get(s.id, (0, 0))
        s.attendance_rate = round(present / marks, 3) if marks else None
        s.fees_invoiced_minor, s.fees_collected_minor, s.fees_outstanding_minor = fee_by.get(
            s.id, (0, 0, 0)
        )
        n, ok, pts = perf_by.get(s.id, (0, 0, Decimal(0)))
        s.results = n
        s.average_score = str(round2(pts / n)) if n else None
        s.pass_rate = round(ok / n, 3) if n else None
    # A private school's compliance is measured in its own tenant, on its working record.
    for inst_id, cf in (await compliance.latest_by_institution(session, ids)).items():
        stats[key(inst_id)].compliance_score = cf.score
        stats[key(inst_id)].compliance_status = cf.status
        stats[inst_id].topic_coverage = cf.coverage
    today_regs = (
        await session.execute(
            select(func.count(func.distinct(Register.class_group_id)))
            .where(
                Register.institution_id.in_(ids),
                Register.on_date == local_today,
                Register.session == "am",
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one()

    admissions_open = (
        await session.execute(
            select(func.count(AdmissionApplication.id)).where(
                AdmissionApplication.institution_id.in_(ids),
                AdmissionApplication.status.in_(("submitted", "under_review", "assessment")),
            )
        )
    ).scalar_one()
    admissions_overdue = (
        await session.execute(
            select(func.count(AdmissionApplication.id)).where(
                AdmissionApplication.institution_id.in_(ids),
                AdmissionApplication.status.in_(("submitted", "under_review", "assessment")),
                AdmissionApplication.due_by < on,
            )
        )
    ).scalar_one()
    transfers = (
        await session.execute(
            select(func.count(LearnerTransfer.id))
            .where(
                LearnerTransfer.to_institution_id.in_(ids), LearnerTransfer.status == "requested"
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    documents = (
        await session.execute(
            select(func.count(Document.id)).where(Document.institution_id.in_(ids))
        )
    ).scalar_one()
    messages = (
        await session.execute(
            select(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.tenant_id == ctx.tenant_id,
                Conversation.scope_node_id.in_(governance.subtree_of(ctx.scope_node_id)),
                Message.sent_at >= utcnow() - timedelta(days=7),
                Message.kind != "system",
            )
        )
    ).scalar_one()

    areas: dict[str, AreaStat] = {}
    by_type: dict[str, int] = {}
    for s in stats.values():
        a = areas.setdefault(s.lga, AreaStat(s.lga))
        a.institutions += 1
        a.learners += s.learners
        a.teachers += s.teachers
        by_type[s.institution_type] = by_type.get(s.institution_type, 0) + 1
    schools = list(stats.values())
    by_owner: dict[str, int] = {}
    learners_owner: dict[str, int] = {}
    for s in schools:
        label = "private" if s.ownership == "private" else "government"
        by_owner[label] = by_owner.get(label, 0) + 1
        learners_owner[label] = learners_owner.get(label, 0) + s.learners
    learners = sum(s.learners for s in schools)
    teachers = sum(s.teachers for s in schools)
    return Overview(
        as_of=utcnow(),
        scope_name=node.name,
        institutions=len(schools),
        institutions_by_type=by_type,
        learners=learners,
        girls=sum(s.girls for s in schools),
        boys=sum(s.boys for s in schools),
        demo_learners=sum(s.demo_learners for s in schools),
        teachers=teachers,
        demo_teachers=sum(s.demo_teachers for s in schools),
        classes=sum(s.classes for s in schools),
        places=sum(s.places for s in schools),
        pupil_teacher_ratio=_ratio(learners, teachers),
        learners_by_level=dict(sorted(by_level.items(), key=lambda kv: -kv[1])),
        admissions_open=int(admissions_open),
        admissions_overdue=int(admissions_overdue),
        transfers_waiting=int(transfers),
        documents=int(documents),
        messages_7_days=int(messages),
        attendance_rate=(
            round(rates.learner_present / rates.learner_marks, 3) if rates.learner_marks else None
        ),
        staff_attendance_rate=(
            round(rates.staff_present / rates.staff_days, 3) if rates.staff_days else None
        ),
        registers_today=int(today_regs),
        classes_today=sum(s.classes for s in schools) if local_today.weekday() < 5 else 0,
        results=perf.results,
        average_score=perf.average,
        pass_rate=round(perf.passed / perf.results, 3) if perf.results else None,
        by_lga=sorted(areas.values(), key=lambda a: (-a.learners, a.lga)),
        schools=schools,
        infrastructure=await infra.summary(session, insts),
        inspection=await inspection.summary(session, [s.id for s in schools]),
        # Private schools counted through their working records, in their own tenants.
        safeguarding=await safeguarding.summary(session, ids, tenants),
        behaviour=await wellbeing.summary(session, ids, tenants),
        send=await inclusion.summary(session, ids),
        compliance=await compliance.summary(session, ctx.scope_node_id),
        ownership=ownership if ownership in OWNERSHIP else "all",
        institutions_by_ownership=by_owner,
        learners_by_ownership=learners_owner,
        fees_invoiced_minor=sum(s.fees_invoiced_minor for s in schools),
        fees_collected_minor=sum(s.fees_collected_minor for s in schools),
        fees_outstanding_minor=sum(s.fees_outstanding_minor for s in schools),
    )
