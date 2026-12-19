"""Army education (ADR-049): a Command School run day to day.

``load_operations`` staffs and fills an Army school whose classes are open, from
``data/depot-operations.json``, so every school module works there as it does in an Abia school:

* **Leadership and office staff** are appointed by the Directorate (the employer), each with an
  account and the role their post carries at the school: head teacher (HEAD), assistant head
  (IADM), registrar (REG), bursar (FINO), safeguarding lead (DSL), SEND coordinator (SENCO),
  pastoral lead (PAST) and records officer (REC).
* **Every class has a class teacher**, who teaches the core of the week; specialists teach PE,
  religious studies, languages, arts, business and digital literacy, and an Army instructor
  takes drill. A second specialist is appointed when one would pass the weekly limit.
  In a secondary school every subject has its specialist teacher.
* **Learners and their guardians** fill each class, a few guardians have parent accounts, and
  the classes have registers, staff attendance and the term's first tests; with
  ``examinations`` the first-term examinations are taken, and the result sheets submitted and
  approved, so the Army dashboard has results to show; with ``lecture_days`` the core subjects'
  courses are opened and their lectures held in the classroom, online or both (ADR-050).
* **The Directorate's fee rules** for Command Schools are published, and the school's file plan
  is adopted.

The people are made up and marked as demonstration data (ADR-031), never matched with real
people; the real staff and pupils replace them by import before go-live. Safe to run again: a
school that already has learners is left as it is.

``load_demo_schools`` does the same for a sample of other Army schools (a command secondary
school, a Command Children School and a NAOWA school) from ``data/army-demo-schools.json``,
each a set of changes to the Depot's file.
"""

from __future__ import annotations

import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import year
from syntegra.assessment import api as assessment
from syntegra.attendance import api as attendance
from syntegra.billing import api as billing
from syntegra.compliance import demo as compliance_demo
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, NotFound
from syntegra.defence import api as defence
from syntegra.governance import api as governance
from syntegra.hr import api as hr
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.learners import api as learners
from syntegra.learners.models import Enrolment
from syntegra.lms import demo as lms_demo
from syntegra.mdm import api as mdm
from syntegra.mdm.domain import Sex
from syntegra.pilot import api as pilot
from syntegra.pilot.names import Names
from syntegra.platform.crypto import FieldCrypto
from syntegra.records import api as records

OPERATIONS = Path(__file__).parent / "data" / "depot-operations.json"
DEMO_SCHOOLS = Path(__file__).parent / "data" / "army-demo-schools.json"
FEES_FROM = date(2026, 9, 1)
STARTED = date(2019, 9, 2)
LECTURE_SUBJECTS = 3  # demonstration lectures in this many core subjects a class


@dataclass
class OperationsSummary:
    school: str
    officers: list[str] = field(default_factory=list)
    qualifications: list[str] = field(default_factory=list)
    staff: int = 0
    accounts: list[str] = field(default_factory=list)
    learners: int = 0
    parents: list[str] = field(default_factory=list)
    assignments: int = 0
    fee_rules: int = 0
    file_series: int = 0
    registers: int = 0
    scores: int = 0
    approved_sheets: int = 0
    lectures: int = 0
    lesson_registers: int = 0  # demonstration lessons naming a topic (ADR-052)
    skipped: bool = False


def _ctx(tenant_id: uuid.UUID, scope_id: uuid.UUID) -> RequestContext:
    return RequestContext(tenant_id, scope_id, None, system=True, purpose="army-operations")


async def _person(
    session: AsyncSession, crypto: FieldCrypto, names: Names, scope_id: uuid.UUID
) -> tuple[uuid.UUID, str]:
    given, family, sex, born = names.adult()  # no identity numbers, so never blocked
    p = await mdm.create_person(
        session,
        crypto,
        mdm.PersonIn(
            given_name=given,
            family_name=family,
            date_of_birth=born,
            sex_at_registration=Sex(sex),
            source_system=mdm.DEMO_SOURCE,
            scope_node_id=scope_id,
        ),
    )
    return p.person_id, f"{given} {family}"


async def _staff(
    session: AsyncSession,
    crypto: FieldCrypto,
    names: Names,
    inst_id: uuid.UUID,
    inst_scope: uuid.UUID,
    position: str,
    *,
    category: str = "teaching",
    grade_level: int = 8,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    """A made-up staff member appointed to the school by its employer: (staff, person, name)."""
    person_id, name = await _person(session, crypto, names, inst_scope)
    s = await hr.appoint(
        session,
        hr.AppointmentIn(
            person_id=person_id,
            category=category,
            position=position,
            start_date=STARTED,
            institution_id=inst_id,
            grade_level=grade_level,
            step=2,
            salary_structure="CONPSS",
        ),
    )
    return s.id, person_id, name


async def _account(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    login: str,
    name: str,
    person_id: uuid.UUID,
    roles: list[str],
    scope_id: uuid.UUID,
) -> None:
    u = await iam.create_user(session, tenant_id=tenant_id, login=login, display_name=name)
    row = await session.get(AppUser, u.id)
    assert row is not None
    row.person_id = person_id
    for role in roles:
        await iam.grant_role(session, user_id=u.id, role_code=role, scope_node_id=scope_id)


async def _learners_at(session: AsyncSession, inst_id: uuid.UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Enrolment.id)).where(Enrolment.institution_id == inst_id)
            )
        ).scalar_one()
    )


async def load_authorities(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    bodies: dict[str, uuid.UUID],
    doc: dict[str, Any],
    out: OperationsSummary,
) -> None:
    """The Army's own officers in the roles a State's bodies hold in Abia (the Education Corps
    over the whole estate, the Directorate's inspectors, HR and finance, the curriculum and
    certificate authorities, SEND, archives and data protection), and the certificate
    authority's qualifications. Officers and qualifications already there are kept."""
    from syntegra.certificates import api as certificates

    root = (await governance.get_tenant(session, tenant_id)).root_scope_node_id
    where = {"ROOT": root, **bodies}
    cert_user: uuid.UUID | None = None
    with use_context(_ctx(tenant_id, root)):
        for officer in doc.get("authorities", []):
            existing = await iam.user_by_login(session, tenant_id, officer["login"])
            if existing is None:
                u = await iam.create_user(
                    session,
                    tenant_id=tenant_id,
                    login=officer["login"],
                    display_name=officer["name"],
                )
                for role, scope in officer["roles"]:
                    await iam.grant_role(
                        session, user_id=u.id, role_code=role, scope_node_id=where[scope]
                    )
                out.officers.append(officer["login"])
                uid = u.id
            else:
                uid = existing.id
            if any(role == "CERT" for role, _ in officer["roles"]):
                cert_user = uid
    if cert_user is None:
        return
    with use_context(RequestContext(tenant_id, root, cert_user, purpose="army-operations")):
        have = {q.code for q in await certificates.qualifications(session)}
        for q in doc.get("qualifications", []):
            if q["code"] in have:
                continue
            await certificates.create_qualification(
                session,
                certificates.QualificationIn(
                    q["code"], q["name"], q["kind"], q.get("year_code"), q["description"]
                ),
            )
            out.qualifications.append(q["code"])


def _per_class(plan: dict[str, int], year_code: str) -> int:
    return plan.get(year_code, plan.get(year_code[0], 0))


async def load_operations(
    session: AsyncSession,
    crypto: FieldCrypto,
    tenant_id: uuid.UUID,
    bodies: dict[str, uuid.UUID],
    *,
    doc: dict[str, Any] | None = None,
    activity_days: int = 10,
    examinations: bool = False,
    lecture_days: int = 0,
    seed: int = 2049,
) -> OperationsSummary:
    """Staff, enrol and set running the school named in the operations file (see above)."""
    doc = doc or json.loads(OPERATIONS.read_text(encoding="utf-8"))
    dcss = bodies["DCSS"]
    out = OperationsSummary(doc["school"])
    await load_authorities(session, tenant_id, bodies, doc, out)
    with use_context(_ctx(tenant_id, dcss)):
        found = [s for s in await defence.schools(session) if s.name == doc["school"]]
        if not found:
            raise NotFound(f"{doc['school']} is not registered: load the estate first")
        school = found[0]
        inst_id = school.institution_id
        if await _learners_at(session, inst_id):
            out.skipped = True
            return out
        # The Directorate's fee rules for every Command School it runs.
        live = {(r.charge_code, r.name) for r in await billing.rules(session)}
        for f in doc["fees"]:
            if (f["charge_code"], f["name"]) in live:
                continue
            r = await billing.create_rule(
                session,
                billing.RuleIn(
                    charge_code=f["charge_code"],
                    name=f["name"],
                    amount_minor=int(f["amount_minor"]),
                    effective_from=FEES_FROM,
                    period=f.get("period", "term"),
                    levels=f.get("levels"),
                ),
            )
            await billing.publish_rule(session, r.id)
            out.fee_rules += 1
        inst = await academic.institution(session, inst_id)
        scope = inst.scope_node_id
        sessions = await academic.sessions(session)
        name = json.loads(defence.ESTATE.read_text(encoding="utf-8"))["session"]
        sess = next(s for s in sessions if s.name == name)
        names = Names(seed)
        # Leadership and office staff, appointed by the Directorate, each with an account.
        for post in doc["leadership"]:
            _, person_id, name = await _staff(
                session,
                crypto,
                names,
                inst_id,
                scope,
                post["position"],
                category=post.get("category", "teaching"),
                grade_level=int(post.get("grade_level", 8)),
            )
            await _account(session, tenant_id, post["login"], name, person_id, post["roles"], scope)
            out.staff += 1
            out.accounts.append(post["login"])
        # A class teacher for every class.
        classes = await academic.classes(session, inst_id, session_id=sess.id)
        teacher_of: dict[uuid.UUID, uuid.UUID] = {}
        for c in classes:
            sid, person_id, name = await _staff(
                session, crypto, names, inst_id, scope, f"Class teacher, {c.name}"
            )
            out.staff += 1
            teacher_of[c.id] = sid
            await academic.change_class(
                session, c.id, academic.ClassChange(class_teacher_staff_id=sid)
            )
            login = doc.get("class_teacher_login", {}).get(f"{c.year_code}{c.arm}")
            if login:
                await _account(session, tenant_id, login, name, person_id, ["TCH"], scope)
                out.accounts.append(login)
    # Teaching: the class teacher keeps the core of the week; specialists take the rest.
    keeps = set(doc["class_teacher_keeps"])
    specialists: dict[str, list[uuid.UUID]] = {}
    with use_context(_ctx(tenant_id, scope)):
        for c in classes:
            level = year(c.year_code).level
            for o in await academic.class_offerings(session, c.id):
                code = o.subject.code
                title = doc["specialists"].get(code) or (
                    f"{o.subject.name} teacher" if level in ("jss", "sss") else None
                )
                if level == "eccde" or code in keeps or title is None:
                    await academic.assign_teacher(session, o.id, teacher_of[c.id])
                    out.assignments += 1
                    continue
                pool = specialists.setdefault(code, [])
                if pool:
                    try:
                        await academic.assign_teacher(session, o.id, pool[-1])
                        out.assignments += 1
                        continue
                    except Conflict:  # the weekly limit: a further specialist takes it
                        pass
                with use_context(_ctx(tenant_id, dcss)):
                    sid, _, _ = await _staff(session, crypto, names, inst_id, scope, title)
                pool.append(sid)
                out.staff += 1
                await academic.assign_teacher(session, o.id, sid)
                out.assignments += 1
        # Learners and their guardians in every class.
        plan = doc["learners_per_class"]
        serial = 0
        first_of_class: list[uuid.UUID] = []
        for c in classes:
            y = year(c.year_code)
            age = y.typical_age if y.typical_age is not None else 5
            for i in range(_per_class(plan, c.year_code)):
                serial += 1
                ch = names.child(age, sess.starts_on)
                e = await learners.register_direct(
                    session,
                    crypto,
                    inst_id,
                    learners.PupilIn(
                        given_name=ch.given,
                        family_name=ch.family,
                        other_names=ch.other,
                        date_of_birth=ch.born,
                        sex=ch.sex,
                        guardian_name=ch.guardian,
                        guardian_phone=ch.guardian_phone,
                        guardian_relationship=ch.guardian_relationship,
                        demo=True,
                    ),
                    learners.EnrolIn(
                        sess.id,
                        c.year_code,
                        class_id=c.id,
                        admission_number=f"DEMO/{doc['admission_prefix']}/{serial:04d}",
                        starts_on=sess.starts_on,
                    ),
                )
                out.learners += 1
                if i == 0 and c.year_code.startswith("P"):
                    first_of_class.append(e.learner_id)
        # A few guardians have parent accounts (sign-in by a code to their email).
        for n, lid in enumerate(first_of_class[: int(doc.get("parents", 0))], start=1):
            ln = await learners.get_learner(session, lid)
            email = f"parent{n}.{doc.get('login_tag', 'depot')}@example.com"
            await learners.give_guardian_account(
                session, lid, ln.guardians[0].person_id, email, sign_in_url="/app/"
            )
            out.parents.append(email)
        out.file_series = len(await records.adopt_plan(session, inst_id))
    # This fortnight's registers, staff attendance and the term's first tests.
    if activity_days:
        p = pilot.PilotInstitution(inst_id, school.name, "DCSS", dcss, scope, school.lga, False)
        act = await pilot.load_activity(session, tenant_id, [p], days=activity_days, seed=seed)
        out.registers, out.scores = act.registers, act.scores
    if examinations:
        with use_context(_ctx(tenant_id, scope)):
            out.approved_sheets = await _examinations(session, classes, seed)
    if lecture_days:
        with use_context(_ctx(tenant_id, scope)):
            core: list[uuid.UUID] = []
            for c in classes:
                offered = await academic.class_offerings(session, c.id)
                core += [o.id for o in offered if o.kind == "core"][:LECTURE_SUBJECTS]
            lec = await lms_demo.load_lectures(
                session,
                core,
                today=attendance.local_now().date(),
                days=lecture_days,
                seed=seed,
            )
            out.lectures = lec.delivered
            # Lessons naming the topics of the scheme, for curriculum compliance (ADR-052).
            taught = await compliance_demo.load_delivery(
                session, core, today=attendance.local_now().date(), days=lecture_days, seed=seed
            )
            out.lesson_registers = taught.registers
    return out


async def _examinations(session: AsyncSession, classes: list[academic.ClassView], seed: int) -> int:
    """The first-term examinations for the demonstration learners: every part of every core
    subject not yet marked is marked, and each sheet is submitted and approved. Returns the
    number of sheets approved."""
    r = random.Random(seed)  # noqa: S311 - demonstration marks, not security
    today = attendance.local_now().date()
    approved = 0
    for c in classes:
        # In term time the current term; in a holiday, the term just ended.
        term = await attendance.latest_term(session, c.session_id, today)
        if term is None:
            continue  # pragma: no cover - the session has always begun by then
        for o in await academic.class_offerings(session, c.id):
            if o.kind != "core":
                continue
            sheet = await assessment.get_sheet(session, o.id, term.id)
            parts = {x["code"]: x["max_score"] for x in sheet.rules["components"]}
            entries: list[assessment.ScoreIn] = []
            for line in sheet.lines:
                ability = r.gauss(0.6, 0.16)
                for code, top in parts.items():
                    if line.scores.get(code, {}).get("score") is not None:
                        continue
                    v = max(0.0, min(1.0, r.gauss(ability, 0.1))) * top
                    entries.append(
                        assessment.ScoreIn(line.learner_id, code, Decimal(str(round(v * 2) / 2)))
                    )
            await assessment.enter_scores(session, o.id, term.id, entries)
            await assessment.submit(session, o.id, term.id)
            await assessment.approve(session, o.id, term.id)
            approved += 1
    return approved


async def load_demo_schools(
    session: AsyncSession,
    crypto: FieldCrypto,
    tenant_id: uuid.UUID,
    bodies: dict[str, uuid.UUID],
    *,
    activity_days: int = 10,
    examinations: bool = True,
    schools: list[dict[str, Any]] | None = None,
) -> list[OperationsSummary]:
    """Staff, enrol and run the sample of Army schools in the demo file, each with its own
    head teacher and the Depot's teaching pattern, and their first-term examinations. ``schools``
    replaces the demo file's list."""
    base = json.loads(OPERATIONS.read_text(encoding="utf-8"))
    out: list[OperationsSummary] = []
    if schools is None:
        schools = json.loads(DEMO_SCHOOLS.read_text(encoding="utf-8"))["schools"]
    for n, change in enumerate(schools):
        out.append(
            await load_operations(
                session,
                crypto,
                tenant_id,
                bodies,
                doc={**base, **change},
                activity_days=activity_days,
                examinations=examinations,
                lecture_days=activity_days,
                seed=3000 + n,
            )
        )
    return out
