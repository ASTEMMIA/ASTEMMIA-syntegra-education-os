"""Demonstration data for Army C (ADR-051), from ``data/army-people-demo.json``.

Made-up members of the Army (Army numbers beginning DEMO) are the sponsors of some of the Depot
school's demonstration pupils, one of them the child of a parent with an account; an Education
Corps officer verifies the wards; the Directorate sets illustrative concession rules, approved by
a second officer, and concessions for the wards; one sponsor is posted and their ward's transfer
to a Command School near the new posting is started; two NAEC course sittings and the College of
Education's programmes, intakes and students are set. Everything is marked as demonstration data
and never matched with real people. It needs the Depot school's operations (``load_operations``)
first. Safe to run again: nothing is loaded twice.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import NotFound
from syntegra.defence import api as defence
from syntegra.defence import courses
from syntegra.defence import personnel as army
from syntegra.defence import rules as dom
from syntegra.defence.models import ServicePerson
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.learners import api as lrn
from syntegra.learners.models import Enrolment, LearnerGuardian
from syntegra.pilot.names import Names
from syntegra.platform.crypto import FieldCrypto

DEMO = Path(__file__).parent / "data" / "army-people-demo.json"


@dataclass
class PeopleSummary:
    skipped: bool = False
    officers: list[str] = field(default_factory=list)
    personnel: int = 0
    wards: int = 0
    verified: int = 0
    rules: int = 0
    concessions: dict[str, int] = field(default_factory=dict)
    transfers: int = 0
    courses: int = 0
    course_results: int = 0
    programmes: int = 0
    students: int = 0


def _d(v: str) -> date:
    return date.fromisoformat(v)


async def load_people(
    session: AsyncSession,
    crypto: FieldCrypto,
    tenant_id: uuid.UUID,
    bodies: dict[str, uuid.UUID],
    *,
    doc: dict[str, Any] | None = None,
) -> PeopleSummary:
    doc = doc or json.loads(DEMO.read_text(encoding="utf-8"))
    out = PeopleSummary()
    root = await governance.tenant_root_scope(session, tenant_id)
    system = RequestContext(tenant_id, root, None, system=True, purpose="army-people-demo")
    with use_context(system):
        known = (
            await session.execute(
                select(ServicePerson.id)
                .where(ServicePerson.tenant_id == tenant_id, ServicePerson.demo.is_(True))
                .limit(1)
            )
        ).first()
        if known:
            out.skipped = True
            return out
        schools = {s.name: s for s in await defence.schools(session)}
        depot = schools.get(doc["school"])
        if depot is None or not depot.learners:
            raise NotFound(f"{doc['school']} has no learners: load its operations first")
        nacoe = schools[dom.reference()["nacoe"]["institution"]]
        nacoe_scope = (await academic.institution(session, nacoe.institution_id)).scope_node_id
        where = {"ROOT": root, "NACOE": nacoe_scope, **bodies}
        for o in doc["officers"]:
            if await iam.user_by_login(session, tenant_id, o["login"]) is None:
                u = await iam.create_user(
                    session, tenant_id=tenant_id, login=o["login"], display_name=o["name"]
                )
                for role, scope in o["roles"]:
                    await iam.grant_role(
                        session, user_id=u.id, role_code=role, scope_node_id=where[scope]
                    )
                out.officers.append(o["login"])

        async def uid(login: str) -> uuid.UUID:
            with use_context(system):
                u = await iam.user_by_login(session, tenant_id, login)
            assert u is not None, login
            return u.id

        users = {
            k: await uid(doc[k])
            for k in ("recorded_by", "verified_by", "proposed_by", "approved_by")
        }
        depot_scope = (await academic.institution(session, depot.institution_id)).scope_node_id
        pupils = list(
            (
                await session.execute(
                    select(Enrolment.learner_id)
                    .where(
                        Enrolment.institution_id == depot.institution_id,
                        Enrolment.status == "active",
                    )
                    .order_by(Enrolment.admission_number)
                )
            ).scalars()
        )

        async def child_of(login: str) -> tuple[uuid.UUID, uuid.UUID]:
            user = await uid(login)
            with use_context(system):
                person = await iam.person_of_user(session, user)
                assert person is not None, login
                q = select(LearnerGuardian.learner_id).where(
                    LearnerGuardian.guardian_person_id == person,
                    LearnerGuardian.valid_to.is_(None),
                )
                lid = (await session.execute(q)).scalars().first()
            assert lid is not None, login
            return lid, person

    def as_user(user: uuid.UUID, scope: uuid.UUID) -> Any:
        return use_context(RequestContext(tenant_id, scope, user, purpose="army-people-demo"))

    # Members of the Army, kept by the Directorate.
    sponsors: dict[str, uuid.UUID] = {}
    with as_user(users["proposed_by"], bodies["DCSS"]):
        for p in doc["personnel"]:
            link = (await child_of(p["parent_of"]))[1] if p.get("parent_of") else None
            v = await army.record_person(
                session,
                army.PersonIn(
                    p["army_number"], p["rank_code"], p["name"], p["unit"], p["formation"],
                    p["service_status"], bool(p.get("killed_in_service")), link, demo=True,
                ),
            )  # fmt: skip
            sponsors[p["army_number"]] = v.id
            out.personnel += 1
    # Wards recorded by the school's registrar, verified by an Education Corps officer.
    wards: dict[str, uuid.UUID] = {}
    for w in doc["wards"]:
        learner = (
            (await child_of(w["learner"]))[0]
            if isinstance(w["learner"], str)
            else pupils[int(w["learner"])]
        )
        with as_user(users["recorded_by"], depot_scope):
            wv0 = await army.record_ward(session, learner, sponsors[w["sponsor"]], "child")
        wards[w["sponsor"]] = wv0.id
        out.wards += 1
        if w.get("verify"):
            with as_user(users["verified_by"], root):
                await army.verify_ward(session, wv0.id, accept=True, note="Checked (demonstration)")
            out.verified += 1
    # The Directorate's concession rules, each approved by a second officer.
    rules: dict[str, uuid.UUID] = {}
    for r in doc["rules"]:
        with as_user(users["proposed_by"], bodies["DCSS"]):
            rv = await army.propose_rule(
                session,
                army.RuleIn(
                    r["name"], r["basis"], r.get("percent_bp"), r.get("amount_minor"),
                    r.get("charges"), r.get("verification", "to_confirm"),
                ),
            )  # fmt: skip
        with as_user(users["approved_by"], bodies["DCSS"]):
            await army.decide_rule(session, rv.id, approve=True)
        rules[r["name"]] = rv.id
        out.rules += 1
    for c in doc["concessions"]:
        with as_user(users["proposed_by"], bodies["DCSS"]):
            wv = await army.propose_concession(
                session,
                wards[c["sponsor"]],
                rules[c["rule"]],
                starts_on=_d(doc["concessions_from"]),
            )
        if c["approve"]:
            with as_user(users["approved_by"], bodies["DCSS"]):
                await army.decide_concession(session, wv.concessions[-1].id, approve=True)
        key = "approved" if c["approve"] else "proposed"
        out.concessions[key] = out.concessions.get(key, 0) + 1
    # A posting order, and the ward's transfer to a Command School near the new posting.
    p = doc["posting"]
    with as_user(users["proposed_by"], bodies["DCSS"]):
        pv = await army.record_posting(
            session,
            army.PostingIn(
                sponsors[p["sponsor"]], p["order_ref"], p["to_formation"], p["to_unit"],
                _d(p["effective_on"]), p["reason"], p["to_state"],
            ),
        )  # fmt: skip
        to = schools[p["to_school"]].institution_id
        pv = await army.start_transfers(session, pv.id, {w.ward_id: to for w in pv.wards})
        out.transfers = sum(1 for w in pv.wards if w.transfer_id)
    # The Education Corps' catalogue, two sittings and their students.
    with as_user(users["verified_by"], root):
        out.courses = len(await courses.load_catalogue(session))
        by_code = {c.code: c.id for c in await courses.courses(session)}
        for s in doc["sittings"]:
            sv = await courses.open_sitting(
                session,
                courses.SittingIn(
                    by_code[s["course"]], schools[s["institution"]].institution_id, s["name"],
                    _d(s["starts_on"]), _d(s["ends_on"]), int(s["capacity"]),
                ),
            )  # fmt: skip
            for number, _ in s["students"]:
                sv = await courses.enrol(session, sv.id, sponsors[number])
            scores = {sponsors[n]: score for n, score in s["students"]}
            for line in sv.students:
                if scores[line.person.id] is not None:
                    await courses.record_result(session, line.id, score=scores[line.person.id])
                    out.course_results += 1
            if s["close"]:
                await courses.close_sitting(session, sv.id)
    # The College of Education: programmes, a session of two semesters, intakes and students.
    n = doc["nacoe"]
    with as_user(await uid("registrar.nacoe@army.example"), nacoe_scope):
        out.programmes = len(await courses.load_programmes(session, nacoe.institution_id))
        sess = next((s for s in await academic.sessions(session) if s.name == n["session"] and
                     len(s.parts) == 2), None)  # fmt: skip
        if sess is None:
            sess = await academic.create_session(
                session,
                academic.SessionIn(
                    n["session"], [(_d(a), _d(b)) for a, b in n["semesters"]], tertiary=True
                ),
            )
        progs = {p.code: p for p in await courses.programmes(session, nacoe.institution_id)}
        names = Names(5101)
        for i in n["intakes"]:
            pv2 = await courses.open_intake(session, progs[i["programme"]].id, sess.id, i["quota"])
            intake = pv2.intakes[0].id
            for k in range(int(i["students"])):
                serving = sponsors[i["service"]] if k == 0 and i.get("service") else None
                given, family, sex, born = names.adult()
                _, kin_family, _, _ = names.adult()
                await courses.admit(
                    session,
                    crypto,
                    intake,
                    lrn.PupilIn(
                        given_name=given,
                        family_name=family,
                        date_of_birth=born,
                        sex=sex,
                        guardian_name=f"{names.adult()[0]} {kin_family}",
                        guardian_phone=f"+234803{5101000 + out.students:07d}",
                        guardian_relationship="other",
                        demo=True,
                    ),
                    service_person_id=serving,
                    mode="part_time" if serving else "full_time",
                )
                out.students += 1
    return out
