"""Entrance examinations, Primary to JSS 1 (ADR-045): the State placement examination and a
school's own test, the item bank, registration and slips, the CBT kiosk, OMR sheets, marking,
results, item analysis and the allocation of places."""

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.entrance import api as ent
from syntegra.entrance.models import Item, Section
from syntegra.learners import api as lrn
from syntegra.learners.models import AdmissionApplication
from tests.integration.test_attendance_exams import _class
from tests.integration.test_inclusion import BYPASS, _inbox
from tests.integration.test_learners import _user
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import as_

NOW = datetime(2026, 11, 23, 9, 0)
DAY = NOW.date()
CORE = ("mathematics", "english", "basic_science", "social_studies", "quantitative", "verbal")
TOPIC = {
    "mathematics": "fractions",
    "english": "grammar",
    "basic_science": "energy",
    "social_studies": "national_values",
    "quantitative": "sequences",
    "verbal": "analogies",
    "composition": "narrative",
    "maths_workings": "money",
}


class Clock:
    now = NOW


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(ent, "utcnow", lambda: c.now)
    monkeypatch.setattr(ent, "today", lambda: c.now.date())
    return c


def exam_in(kind="state_placement", **kw):
    return ent.ExamIn(
        kind=kind,
        name=kw.pop("name", "Abia State Placement Examination 2027"),
        year=kw.pop("year", 2027),
        session_id=kw.pop("session_id"),
        registration_opens=kw.pop("registration_opens", DAY - timedelta(days=10)),
        registration_closes=kw.pop("registration_closes", DAY + timedelta(days=10)),
        exam_on=kw.pop("exam_on", DAY + timedelta(days=20)),
        age_on=kw.pop("age_on", date(2027, 9, 1)),
        **kw,
    )


def item_in(area, n=0, **kw):
    if area in ent.THEORY_AREAS:
        return ent.ItemIn(area, TOPIC[area], "P6", f"Write about question {n}", max_marks=10)
    return ent.ItemIn(
        area,
        kw.pop("topic", TOPIC[area]),
        kw.pop("level", "P6"),
        kw.pop("stem", f"{area} question {n}: which is right?"),
        kw.pop("options", [f"Right {n}", f"Wrong {n}a", f"Wrong {n}b", f"Wrong {n}c"]),
        kw.pop("answer_key", 0),
        **kw,
    )


def pupil(n, **kw):
    return ent.CandidateIn(
        given_name=kw.pop("given_name", f"Pupil{n}"),
        family_name=kw.pop("family_name", "Okafor"),
        date_of_birth=kw.pop("date_of_birth", date(2016, 3, 1)),
        sex=kw.pop("sex", "F" if n % 2 else "M"),
        year_code=kw.pop("year_code", "P6"),
        primary_school=kw.pop("primary_school", "TEST Central School Aba"),
        state_of_origin=kw.pop("state_of_origin", "Abia"),
        lga=kw.pop("lga", "Aba North"),
        guardian_name=kw.pop("guardian_name", "Ngozi Okafor"),
        guardian_phone=kw.pop("guardian_phone", "0803 123 4567"),
        guardian_relationship=kw.pop("guardian_relationship", "mother"),
        documents=kw.pop("documents", ("birth_certificate", "ca_records")),
        **kw,
    )


async def _world(sm, world):
    """Primary 4A at Aba (whose pupils stand in for Primary 6 here), the State officer, a second
    State officer to approve, a teacher at Aba, the registrar and head at the secondary school,
    and Chidi's mother with an account."""
    a = await _class(sm, world)
    a.root = a.tenant.root_scope_node_id
    a.sec_scope = a.sec.scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=a.root):
        a.sta2 = await _user(s, a, "placement@abia.example", "STA", a.root)
        a.reg_sec = await _user(s, a, "registrar@secondary.example", "REG", a.sec_scope)
        a.head_sec = await _user(s, a, "head@secondary.example", "HEAD", a.sec_scope)
        a.tch_sec = await _user(s, a, "teacher@secondary.example", "TCH", a.sec_scope)
    a.mother = await _mother_account(sm, a, a.kids[0], "ngozi@example.org")
    return a


async def _bank(sm, a, user, scope, areas=CORE, per=5):
    ids = {}
    async with sm() as s, s.begin(), as_(a, user, scope):
        for area in areas:
            ids[area] = [(await ent.add_item(s, item_in(area, n))).id for n in range(per)]
    return ids


async def _state_exam(sm, a, **kw):
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        v = await ent.create_exam(s, exam_in(session_id=a.s1.id, **kw))
    bank = await _bank(sm, a, a.sta, a.root)
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        for area, ids in bank.items():
            await ent.update_section(s, v.id, area, items=ids)
        await ent.set_places(s, v.id, a.umu.id, 2)
        await ent.set_places(s, v.id, a.sec.id, 2)
        v = await ent.advance(s, v.id, "open")
    return v, bank


async def _register(sm, a, exam_id, n, **kw):
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        return await ent.register(s, exam_id, pupil(n, **kw))


async def _answer_all(sm, a, token, section, right):
    """Answer every item of a section on the kiosk: the first ``right`` in the section's own
    order correctly, whatever order this candidate was shown them in."""
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        paper = await ent.open_section(s, token, section)
        sec = (
            await s.execute(
                select(Section).where(Section.id == section).execution_options(**BYPASS)
            )
        ).scalar_one()
        order = [str(x) for x in sec.items]
        for it in paper.items:
            n = order.index(str(it.id))
            item = (
                await s.execute(select(Item).where(Item.id == it.id).execution_options(**BYPASS))
            ).scalar_one()
            good = it.options.index(item.options[item.answer_key])
            choice = good if n < right else (good + 1) % len(it.options)
            paper = await ent.save_answer(s, token, section, it.id, choice=choice)
        return await ent.hand_in(s, token, section)


async def _start(sm, a, number, pin):
    async with sm() as s, s.begin():
        return await ent.kiosk_start(s, tenant_code="NG-AB", number=number, pin=pin)


# --------------------------------------------------------------------------- rules


def test_allocation_quotas():
    x, y = uuid.uuid4(), uuid.uuid4()
    c = [uuid.uuid4() for _ in range(8)]
    places = {x: (4, "aba north"), y: (2, "umuahia north")}
    ranked = [
        (c[0], [x], "Abia", "aba north"),
        (c[1], [x], "Abia", "aba north"),
        (c[2], [x], "Abia", "aba north"),
        (c[3], [x, y], "Imo", "umuahia north"),
        (c[4], [x], "Imo", "aba north"),
        (c[5], [y], "Lagos", "aba north"),
        (c[6], [y], "Abia", "umuahia north"),
        (c[7], [x], "Enugu", "ikeja"),
    ]
    # x: 4 places = 2 merit, 1 state, 1 catchment; y: 2 = 1 merit, 0 state, 1 catchment.
    got = ent.allocate(ranked, places, (50, 25, 25))
    assert got == {
        c[0]: (x, "merit"),
        c[1]: (x, "merit"),
        c[3]: (y, "merit"),  # x's merit places are gone; y is the next choice
        c[2]: (x, "state"),  # Abia's best, then Enugu's turn: no place left
        c[6]: (y, "catchment"),
        c[4]: (x, "catchment"),
    }
    # Places nobody fills under a share go back to merit.
    got = ent.allocate(ranked[:3], {x: (3, "elsewhere")}, (0, 0, 100))
    assert set(got.values()) == {(x, "merit")}
    assert ent.allocate([], places, (100, 0, 0)) == {}


def test_eligibility_and_scores():
    class E:
        allow_primary5, min_age, age_on = False, 10, date(2027, 9, 1)

    e = E()
    assert ent.eligibility(e, pupil(1)) == []
    reasons = ent.eligibility(
        e, pupil(1, year_code="P5", date_of_birth=date(2018, 1, 1), documents=())
    )
    assert reasons == [
        "only Primary 6 pupils may sit",
        "the pupil must be 10 or older on 01 September 2027",
        "see a birth certificate or a sworn declaration of age",
        "see the Primary 5 and 6 continuous assessment records",
    ]
    e.allow_primary5 = True
    assert ent.eligibility(e, pupil(1, year_code="P4")) == [
        "only Primary 6 pupils and advanced Primary 5 pupils may sit"
    ]
    assert not ent.eligibility(
        e, pupil(1, year_code="P5", documents=("age_declaration", "ca_records"))
    )
    # Where primary ends at Primary 5 (Army and Command Schools, ADR-049), Primary 5 pupils sit.
    assert ent.eligibility(e, pupil(1, year_code="P5"), "P5") == []
    assert ent.eligibility(e, pupil(1, year_code="P6", documents=("age_declaration",)), "P5") == [
        "only Primary 5 pupils may sit",
        "see the Primary 4 and 5 continuous assessment records",
    ]
    assert ent._age(date(2016, 9, 2), date(2027, 9, 1)) == 10
    assert ent._flags(0.1, 0.1, [1, 0, 3, 4], 0) == [
        "too hard",
        "does not discriminate",
        "a distractor nobody chose",
    ]
    assert ent._flags(0.95, None, [9, 1, 1, 1], 0) == ["too easy"]
    assert set(ent.SYLLABUS) == set(ent.AREA_NAMES) == set(ent.WEIGHTS)
    assert ent.PAPER["verbal"] == 2 and ent.PAPER["english"] == 1


# --------------------------------------------------------------------------- the State


async def test_state_placement_setup(sm, world, clock):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        for kw, err in (
            ({"kind": "jamb"}, "the kind is one of"),
            ({"kind": "school_entrance"}, "a school sets"),
            ({"year": 1999}, "the year"),
            ({"exam_on": DAY - timedelta(days=30)}, "registration opens"),
            ({"min_age": 7}, "minimum age"),
            ({"cut_off": 101}, "cut-off"),
            ({"shares": (50, 50, 50)}, "add up to 100"),
            ({"name": "Exam"}, "the name"),
        ):
            args = {"session_id": a.s1.id} | kw
            with pytest.raises(ValidationFailed, match=err):
                await ent.create_exam(s, exam_in(**args))
        v = await ent.create_exam(s, exam_in(session_id=a.s1.id, venue="Aba Township Stadium"))
        assert (v.status, v.provider, v.kind_name, v.shares) == (
            "draft",
            "The State",
            "State placement examination",
            {"merit": 60, "state": 0, "catchment": 40},
        )
        assert [(x.paper, x.area, x.minutes, x.weight) for x in v.sections] == [
            (1, "mathematics", 60, 3),
            (1, "english", 60, 3),
            (1, "basic_science", 60, 1),
            (1, "social_studies", 60, 1),
            (2, "quantitative", 45, 2),
            (2, "verbal", 45, 2),
        ]
        assert v.can_manage and v.can_approve and not v.can_register
        with pytest.raises(Conflict, match="already a State placement"):
            await ent.create_exam(s, exam_in(session_id=a.s1.id))
        with pytest.raises(ValidationFailed, match="a school sets"):
            await ent.create_exam(s, exam_in("ncee", session_id=a.s1.id), institution_id=a.sec.id)
        # The item bank: the Primary 4-6 syllabus, 4-5 options and a key.
        for kw, err in (
            ({"area": "art"}, "the area is one of"),
            ({"topic": "calculus"}, "the topic is one of"),
            ({"level": "P3"}, "the level"),
            ({"stem": "Hm"}, "the question"),
            ({"options": ["a", "b", "c"]}, "4 or 5 options"),
            ({"options": ["a", "A", "b", "c"]}, "all different"),
            ({"answer_key": 4}, "give the key"),
        ):
            data = item_in("mathematics", 1)
            fields = {f: getattr(data, f) for f in data.__dataclass_fields__} | kw
            with pytest.raises(ValidationFailed, match=err):
                await ent.add_item(s, ent.ItemIn(**fields))
        with pytest.raises(ValidationFailed, match="no options or key"):
            await ent.add_item(
                s, ent.ItemIn("composition", "narrative", "P6", "Write a story", ["a"], 0)
            )
        with pytest.raises(ValidationFailed, match="2-50 marks"):
            await ent.add_item(s, ent.ItemIn("composition", "narrative", "P6", "Write a story"))
        first = await ent.add_item(s, item_in("mathematics", 99))
        fixed = await ent.update_item(
            s, first.id, item_in("mathematics", 99, stem="What is a half of ten?")
        )
        assert (fixed.stem, fixed.locked) == ("What is a half of ten?", False)
        with pytest.raises(ValidationFailed, match="keeps its area"):
            await ent.update_item(s, first.id, item_in("english", 1))
        assert (await ent.retire_item(s, first.id)).status == "retired"
        assert await ent.items(s, area="mathematics") == []
        with pytest.raises(NotFound):
            await ent.retire_item(s, uuid.uuid4())
    for user, scope in ((a.reg, a.school), (a.head, a.school)):
        async with sm() as s, s.begin(), as_(a, user, scope):
            with pytest.raises(Forbidden):
                await ent.create_exam(s, exam_in("ncee", session_id=a.s1.id))
            with pytest.raises(NotFound):
                await ent.get_exam(s, v.id)
            assert await ent.exams(s) == []  # a draft of the State's is not shown
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        ncee = await ent.create_exam(
            s, exam_in("ncee", name="National Common Entrance 2027", session_id=a.s1.id)
        )
        assert ncee.shares == {"merit": 45, "state": 35, "catchment": 20}
        for area in CORE[:-1]:
            await ent.update_section(s, ncee.id, area, remove=True)
        with pytest.raises(Conflict, match="keeps at least one"):
            await ent.update_section(s, ncee.id, "verbal", remove=True)
        with pytest.raises(NotFound):
            await ent.get_exam(s, uuid.uuid4())
    async with sm() as s, s.begin(), as_(a, scope=a.root):  # no signed-in user
        with pytest.raises(NotFound):
            await ent.get_exam(s, ncee.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(NotFound):
            await ent.register(s, ncee.id, pupil(1))
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Forbidden):
            await ent.add_item(s, item_in("english"))

    bank = await _bank(sm, a, a.sta, a.root)
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        assert len(await ent.items(s)) == 30
        with pytest.raises(Conflict, match="needs 5 or more"):
            await ent.advance(s, v.id, "open")
        for area, kw, err in (
            ("art", {}, "the area is one of"),
            ("composition", {}, "only a school's own"),
            ("english", {"minutes": 30}, "45-60 minutes"),
            ("english", {"weight": 9}, "the weight is 1-5"),
            ("english", {"items": [uuid.uuid4()]}, "ready English Language item"),
            ("english", {"items": bank["mathematics"]}, "ready English Language item"),
            ("english", {"items": [uuid.uuid4() for _ in range(101)]}, "at most 100"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await ent.update_section(s, v.id, area, **kw)
        for area, ids in bank.items():
            v = await ent.update_section(s, v.id, area, items=ids + ids[:1], minutes=50)
        v = await ent.update_section(s, v.id, "english", weight=4)
        assert {x.area: (x.items, x.minutes, x.weight) for x in v.sections}["english"] == (
            5,
            50,
            4,
        )
        v = await ent.update_section(s, v.id, "social_studies", remove=True)
        v = await ent.update_section(s, v.id, "social_studies", items=bank["social_studies"])
        assert len(v.sections) == 6
        await ent.update_section(s, v.id, "verbal", remove=True)
        with pytest.raises(NotFound, match="no such section"):
            await ent.update_section(s, v.id, "verbal", remove=True)
        v = await ent.update_section(s, v.id, "verbal", items=bank["verbal"])
        with pytest.raises(Conflict, match="which schools offer places"):
            await ent.advance(s, v.id, "open")
        for inst, n, err in (
            (a.aba.id, 2, "no junior secondary"),
            (uuid.uuid4(), 2, "institution not found"),
            (a.umu.id, 2001, "places are 0-2000"),
        ):
            with pytest.raises((ValidationFailed, NotFound), match=err):
                await ent.set_places(s, v.id, inst, n)
        await ent.set_places(s, v.id, a.umu.id, 5)
        v = await ent.set_places(s, v.id, a.umu.id, 2)
        v = await ent.set_places(s, v.id, a.sec.id, 9)
        v = await ent.set_places(s, v.id, a.sec.id, 0)
        v = await ent.set_places(s, v.id, a.sec.id, 0)  # already none
        assert [(p.school, p.lga, p.places) for p in v.places] == [
            ("TEST Township School Umuahia", "Umuahia North", 2)
        ]
        with pytest.raises(ValidationFailed, match="the action is"):
            await ent.advance(s, v.id, "close")
        v = await ent.advance(s, v.id, "open")
        assert v.status == "open"
        with pytest.raises(Conflict, match="cannot change"):
            await ent.update_item(s, bank["english"][0], item_in("english", 7))
        with pytest.raises(Conflict, match="the examination is open"):
            await ent.update_section(s, v.id, "english", weight=1)
        for action in ("open", "end", "publish"):
            with pytest.raises(Conflict, match="the examination is open"):
                await ent.advance(s, v.id, action)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        [seen] = await ent.exams(s)
        assert (seen.id, seen.can_manage, seen.can_register) == (v.id, False, True)
        assert (await ent.get_exam(s, v.id)).candidates == 0


async def test_registration_cbt_results_and_places(sm, world, clock):
    a = await _world(sm, world)
    v, bank = await _state_exam(sm, a)
    chidi = a.kids[0]
    # Registration: eligibility, documents, choices, the window.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        for kw, err in (
            ({"year_code": "P5"}, "not eligible: only Primary 6"),
            ({"documents": ("birth_certificate", "passport")}, "documents are among"),
            ({"state_of_origin": "Wakanda"}, "state of origin"),
            ({"lga": " "}, "local government area"),
            ({"choices": [a.umu.id, a.sec.id, a.aba.id, a.poly.id]}, "choose 1-3"),
            ({"choices": [a.aba.id]}, "each choice is a school offering"),
            ({"guardian_name": "Ngozi"}, "first name and surname"),
            ({"learner_id": uuid.uuid4(), "choices": [a.umu.id]}, "learner not found"),
        ):
            with pytest.raises((ValidationFailed, NotFound), match=err):
                await ent.register(s, v.id, pupil(1, **kw))
        with pytest.raises(ValidationFailed, match="choose 1-3"):
            await ent.register(s, v.id, pupil(1))  # the State's examination needs choices
    async with sm() as s, s.begin(), as_(a, a.tch_sec, a.sec_scope):
        with pytest.raises(Forbidden, match="only registrars"):
            await ent.candidates(s, v.id)
    async with sm() as s, s.begin(), as_(a, a.tch_sec, a.sec_scope):
        with pytest.raises(Forbidden, match="only registrars"):
            await ent.register(s, v.id, pupil(1, choices=[a.umu.id]))
    # Six pupils from Aba: Chidi (a learner), and five others.
    origins = ["Abia", "Abia", "Imo", "Abia", "Enugu", "Abia"]
    lgas = ["Umuahia North", "Aba North", "Aba North", "Umuahia North", "Aba North", "Aba North"]
    regs = []
    for n in range(6):
        regs.append(
            await _register(
                sm,
                a,
                v.id,
                n,
                choices=[a.umu.id],
                state_of_origin=origins[n],
                lga=lgas[n],
                learner_id=chidi if n == 0 else None,
            )
        )
    assert [r.number for r in regs] == [f"PLC2700{i:03d}" for i in range(1, 7)]
    assert (
        regs[0].pin
        and len(regs[0].pin) == 6
        and regs[0].choices == ["TEST Township School Umuahia"]
    )
    with pytest.raises(Conflict, match="already registered"):
        await _register(sm, a, v.id, 9, choices=[a.umu.id], learner_id=chidi)
    clock.now = NOW + timedelta(days=11)
    with pytest.raises(Conflict, match="registration is open"):
        await _register(sm, a, v.id, 9, choices=[a.umu.id])
    clock.now = NOW
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        mine = await ent.candidates(s, v.id)
        assert len(mine) == 6 and mine[0].pin is None
        gone = await ent.withdraw(s, regs[5].id)
        assert gone.status == "withdrawn"
        with pytest.raises(NotFound):
            await ent.withdraw(s, uuid.uuid4())
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Forbidden, match="only registrars and the examination"):
            await ent.withdraw(s, regs[4].id)
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        assert await ent.candidates(s, v.id) == []  # another school's registrar sees none
        with pytest.raises(NotFound):
            await ent.reissue_pin(s, regs[0].id)
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        assert len(await ent.candidates(s, v.id)) == 6
        assert (await ent.get_exam(s, v.id)).candidates == 5

    # Before the sitting the kiosk turns candidates away.
    with pytest.raises(Conflict, match="not being sat now"):
        await _start(sm, a, regs[0].number, regs[0].pin)
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        v = await ent.advance(s, v.id, "start")
        with pytest.raises(Conflict, match="the examination is sitting"):
            await ent.withdraw(s, regs[4].id)
    # Wrong PINs count, and five lock the sign-in until the PIN is reissued.
    for _ in range(5):
        got = await _start(sm, a, regs[1].number, "000000")
        assert isinstance(got, Forbidden)
    got = await _start(sm, a, regs[1].number, regs[1].pin)
    assert isinstance(got, Forbidden) and "locked" in str(got)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        assert [c.locked for c in await ent.candidates(s, v.id)][1]
        slip = await ent.reissue_pin(s, regs[1].id)
        assert (slip.number, slip.name, slip.exam_on) == (
            regs[1].number,
            "Pupil1 Okafor",
            DAY + timedelta(days=20),
        )
        assert slip.sections[0] == "Paper I: Mathematics, 60 minutes"
        assert slip.sections[-1] == "Paper II: Verbal Reasoning, 45 minutes"
    for number, pin in (
        ("PLC2799999", "123456"),
        (regs[5].number, regs[5].pin),  # withdrawn
    ):
        assert isinstance(await _start(sm, a, number, pin), Forbidden)
    async with sm() as s, s.begin():
        with pytest.raises(Forbidden):
            await ent.kiosk_start(s, tenant_code="NG-XX", number="x", pin="1")

    # Chidi sits every section on the CBT, his own order of items and options.
    start = await _start(sm, a, regs[0].number, regs[0].pin)
    assert (start.name, start.number, [x.state for x in start.sections]) == (
        "Pupil0 Okafor",
        "PLC2700001",
        ["not_started"] * 6,
    )
    maths, english = start.sections[0].id, start.sections[1].id
    for sec in start.sections:
        await _answer_all(sm, a, start.token, sec.id, right=4)
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        done = await ent.hand_in(s, start.token, maths)
        assert (done.submitted, done.auto_submitted, done.answered, done.items) == (
            True,
            False,
            5,
            [],
        )
        with pytest.raises(Conflict, match="time is up"):
            await ent.save_answer(s, start.token, maths, bank["mathematics"][0], choice=0)
        with pytest.raises(NotFound, match="section not found"):
            await ent.open_section(s, start.token, uuid.uuid4())
        with pytest.raises(Forbidden, match="sign in again"):
            await ent.open_section(s, "not-a-token-at-all-really", maths)
    again = await _start(sm, a, regs[0].number, regs[0].pin)
    assert {x.state for x in again.sections} == {"submitted"}
    # The order is the candidate's own, and the same each time it is opened.
    pin1 = (await _start(sm, a, regs[1].number, slip.pin)).token
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        p1 = await ent.open_section(s, pin1, english)
        p1b = await ent.open_section(s, pin1, english)
        assert [i.id for i in p1.items] == [i.id for i in p1b.items]
        assert sorted(str(i.id) for i in p1.items) == sorted(str(i) for i in bank["english"])
        assert (p1.minutes, p1.seconds_left, p1.answered) == (60, 3600, 0)
        it = p1.items[0]
        for kw, err in (
            ({"choice": 9}, "choose one of the options"),
            ({"text": "B"}, "choose an option"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await ent.save_answer(s, pin1, english, it.id, **kw)
        with pytest.raises(NotFound, match="item not found"):
            await ent.save_answer(s, pin1, english, bank["mathematics"][0], choice=0)
        with pytest.raises(Conflict, match="start the section first"):
            await ent.save_answer(s, pin1, maths, it.id, choice=0)
        with pytest.raises(Conflict, match="start the section first"):
            await ent.hand_in(s, pin1, maths)
        p = await ent.save_answer(s, pin1, english, it.id, choice=2, flagged=True)
        assert (p.items[0].choice, p.items[0].flagged, p.answered) == (2, True, 1)
        p = await ent.save_answer(s, pin1, english, it.id)  # cleared
        assert (p.items[0].choice, p.answered) == (None, 0)
        await ent.save_answer(s, pin1, english, it.id, choice=1)
    # Time runs out: the server hands the section in.
    clock.now = NOW + timedelta(minutes=61)
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        with pytest.raises(Conflict, match="time is up"):
            await ent.save_answer(s, pin1, english, it.id, choice=0)
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        late = await ent.open_section(s, pin1, english)
        assert (late.submitted, late.auto_submitted, late.seconds_left, late.answered) == (
            True,
            True,
            0,
            1,
        )
        assert (await ent.hand_in(s, pin1, english)).submitted
    clock.now = NOW + timedelta(hours=7)  # the token has expired
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        with pytest.raises(Forbidden, match="sign in again"):
            await ent.open_section(s, pin1, english)
    clock.now = NOW

    # Pupils 2 and 3 sat on paper: their OMR sheets, in canonical order (A is right).
    sheet = "number,area,answers\n" + "".join(
        f"{regs[n].number},{area},{answers}\n"
        for n, answers in ((2, "AAAAA"), (3, "AAB-C"))
        for area in CORE
    )
    bad = (
        "number,area,answers\n"
        "PLC2799999,english,AAAAA\n"
        f"{regs[2].number},composition,AAAAA\n"
        f"{regs[2].number},english,AAAA\n"
        f"{regs[2].number},english,AAAAZ\n"
        f"{regs[0].number},english,AAAAA\n"
    )
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        got = await ent.import_omr(s, v.id, sheet)
        assert got == {"imported": 12, "problems": []}
        got = await ent.import_omr(s, v.id, bad)
        assert got["imported"] == 0 and got["problems"] == [
            "line 2: no such candidate",
            "line 3: no such multiple-choice section",
            "line 4: 5 answers, each A-E or -",
            "line 5: 5 answers, each A-E or -",
            "line 6: already recorded",
        ]
        with pytest.raises(ValidationFailed, match="the columns are"):
            await ent.import_omr(s, v.id, "a,b\n1,2\n")
        with pytest.raises(Conflict, match="the examination is sitting"):
            await ent.advance(s, v.id, "publish")
        with pytest.raises(Conflict, match="the examination is sitting"):
            await ent.results(s, v.id)
        v = await ent.advance(s, v.id, "end")
        assert v.status == "marking"
        with pytest.raises(Conflict, match="the examination is marking"):
            await ent.propose(s, v.id)
        assert await ent.to_mark(s, v.id) == []  # no theory in the State's examination
        v = await ent.advance(s, v.id, "publish")
        assert v.status == "published"
        rows = await ent.results(s, v.id)
        assert [(r.number[-3:], r.rank, r.outcome) for r in rows] == [
            ("003", 1, "qualified"),
            ("001", 2, "qualified"),
            ("004", 3, "below_cut_off"),
            ("002", 4, "below_cut_off"),
            ("005", None, "absent"),
        ]
        assert (rows[0].total, rows[1].total, rows[2].total) == (100, 80, 40)
        assert rows[1].sections["english"] == "80.00"
        text = await ent.results_csv(s, v.id)
        assert text.splitlines()[0] == (
            "rank,number,name,mathematics,english,basic_science,social_studies,quantitative,"
            "verbal,total,outcome,placed_at,route"
        )
        assert text.splitlines()[1].startswith("1,PLC2700003,Pupil2 Okafor,100.00")
        stats = {x.area: x for x in await ent.item_analysis(s, v.id)}
        maths_stats = stats["mathematics"]
        assert (maths_stats.sat, maths_stats.mean) == (3, 73.3)
        first = maths_stats.items[0]
        assert (first.position, first.p, first.d, first.choices, first.key) == (
            1,
            1.0,
            0.0,
            [3, 0, 0, 0],
            0,
        )
        assert first.flags == ["too easy", "does not discriminate", "a distractor nobody chose"]
        assert stats["english"].sat == 4
        # The allocation: Pupil2 on merit, Chidi from the catchment (he lives in Umuahia North).
        proposal = await ent.propose(s, v.id)
        assert [(r.number[-3:], r.placed_at, r.route) for r in proposal if r.placed_at] == [
            ("003", "TEST Township School Umuahia", "merit"),
            ("001", "TEST Township School Umuahia", "catchment"),
        ]
        with pytest.raises(Conflict, match="the examination is published"):
            await ent.set_places(s, v.id, a.umu.id, 3)
        with pytest.raises(Forbidden, match="whoever proposed"):
            await ent.approve(s, v.id)
        assert not (await ent.get_exam(s, v.id)).can_approve  # so the screen offers no approval
    async with sm() as s, s.begin(), as_(a, a.sta2, a.root):
        assert (await ent.get_exam(s, v.id)).can_approve
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        assert [r.number[-3:] for r in await ent.results(s, v.id)] == [
            "003",
            "001",
            "004",
            "002",
            "005",
        ]
    async with sm() as s, s.begin(), as_(a, a.tch_sec, a.sec_scope):
        with pytest.raises(Forbidden, match="only registrars"):
            await ent.results(s, v.id)
        with pytest.raises(Forbidden):
            await ent.item_analysis(s, v.id)
    assert "Entrance examination results" in await _inbox(sm, a, a.mother)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [mine] = await ent.family_entrance(s, [chidi])
        assert (mine.number, mine.total, mine.outcome, mine.placed_at) == (
            "PLC2700001",
            80,
            "qualified",
            None,
        )
        assert await ent.family_entrance(s, []) == []
    async with sm() as s, s.begin(), as_(a, a.sta2, a.root):
        v = await ent.approve(s, v.id)
        assert (v.status, v.proposed_by, v.approved_by) == (
            "placed",
            "DPS",
            "placement@abia.example",
        )
        rows = await ent.results(s, v.id)
        assert rows[0].application and rows[0].application.startswith("ADM-")
    async with sm() as s, s.begin():
        apps = list(
            (
                await s.execute(
                    select(AdmissionApplication)
                    .where(AdmissionApplication.channel == "entrance")
                    .order_by(AdmissionApplication.reference)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
    assert [(x.status, x.year_code, x.institution_id, float(x.assessment_score)) for x in apps] == [
        ("offered", "JSS1", a.umu.id, 100.0),
        ("offered", "JSS1", a.umu.id, 80.0),
    ]
    assert apps[1].assessment_note.startswith("Placed through the Abia State Placement")
    assert apps[1].previous_school == "TEST Central School Aba" and apps[1].offer_expires_on
    assert "JSS 1 places" in await _inbox(sm, a, a.mother)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [mine] = await ent.family_entrance(s, [chidi])
        assert (mine.placed_at, mine.interview) == ("TEST Township School Umuahia", False)
        assert mine.application == apps[1].reference
    # A family without an account checks the result with the slip.
    async with sm() as s, s.begin():
        got = await ent.kiosk_result(s, tenant_code="NG-AB", number=regs[2].number, pin=regs[2].pin)
        assert (got.total, got.placed_at, got.published) == (
            100,
            "TEST Township School Umuahia",
            True,
        )
        assert isinstance(
            await ent.kiosk_result(s, tenant_code="NG-AB", number=regs[2].number, pin="999999"),
            Forbidden,
        )
    async with sm() as s, s.begin(), as_(a, a.sta2, a.root):
        with pytest.raises(Conflict, match="the examination is placed"):
            await ent.approve(s, v.id)


# --------------------------------------------------------------------------- a school's own


async def test_school_entrance_with_theory_and_interview(sm, world, clock):
    a = await _world(sm, world)
    kw = {
        "name": "TEST Comprehensive Entrance Test 2027",
        "session_id": a.s1.id,
        "allow_primary5": True,
        "interview": True,
        "cut_off": 30,
    }
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        with pytest.raises(ValidationFailed, match="merit alone"):
            await ent.create_exam(
                s, exam_in("school_entrance", shares=(50, 0, 50), **kw), institution_id=a.sec.id
            )
        v = await ent.create_exam(s, exam_in("school_entrance", **kw), institution_id=a.sec.id)
        assert (v.provider, v.shares["merit"], v.can_manage) == (
            "TEST Comprehensive Secondary School",
            100,
            True,
        )
        [seen] = await ent.exams(s)  # its own draft
        assert seen.id == v.id
        with pytest.raises(ValidationFailed, match="only its own places"):
            await ent.set_places(s, v.id, a.umu.id, 2)
        await ent.set_places(s, v.id, a.sec.id, 1)
        comp = await ent.add_item(s, item_in("composition", 1))
        assert (comp.max_marks, comp.answer_key, comp.options) == (10, None, [])
        v = await ent.update_section(s, v.id, "composition", items=[comp.id], minutes=45)
        assert [x.area for x in v.sections][-1] == "composition" and v.sections[-1].theory
        v = await ent.update_section(s, v.id, "composition", remove=True)
        v = await ent.update_section(s, v.id, "composition", items=[comp.id])
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="no junior secondary"):
            await ent.create_exam(s, exam_in("school_entrance", **kw), institution_id=a.aba.id)
    bank = await _bank(sm, a, a.head_sec, a.sec_scope, areas=("mathematics", "english"))
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        for area in ("basic_science", "social_studies", "quantitative", "verbal"):
            v = await ent.update_section(s, v.id, area, remove=True)
        for area, ids in bank.items():
            await ent.update_section(s, v.id, area, items=ids)
        with pytest.raises(Conflict, match="Composition has 1 items"):
            await ent.advance(s, v.id, "open")
        more = [comp.id] + [
            (await ent.add_item(s, item_in("composition", n))).id for n in range(2, 6)
        ]
        await ent.update_section(s, v.id, "composition", items=more)
        v = await ent.advance(s, v.id, "open")
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Forbidden, match="the school's own registrars"):
            await ent.register(s, v.id, pupil(1))
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        one = await ent.register(s, v.id, pupil(1, year_code="P5"))
        two = await ent.register(s, v.id, pupil(2, given_name="Amaka"))
        assert one.number == "ENT2700001" and one.choices == ["TEST Comprehensive Secondary School"]
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        await ent.advance(s, v.id, "start")
    t1 = (await _start(sm, a, one.number, one.pin)).token
    t2 = (await _start(sm, a, two.number, two.pin)).token
    sections = {x.area: x.id for x in v.sections}
    await _answer_all(sm, a, t1, sections["mathematics"], right=5)
    await _answer_all(sm, a, t2, sections["english"], right=2)
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        p = await ent.open_section(s, t1, sections["composition"])
        assert p.items[0].theory and p.items[0].options == []
        with pytest.raises(ValidationFailed, match="write the answer"):
            await ent.save_answer(s, t1, sections["composition"], p.items[0].id, choice=0)
        story = "On the market day my mother took me to Ariaria. " * 12
        p = await ent.save_answer(s, t1, sections["composition"], p.items[0].id, text=story)
        assert p.items[0].text == story.strip() and p.answered == 1
        await ent.save_answer(s, t1, sections["composition"], p.items[1].id, text="  ")
        await ent.open_section(s, t2, sections["composition"])
    clock.now = NOW + timedelta(minutes=46)
    async with sm() as s, s.begin(), ent.Kiosk(s, "NG-AB"):
        late = await ent.open_section(s, t2, sections["composition"])
        assert (late.submitted, late.auto_submitted) == (True, True)
    clock.now = NOW
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        await ent.advance(s, v.id, "end")
        with pytest.raises(Conflict, match="1 theory answers are still to be marked"):
            await ent.advance(s, v.id, "publish")
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        with pytest.raises(Forbidden, match="only examiners"):
            await ent.to_mark(s, v.id)
    async with sm() as s, s.begin(), as_(a, a.tch_sec, a.sec_scope):
        [answer] = await ent.to_mark(s, v.id)
        assert (answer.section, answer.max_marks, answer.words, answer.marks) == (
            "Composition",
            10,
            120,
            None,
        )
        assert "Pupil" not in str(answer)  # blind: no name, no number
        with pytest.raises(ValidationFailed, match="the marks are 0-10"):
            await ent.mark(s, v.id, answer.response_id, 11)
        with pytest.raises(NotFound, match="answer not found"):
            await ent.mark(s, v.id, uuid.uuid4(), 5)
        [answer] = await ent.mark(s, v.id, answer.response_id, 8)
        assert answer.marks == 8
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        await ent.advance(s, v.id, "publish")
        rows = await ent.results(s, v.id)
        assert [(r.name, r.total, r.outcome) for r in rows] == [
            ("Pupil1 Okafor", 41.5, "qualified"),  # (100 x 3 + 0 x 3 + 16 x 2) / 8
            ("Amaka Okafor", 15, "below_cut_off"),
        ]
        assert [x.area for x in await ent.item_analysis(s, v.id)] == ["mathematics", "english"]
        with pytest.raises(Conflict, match="propose the allocation first"):
            await ent.approve(s, v.id)
        [placed] = [r for r in await ent.propose(s, v.id) if r.placed_at]
        assert (placed.name, placed.route) == ("Pupil1 Okafor", "merit")
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        assert len(await ent.results(s, v.id)) == 2
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):  # the State approves for the school
        assert (await ent.approve(s, v.id)).status == "placed"
    async with sm() as s, s.begin():
        got = await ent.kiosk_result(s, tenant_code="NG-AB", number=one.number, pin=one.pin)
        assert (got.placed_at, got.interview) == ("TEST Comprehensive Secondary School", True)
        app = (
            await s.execute(
                select(AdmissionApplication)
                .where(AdmissionApplication.reference == got.application)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        assert (app.status, app.offer_expires_on, app.decided_by) == ("assessment", None, None)
        got = await ent.kiosk_result(s, tenant_code="NG-AB", number=two.number, pin=two.pin)
        assert (got.total, got.outcome, got.placed_at, got.application) == (
            15,
            "below_cut_off",
            None,
            None,
        )


# --------------------------------------------------------------------------- over HTTP


async def test_http(client, sm, world, clock):
    a = await _world(sm, world)
    n = iter(range(500))

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    state = await login("dps@abia.example", a.root)
    state2 = await login("placement@abia.example", a.root)
    reg = await login("registrar@central.example", a.school)
    mum = await login("ngozi@example.org")

    body = {
        "kind": "state_placement",
        "name": "Abia State Placement Examination 2027",
        "year": 2027,
        "session_id": str(a.s1.id),
        "registration_opens": (DAY - timedelta(days=1)).isoformat(),
        "registration_closes": (DAY + timedelta(days=1)).isoformat(),
        "exam_on": (DAY + timedelta(days=2)).isoformat(),
        "age_on": "2027-09-01",
    }
    r = await client.post("/v1/entrance/exams", json=body, headers=k(state))
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    item = {
        "area": "english",
        "topic": "grammar",
        "level": "P6",
        "stem": "Choose the right word: She ___ to school.",
        "options": ["goes", "go", "going", "gone"],
        "answer_key": 0,
    }
    ids = []
    for i in range(6):
        r = await client.post(
            "/v1/entrance/items", json=item | {"stem": f"{item['stem']} ({i})"}, headers=k(state)
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = await client.put(f"/v1/entrance/items/{ids[5]}", json=item, headers=k(state))
    assert r.json()["stem"] == item["stem"]
    r = await client.post(f"/v1/entrance/items/{ids[5]}/retire", headers=k(state))
    assert r.json()["status"] == "retired"
    r = await client.get("/v1/entrance/items?area=english", headers=state)
    assert len(r.json()["items"]) == 5 and "grammar" in r.json()["syllabus"]["english"]
    for area in CORE[:-1]:
        if area != "english":
            r = await client.put(
                f"/v1/entrance/exams/{eid}/sections/{area}", json={"remove": True}, headers=k(state)
            )
            assert r.status_code == 200, r.text
    r = await client.put(
        f"/v1/entrance/exams/{eid}/sections/verbal", json={"remove": True}, headers=k(state)
    )
    r = await client.put(
        f"/v1/entrance/exams/{eid}/sections/english",
        json={"items": ids[:5], "minutes": 45},
        headers=k(state),
    )
    assert [x["area"] for x in r.json()["sections"]] == ["english"]
    r = await client.put(
        f"/v1/entrance/exams/{eid}/places",
        json={"institution_id": str(a.umu.id), "places": 1},
        headers=k(state),
    )
    assert r.json()["places"][0]["places"] == 1
    r = await client.post(
        f"/v1/entrance/exams/{eid}/advance", json={"action": "open"}, headers=k(state)
    )
    assert r.json()["status"] == "open"
    r = await client.get("/v1/entrance/exams", headers=reg)
    assert [x["id"] for x in r.json()["items"]] == [eid] and r.json()["areas"]["verbal"]
    assert (await client.get(f"/v1/entrance/exams/{eid}", headers=reg)).json()["can_register"]

    cand = {
        "given_name": "Chidi",
        "family_name": "Eze",
        "date_of_birth": "2016-03-01",
        "sex": "M",
        "year_code": "P6",
        "primary_school": "TEST Central School Aba",
        "state_of_origin": "Abia",
        "lga": "Umuahia North",
        "guardian_name": "Ngozi Eze",
        "guardian_phone": "0803 123 4567",
        "guardian_relationship": "mother",
        "documents": ["birth_certificate", "ca_records"],
        "choices": [str(a.umu.id)],
        "learner_id": str(a.kids[0]),
    }
    r = await client.post(f"/v1/entrance/exams/{eid}/candidates", json=cand, headers=k(reg))
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store", r.text
    chidi = r.json()
    r = await client.post(
        f"/v1/entrance/exams/{eid}/candidates",
        json=cand | {"given_name": "Tobe", "learner_id": None},
        headers=k(reg),
    )
    tobe = r.json()
    r = await client.post(f"/v1/entrance/candidates/{tobe['id']}/withdraw", headers=k(reg))
    assert r.json()["status"] == "withdrawn"
    r = await client.post(f"/v1/entrance/candidates/{chidi['id']}/pin", headers=k(reg))
    pin = r.json()["pin"]
    r = await client.get(f"/v1/entrance/exams/{eid}/candidates", headers=reg)
    assert len(r.json()["items"]) == 2 and "Lagos" in r.json()["states"]
    await client.post(
        f"/v1/entrance/exams/{eid}/advance", json={"action": "start"}, headers=k(state)
    )

    # The kiosk.
    start = {"tenant_code": "NG-AB", "number": chidi["number"], "pin": pin}
    r = await client.post("/v1/cbt/start", json=start | {"pin": "000000"})
    assert r.status_code == 403
    r = await client.post("/v1/cbt/start", json=start)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store", r.text
    kh = {"X-CBT-Token": r.json()["token"], "X-Tenant": "NG-AB"}
    sid = r.json()["sections"][0]["id"]
    r = await client.get(f"/v1/cbt/sections/{sid}", headers=kh)
    paper = r.json()
    assert paper["seconds_left"] == 45 * 60 and len(paper["items"]) == 5
    first = paper["items"][0]
    r = await client.put(
        f"/v1/cbt/sections/{sid}/answers/{first['id']}",
        json={"choice": first["options"].index("goes")},
        headers=kh,
    )
    assert r.json()["answered"] == 1
    r = await client.post(f"/v1/cbt/sections/{sid}/submit", headers=kh)
    assert r.json()["submitted"]
    r = await client.get(f"/v1/cbt/sections/{sid}", headers=kh | {"X-CBT-Token": "x" * 30})
    assert r.status_code == 403

    sheet = "number,area,answers\nPLC2799999,english,AAAAA\n"
    r = await client.post(f"/v1/entrance/exams/{eid}/omr", json={"csv": sheet}, headers=k(state))
    assert r.json()["problems"] == ["line 2: no such candidate"]
    await client.post(f"/v1/entrance/exams/{eid}/advance", json={"action": "end"}, headers=k(state))
    r = await client.get(f"/v1/entrance/exams/{eid}/marking", headers=state)
    assert r.json() == {"items": []}
    r = await client.put(
        f"/v1/entrance/exams/{eid}/marking/{uuid.uuid4()}", json={"marks": 1}, headers=k(state)
    )
    assert r.status_code == 404
    await client.post(
        f"/v1/entrance/exams/{eid}/advance", json={"action": "publish"}, headers=k(state)
    )
    r = await client.get(f"/v1/entrance/exams/{eid}/results", headers=state)
    [row] = r.json()["items"]
    assert (row["total"], row["outcome"]) == ("20.00", "below_cut_off")
    r = await client.get(f"/v1/entrance/exams/{eid}/results.csv", headers=state)
    assert r.headers["content-type"].startswith("text/csv") and "PLC2700001" in r.text
    r = await client.get(f"/v1/entrance/exams/{eid}/analysis", headers=state)
    assert r.json()["items"][0]["sat"] == 1
    r = await client.post(f"/v1/entrance/exams/{eid}/proposal", headers=k(state))
    assert r.json()["items"][0]["placed_at"] is None
    r = await client.post(f"/v1/entrance/exams/{eid}/approval", headers=k(state2))
    assert r.json()["status"] == "placed"
    r = await client.post("/v1/cbt/result", json=start)
    assert r.json()["outcome"] == "below_cut_off"
    r = await client.post("/v1/cbt/result", json=start | {"pin": "000000"})
    assert r.status_code == 403
    r = await client.get("/v1/my/entrance", headers=mum)
    assert [x["number"] for x in r.json()["items"]] == [chidi["number"]]
    r = await client.get("/v1/my/entrance", headers=reg)
    assert r.status_code == 403


async def test_offer_place_checks(sm, world):
    a = await _world(sm, world)
    data = lrn.ApplicationIn(
        session_id=a.s1.id,
        year_code="JSS1",
        given_name="Chidi",
        family_name="Eze",
        date_of_birth=date(2016, 3, 1),
        sex="M",
        guardian_name="Ngozi Eze",
        guardian_phone="0803 123 4567",
        guardian_relationship="mother",
    )
    async with sm() as s, s.begin(), as_(a, a.sta, a.root):
        with pytest.raises(ValidationFailed, match="does not admit into JSS 1"):
            await lrn.offer_place(s, a.aba.id, data, score=60, note="x", interview=False)
    with pytest.raises(ValidationFailed, match="not in the past"):
        lrn.check_applicant(replace(data, date_of_birth=date(2100, 1, 1)))
