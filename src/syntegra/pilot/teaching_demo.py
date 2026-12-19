"""Demonstration teachers (ADR-061): a primary school teacher, a secondary school teacher and a
university lecturer, each a demonstration member of staff with a sign-in, and a term of
assignments run through the real learning-management workflows.

* **Primary:** the class teacher of a Primary class at the demonstration primary school teaches
  its Mathematics and English.
* **Secondary:** the class teacher of a junior secondary class at the demonstration secondary
  school teaches Mathematics in that class and the next.
* **University:** at the demonstration university the B.Sc. Computer Science courses come from
  the NUC catalogue (ADR-059); the first semester's 100 Level courses run, the lecturer leads
  two of them, and the 100 Level students are registered for them.

For one subject of each teacher: the course is opened; a first assignment is set, every learner
hands in (written answers, marked demonstration), the teacher marks it, releases the marks to
learners and families and posts them to the term's result sheet (the second test at school,
continuous assessment at university); a second assignment is open with some work handed in and
some of it marked; and an online test of four questions is open for learners to sit (ADR-067).
Nothing is written twice.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic import catalogue
from syntegra.academic.models import (
    AcademicPeriod,
    ClassGroup,
    Offering,
    Subject,
    TeachingAssignment,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.hr.models import Staff, StaffPost
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.institutions.models import Institution, InstitutionLevel
from syntegra.learners import api as learners
from syntegra.learners.models import Enrolment, SubjectRegistration
from syntegra.lms import api as lms
from syntegra.lms import online_tests
from syntegra.lms.models import Assignment, Submission
from syntegra.mdm.models import Person
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.schoolsetup import api as setup

BYPASS = {PLATFORM_BYPASS: True}
PROGRAMME = ("nuc-ccmas-2023", "b-sc-computer-science")
# The demonstration online test: general questions any class can sit (stem, options, right one).
QUIZ = (
    ("Which of these is a prime number?", ["9", "15", "17", "21"], 2),
    ("How many minutes are there in two hours?", ["60", "100", "120", "200"], 2),
    ("Which is the capital of Abia State?", ["Aba", "Umuahia", "Enugu", "Owerri"], 1),
    ("What is half of 50?", ["25", "20", "30", "15"], 0),
)
FEEDBACK = ("Good work.", "Well done; check question 3.", "Show more working.")
ANSWERS = (
    "I worked each question step by step and checked my answers.",
    "My answers are below, with the working shown for each question.",
    "I have answered all the questions; question 4 was the hardest.",
)


@dataclass
class TeacherDone:
    login: str
    name: str
    institution: str
    subjects: list[str] = field(default_factory=list)
    assignments: int = 0
    submissions: int = 0
    marked: int = 0
    posted: int = 0
    houses: int = 0  # learners given a house (School set-up demonstration)


@dataclass
class TeachingDemo:
    teachers: list[TeacherDone] = field(default_factory=list)
    courses_offered: int = 0
    registrations: int = 0


def _system(tenant: uuid.UUID, scope: uuid.UUID) -> RequestContext:
    return RequestContext(tenant, scope, None, system=True, purpose="demo-teaching")


async def _school(
    session: AsyncSession, tenant_id: uuid.UUID, level: str, prefix: str
) -> Institution | None:
    """The demonstration institution at a level with the most classes (or any, at university)."""
    q = (
        select(Institution)
        .join(InstitutionLevel, InstitutionLevel.institution_id == Institution.id)
        .where(
            Institution.tenant_id == tenant_id,
            Institution.status == "active",
            Institution.name.like(f"{prefix}%"),
            InstitutionLevel.level == level,
        )
    )
    if level != "degree":
        q = (
            q.join(ClassGroup, ClassGroup.institution_id == Institution.id)
            .group_by(Institution.id)
            .order_by(func.count(ClassGroup.id).desc(), Institution.name)
        )
    else:
        q = q.order_by(Institution.name)
    return (await session.execute(q.limit(1).execution_options(**BYPASS))).scalars().first()


async def _person_name(session: AsyncSession, staff_id: uuid.UUID) -> tuple[uuid.UUID, str]:
    p = (
        await session.execute(
            select(Person)
            .join(Staff, Staff.person_id == Person.id)
            .where(Staff.id == staff_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    return p.id, f"{p.given_name} {p.family_name}"


async def _account(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    inst: Institution,
    staff_id: uuid.UUID,
    login: str,
    title: str,
) -> tuple[uuid.UUID, str]:
    """The teacher's sign-in, linked to their staff record, as a teacher at the institution."""
    person, name = await _person_name(session, staff_id)
    existing = await iam.user_by_login(session, tenant_id, login)
    if existing is not None:
        return existing.id, name
    with use_context(_system(tenant_id, inst.scope_node_id)):
        u = await iam.create_user(
            session, tenant_id=tenant_id, login=login, display_name=f"{name} ({title})"[:120]
        )
        row = await session.get(AppUser, u.id)
        assert row is not None
        row.person_id = person
        await iam.grant_role(
            session, user_id=u.id, role_code="TCH", scope_node_id=inst.scope_node_id
        )
    return u.id, name


async def _lead(session: AsyncSession, offering_id: uuid.UUID) -> uuid.UUID | None:
    return (
        (
            await session.execute(
                select(TeachingAssignment.staff_id)
                .where(
                    TeachingAssignment.offering_id == offering_id,
                    TeachingAssignment.role == "lead",
                    TeachingAssignment.valid_to.is_(None),
                )
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .first()
    )


async def _ensure_lead(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    inst: Institution,
    offering_id: uuid.UUID,
    staff_id: uuid.UUID,
) -> None:
    if await _lead(session, offering_id) != staff_id:
        with use_context(_system(tenant_id, inst.scope_node_id)):
            await academic.assign_teacher(session, offering_id, staff_id, starts_on=today())


async def _class_offerings(
    session: AsyncSession, inst: Institution, years: tuple[str, ...]
) -> list[tuple[ClassGroup, dict[str, Offering]]]:
    classes = (
        (
            await session.execute(
                select(ClassGroup)
                .where(
                    ClassGroup.institution_id == inst.id,
                    ClassGroup.status == "active",
                    ClassGroup.year_code.in_(years),
                )
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for c in sorted(classes, key=lambda c: (years.index(c.year_code), c.arm)):
        rows = (
            await session.execute(
                select(Offering, Subject.code)
                .join(Subject, Subject.id == Offering.subject_id)
                .where(Offering.class_group_id == c.id, Offering.active.is_(True))
                .execution_options(**BYPASS)
            )
        ).all()
        out.append((c, {code: o for o, code in rows}))
    return out


async def _term(session: AsyncSession, session_id: uuid.UUID) -> AcademicPeriod | None:
    return (
        await session.execute(
            select(AcademicPeriod)
            .where(AcademicPeriod.parent_id == session_id, AcademicPeriod.starts_on <= today())
            .order_by(AcademicPeriod.starts_on.desc())
            .limit(1)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


async def _assignments(
    session: AsyncSession,
    ctx: RequestContext,
    offering_id: uuid.UUID,
    term: AcademicPeriod,
    component: str,
    subject: str,
    done: TeacherDone,
    r: random.Random,
) -> None:
    """The course, one assignment marked and posted to the result sheet, one still open."""
    with use_context(ctx):
        course = await lms._course_of(session, offering_id)
        if course is None:
            await lms.open_course(
                session, offering_id, subject, f"{subject}: notes, assignments and marks."
            )
            course = await lms._course_of(session, offering_id)
        assert course is not None
        if (
            await session.execute(
                select(func.count())
                .where(Assignment.course_id == course.id)
                .execution_options(**BYPASS)
            )
        ).scalar_one():
            return  # already has its assignments
        o = await lms._offering(session, offering_id)
        members = [lid for lid, _p in await lms._members(session, o)]
        if not members:
            return
        now = utcnow()
        first = await lms.create_assignment(
            session,
            course.id,
            lms.AssignmentIn(
                title=f"{subject}: assignment 1",
                instructions="Answer all the questions. Show your working.",
                due_at=now - timedelta(days=14),
                max_score=Decimal(20),
                term_id=term.id,
                component=component,
            ),
        )
        second = await lms.create_assignment(
            session,
            course.id,
            lms.AssignmentIn(
                title=f"{subject}: assignment 2",
                instructions="Read the notes and answer the five questions.",
                due_at=now + timedelta(days=5),
                max_score=Decimal(10),
            ),
        )
        # An online test (ADR-067), open now: learners sit it on screen and it is marked at once.
        quiz = await lms.create_assignment(
            session,
            course.id,
            lms.AssignmentIn(
                title=f"{subject}: online test",
                instructions="(Demonstration) Four multiple-choice questions. You have 20 minutes.",
                due_at=now + timedelta(days=7),
                max_score=Decimal(4),
                time_limit_minutes=20,
            ),
        )
        for stem, options, answer in QUIZ:
            await online_tests.add_question(
                session, quiz.id, stem=stem, options=options, answer=answer, marks=1
            )
        for x in (first, second, quiz):
            await lms.set_assignment(session, x.id)
        done.assignments += 3
        for x, share, handed_before in ((first, 1.0, 16), (second, 0.6, 2)):
            row = await session.get(Assignment, x.id)
            assert row is not None
            took = members if share == 1.0 else r.sample(members, max(1, int(len(members) * share)))
            for lid in took:
                session.add(
                    Submission(
                        tenant_id=row.tenant_id,
                        scope_node_id=row.scope_node_id,
                        assignment_id=row.id,
                        learner_id=lid,
                        version_no=1,
                        submitted_at=now - timedelta(days=handed_before, hours=r.randint(0, 48)),
                        submitted_by=None,
                        text=f"(Demonstration) {r.choice(ANSWERS)}",
                        files=[],
                        scan_pending=False,
                        status="submitted",
                    )
                )
                done.submissions += 1
            await session.flush()
            marked = took if share == 1.0 else took[: len(took) // 2]
            top = int(row.max_score)
            for lid in marked:
                ability = min(1.0, max(0.25, r.gauss(0.66, 0.15)))
                score = Decimal(str(round(ability * top * 2) / 2))
                await lms.grade(
                    session, row.id, lid, score=score, levels=None, feedback=r.choice(FEEDBACK)
                )
                done.marked += 1
        await lms.close_assignment(session, first.id)
        await lms.release(session, first.id)
        posted = await lms.posting(session, first.id)
        if posted.can_post and posted.ready and posted.sheet_status == "open":
            await lms.post_to_results(session, first.id)
            done.posted += posted.ready


async def _school_teacher(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    domain: str,
    level: str,
    years: tuple[str, ...],
    login: str,
    title: str,
    r: random.Random,
    prefix: str,
) -> TeacherDone | None:
    inst = await _school(session, tenant_id, level, prefix)
    if inst is None:
        return None
    classes = await _class_offerings(session, inst, years)
    classes = [(c, offs) for c, offs in classes if "MTH" in offs and c.class_teacher_staff_id]
    if not classes:
        return None
    cls, offs = classes[0]
    assert cls.class_teacher_staff_id is not None
    staff_id = cls.class_teacher_staff_id
    if level == "primary":
        english = next((offs[c] for c in ("ENG", "ENGL") if c in offs), None)
        taught = [(offs["MTH"], f"Mathematics, {cls.name}")]
        if english is not None:
            taught.append((english, f"English, {cls.name}"))
    else:
        taught = [(o["MTH"], f"Mathematics, {c.name}") for c, o in classes[:2]]
    user, name = await _account(session, tenant_id, inst, staff_id, f"{login}@{domain}", title)
    done = TeacherDone(f"{login}@{domain}", name, inst.name, [s for _o, s in taught])
    for o, _s in taught:
        await _ensure_lead(session, tenant_id, inst, o.id, staff_id)
    term = await _term(session, cls.session_id)
    ctx = RequestContext(tenant_id, inst.scope_node_id, user, purpose="demo-teaching")
    if term is not None:
        o, subject = taught[0]
        await _assignments(session, ctx, o.id, term, "CA2", subject, done, r)
    done.houses = await _houses(session, ctx, inst.id)
    return done


HOUSES = ["Red", "Blue", "Green", "Yellow"]


async def _houses(session: AsyncSession, ctx: RequestContext, institution_id: uuid.UUID) -> int:
    """School set-up (ADR-068): a House field on the school's learner records, every learner on
    the roll in one of four houses. Done once: a school that has fields already is left alone."""
    with use_context(ctx):
        if await setup.fields(session, institution_id, "learner"):
            return 0
        f = await setup.add_field(
            session, institution_id, setup.FieldIn("learner", "House", "choice", HOUSES)
        )
        roll = await learners.school_roll(session, institution_id)
        for i, line in enumerate(roll):
            await setup.set_values(
                session,
                institution_id,
                "learner",
                line.learner_id,
                {f.id: HOUSES[i % len(HOUSES)]},
                see_sensitive=False,
            )
        return len(roll)


async def _lecturer(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    domain: str,
    out: TeachingDemo,
    r: random.Random,
    prefix: str,
) -> TeacherDone | None:
    inst = await _school(session, tenant_id, "degree", prefix)
    if inst is None:
        return None
    sys = _system(tenant_id, inst.scope_node_id)
    semester = (
        await session.execute(
            select(AcademicPeriod)
            .where(
                AcademicPeriod.scope_node_id == inst.scope_node_id,
                AcademicPeriod.kind == "semester",
                AcademicPeriod.starts_on <= today(),
            )
            .order_by(AcademicPeriod.starts_on.desc())
            .limit(1)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    lecturers = (
        (
            await session.execute(
                select(StaffPost.staff_id)
                .join(Staff, Staff.id == StaffPost.staff_id)
                .where(
                    StaffPost.institution_id == inst.id,
                    Staff.status == "active",
                    StaffPost.end_date.is_(None),
                )
                .order_by(StaffPost.start_date, StaffPost.staff_id)
                .execution_options(**BYPASS)
            )
        )
        .scalars()
        .all()
    )
    if semester is None or not lecturers:
        return None
    with use_context(sys):
        await catalogue.add_programme(session, inst.id, *PROGRAMME)
        ours = {
            s.code: s
            for s in (
                await session.execute(
                    select(Subject).where(
                        Subject.institution_id == inst.id, Subject.year_code == "100L"
                    )
                )
            ).scalars()
        }
        # 100 Level courses within the semester's unit limits: first-semester (odd-numbered)
        # courses first, then others until the minimum is reached.
        courses = [c for c in catalogue.programme(*PROGRAMME)["courses"] if c[4] == "100L"]
        courses.sort(key=lambda c: int(c[0][-1]) % 2 == 0)
        wanted, units = [], 0
        for c in courses:
            code, units_c = c[0], c[2]
            if code not in ours or units + units_c > learners.UNITS[1]:
                continue
            if units >= learners.UNITS[0] and int(code[-1]) % 2 == 0:
                break
            wanted.append(ours[code])
            units += units_c
        offered: list[Offering] = []
        for s in wanted:
            o = (
                await session.execute(
                    select(Offering).where(
                        Offering.period_id == semester.id, Offering.subject_id == s.id
                    )
                )
            ).scalar_one_or_none()
            if o is None:
                view = await academic.offer_course(session, semester.id, s.id)
                o = await session.get(Offering, view.id)
                out.courses_offered += 1
            assert o is not None
            offered.append(o)
    if not offered or units < learners.UNITS[0]:
        return None
    lead = lecturers[0]
    for i, o in enumerate(offered):
        await _ensure_lead(
            session, tenant_id, inst, o.id, lead if i < 2 else lecturers[i % len(lecturers)]
        )
    with use_context(sys):
        first_years = (
            (
                await session.execute(
                    select(Enrolment.id).where(
                        Enrolment.institution_id == inst.id,
                        Enrolment.year_code == "100L",
                        Enrolment.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        for eid in first_years:
            have = set(
                (
                    await session.execute(
                        select(SubjectRegistration.offering_id).where(
                            SubjectRegistration.enrolment_id == eid,
                            SubjectRegistration.status == "registered",
                        )
                    )
                ).scalars()
            )
            if {o.id for o in offered} <= have:
                continue
            await learners.register_subjects(session, eid, [o.id for o in offered])
            out.registrations += 1
    user, name = await _account(session, tenant_id, inst, lead, f"lecturer@{domain}", "lecturer")
    names = {s.id: s for s in wanted}
    taught = [f"{names[o.subject_id].code} {names[o.subject_id].name}" for o in offered[:2]]
    done = TeacherDone(f"lecturer@{domain}", name, inst.name, taught)
    ctx = RequestContext(tenant_id, inst.scope_node_id, user, purpose="demo-teaching")
    await _assignments(session, ctx, offered[0].id, semester, "CA", taught[0], done, r)
    return done


async def load_teachers(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    domain: str,
    *,
    prefix: str = "EXAMPLE ",
    seed: int = 48,
) -> TeachingDemo:
    """The demonstration teachers at the institutions whose names start with ``prefix``."""
    out = TeachingDemo()
    r = random.Random(seed)  # noqa: S311 - demonstration data, not security
    for level, years, login, title in (
        ("primary", ("P4", "P5", "P3", "P6", "P2", "P1"), "teacher.primary", "primary teacher"),
        ("jss", ("JSS2", "JSS1", "JSS3"), "teacher.secondary", "secondary teacher"),
    ):
        t = await _school_teacher(session, tenant_id, domain, level, years, login, title, r, prefix)
        if t is not None:
            out.teachers.append(t)
    t = await _lecturer(session, tenant_id, domain, out, r, prefix)
    if t is not None:
        out.teachers.append(t)
    return out
