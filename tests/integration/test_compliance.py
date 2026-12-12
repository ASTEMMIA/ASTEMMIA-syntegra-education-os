"""Curriculum compliance and the learner learning profile (CEDA §24.3, ADR-052)."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from syntegra import cli
from syntegra.academic import api as acad
from syntegra.academic.models import Offering, Subject
from syntegra.assessment import api as ass
from syntegra.assessment.models import ReportCard
from syntegra.attendance import api as att
from syntegra.attendance import lessons
from syntegra.compliance import api as comp
from syntegra.compliance import domain as d
from syntegra.compliance.models import ComplianceClass, ComplianceGap, ComplianceRollup
from syntegra.core.clock import utcnow
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.curriculum import api as cur
from syntegra.learners import api as lrn
from syntegra.lms import api as lms
from syntegra.monitoring import api as monitoring
from syntegra.portal import learner360 as l360
from tests.integration.test_attendance_exams import _class, friday, marks  # noqa: F401
from tests.integration.test_curriculum import PLAN, _scheme
from tests.integration.test_learners import pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import CRYPTO, as_

FRI, THU, WED = date(2026, 11, 20), date(2026, 11, 19), date(2026, 11, 18)


# --------------------------------------------------------------------------- the rules


def _subject(**kw):
    base = dict(
        subject="Mathematics",
        in_curriculum=True,
        required=True,
        teachers=1,
        topics=4,
        due=4,
        taught_due=4,
        untaught_due=(),
        flags=(),
        registers=40,
        no_topic=0,
        unplanned=0,
        periods_required=4,
        periods_offered=4,
        assessed=True,
    )
    return d.SubjectFacts(**(base | kw))


def _facts(*subjects, week=10, weeks=14, curriculum=True, missing=()):
    return d.ClassFacts(week, weeks, curriculum, tuple(missing), tuple(subjects))


def test_rules():
    good = d.measure(_facts(_subject()))
    assert (good.score, good.status, good.gaps, good.coverage) == (100, "on_track", (), 1.0)
    bad = _subject(
        subject="English",
        in_curriculum=False,
        required=False,
        teachers=0,
        taught_due=0,
        untaught_due=("Phonics", "Spelling"),
        flags=("no_teacher", "behind", "skipped", "quiet"),
        registers=3,
        no_topic=2,
        unplanned=1,
        periods_offered=2,
        assessed=False,
    )
    m = d.measure(_facts(_subject(), bad, curriculum=False, missing=("Basic Science",)))
    kinds = {g.kind: g for g in m.gaps}
    assert set(kinds) == {
        "no_curriculum", "missing_subject", "not_in_curriculum", "no_teacher", "behind",
        "skipped", "unplanned", "no_topic", "quiet", "periods_short", "lessons_short",
        "no_assessment",
    }  # fmt: skip
    assert [g.severity for g in m.gaps][:4] == ["high"] * 4  # high first
    assert kinds["behind"].severity == "high"  # 4 topics behind
    assert kinds["behind"].reason == (
        "4 due topics not taught (first: Phonics); 4 weeks left in the term"
    )
    assert kinds["no_assessment"].severity == "medium"
    assert kinds["periods_short"].reason == "2 of 4 periods a week timetabled"
    assert kinds["lessons_short"].reason == "3 of 40 lessons registered so far"
    assert (m.required, m.offered_required, m.due, m.taught_due) == (2, 1, 8, 4)
    assert m.status == "off_track" and m.count("high") == 4
    # Behind with one week left is serious, as is an unassessed subject that late.
    late = d.measure(
        _facts(_subject(taught_due=3, untaught_due=(), flags=("behind",), assessed=False), week=13)
    )
    assert {(g.kind, g.severity) for g in late.gaps} == {
        ("behind", "high"),
        ("no_assessment", "high"),
    }
    assert late.gaps[0].reason.startswith("1 due topic not taught; 1 week left")
    # Before the term only the subjects offered count; with none, there is nothing to measure.
    early = d.measure(_facts(_subject(due=0, taught_due=0, registers=0), week=None))
    assert (early.score, early.status, early.gaps) == (100, "on_track", ())
    assert d.measure(_facts(week=None)).score is None and d.weeks_left(_facts()) == 4
    assert d.measure(_facts(week=None, curriculum=False)).status == "off_track"
    no_scheme = d.subject_gaps(_subject(flags=("no_scheme",), periods_required=None), _facts())
    assert [g.kind for g in no_scheme] == ["no_scheme"]
    assert d.lessons_due(_subject(periods_required=None, periods_offered=None), _facts()) == 0
    assert (d.status_of(70, False), d.status_of(90, True), d.status_of(50, False)) == (
        "at_risk",
        "at_risk",
        "off_track",
    )
    assert d.weighted({"coverage": None}) is None
    assert d.weighted({"coverage": 0.5, "subjects": None, "delivery": 1.0}) == 67
    t = d.Tally()
    assert (t.score, t.coverage, t.status) == (None, None, "on_track")
    t.add("a", m, demo=True)
    t.add("a", good)
    assert (t.classes, t.demo_classes, len(t.institutions), t.off_track) == (2, 1, 1, 1)
    assert t.score == round((m.score + 100) / 2) and t.status == "at_risk"


def test_learner_flags():
    r = [
        d.TermResult("First term", Decimal(62), "B", True),
        d.TermResult("Second term", Decimal(35), "F", False),
    ]
    assert [f.kind for f in d.result_flags("Mathematics", r)] == ["declining"]
    fail = [*r, d.TermResult("Third term", Decimal(30), "F", False)]
    assert [f.kind for f in d.result_flags("Mathematics", fail)] == ["repeated_failure"]
    assert d.result_flags("Mathematics", r[:1]) == []
    unknown = [d.TermResult("First term", Decimal(30), None, None)] * 2
    assert d.result_flags("Mathematics", unknown) == []
    assert d.coursework_flag("Mathematics", 1) is None
    assert d.coursework_flag(None, 3).reason == "3 assignments past due not handed in"
    assert d.attendance_flag(None) is None and d.attendance_flag(0.95) is None
    assert d.attendance_flag(0.5).reason == "attendance this term is 50%, below 90%"
    assert d.gap_flag("English", ["Phonics"], 1) is None
    assert d.gap_flag("English", ["Phonics", "Blends"], 0).reason.startswith("missed 2 topics")
    assert d.gap_flag("English", [], 3).reason == "the class has 3 due topics not taught"


# --------------------------------------------------------------------------- the engine


async def _delivery(sm, a):
    """Primary 4A in week 10 of the first term: Mathematics has four topics due; the first is
    taught (twice, once as cover) and the third (with no approved plan), so two are owed and one
    was skipped; Tobe was away for both. Mathematics has a test; Basic Science is dropped; one
    subject is timetabled short; an extra subject outside the curriculum is added."""
    a = await _scheme(sm, a)
    first, _second, third, _fourth = a.topics
    k = a.kids
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        p = await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        await cur.submit_plan(s, [a.t1.id], p.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await cur.decide_plan(s, p.id, approve=True)
    away = marks(k, "present", "present", "absent")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await lessons.take_lesson(s, a.mth, FRI, 1, away, topic_id=first.id)
        await lessons.take_lesson(s, a.mth, THU, 2, away, topic_id=third.id)
        await ass.enter_scores(s, a.mth, a.term1.id, [ass.ScoreIn(k[0], "CA1", Decimal(15))])
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await lessons.take_lesson(
            s, a.mth, FRI, 3, away, topic_id=first.id, cover_reason="Ada at a workshop"
        )
        offered = {o.subject.code: o for o in await acad.class_offerings(s, a.p4a.id)}
        a.dropped = next(
            o for c, o in sorted(offered.items()) if o.kind == "core" and c not in ("MTH", "ENG")
        )
        await acad.drop_offering(s, a.dropped.id)
        a.extra = (
            (
                await s.execute(
                    select(Subject)
                    .where(Subject.code.not_in(list(offered)))
                    .order_by(Subject.code)
                    .execution_options(**comp.BYPASS)
                )
            )
            .scalars()
            .first()
        )
        await acad.add_class_subject(s, a.p4a.id, a.extra.id, kind="elective")
        await s.execute(update(Offering).where(Offering.id == a.eng).values(periods_per_week=1))
    return a


async def test_class_school_snapshots_and_rollup(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    a = await _delivery(sm, a)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        v = await comp.class_compliance(s, a.p4a.id, FRI)
        assert (v.class_name, v.term_name, v.week_now, v.weeks) == (
            "Primary 4A",
            "First term",
            10,
            14,
        )
        assert v.curriculum and v.curriculum.endswith("version 1") and not v.demo
        subjects = {x.subject: x for x in v.subjects}
        m = subjects["Mathematics"]
        assert (m.topics, m.due, m.taught_due, m.registers, m.assessed) == (4, 4, 2, 3, True)
        assert m.untaught_due == ["Addition and subtraction", "Measurement of length"]
        assert m.required and m.lessons_due == (m.periods_required or 0) * 10
        assert not subjects[a.extra.name].in_curriculum
        assert v.missing_subjects == [a.dropped.subject.name]
        kinds = {(g.kind, g.subject) for g in v.gaps}
        assert ("missing_subject", a.dropped.subject.name) in kinds
        assert {("behind", "Mathematics"), ("skipped", "Mathematics")} <= kinds
        assert ("unplanned", "Mathematics") in kinds
        assert ("not_in_curriculum", a.extra.name) in kinds
        assert ("periods_short", "English Language") in kinds or any(
            g.kind == "periods_short" for g in v.gaps
        )
        assert ("no_assessment", "English Language") in kinds or any(
            g.kind == "no_assessment" for g in v.gaps
        )
        assert v.gaps[0].severity == "high" and v.status == "off_track"
        assert v.high == sum(1 for g in v.gaps if g.severity == "high")
        with pytest.raises(NotFound):
            await comp.class_compliance(s, a.mth, FRI)
        with pytest.raises(ValidationFailed, match="no term under way"):
            await comp.class_compliance(s, a.p4a.id, date(2026, 9, 1))
        sch = await comp.school(s, a.aba.id, FRI)
        assert sch.trend == [] and [c.class_name for c in sch.classes] == [
            "Primary 4A",
            "Primary 4B",
        ]
        assert sch.total.classes == 2 and sch.total.institutions == 1
        assert sch.gap_labels["behind"] == "behind the scheme of work"
        # The head keeps a snapshot of the school.
        r1 = await comp.run(s, FRI)
        assert (r1.kind, r1.classes, r1.institutions, r1.by) == (
            "on_demand",
            2,
            1,
            "head@central.example",
        )
        mine = await comp.rollup(s)
        assert mine.node is not None and mine.node.institution_id == a.aba.id
        assert mine.children == [] and len(mine.trend) == 1 and mine.run.id == r1.id
        with pytest.raises(NotFound, match="not in your scope"):
            await comp.rollup(s, root)
    # The State takes the scheduled snapshot of the whole tenant, and one on demand.
    async with sm() as s, s.begin():
        assert a.tenant.id in await comp.tenants_with_classes(s)
        r2 = await comp.scheduled(s, a.tenant.id, FRI)
        assert r2.kind == "scheduled" and r2.by is None and r2.classes == 2
    async with sm() as s, s.begin(), as_(a, a.sta, root):
        r3 = await comp.run(s, FRI)
        state = await comp.rollup(s)
        assert state.run.id == r3.id and state.node.figures.classes == 2
        assert state.node.figures.institutions == 1 and len(state.trend) == 2
        [child] = state.children
        assert child.figures.classes == 2
        # Down the chain to the school.
        node, path = child, [child.name]
        while node.institution_id is None:
            below = await comp.rollup(s, node.node_id)
            [node] = below.children
            path.append(node.name)
        assert node.institution_id == a.aba.id and path[-1] == a.aba.name
        school_view = await comp.rollup(s, node.node_id)
        assert [p.run_id for p in school_view.trend] == [r1.id, r2.id, r3.id]
        # An office with no snapshot yet.
        quiet = await comp.rollup(s, a.bodies["MIN-TERTIARY-EDUCATION"])
        assert quiet.node is None and quiet.run is None and quiet.children == []
        assert [x.id for x in await comp.runs(s)] == [r3.id, r2.id, r1.id]
        items = await comp.run_classes(s, r3.id)
        assert {i["class_name"] for i in items} == {"Primary 4A", "Primary 4B"}
        p4a = next(i for i in items if i["class_name"] == "Primary 4A")
        assert p4a["gaps"][0].severity == "high" and p4a["high"] == v.high
        with pytest.raises(NotFound):
            await comp.run_classes(s, a.p4a.id)
        latest = await comp.latest_by_institution(s, [a.aba.id, a.umu.id])
        assert set(latest) == {a.aba.id} and latest[a.aba.id].classes == 2
        assert await comp.latest_by_institution(s, []) == {}
        assert (await comp.summary(s, root)).figures.classes == 2
        dash = await monitoring.overview(s)
        assert dash.compliance.figures.classes == 2
        stat = next(x for x in dash.schools if x.id == a.aba.id)
        assert stat.compliance_score == latest[a.aba.id].score and stat.compliance_status
    async with sm() as s, as_(a, scope=root):
        gaps = (await s.execute(select(ComplianceGap).limit(500))).scalars().all()
        assert gaps and all(g.tenant_id == a.tenant.id for g in gaps)
        assert any(g.subject_id is not None for g in gaps)
        assert any(g.kind == "missing_subject" and g.subject_id for g in gaps)
        rows = (await s.execute(select(ComplianceClass))).scalars().all()
        assert len(rows) == 6 and {r.run_id for r in rows} == {r1.id, r2.id, r3.id}
        roll = (await s.execute(select(ComplianceRollup))).scalars().all()
        assert {r.parent_node_id for r in roll if r.run_id == r1.id} == {None}
    # The head reads the State's later snapshot of the school: its own counts, not the State's.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        mine = await comp.rollup(s)
        assert mine.run.id == r3.id and mine.run.by == "DPS"
        assert (mine.run.classes, mine.run.institutions) == (2, 1)
        assert [x.id for x in await comp.runs(s)] == [r1.id]


async def test_scheduled_command(sm, world, friday, engine, monkeypatch):  # noqa: F811
    a = await _class(sm, world)
    monkeypatch.setattr(cli, "make_engine", lambda url: engine)
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x"))
    [one] = await cli.compliance_run(["ng-ab"], "2026-11-20")
    assert (one["on"], one["classes"], one["institutions"]) == ("2026-11-20", 2, 1)
    every = await cli.compliance_run([], None)
    assert [x["tenant_id"] for x in every] == [str(a.tenant.id)]
    with pytest.raises(SystemExit, match="NOPE not found"):
        await cli.compliance_run(["NOPE"], None)


# --------------------------------------------------------------------------- the learner


async def test_learner_profile(sm, world, friday, monkeypatch):  # noqa: F811
    a = await _class(sm, world)
    a = await _delivery(sm, a)
    k = a.kids
    past = (utcnow() - timedelta(days=2)).replace(microsecond=0)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        course = await lms.open_course(s, a.mth, "Mathematics, Primary 4A", None)
        works = []
        for title in ("Number bonds", "Times tables"):
            x = await lms.create_assignment(
                s,
                course.id,
                lms.AssignmentIn(title, "Do the exercise on page 12.", past, Decimal(10)),
            )
            works.append(await lms.set_assignment(s, x.id))
        await lms.grade(s, works[0].id, k[0], score=Decimal(8), levels=None, feedback="Good")
        await lms.release(s, works[0].id)
        await att.take_register(s, a.p4a.id, FRI, "am", marks(k, "present", "present", "absent"))
    # Every subject is marked; Tobe fails them; the term's report cards are published.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        offered = [o.id for o in await acad.class_offerings(s, a.p4a.id) if o.kind == "core"]
        for oid in offered:
            await ass.enter_scores(
                s,
                oid,
                a.term1.id,
                [
                    ass.ScoreIn(kid, part, Decimal(str(round(t * share, 2))))
                    for kid, t in zip(k, (80, 60, 30), strict=True)
                    for part, share in (("CA1", 0.2), ("CA2", 0.2), ("EXAM", 0.6))
                ],
            )
            await ass.submit(s, oid, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        for oid in offered:
            await ass.approve(s, oid, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await ass.publish_reports(s, a.p4a.id, a.term1.id)
        # A pupil enrolled without a class yet has a profile with nothing to measure.
        a.new = (
            await lrn.register_direct(
                s,
                CRYPTO,
                a.aba.id,
                pupil("Ifeoma", "Nnaji", guardian_phone="08031110009"),
                lrn.EnrolIn(a.s1.id, "P4", starts_on=date(2026, 11, 16)),
            )
        ).learner_id
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        tobe = await comp.learner_profile(s, k[2], "staff", FRI)
        assert (tobe.class_name, tobe.term_name, tobe.week_now, tobe.weeks) == (
            "Primary 4A",
            "First term",
            10,
            14,
        )
        subjects = {x.subject: x for x in tobe.subjects}
        m = subjects["Mathematics"]
        assert (m.topics_due, m.topics_taught) == (4, 2)
        assert m.missed == ["Fractions", "Whole numbers to 10,000"] or sorted(m.missed) == [
            "Fractions",
            "Whole numbers to 10,000",
        ]
        assert (m.coursework_set, m.coursework_missing, m.coursework_average) == (2, 2, None)
        assert m.results[0]["total"] == "30.00" and m.results[0]["passed"] is False
        kinds = {(f["kind"], f["subject"]) for f in tobe.flags}
        assert ("low_attendance", None) in kinds
        assert ("learning_gap", "Mathematics") in kinds
        assert ("missing_coursework", "Mathematics") in kinds
        assert tobe.flags[0]["kind"] == "low_attendance" and tobe.attendance["absent"] == 1
        assert tobe.coverage is not None and "Decision support" in tobe.note
        chidi = await comp.learner_profile(s, k[0], "staff", FRI)
        cm = {x.subject: x for x in chidi.subjects}["Mathematics"]
        assert cm.missed == [] and cm.coursework_missing == 1 and cm.coursework_average == 0.8
        assert not any(f["kind"] == "low_attendance" for f in chidi.flags)
        gap = next(f for f in chidi.flags if f["kind"] == "learning_gap")
        assert gap["reason"] == "the class has 2 due topics not taught"
        tobe_gap = next(f for f in tobe.flags if f["kind"] == "learning_gap")
        assert tobe_gap["reason"].startswith("missed 2 topics taught while away")
        # A report card published before its rules were kept on it says nothing of passing.
        s.add(
            ReportCard(
                tenant_id=a.tenant.id,
                scope_node_id=a.school,
                learner_id=a.new,
                institution_id=a.aba.id,
                class_group_id=a.p4b.id,
                term_id=a.term1.id,
                content={
                    "subjects": [{"subject": "Mathematics", "total": "20.00"}],
                    "term": {"name": "First term"},
                    "session": "2026/2027",
                },
                content_sha256="0" * 64,
            )
        )
        await s.flush()
        new = await comp.learner_profile(s, a.new, "staff", FRI)
        assert new.class_id is None and new.coverage is None
        [old_card] = new.subjects
        assert old_card.results[0]["passed"] is None and old_card.results[0]["grade"] is None
        assert new.term_name == "First term" and new.attendance == {
            "opened": 0, "present": 0, "late": 0, "absent": 0, "excused": 0, "rate": None,
        }  # fmt: skip
        # Learner 360 shows it as a section, read from compliance.
        rec = await l360.learner_record(s, k[2], "staff", FRI)
        sec = next(x for x in rec.sections if x.key == "learning_profile")
        assert sec.status == "shown" and sec.source == "Curriculum compliance (ADR-052)"
        # No term under way yet: no attendance and nothing due.
        before = await comp.learner_profile(s, k[0], "staff", date(2026, 9, 1))
        assert before.term_name is None and before.attendance is None


# --------------------------------------------------------------------------- over HTTP


async def test_http(client, sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    a = await _delivery(sm, a)
    root = a.tenant.root_scope_node_id
    await _mother_account(sm, a, a.kids[1], "amaka.mum@example.org")
    n = iter(range(100))

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    def key():
        return {"Idempotency-Key": f"compliance-{next(n)}"}

    head = await login("head@central.example", a.school)
    r = await client.get(f"/v1/compliance/classes/{a.p4a.id}?on=2026-11-20", headers=head)
    assert r.status_code == 200 and r.json()["class_name"] == "Primary 4A"
    assert r.json()["gaps"][0]["severity"] == "high"
    r = await client.get(f"/v1/compliance/institutions/{a.aba.id}", headers=head)
    assert r.status_code == 200 and r.json()["total"]["classes"] == 2
    assert (await client.post("/v1/compliance/runs", json={}, headers=head)).status_code == 428
    body = {"on": "2026-11-20"}
    r = await client.post("/v1/compliance/runs", json=body, headers=head | key())
    assert r.status_code == 201 and r.json()["classes"] == 2
    again = head | {"Idempotency-Key": "compliance-0"}
    r2 = await client.post("/v1/compliance/runs", json=body, headers=again)
    assert r2.headers["Idempotent-Replayed"] == "true" and r2.json()["id"] == r.json()["id"]
    run_id = r.json()["id"]
    r = await client.get("/v1/compliance/runs", headers=head)
    assert [x["id"] for x in r.json()["items"]] == [run_id]
    r = await client.get(f"/v1/compliance/runs/{run_id}/classes", headers=head)
    assert len(r.json()["items"]) == 2
    r = await client.get("/v1/compliance/rollup", headers=head)
    assert r.json()["node"]["institution_id"] == str(a.aba.id)
    r = await client.get(f"/v1/learners/{a.kids[2]}/learning-profile", headers=head)
    assert r.status_code == 200 and r.json()["viewer"] == "staff"
    # The State's roll-up; a teacher sees no compliance screens; parents see their own child.
    sta = await login("dps@abia.example", root)
    r = await client.post("/v1/compliance/runs", json=body, headers=sta | key())
    assert r.status_code == 201
    r = await client.get("/v1/compliance/rollup", headers=sta)
    assert r.json()["node"]["figures"]["classes"] == 2 and len(r.json()["children"]) == 1
    ada = await login("ada@central.example", a.school)
    assert (await client.get("/v1/compliance/rollup", headers=ada)).status_code == 403
    r = await client.post("/v1/compliance/runs", json=body, headers=ada | key())
    assert r.status_code == 403
    mum = await login("amaka.mum@example.org")
    r = await client.get(f"/v1/learners/{a.kids[1]}/learning-profile", headers=mum)
    assert r.status_code == 200 and r.json()["viewer"] == "parent"
    r = await client.get(f"/v1/learners/{a.kids[2]}/learning-profile", headers=mum)
    assert r.status_code == 404


# --------------------------------------------------------------------------- edges


def test_unscored_classes_and_schools():
    nothing = d.measure(_facts(week=None))
    t = d.Tally()
    t.add("a", nothing)
    assert (t.classes, t.scored, t.score) == (1, 0, None)
    from datetime import datetime

    from syntegra.defence import performance as army

    acc = army._Sum()
    acc.comply(None)
    acc.comply(comp.InstitutionFigure(None, "on_track", None, 0, 2, 3, 1, datetime(2026, 11, 20)))
    g = acc.fill(army.GroupLine("X", "X"))
    assert (g.compliance_score, g.topic_coverage) == (None, round(1 / 3, 3))


async def test_curriculum_resolved_or_missing(sm, world, friday, monkeypatch):  # noqa: F811
    """A class with no version of its own follows the one adopted above the school; with none
    adopted, the class has no curriculum to be measured against."""
    from syntegra.academic.models import ClassGroup

    a = await _class(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await s.execute(
            update(ClassGroup).where(ClassGroup.id == a.p4b.id).values(curriculum_version_id=None)
        )
        v = await comp.class_compliance(s, a.p4b.id, FRI)
        assert v.curriculum and v.curriculum.endswith("version 1") and v.required > 0
        monkeypatch.setattr(comp.academic, "resolve_curriculum", _none)
        bare = await comp.class_compliance(s, a.p4b.id, FRI)
        assert bare.curriculum is None and bare.required == 0
        assert bare.gaps[0].kind == "no_curriculum" and bare.status == "off_track"
        assert all(not x.in_curriculum for x in bare.subjects)


async def _none(*_a, **_k):
    return None


async def test_demonstration_delivery(sm, world, friday):  # noqa: F811
    from syntegra.academic.models import SchemeTopic
    from syntegra.attendance.models import LessonMark, LessonRegister
    from syntegra.compliance import demo
    from syntegra.mdm.api import DEMO_SOURCE

    a = await _class(sm, world)
    a = await _scheme(sm, a)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        offered = {o.subject.code: o for o in await acad.class_offerings(s, a.p4a.id)}
        extra = (
            (
                await s.execute(
                    select(Subject)
                    .where(Subject.code.not_in(list(offered)))
                    .order_by(Subject.code)
                    .execution_options(**comp.BYPASS)
                )
            )
            .scalars()
            .first()
        )
        local = await acad.add_class_subject(s, a.p4a.id, extra.id, kind="elective")
        other, spare = [
            o.id for c, o in sorted(offered.items()) if c not in ("MTH", "ENG") and o.kind == "core"
        ][:2]
        ids = [a.mth, a.eng, other, local.id]
    async with sm() as s, s.begin(), as_(a, scope=a.school):
        out = await demo.load_delivery(s, ids, today=FRI, days=7, seed=7)
        # Mathematics and English have the State's topics; the other subject gets demonstration
        # topics; the local elective is not in the curriculum, so nothing is written for it.
        assert out.topics == 7 and out.registers == 3 * 7 and out.marks == 3 * 7 * 3
        again = await demo.load_delivery(s, ids, today=FRI, days=7, seed=7)
        assert (again.topics, again.registers) == (0, 0)
        before = await demo.load_delivery(s, ids, today=date(2026, 9, 1), days=3, seed=7)
        assert before.registers == 0  # no term yet
        topics = (
            await s.execute(
                select(SchemeTopic)
                .where(SchemeTopic.source_system == DEMO_SOURCE)
                .execution_options(**comp.BYPASS)
            )
        ).scalars()
        assert {t.title.split(":")[0][:-2] for t in topics} == {demo.TOPIC}
        regs = (await s.execute(select(LessonRegister))).scalars().all()
        assert regs and {r.source_system for r in regs} == {DEMO_SOURCE}
        assert all(r.topic_id for r in regs)
        assert {m.source_system for m in (await s.execute(select(LessonMark))).scalars()} == {
            DEMO_SOURCE
        }
    # In the first week of term, the days before the term starts are skipped.
    async with sm() as s, s.begin(), as_(a, scope=a.school):
        first_week = await demo.load_delivery(s, [spare], today=date(2026, 9, 16), days=4, seed=7)
        assert first_week.registers == 2  # Monday 14 and Tuesday 15 September
