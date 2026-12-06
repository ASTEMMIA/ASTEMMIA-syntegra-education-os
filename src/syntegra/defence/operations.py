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
* **Learners and their guardians** fill each class, a few guardians have parent accounts, and
  the classes have registers, staff attendance and the term's first tests.
* **The Directorate's fee rules** for Command Schools are published, and the school's file plan
  is adopted.

The people are made up and marked as demonstration data (ADR-031), never matched with real
people; the real staff and pupils replace them by import before go-live. Safe to run again: a
school that already has learners is left as it is.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import year
from syntegra.billing import api as billing
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, NotFound
from syntegra.defence import api as defence
from syntegra.governance import api as governance
from syntegra.hr import api as hr
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.learners import api as learners
from syntegra.learners.models import Enrolment
from syntegra.mdm import api as mdm
from syntegra.mdm.domain import Sex
from syntegra.pilot import api as pilot
from syntegra.pilot.names import Names
from syntegra.platform.crypto import FieldCrypto
from syntegra.records import api as records

OPERATIONS = Path(__file__).parent / "data" / "depot-operations.json"
FEES_FROM = date(2026, 9, 1)
STARTED = date(2019, 9, 2)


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
            early = year(c.year_code).level == "eccde"
            for o in await academic.class_offerings(session, c.id):
                code = o.subject.code
                if early or code in keeps or code not in doc["specialists"]:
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
                    sid, _, _ = await _staff(
                        session, crypto, names, inst_id, scope, doc["specialists"][code]
                    )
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
            email = f"parent{n}.depot@example.com"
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
    return out
