"""The curriculum compliance engine and the learner learning profile (CEDA §24.3, ADR-052).

**Measuring a class.** Each class is measured in the term running on the day (or the last term
that has started, between terms) against the curriculum it follows: the version set on the class,
or else the version adopted nearest above its school for its year (ADR-029). The figures come from
the module that owns them, read the way that module reads them:

* the subjects the curriculum requires (its core entries for the year) against the class's active
  subjects (offerings), and the periods a week each entry asks for against those timetabled;
* the head's oversight of each subject (ADR-037): topics due by this week against those taught at
  lesson registers, topics skipped, lessons without an approved plan or with no topic, no teacher,
  no scheme, no register for a fortnight;
* lessons registered against the lessons the periods a week make due by now;
* whether the subject has been assessed this term: scores on its result sheet (ADR-032) or
  coursework set in its course (ADR-048).

The rules that turn these into gaps, a score and a status are in ``compliance.domain``.

**Snapshots and roll-up.** ``run`` measures every class beneath the caller's scope and keeps the
result: the run, each class with its gaps, and the sums for every scope node from each school up to
the caller's scope (the LGEA or formation, the board, the State or the Army). Rows carry the scope
they describe, so each office reads its own and what is beneath it. ``scheduled`` does the same
for a whole tenant, for the nightly job (``syntegra compliance``). Nothing is edited afterwards;
trends are read across runs.

**The learner learning profile.** For one learner, the subjects of their class this term with the
topics due, taught and those taught while the learner was away; their results by subject and part
from published report cards; their coursework; their attendance; and decision-support flags. Read
for a staff member, a parent or the learner once the caller has checked they may see the learner
(Learner 360, ADR-046). It holds nothing about SEND or safeguarding.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic import scheme
from syntegra.academic.models import (
    AcademicPeriod,
    ClassGroup,
    CurriculumEntry,
    CurriculumVersion,
    Offering,
    Subject,
)
from syntegra.compliance import domain
from syntegra.compliance.models import (
    ComplianceClass,
    ComplianceGap,
    ComplianceRollup,
    ComplianceRun,
)
from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.institutions.models import Institution
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
TREND = 12  # snapshots shown in a trend


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class GapView:
    kind: str
    label: str
    severity: str
    subject: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class SubjectLine:
    offering_id: uuid.UUID
    subject_id: uuid.UUID
    subject: str
    kind: str
    in_curriculum: bool
    required: bool
    teachers: list[str]
    topics: int
    due: int
    taught_due: int
    untaught_due: list[str]
    registers: int
    lessons_due: int
    periods_required: int | None
    periods_offered: int | None
    assessed: bool


@dataclass(frozen=True, slots=True)
class ClassCompliance:
    class_id: uuid.UUID
    class_name: str
    year_code: str
    institution_id: uuid.UUID
    term_id: uuid.UUID
    term_name: str
    week_now: int | None
    weeks: int
    curriculum: str | None
    score: int | None
    status: str
    coverage: float | None
    required: int
    offered_required: int
    due: int
    taught_due: int
    assessed: int
    to_assess: int
    lessons: int
    lessons_due: int
    high: int
    medium: int
    low: int
    demo: bool
    subjects: list[SubjectLine]
    gaps: list[GapView]
    missing_subjects: list[str]


@dataclass(frozen=True, slots=True)
class Figures:
    """Roll-up figures for a school, an authority, the State or the Army."""

    institutions: int
    classes: int
    demo_classes: int
    score: int | None
    status: str
    coverage: float | None
    due: int
    taught_due: int
    required: int
    offered_required: int
    to_assess: int
    assessed: int
    high: int
    medium: int
    low: int
    off_track: int


@dataclass(frozen=True, slots=True)
class TrendPoint:
    run_id: uuid.UUID
    on_date: date
    at: datetime
    score: int | None
    coverage: float | None
    high: int
    classes: int


@dataclass(frozen=True, slots=True)
class SchoolCompliance:
    institution_id: uuid.UUID
    name: str
    on: date
    total: Figures
    classes: list[ClassCompliance]
    trend: list[TrendPoint]
    status_labels: dict[str, str]
    gap_labels: dict[str, str]


@dataclass(frozen=True, slots=True)
class RunView:
    id: uuid.UUID
    on_date: date
    kind: str  # on_demand or scheduled
    at: datetime
    by: str | None
    institutions: int
    classes: int
    score: int | None


@dataclass(frozen=True, slots=True)
class NodeLine:
    node_id: uuid.UUID
    name: str
    level: int
    institution_id: uuid.UUID | None
    figures: Figures


@dataclass(frozen=True, slots=True)
class Rollup:
    node_id: uuid.UUID
    name: str
    run: RunView | None
    node: NodeLine | None
    children: list[NodeLine]
    trend: list[TrendPoint]
    status_labels: dict[str, str]


@dataclass(frozen=True, slots=True)
class InstitutionFigure:
    """The latest snapshot of a school, for the dashboards."""

    score: int | None
    status: str
    coverage: float | None
    high: int
    classes: int
    due: int
    taught_due: int
    at: datetime


# --------------------------------------------------------------------------- helpers


def _figures(t: domain.Tally) -> Figures:
    return Figures(
        len(t.institutions),
        t.classes,
        t.demo_classes,
        t.score,
        t.status,
        t.coverage,
        t.due,
        t.taught_due,
        t.required,
        t.offered_required,
        t.to_assess,
        t.assessed,
        t.high,
        t.medium,
        t.low,
        t.off_track,
    )


def _row_figures(r: ComplianceRollup) -> Figures:
    return Figures(
        r.institutions,
        r.classes,
        r.demo_classes,
        r.score,
        r.status,
        domain.ratio(r.taught_due, r.due),
        r.due,
        r.taught_due,
        r.required,
        r.offered_required,
        r.to_assess,
        r.assessed,
        r.high,
        r.medium,
        r.low,
        r.off_track,
    )


async def _period(session: AsyncSession, period_id: uuid.UUID) -> AcademicPeriod:
    return (
        await session.execute(
            select(AcademicPeriod).where(AcademicPeriod.id == period_id).execution_options(**BYPASS)
        )
    ).scalar_one()


async def term_for(session: AsyncSession, session_id: uuid.UUID, on: date) -> AcademicPeriod | None:
    """The term running on the day; between terms, the last one that has started."""
    terms = (
        await session.execute(
            select(AcademicPeriod)
            .where(AcademicPeriod.parent_id == session_id, AcademicPeriod.starts_on <= on)
            .order_by(AcademicPeriod.starts_on.desc())
            .execution_options(**BYPASS)
        )
    ).scalars()
    return next(iter(terms), None)


async def _version(
    session: AsyncSession, c: ClassGroup, inst: Institution
) -> CurriculumVersion | None:
    if c.curriculum_version_id:
        return (
            await session.execute(
                select(CurriculumVersion)
                .where(CurriculumVersion.id == c.curriculum_version_id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
    sess = await _period(session, c.session_id)
    return await academic.resolve_curriculum(session, inst.scope_node_id, c.year_code, sess.name)


async def _curriculum_name(session: AsyncSession, v: CurriculumVersion) -> str:
    from syntegra.academic.models import Curriculum

    name = (
        await session.execute(
            select(Curriculum.name)
            .where(Curriculum.id == v.curriculum_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    return f"{name}, version {v.version}"


async def _assessed(
    session: AsyncSession, offering_ids: list[uuid.UUID], term_id: uuid.UUID
) -> set[uuid.UUID]:
    """Subjects with scores on their result sheet, or coursework set, in the term."""
    from syntegra.assessment.models import ResultSheet, Score
    from syntegra.lms.models import Assignment, Course

    scored = (
        await session.execute(
            select(ResultSheet.offering_id)
            .join(Score, Score.sheet_id == ResultSheet.id)
            .where(
                ResultSheet.offering_id.in_(offering_ids),
                ResultSheet.term_id == term_id,
                Score.score.is_not(None),
            )
            .distinct()
            .execution_options(**BYPASS)
        )
    ).scalars()
    set_work = (
        await session.execute(
            select(Course.offering_id)
            .join(Assignment, Assignment.course_id == Course.id)
            .where(
                Course.offering_id.in_(offering_ids),
                Assignment.term_id == term_id,
                Assignment.status != "draft",
            )
            .distinct()
            .execution_options(**BYPASS)
        )
    ).scalars()
    return set(scored) | set(set_work)


async def _demo(session: AsyncSession, class_id: uuid.UUID, term: AcademicPeriod) -> bool:
    """Every learner in the class is demonstration data (ADR-031)."""
    from syntegra.assessment import api as assessment
    from syntegra.mdm import api as mdm

    members = await assessment.class_members(session, class_id, term)
    return bool(members) and all(mdm.is_demo(p.source_system) for _l, _e, p in members)


def _gap_view(g: domain.Gap) -> GapView:
    return GapView(g.kind, domain.GAP_LABELS[g.kind], g.severity, g.subject, g.reason)


# --------------------------------------------------------------------------- measuring


@dataclass
class _SchoolTerm:
    """What one school's oversight says about one term, read once for all its classes."""

    rows: dict[uuid.UUID, Any]
    assessed: set[uuid.UUID]


async def _school_term(
    session: AsyncSession,
    cache: dict[tuple[uuid.UUID, uuid.UUID], _SchoolTerm],
    inst_id: uuid.UUID,
    term: AcademicPeriod,
    on: date,
) -> _SchoolTerm:
    from syntegra.curriculum import api as cur

    key = (inst_id, term.id)
    if key not in cache:
        view = await cur.oversight(session, inst_id, term.id, on)
        rows = {r.offering_id: r for r in view.rows}
        cache[key] = _SchoolTerm(rows, await _assessed(session, list(rows), term.id))
    return cache[key]


@dataclass(frozen=True, slots=True)
class _Measured:
    view: ClassCompliance
    measure: domain.Measure
    institution: Institution
    subject_ids: dict[str, uuid.UUID]  # by subject name, for storing gaps


async def _measure(
    session: AsyncSession,
    c: ClassGroup,
    on: date,
    cache: dict[tuple[uuid.UUID, uuid.UUID], _SchoolTerm],
) -> _Measured | None:
    """One class measured in its term, or None before its session's first term."""
    term = await term_for(session, c.session_id, on)
    if term is None:
        return None
    inst = await academic.institution(session, c.institution_id)
    version = await _version(session, c, inst)
    entries: dict[uuid.UUID, CurriculumEntry] = {}
    names: dict[uuid.UUID, str] = {}
    if version is not None:
        for e, name in await session.execute(
            select(CurriculumEntry, Subject.name)
            .join(Subject, Subject.id == CurriculumEntry.subject_id)
            .where(
                CurriculumEntry.version_id == version.id,
                CurriculumEntry.year_code == c.year_code,
            )
            .execution_options(**BYPASS)
        ):
            entries[e.subject_id] = e
            names[e.subject_id] = name
    offerings = list(
        (
            await session.execute(
                select(Offering)
                .where(Offering.class_group_id == c.id, Offering.active.is_(True))
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    st = await _school_term(session, cache, c.institution_id, term, on)
    offered = {o.subject_id for o in offerings}
    missing = sorted(
        names[sid] for sid, e in entries.items() if e.kind == "core" and sid not in offered
    )
    facts: list[domain.SubjectFacts] = []
    pairs: list[tuple[Offering, Any]] = []
    subject_ids = {n: sid for sid, n in names.items()}
    for o in offerings:
        row = st.rows.get(o.id)
        if row is None:  # pragma: no cover - oversight reads every active offering of the term
            continue
        ent = entries.get(o.subject_id)
        facts.append(
            domain.SubjectFacts(
                subject=row.subject,
                in_curriculum=row.in_curriculum,
                required=ent is not None and ent.kind == "core",
                teachers=len(row.teachers),
                topics=row.topics,
                due=row.due,
                taught_due=row.due - row.untaught,
                untaught_due=tuple(row.untaught_due),
                flags=tuple(row.flags),
                registers=row.registers,
                no_topic=row.no_topic,
                unplanned=row.unplanned,
                periods_required=ent.periods_per_week if ent else None,
                periods_offered=o.periods_per_week,
                assessed=o.id in st.assessed,
            )
        )
        pairs.append((o, row))
        subject_ids[row.subject] = o.subject_id
    week_now = scheme.week_of(term, on)
    cf = domain.ClassFacts(
        week_now=week_now,
        weeks=scheme.weeks_in(term),
        has_curriculum=version is not None,
        missing_required=tuple(missing),
        subjects=tuple(facts),
    )
    lines = [
        SubjectLine(
            o.id,
            o.subject_id,
            f.subject,
            o.kind,
            f.in_curriculum,
            f.required,
            row.teachers,
            f.topics,
            f.due,
            f.taught_due,
            row.untaught_due,
            f.registers,
            domain.lessons_due(f, cf),
            f.periods_required,
            f.periods_offered,
            f.assessed,
        )
        for (o, row), f in zip(pairs, facts, strict=True)
    ]
    m = domain.measure(cf)
    view = ClassCompliance(
        class_id=c.id,
        class_name=c.name,
        year_code=c.year_code,
        institution_id=c.institution_id,
        term_id=term.id,
        term_name=term.name,
        week_now=week_now,
        weeks=cf.weeks,
        curriculum=await _curriculum_name(session, version) if version else None,
        score=m.score,
        status=m.status,
        coverage=m.coverage,
        required=m.required,
        offered_required=m.offered_required,
        due=m.due,
        taught_due=m.taught_due,
        assessed=m.assessed,
        to_assess=m.to_assess,
        lessons=m.lessons,
        lessons_due=m.lessons_due,
        high=m.count("high"),
        medium=m.count("medium"),
        low=m.count("low"),
        demo=await _demo(session, c.id, term),
        subjects=sorted(lines, key=lambda x: (not x.required, x.subject)),
        gaps=[_gap_view(g) for g in m.gaps],
        missing_subjects=missing,
    )
    return _Measured(view, m, inst, subject_ids)


async def _get_class(session: AsyncSession, class_id: uuid.UUID) -> ClassGroup:
    c = (
        await session.execute(select(ClassGroup).where(ClassGroup.id == class_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("class not found in your scope")
    return c


async def class_compliance(session: AsyncSession, class_id: uuid.UUID, on: date) -> ClassCompliance:
    """One class measured now (nothing is stored)."""
    c = await _get_class(session, class_id)
    out = await _measure(session, c, on, {})
    if out is None:
        raise ValidationFailed(
            "the class's session has no term under way yet",
            next_action="Compliance is measured from the first day of the first term.",
        )
    return out.view


async def _classes_on(
    session: AsyncSession, on: date, institution_id: uuid.UUID | None = None
) -> list[ClassGroup]:
    """Active classes beneath the caller's scope whose session runs on the day."""
    q = (
        select(ClassGroup)
        .join(AcademicPeriod, AcademicPeriod.id == ClassGroup.session_id)
        .where(
            ClassGroup.status == "active",
            AcademicPeriod.starts_on <= on,
            AcademicPeriod.ends_on >= on,
        )
        .order_by(ClassGroup.institution_id, ClassGroup.year_code, ClassGroup.arm)
    )
    if institution_id is not None:
        q = q.where(ClassGroup.institution_id == institution_id)
    return list((await session.execute(q)).scalars())


async def school(session: AsyncSession, institution_id: uuid.UUID, on: date) -> SchoolCompliance:
    """Every class of a school measured now, with the school's trend from its snapshots."""
    inst = await academic.institution(session, institution_id)
    cache: dict[tuple[uuid.UUID, uuid.UUID], _SchoolTerm] = {}
    tally = domain.Tally()
    views: list[ClassCompliance] = []
    for c in await _classes_on(session, on, institution_id):
        out = await _measure(session, c, on, cache)
        if out is None:  # pragma: no cover - a session running on the day has a term started
            continue
        views.append(out.view)
        tally.add(str(institution_id), out.measure, demo=out.view.demo)
    return SchoolCompliance(
        inst.id,
        inst.name,
        on,
        _figures(tally),
        views,
        await trend(session, inst.scope_node_id),
        domain.STATUS_LABELS,
        domain.GAP_LABELS,
    )


# --------------------------------------------------------------------------- snapshots


async def _names(session: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    from syntegra.iam import api as iam

    want = [u for u in ids if u]
    return await iam.user_names(session, current_context().tenant_id, want) if want else {}


async def _run_view(session: AsyncSession, r: ComplianceRun) -> RunView:
    names = await _names(session, {r.by_user})
    return RunView(
        r.id,
        r.on_date,
        r.kind,
        r.created_at,
        names.get(r.by_user) if r.by_user else None,
        r.institutions,
        r.classes,
        r.score,
    )


async def run(session: AsyncSession, on: date, *, kind: str = "on_demand") -> RunView:
    """Measure every class beneath the caller's scope and keep the snapshot (see above)."""
    ctx = current_context()
    cache: dict[tuple[uuid.UUID, uuid.UUID], _SchoolTerm] = {}
    measured: list[_Measured] = []
    for c in await _classes_on(session, on):
        out = await _measure(session, c, on, cache)
        if out is not None:  # pragma: no branch - a session running on the day has a term started
            measured.append(out)
    total = domain.Tally()
    above = await governance.ancestor_ids(session, ctx.scope_node_id) - {ctx.scope_node_id}
    tallies: dict[uuid.UUID, domain.Tally] = defaultdict(domain.Tally)
    schools: dict[uuid.UUID, uuid.UUID] = {}
    for x in measured:
        view, m, inst = x.view, x.measure, x.institution
        total.add(str(inst.id), m, demo=view.demo)
        schools[inst.scope_node_id] = inst.id
        for node in await governance.ancestor_ids(session, inst.scope_node_id) - above:
            tallies[node].add(str(inst.id), m, demo=view.demo)
    r = ComplianceRun(
        tenant_id=ctx.tenant_id,
        scope_node_id=ctx.scope_node_id,
        on_date=on,
        kind=kind,
        by_user=ctx.user_id,
        institutions=len(total.institutions),
        classes=total.classes,
        score=total.score,
    )
    session.add(r)
    await session.flush()
    for x in measured:
        view, m, inst = x.view, x.measure, x.institution
        row = ComplianceClass(
            tenant_id=ctx.tenant_id,
            scope_node_id=inst.scope_node_id,
            run_id=r.id,
            institution_id=inst.id,
            class_group_id=view.class_id,
            term_id=view.term_id,
            class_name=view.class_name,
            year_code=view.year_code,
            score=view.score,
            status=view.status,
            week_now=view.week_now,
            weeks=view.weeks,
            required=view.required,
            offered_required=view.offered_required,
            due=view.due,
            taught_due=view.taught_due,
            to_assess=view.to_assess,
            assessed=view.assessed,
            lessons=view.lessons,
            lessons_due=view.lessons_due,
            high=view.high,
            medium=view.medium,
            low=view.low,
            demo=view.demo,
        )
        session.add(row)
        await session.flush()
        ids = x.subject_ids
        for g in m.gaps:
            session.add(
                ComplianceGap(
                    tenant_id=ctx.tenant_id,
                    scope_node_id=inst.scope_node_id,
                    class_result_id=row.id,
                    subject_id=ids.get(g.subject) if g.subject else None,
                    subject=g.subject,
                    kind=g.kind,
                    severity=g.severity,
                    reason=g.reason[:300],
                )
            )
    for node_id, t in tallies.items():
        sn = await governance.get_scope_node(session, node_id)
        session.add(
            ComplianceRollup(
                tenant_id=ctx.tenant_id,
                scope_node_id=node_id,
                run_id=r.id,
                parent_node_id=sn.parent_id if node_id != ctx.scope_node_id else None,
                level=sn.level,
                name=sn.name,
                institution_id=schools.get(node_id),
                institutions=len(t.institutions),
                classes=t.classes,
                demo_classes=t.demo_classes,
                score=t.score,
                status=t.status,
                due=t.due,
                taught_due=t.taught_due,
                required=t.required,
                offered_required=t.offered_required,
                to_assess=t.to_assess,
                assessed=t.assessed,
                high=t.high,
                medium=t.medium,
                low=t.low,
                off_track=t.off_track,
            )
        )
    await session.flush()
    return await _run_view(session, r)


async def scheduled(session: AsyncSession, tenant_id: uuid.UUID, on: date) -> RunView:
    """The scheduled snapshot of a whole tenant, at its root, by the system."""
    root = await governance.tenant_root_scope(session, tenant_id)
    with use_context(RequestContext(tenant_id, root, None, system=True)):
        return await run(session, on, kind="scheduled")


async def tenants_with_classes(session: AsyncSession) -> list[uuid.UUID]:
    """Every tenant that has classes, for the scheduled job."""
    return list(
        (
            await session.execute(
                select(ClassGroup.tenant_id)
                .where(ClassGroup.status == "active")
                .distinct()
                .execution_options(**BYPASS)
            )
        ).scalars()
    )


async def runs(session: AsyncSession, limit: int = 20) -> list[RunView]:
    """The snapshots taken at or beneath the caller's scope, newest first."""
    rows = (
        await session.execute(
            select(ComplianceRun).order_by(ComplianceRun.created_at.desc()).limit(limit)
        )
    ).scalars()
    return [await _run_view(session, r) for r in rows]


async def run_classes(session: AsyncSession, run_id: uuid.UUID) -> list[dict[str, Any]]:
    """The classes of one snapshot the caller may see, with their gaps."""
    rows = list(
        (
            await session.execute(
                select(ComplianceClass)
                .where(ComplianceClass.run_id == run_id)
                .order_by(ComplianceClass.score, ComplianceClass.class_name)
            )
        ).scalars()
    )
    if not rows:
        raise NotFound("snapshot not found in your scope")
    gaps: dict[uuid.UUID, list[GapView]] = defaultdict(list)
    for g in (
        await session.execute(
            select(ComplianceGap).where(ComplianceGap.class_result_id.in_([r.id for r in rows]))
        )
    ).scalars():
        gaps[g.class_result_id].append(
            GapView(g.kind, domain.GAP_LABELS.get(g.kind, g.kind), g.severity, g.subject, g.reason)
        )
    return [
        {
            "class_id": r.class_group_id,
            "institution_id": r.institution_id,
            "class_name": r.class_name,
            "score": r.score,
            "status": r.status,
            "coverage": domain.ratio(r.taught_due, r.due),
            "high": r.high,
            "medium": r.medium,
            "low": r.low,
            "demo": r.demo,
            "gaps": sorted(
                gaps[r.id], key=lambda g: (domain.SEVERITIES.index(g.severity), g.subject or "")
            ),
        }
        for r in rows
    ]


async def trend(session: AsyncSession, node_id: uuid.UUID) -> list[TrendPoint]:
    """A scope node's figures across its last snapshots, oldest first."""
    rows = list(
        (
            await session.execute(
                select(ComplianceRollup, ComplianceRun.on_date)
                .join(ComplianceRun, ComplianceRun.id == ComplianceRollup.run_id)
                .where(
                    ComplianceRollup.tenant_id == current_context().tenant_id,
                    ComplianceRollup.scope_node_id == node_id,
                )
                .order_by(ComplianceRollup.created_at.desc())
                .limit(TREND)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    return [
        TrendPoint(
            r.run_id,
            on_date,
            r.created_at,
            r.score,
            domain.ratio(r.taught_due, r.due),
            r.high,
            r.classes,
        )
        for r, on_date in reversed(rows)
    ]


async def _latest(session: AsyncSession, node_id: uuid.UUID) -> ComplianceRollup | None:
    return (
        (
            await session.execute(
                select(ComplianceRollup)
                .where(ComplianceRollup.scope_node_id == node_id)
                .order_by(ComplianceRollup.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


def _line(r: ComplianceRollup) -> NodeLine:
    return NodeLine(r.scope_node_id, r.name, r.level, r.institution_id, _row_figures(r))


async def rollup(session: AsyncSession, node_id: uuid.UUID | None = None) -> Rollup:
    """The latest snapshot of a scope node (the caller's own by default) and of the nodes
    directly beneath it, with the node's trend."""
    ctx = current_context()
    node_id = node_id or ctx.scope_node_id
    if not await governance.is_within(session, ctx.scope_node_id, node_id):
        raise NotFound("that office or school is not in your scope")
    node = await governance.get_scope_node(session, node_id)
    latest = await _latest(session, node_id)
    if latest is None:
        return Rollup(node_id, node.name, None, None, [], [], domain.STATUS_LABELS)
    # The run may have been taken above the caller (the State's nightly run): its date, kind and
    # who took it are shown, with this node's own counts, never the wider run's.
    r = (
        await session.execute(
            select(ComplianceRun)
            .where(ComplianceRun.tenant_id == ctx.tenant_id, ComplianceRun.id == latest.run_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    names = await _names(session, {r.by_user})
    run_view = RunView(
        r.id,
        r.on_date,
        r.kind,
        r.created_at,
        names.get(r.by_user) if r.by_user else None,
        latest.institutions,
        latest.classes,
        latest.score,
    )
    children = (
        await session.execute(
            select(ComplianceRollup).where(
                ComplianceRollup.run_id == latest.run_id,
                ComplianceRollup.parent_node_id == node_id,
            )
        )
    ).scalars()
    return Rollup(
        node_id,
        node.name,
        run_view,
        _line(latest),
        sorted(
            (_line(c) for c in children),
            key=lambda x: (x.figures.score is None, x.figures.score or 0, x.name),
        ),
        await trend(session, node_id),
        domain.STATUS_LABELS,
    )


async def summary(session: AsyncSession, node_id: uuid.UUID) -> NodeLine | None:
    """The latest snapshot of a scope node, for the monitoring dashboard."""
    latest = await _latest(session, node_id)
    return _line(latest) if latest else None


async def latest_by_institution(
    session: AsyncSession, institution_ids: list[uuid.UUID]
) -> dict[uuid.UUID, InstitutionFigure]:
    """Each school's latest snapshot, for the dashboards."""
    out: dict[uuid.UUID, InstitutionFigure] = {}
    if not institution_ids:
        return out
    newest = (
        select(
            ComplianceRollup.institution_id.label("inst"),
            func.max(ComplianceRollup.created_at).label("at"),
        )
        .where(ComplianceRollup.institution_id.in_(institution_ids))
        .group_by(ComplianceRollup.institution_id)
        .subquery()
    )
    rows = await session.execute(
        select(newest.c.inst, ComplianceRollup).join(
            newest,
            (newest.c.inst == ComplianceRollup.institution_id)
            & (newest.c.at == ComplianceRollup.created_at),
        )
    )
    for inst, r in rows:
        out[inst] = InstitutionFigure(
            r.score,
            r.status,
            domain.ratio(r.taught_due, r.due),
            r.high,
            r.classes,
            r.due,
            r.taught_due,
            r.created_at,
        )
    return out


# --------------------------------------------------------------------------- learner profile


@dataclass(frozen=True, slots=True)
class ProfileSubject:
    subject: str
    topics_due: int
    topics_taught: int
    untaught: list[str]  # due topics the class has not been taught
    missed: list[str]  # topics taught at lessons the learner missed
    results: list[dict[str, Any]]  # by term, oldest first: total, grade, parts
    coursework_set: int
    coursework_missing: int
    coursework_average: float | None  # released grades, as a share of the maximum


@dataclass(frozen=True, slots=True)
class LearningProfile:
    learner_id: uuid.UUID
    viewer: str
    class_id: uuid.UUID | None
    class_name: str | None
    term_name: str | None
    week_now: int | None
    weeks: int | None
    coverage: float | None  # due topics taught to the class, across subjects
    attendance: dict[str, Any] | None
    subjects: list[ProfileSubject]
    flags: list[dict[str, Any]]
    flag_labels: dict[str, str] = field(default_factory=lambda: dict(domain.FLAG_LABELS))
    note: str = (
        "Decision support: each flag says why it is raised. Teachers and the family decide what "
        "to do; nothing here is a judgement of the learner."
    )


async def _taught(
    session: AsyncSession, o: Offering, term: AcademicPeriod, on: date, learner_id: uuid.UUID
) -> tuple[int, int, list[str], list[str]]:
    """(due, taught of the due, untaught due titles, topics missed while away)."""
    from syntegra.attendance.models import LessonMark, LessonRegister

    sch = await scheme.offering_scheme(session, o, term, on)
    week_now = sch.week_now
    titles = {t.id: t.title for t in sch.topics}
    due = [t for t in sch.topics if week_now is not None and t.week_no <= week_now]
    regs = list(
        (
            await session.execute(
                select(LessonRegister)
                .where(LessonRegister.offering_id == o.id, LessonRegister.term_id == term.id)
                .order_by(LessonRegister.on_date)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    taught = {r.topic_id for r in regs if r.topic_id}
    away = {
        reg_id
        for reg_id, status in await session.execute(
            select(LessonMark.lesson_register_id, LessonMark.status)
            .where(
                LessonMark.learner_id == learner_id,
                LessonMark.lesson_register_id.in_([r.id for r in regs] or [uuid.UUID(int=0)]),
            )
            .execution_options(**BYPASS)
        )
        if status in ("absent", "excused")
    }
    present = {r.topic_id for r in regs if r.topic_id and r.id not in away}
    missed: list[str] = []
    for r in regs:
        if r.id in away and r.topic_id in titles and r.topic_id not in present:
            title = titles[r.topic_id]
            if title not in missed:
                missed.append(title)
    untaught = [t.title for t in due if t.id not in taught]
    return len(due), len(due) - len(untaught), untaught, missed


async def learner_profile(
    session: AsyncSession, learner_id: uuid.UUID, viewer: str, on: date
) -> LearningProfile:
    """The learner learning profile (see above). The caller has checked that the viewer may see
    the learner."""
    from syntegra.assessment import api as assessment
    from syntegra.attendance import api as att
    from syntegra.learners import api as lrn
    from syntegra.lms import api as lms
    from syntegra.lms.models import Course

    v = await lrn.get_learner(session, learner_id)
    cur = v.current
    term = await term_for(session, cur.session_id, on) if cur else None
    by_subject: dict[str, dict[str, Any]] = {}

    def entry(name: str) -> dict[str, Any]:
        return by_subject.setdefault(
            name,
            {"due": 0, "taught": 0, "untaught": [], "missed": [], "results": [], "work": []},
        )

    week_now = weeks = None
    if cur and cur.class_id and term:
        week_now, weeks = scheme.week_of(term, on), scheme.weeks_in(term)
        offerings = (
            await session.execute(
                select(Offering, Subject.name)
                .join(Subject, Subject.id == Offering.subject_id)
                .where(Offering.class_group_id == cur.class_id, Offering.active.is_(True))
                .execution_options(**BYPASS)
            )
        ).all()
        for o, name in offerings:
            due, taught, untaught, missed = await _taught(session, o, term, on, learner_id)
            e = entry(name)
            e.update(due=due, taught=taught, untaught=untaught, missed=missed)
    cards = sorted(await assessment.report_cards(session, learner_id), key=lambda c: c.published_at)
    for card in cards:
        # The rules the card was published under give the pass mark; a card without them (made
        # before the rules were kept on it) says nothing about passing.
        mark = (card.content.get("rules") or {}).get("pass_mark")
        for s in card.content["subjects"]:
            total = Decimal(str(s["total"]))
            entry(s["subject"])["results"].append(
                {
                    "term": f"{card.content['term']['name']} {card.content['session']}",
                    "total": str(total),
                    "grade": s.get("grade"),
                    "parts": s.get("parts", {}),
                    "passed": None if mark is None else total >= Decimal(str(mark)),
                }
            )
    work = await lms.coursework_for(session, learner_id)
    if work:
        course_subject = dict(
            (
                await session.execute(
                    select(Course.id, Subject.name)
                    .join(Offering, Offering.id == Course.offering_id)
                    .join(Subject, Subject.id == Offering.subject_id)
                    .where(Course.id.in_({w.course_id for w in work}))
                    .execution_options(**BYPASS)
                )
            ).all()
        )
        for w in work:
            entry(course_subject[w.course_id])["work"].append(w)
    now = utcnow()
    flags: list[domain.LearnerFlag] = []
    subjects: list[ProfileSubject] = []
    for name in sorted(by_subject):
        e = by_subject[name]
        missing = sum(1 for w in e["work"] if w.status == "not_submitted" and w.due_at < now)
        graded = [
            Decimal(w.score) / Decimal(w.out_of)
            for w in e["work"]
            if w.score is not None and Decimal(w.out_of) > 0
        ]
        results = [
            domain.TermResult(r["term"], Decimal(r["total"]), r["grade"], r["passed"])
            for r in e["results"]
        ]
        flags += domain.result_flags(name, results)
        for f in (
            domain.coursework_flag(name, missing),
            domain.gap_flag(name, e["missed"], len(e["untaught"])),
        ):
            if f:
                flags.append(f)
        subjects.append(
            ProfileSubject(
                name,
                e["due"],
                e["taught"],
                e["untaught"],
                e["missed"],
                e["results"],
                len(e["work"]),
                missing,
                round(float(sum(graded) / len(graded)), 3) if graded else None,
            )
        )
    attendance = (
        (await att.learner_summary(session, learner_id, term.id)).as_dict() if term else None
    )
    a = domain.attendance_flag(attendance["rate"] if attendance else None)
    if a:
        flags.insert(0, a)
    due = sum(s.topics_due for s in subjects)
    return LearningProfile(
        learner_id=v.id,
        viewer=viewer,
        class_id=cur.class_id if cur else None,
        class_name=cur.class_name if cur else None,
        term_name=term.name if term else None,
        week_now=week_now,
        weeks=weeks,
        coverage=domain.ratio(sum(s.topics_taught for s in subjects), due),
        attendance=attendance,
        subjects=subjects,
        flags=[
            {
                "kind": f.kind,
                "label": domain.FLAG_LABELS[f.kind],
                "subject": f.subject,
                "reason": f.reason,
            }
            for f in flags
        ],
    )
