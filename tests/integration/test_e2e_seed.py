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
from syntegra.records import billing as records_billing
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import _person, as_

TARGET = os.environ.get("SYNTEGRA_E2E_SEED_TO")

# (area, topic, level, question, options, key): the State's entrance examination item bank.
ENTRANCE_BANK = [
    ("mathematics", "fractions", "P5", "What is 3/4 of 24?", ["16", "18", "20", "21"], 1),
    ("mathematics", "percentages", "P6", "What is 15% of 200?", ["15", "20", "30", "45"], 2),
    (
        "mathematics",
        "roman_numerals",
        "P4",
        "Write 49 in Roman numerals.",
        ["XLIX", "IL", "XXXXIX", "LIX"],
        0,
    ),
    (
        "mathematics",
        "money",
        "P5",
        "Ada buys 3 pencils at ₦45 each. How much change from ₦200?",
        ["₦55", "₦65", "₦75", "₦135"],
        1,
    ),
    (
        "mathematics",
        "geometry",
        "P6",
        "How many degrees are there in a right angle?",
        ["45", "60", "180", "90"],
        3,
    ),
    (
        "english",
        "vocabulary",
        "P5",
        "Choose the word nearest in meaning to RAPID.",
        ["slow", "quick", "heavy", "late"],
        1,
    ),
    (
        "english",
        "grammar",
        "P6",
        "Choose the right word: The children ___ playing football.",
        ["is", "was", "are", "has"],
        2,
    ),
    (
        "english",
        "spelling",
        "P5",
        "Which word is spelt correctly?",
        ["recieve", "receive", "receeve", "riceive"],
        1,
    ),
    (
        "english",
        "punctuation",
        "P4",
        "Which sentence ends with the right mark?",
        ["Where is my bag.", "Where is my bag?", "Where is my bag,", "Where is my bag;"],
        1,
    ),
    (
        "english",
        "vocabulary",
        "P6",
        "Choose the word opposite in meaning to ANCIENT.",
        ["modern", "old", "broken", "famous"],
        0,
    ),
    (
        "basic_science",
        "living_things",
        "P4",
        "Which of these is a mammal?",
        ["Lizard", "Goat", "Frog", "Hen"],
        1,
    ),
    (
        "basic_science",
        "health",
        "P5",
        "Which disease is spread by the female Anopheles mosquito?",
        ["Cholera", "Typhoid", "Malaria", "Measles"],
        2,
    ),
    (
        "basic_science",
        "materials",
        "P5",
        "Which material lets electricity pass through it?",
        ["Rubber", "Wood", "Plastic", "Copper"],
        3,
    ),
    (
        "basic_science",
        "energy",
        "P6",
        "A solar panel turns sunlight into ___ energy.",
        ["electrical", "sound", "chemical", "wind"],
        0,
    ),
    (
        "basic_science",
        "technology",
        "P6",
        "Which of these is an input device of a computer?",
        ["Printer", "Monitor", "Keyboard", "Speaker"],
        2,
    ),
    (
        "social_studies",
        "national_values",
        "P4",
        "What colours are on the Nigerian flag?",
        ["Green and white", "Red and white", "Green and yellow", "Blue and white"],
        0,
    ),
    (
        "social_studies",
        "civic_education",
        "P6",
        "Who is the head of a State government in Nigeria?",
        ["The President", "The Governor", "The Senator", "The Chairman"],
        1,
    ),
    (
        "social_studies",
        "culture",
        "P5",
        "The New Yam Festival is celebrated mostly by which people?",
        ["Igbo", "Hausa", "Kanuri", "Tiv"],
        0,
    ),
    (
        "social_studies",
        "family",
        "P4",
        "Your father's sister is your ___.",
        ["niece", "cousin", "aunt", "grandmother"],
        2,
    ),
    (
        "social_studies",
        "environment",
        "P5",
        "Which of these helps to stop soil erosion?",
        ["Bush burning", "Planting trees", "Sand mining", "Cutting grass"],
        1,
    ),
    (
        "quantitative",
        "sequences",
        "P6",
        "What comes next? 2, 5, 11, 23, ___",
        ["35", "44", "47", "46"],
        2,
    ),
    (
        "quantitative",
        "sequences",
        "P5",
        "What comes next? 81, 27, 9, 3, ___",
        ["1", "0", "2", "6"],
        0,
    ),
    (
        "quantitative",
        "coded_arithmetic",
        "P6",
        "If 3 ★ 4 = 19 and 2 ★ 5 = 15, what is 4 ★ 3?",
        ["16", "19", "21", "25"],
        1,
    ),
    ("quantitative", "analogies", "P5", "4 is to 16 as 6 is to ___", ["12", "24", "30", "36"], 3),
    (
        "quantitative",
        "puzzles",
        "P6",
        "Half of a number is 7 more than 5. What is the number?",
        ["12", "17", "24", "26"],
        2,
    ),
    (
        "verbal",
        "analogies",
        "P5",
        "Bird is to nest as bee is to ___",
        ["hive", "honey", "flower", "sting"],
        0,
    ),
    (
        "verbal",
        "odd_one_out",
        "P4",
        "Which is the odd one out?",
        ["Mango", "Orange", "Cassava", "Pawpaw"],
        2,
    ),
    (
        "verbal",
        "word_relations",
        "P6",
        "Doctor is to hospital as teacher is to ___",
        ["pupil", "school", "chalk", "lesson"],
        1,
    ),
    (
        "verbal",
        "odd_one_out",
        "P5",
        "Which is the odd one out?",
        ["Lagos", "Kano", "Ghana", "Enugu"],
        2,
    ),
    (
        "verbal",
        "analogies",
        "P6",
        "Hot is to cold as tall is to ___",
        ["long", "short", "big", "high"],
        1,
    ),
]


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
        a.archives_user = await _user(s, a, "archives@abia.example", "ARCH", root)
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
    # A scanning contract let by the State, for the billing walk-through (ADR-053).
    async with sm() as s, s.begin(), as_(a, a.archives_user, root):
        await records_billing.create_contract(
            s,
            records_billing.ContractIn(
                "DEMO/ABIA/DIG/2026/01",
                "Demonstration Imaging Services",
                2_500,
                10_000,
                date(2026, 1, 1),
                demo=True,
            ),
        )
    # Ada teaches Primary 4A Mathematics too, for the markbook walk-through (ADR-032).
    from syntegra.academic import api as acad

    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        maths = next(
            o.id for o in await acad.class_offerings(s, a.p4a.id) if o.subject.code == "MTH"
        )
        await acad.assign_teacher(s, maths, a.t1.id, starts_on=date(2026, 9, 14))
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
    # The learning system and lectures (ADR-048, ADR-050): Mrs Uju Eze teaches SSS 1 Science
    # Mathematics at the secondary school; Kene Obi in the class has a student account and his
    # father a parent's; the head assigns her the subject.
    from tests.integration.test_staff import _teacher

    async with sm() as s, s.begin(), as_(a, a.hro):
        uju = await _teacher(s, a, "Uju", "Eze", school=a.sec)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        uju_u = await _user(s, a, "uju@secondary.example", "TCH", a.sec.scope_node_id)
        head_sec = await _user(s, a, "head@secondary.example", "HEAD", a.sec.scope_node_id)
        await s.execute(update(AppUser).where(AppUser.id == uju_u).values(person_id=uju.person_id))
    async with sm() as s, s.begin(), as_(a, reg_sec, a.sec.scope_node_id):
        kene = (
            await lrn.register_direct(
                s,
                crypto,
                a.sec.id,
                pupil("Kene", "Obi", day(2011, 7, 7), guardian_phone="08035550003"),
                lrn.EnrolIn(a.s1.id, "SSS1", class_id=ss1.id, starts_on=day(2026, 9, 14)),
            )
        ).learner_id
        await lrn.give_student_account(s, kene, "kene@example.org", sign_in_url="x")
        dad = (await lrn.get_learner(s, kene)).guardians[0].person_id
        await lrn.give_guardian_account(s, kene, dad, "parent.obi@example.com", sign_in_url="x")
    async with sm() as s, s.begin(), as_(a, head_sec, a.sec.scope_node_id):
        await acad.assign_teacher(s, offered["MTH"], uju.id, starts_on=day(2026, 9, 14))
    # Infrastructure and inspections (ADR-040): the State's infrastructure officer, an inspector,
    # and broadband and solar at the central school with three hours of telemetry.
    from datetime import timedelta

    from syntegra.core.clock import today, utcnow
    from syntegra.infrastructure import api as infra

    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.infra = await _user(s, a, "infra@abia.example", "STA", root)
        await _user(s, a, "inspector@abia.example", "INSP", root)
        # Building repairs (ADR-056): the works department over the State's schools.
        await _user(s, a, "works@abia.example", "WRK", root)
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
    # Entrance examinations (ADR-045): a second State officer to approve the placement, and the
    # State's item bank, five Primary 4-6 questions for each section of Papers I and II.
    from syntegra.entrance import api as ent

    async with sm() as s, s.begin(), as_(a, scope=root):
        await _user(s, a, "placement@abia.example", "STA", root)
    async with sm() as s, s.begin(), as_(a, a.infra, root):
        for area, topic, level, stem, options, key in ENTRANCE_BANK:
            await ent.add_item(s, ent.ItemIn(area, topic, level, stem, options, key))
    # Certificate 360 (ADR-047): two officers of the State's certificate authority, the Primary
    # School Leaving Certificate, and Primary 6B, whose report cards for the whole session are
    # published: Adaeze meets the rules; Emeka's attendance does not.
    from syntegra.assessment.models import ReportCard
    from syntegra.certificates import api as certs

    async with sm() as s, s.begin(), as_(a, scope=root):
        cert1 = await _user(s, a, "certificates@abia.example", "CERT", root)
        await _user(s, a, "certificates2@abia.example", "CERT", root)
    async with sm() as s, s.begin(), as_(a, cert1, root):
        await certs.create_qualification(
            s,
            certs.QualificationIn(
                "PSLC",
                "Primary School Leaving Certificate",
                "certificate",
                "P6",
                "Awarded by the State at the end of Primary 6 to pupils who meet its rules.",
            ),
        )
    # Certificate reissue for past students (ADR-058): the State's fee and statutory bodies.
    from syntegra.certificates import reissue
    from syntegra.governance import api as governance

    async with sm() as s, s.begin(), as_(a, cert1, root):
        await governance.set_config(
            s, scope_node_id=root, key=reissue.FEE_SETTING, value={"amount_minor": 500000}
        )
        await governance.set_config(
            s, scope_node_id=root, key=reissue.NOTICE_SETTING,
            value={"emails": ["exams@education.ab.example", "registry@asubeb.example"]},
        )  # fmt: skip
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        p6b = await acad.create_class(s, a.aba.id, acad.ClassIn(a.s1.id, "P6", "B"))
        terms = [t.id for t in (await acad.get_session(s, a.s1.id)).parts]
        sixes = []
        for given, family, phone in (
            ("Adaeze", "Eze", "08036660021"),
            ("Emeka", "Nwosu", "08036660022"),
        ):
            e = await lrn.register_direct(
                s,
                crypto,
                a.aba.id,
                pupil(
                    given,
                    family,
                    born=day(2015, 5, 1),
                    guardian_name=f"Parent {family}",
                    guardian_phone=phone,
                ),
                lrn.EnrolIn(a.s1.id, "P6", class_id=p6b.id, starts_on=day(2026, 9, 14)),
            )
            sixes.append(e.learner_id)
        parent = (await lrn.get_learner(s, sixes[0])).guardians[0].person_id
        await lrn.give_guardian_account(
            s, sixes[0], parent, "parent.eze@example.com", sign_in_url="x"
        )
    async with sm() as s, s.begin(), as_(a, scope=a.school):
        for learner, present in zip(sixes, (58, 31), strict=True):
            for n, term in enumerate(terms):
                totals = (74, 68, 59, 63, 57, 52)
                s.add(
                    ReportCard(
                        learner_id=learner,
                        institution_id=a.aba.id,
                        class_group_id=p6b.id,
                        term_id=term,
                        content={
                            "subjects": [
                                {"subject": c, "code": c, "total": str(t), "grade": "C"}
                                for c, t in zip(
                                    ("ENG", "MTH", "BST", "NVE", "CCA", "PVS"), totals, strict=True
                                )
                            ],
                            "summary": {"subjects": 6, "average": "62.2", "position": 1},
                            "attendance": {
                                "opened": 60,
                                "present": present,
                                "late": 0,
                                "absent": 60 - present,
                            },
                            "session": "2026/2027",
                            "term": {"name": ("First term", "Second term", "Third term")[n]},
                        },
                        content_sha256="0" * 64,
                        scope_node_id=a.school,
                    )
                )
        await s.flush()
    # Made-up pilot institutions with demonstration learners, for the monitoring walk-through.
    from syntegra.pilot import api as pilot
    from tests.integration.test_pilot import PILOT
    from tests.integration.test_staff import CRYPTO

    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=60)
        # Demonstration admissions at the first pilot school, with its head (ADR-063).
        from sqlalchemy import select

        from syntegra.learners import pipeline_demo
        from syntegra.learners.models import Enrolment

        demo_school = pilots[0]
        with as_(a, scope=a.tenant.root_scope_node_id):
            await _user(s, a, "admissions@demo.example", "HEAD", demo_school.scope_node_id)
        with as_(a, scope=demo_school.scope_node_id):
            demo_session = (
                await s.execute(
                    select(Enrolment.session_id)
                    .where(Enrolment.institution_id == demo_school.id)
                    .limit(1)
                )
            ).scalar_one()
            from syntegra.platform.blobstore import build_blob_store
            from syntegra.platform.settings import get_settings

            # The applicants' placeholder photos go where the e2e server reads documents.
            await pipeline_demo.load_demo(
                s,
                demo_school.id,
                demo_session,
                enquiries=80,
                crypto=CRYPTO,
                blobs=build_blob_store(get_settings()),
            )
        # Twenty school days of demonstration registers there, then attendance, complete:
        # codes, lateness, an early leaver, a fixture, follow-ups, interventions (ADR-064).
        await pilot.load_activity(s, a.tenant.id, [demo_school], days=20)
        from syntegra.attendance import smis_demo

        with as_(a, scope=demo_school.scope_node_id):
            await smis_demo.load_demo(s, demo_school.id)
        # Demonstration private providers and schools (ADR-054), for the providers portal and
        # the dashboard's government / private view.
        from syntegra.pilot import providers_demo

        await providers_demo.load_demo_providers(s, CRYPTO, a.tenant.id, learners_per_school=15)
    # The Nigerian Army as a service tenant, for the Army education walk-through (ADR-049).
    from syntegra.defence import api as defence
    from syntegra.defence import operations as ops
    from syntegra.governance import api as governance
    from syntegra.governance.structure import load_structure

    async with sm() as s, s.begin():
        army, bodies, _ = await governance.apply_structure(
            s,
            load_structure("ng-army"),
            platform_scope_id=world.global_root,
            residency_region="af-south-1",
        )
        await defence.load_estate(s, army.id, bodies)
        # The Depot school staffed, enrolled and running; the Army's officers (ADR-049).
        await ops.load_operations(s, CRYPTO, army.id, bodies, activity_days=5)
        # Four more Army schools with their first-term examinations, for the dashboard.
        await ops.load_demo_schools(s, CRYPTO, army.id, bodies, activity_days=5)
        # Wards of personnel, concessions, a posting, NAEC courses and NACOE (ADR-051).
        from syntegra.defence import people_demo

        await people_demo.load_people(s, CRYPTO, army.id, bodies)

        # The nightly curriculum compliance snapshot of the Army, for its dashboard (ADR-052).
        from syntegra.attendance import api as attendance
        from syntegra.compliance import api as compliance

        await compliance.scheduled(s, army.id, attendance.local_now().date())
    await engine.dispose()
    shutil.copy(str(engine.url.database), str(TARGET))
