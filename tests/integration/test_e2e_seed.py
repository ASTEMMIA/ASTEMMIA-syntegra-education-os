"""Seed a dev database for the browser walk-throughs (web/e2e). Runs only when asked:

    SYNTEGRA_E2E_SEED_TO=/tmp/e2e.db uv run pytest tests/integration/test_e2e_seed.py

One Abia test world for both walk-throughs:

* classes (test_learners._setup): the national curriculum adopted, the 2026/2027 session, two
  teachers posted to TEST Central School Aba, Primary 4A and 4B, a head teacher and registrars;
* records (as test_records._setup): a records officer and a second one, a contractor's scanner,
  a class teacher (linked to Ada Okeke's staff record), the State Archives, the primary file plan,
  a pupil's personal file and the 2025 PTA minutes file.
"""

import os
import shutil
from datetime import date

import pytest
from sqlalchemy import update

from syntegra.iam.models import AppUser
from syntegra.records import api as rec
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import _person, as_

TARGET = os.environ.get("SYNTEGRA_E2E_SEED_TO")


@pytest.mark.skipif(not TARGET, reason="set SYNTEGRA_E2E_SEED_TO to seed a browser run")
async def test_seed_for_browser_run(sm, world, engine):
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.rec = await _user(s, a, "records@central.example", "REC", a.school)
        await _user(s, a, "records2@central.example", "REC", a.school)
        await _user(s, a, "admin@central.example", "IADM", a.school)
        teacher = await _user(s, a, "teacher@central.example", "TCH", a.school)
        await s.execute(
            update(AppUser).where(AppUser.id == teacher).values(person_id=a.t1.person_id)
        )
        await _user(s, a, "scanner@contractor.example", "CAPT", a.school)
        await _user(s, a, "other@contractor.example", "CAPT", a.school)
        await _user(s, a, "archives@abia.example", "ARCH", root)
        # The school's designated safeguarding lead (ADR-041).
        await _user(s, a, "dsl@central.example", "DSL", a.school)
        # Pastoral lead: wellbeing follow-up and interventions (ADR-042).
        await _user(s, a, "pastoral@central.example", "PAST", a.school)
        # The SENCO: the SEND register, support plans and adjustments (ADR-043).
        await _user(s, a, "senco@central.example", "SENCO", a.school)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        series = {x.code: x for x in await rec.adopt_plan(s, a.aba.id)}
        pupil = await _person(s, "Chidi", "Eze", born=date(2016, 5, 1), sex="M")
        await rec.open_file(
            s,
            series["LRN/2"].id,
            rec.FileIn(
                "Eze, Chidi Emmanuel",
                "Registry, cabinet 2",
                person_id=pupil,
                opened_on=date(2022, 9, 12),
            ),
        )
        await rec.open_file(
            s,
            series["GOV/2"].id,
            rec.FileIn("PTA and SBMC minutes 2025", "Head teacher's office", year=2025),
        )
    # Ada teaches Primary 4A Mathematics too, for the markbook walk-through (ADR-032).
    from syntegra.academic import api as acad

    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        maths = next(
            o.id for o in await acad.class_offerings(s, a.p4a.id) if o.subject.code == "MTH"
        )
        await acad.assign_teacher(s, maths, a.t1.id)
    # The State's curriculum authority, and a scheme of work for Primary 4 Mathematics in every
    # term, for the curriculum walk-through (ADR-037). Lesson registers then name a topic.
    from sqlalchemy import select

    from syntegra.academic import scheme
    from syntegra.academic.models import Offering

    async with sm() as s, s.begin(), as_(a, scope=root):
        cura = await _user(s, a, "curriculum@abia.example", "CURA", root)
    async with sm() as s, s.begin(), as_(a, cura, root):
        o = (await s.execute(select(Offering).where(Offering.id == maths))).scalar_one()
        entry = await scheme.entry_for_offering(s, o)
        assert entry is not None
        for term in (1, 2, 3):
            for week, title in (
                (1, "Whole numbers to 10,000"),
                (3, "Addition and subtraction"),
                (5, "Multiplication"),
                (7, "Fractions"),
                (9, "Measurement of length"),
                (11, "Money"),
            ):
                await scheme.add_topic(s, entry.id, term, week, f"{title} ({term})")
    # Two pupils in Primary 4A from the start of term, so registers for past days have them.
    from datetime import date as day

    from syntegra.learners import api as lrn
    from tests.integration.test_learners import pupil
    from tests.integration.test_staff import CRYPTO as crypto

    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        first = None
        for given, family, phone in (
            ("Uchenna", "Ibe", "08036660001"),
            ("Ngozi", "Amadi", "08036660002"),
        ):
            e = await lrn.register_direct(
                s,
                crypto,
                a.aba.id,
                pupil(given, family, guardian_name=f"Parent {family}", guardian_phone=phone),
                lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id, starts_on=day(2026, 9, 14)),
            )
            first = first or e.learner_id
        # Uchenna's parent has an account, for the fees walk-through (ADR-033).
        parent = (await lrn.get_learner(s, first)).guardians[0].person_id
        await lrn.give_guardian_account(s, first, parent, "parent.ibe@example.com", sign_in_url="x")
    # The bursar, and the school's published tuition (ADR-033).
    from syntegra.billing import api as bil

    async with sm() as s, s.begin(), as_(a, scope=root):
        await _user(s, a, "bursar@central.example", "FINO", a.school)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        tuition = await bil.create_rule(
            s, bil.RuleIn("TUITION", "Tuition", 2_500_000, day(2026, 9, 1))
        )
        await bil.publish_rule(s, tuition.id)
    # Primary 4A's other first-term subjects are marked and approved already, so once Ada's
    # Mathematics is approved in the walk-through the head can publish the report cards.
    from decimal import Decimal

    from syntegra.assessment import api as ass

    async with sm() as s, s.begin(), as_(a, scope=a.school):
        term1 = (await acad.get_session(s, a.s1.id)).parts[0]
        for o in await acad.class_offerings(s, a.p4a.id):
            if o.kind != "core" or o.subject.code == "MTH":
                continue
            sheet = await ass.get_sheet(s, o.id, term1.id)
            await ass.enter_scores(
                s,
                o.id,
                term1.id,
                [
                    ass.ScoreIn(ln.learner_id, part, Decimal(v))
                    for i, ln in enumerate(sheet.lines)
                    for part, v in (("CA1", 14 + i), ("CA2", 15), ("EXAM", 41 + 3 * i))
                ],
            )
            await ass.submit(s, o.id, term1.id)
            await ass.approve(s, o.id, term1.id)
    # Central School is NECO's centre for the common entrance (NCEE), with a Primary 6 class of
    # two pupils, one whose father has an account: the external examinations walk-through.
    from syntegra.institutions import bodies as eb

    async with sm() as s, s.begin(), as_(a):
        await eb.link_institution(
            s,
            a.aba.id,
            body_code="NECO",
            link_type="exam_centre",
            exam_code="NCEE",
            reference="2601001",
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        p6a = await acad.create_class(s, a.aba.id, acad.ClassIn(a.s1.id, "P6", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        first = None
        for given, family, phone in (
            ("Chiamaka", "Okafor", "08036660011"),
            ("Tobenna", "Nnaji", "08036660012"),
        ):
            e = await lrn.register_direct(
                s,
                crypto,
                a.aba.id,
                pupil(
                    given,
                    family,
                    born=day(2015, 2, 1),
                    guardian_name=f"Parent {family}",
                    guardian_phone=phone,
                ),
                lrn.EnrolIn(a.s1.id, "P6", class_id=p6a.id, starts_on=day(2026, 9, 14)),
            )
            first = first or e.learner_id
        parent = (await lrn.get_learner(s, first)).guardians[0].person_id
        await lrn.give_guardian_account(
            s, first, parent, "parent.okafor@example.com", sign_in_url="x"
        )
    # The learner portal (ADR-039): Nneka in SSS 1 Science at the secondary school, and its
    # registrar, who gives her a student account in the walk-through.
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        reg_sec = await _user(s, a, "registrar@secondary.example", "REG", a.sec.scope_node_id)
    async with sm() as s, s.begin(), as_(a, reg_sec, a.sec.scope_node_id):
        ss1 = await acad.create_class(s, a.sec.id, acad.ClassIn(a.s1.id, "SSS1", "Science"))
        nneka = await lrn.register_direct(
            s,
            crypto,
            a.sec.id,
            pupil("Nneka", "Agu", day(2011, 4, 4), sex="F", guardian_phone="08035550001"),
            lrn.EnrolIn(a.s1.id, "SSS1", class_id=ss1.id, starts_on=day(2026, 9, 14)),
        )
        offered = {o.subject.code: o.id for o in await acad.class_offerings(s, ss1.id)}
        await lrn.register_subjects(
            s, nneka.id, [offered[c] for c in ("BIO", "CHE", "PHY", "AGR", "DPR")]
        )
        # Behaviour and wellbeing (ADR-042): Ifeoma in JSS 1 checks in from her own account; the
        # secondary school's pastoral lead follows it up.
        ifeoma = await lrn.register_direct(
            s,
            crypto,
            a.sec.id,
            pupil("Ifeoma", "Obi", day(2013, 3, 3), sex="F", guardian_phone="08035550002"),
            lrn.EnrolIn(a.s1.id, "JSS1", starts_on=day(2026, 9, 14)),
        )
        await lrn.give_student_account(s, ifeoma.learner_id, "ifeoma@example.org", sign_in_url="x")
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        await _user(s, a, "pastoral@secondary.example", "PAST", a.sec.scope_node_id)
        # SEND open items (ADR-044): a SENCO at the secondary school, for Ifeoma's own view, and
        # the State SEND officer who decides statutory assessments.
        await _user(s, a, "senco@secondary.example", "SENCO", a.sec.scope_node_id)
        await _user(s, a, "send@abia.example", "SSEN", a.tenant.root_scope_node_id)
    # Infrastructure and inspections (ADR-040): the State's infrastructure officer, an inspector,
    # and broadband and solar at the central school with three hours of telemetry.
    from datetime import timedelta

    from syntegra.core.clock import today, utcnow
    from syntegra.infrastructure import api as infra

    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.infra = await _user(s, a, "infra@abia.example", "STA", root)
        await _user(s, a, "inspector@abia.example", "INSP", root)
    async with sm() as s, s.begin(), as_(a, a.infra, root):
        ten_days = today() - timedelta(days=10)
        await infra.install_link(s, a.aba.id, infra.LinkIn("fibre", 100, 4, ten_days))
        await infra.install_power(s, a.aba.id, infra.PowerIn(5000, 10000, 5000, ten_days))
    top = utcnow().replace(minute=0, second=0, microsecond=0)
    hours = [
        {
            "site": a.aba.institution_code,
            "hour": (top - timedelta(hours=n)).isoformat() + "Z",
            "link_up_minutes": 60,
            "latency_ms": 35,
            "solar_minutes": 60,
            "battery_soc_min": 90,
        }
        for n in (3, 2, 1)
    ]
    async with sm() as s, s.begin(), as_(a, None, root):
        assert (await infra.ingest(s, hours)).accepted == 3
    # Made-up pilot institutions with demonstration learners, for the monitoring walk-through.
    from syntegra.pilot import api as pilot
    from tests.integration.test_pilot import PILOT
    from tests.integration.test_staff import CRYPTO

    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=60)
    await engine.dispose()
    shutil.copy(str(engine.url.database), str(TARGET))
