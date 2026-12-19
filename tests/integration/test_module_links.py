"""Links between the assessment modules (ADR-067): an examination paper feeds its result-sheet
part, with ABS from the register (SMIS-ASM-010); publishing report cards tells families
(SMIS-ASM-011); online tests are marked automatically and post to the result sheet
(SMIS-ASM-012)."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from syntegra.academic import api as acad
from syntegra.assessment import api as ass
from syntegra.attendance import api as att
from syntegra.core.clock import utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.lms import api as lms
from syntegra.lms import online_tests as ot
from syntegra.notifications.models import Notification
from tests.integration.test_attendance_exams import _class, _score_all, friday, marks  # noqa: F401
from tests.integration.test_lessons_absence import _maths, _mother_account
from tests.integration.test_lms import _course, _due, _hw
from tests.integration.test_lms import _world as _lms_world
from tests.integration.test_staff import as_

FRI = date(2026, 11, 20)


async def test_an_exam_paper_feeds_its_result_sheet_part(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    k = a.kids
    subjects = await _maths(sm, a)
    mth, eng = subjects["MTH"], subjects["ENG"]
    # Tobe was away from morning registration on the day of the paper.
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, FRI, "am", marks(k, "present", "present", "absent"))
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(ValidationFailed, match="no part XYZ"):
            await ass.schedule_paper(
                s, ass.PaperIn(mth, a.term1.id, datetime(2026, 11, 20, 8), 90, component="xyz")
            )
        paper = await ass.schedule_paper(
            s, ass.PaperIn(mth, a.term1.id, datetime(2026, 11, 20, 8), 90, component="exam")
        )
        assert paper.component == "EXAM"
        with pytest.raises(Conflict, match="already has a paper for"):
            await ass.schedule_paper(
                s, ass.PaperIn(mth, a.term1.id, datetime(2026, 11, 24, 8), 60, component="EXAM")
            )
        plain = await ass.schedule_paper(
            s, ass.PaperIn(eng, a.term1.id, datetime(2026, 11, 20, 13), 60)
        )
        later = await ass.schedule_paper(
            s, ass.PaperIn(eng, a.term1.id, datetime(2026, 11, 27, 9), 60, component="EXAM")
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Conflict, match="not linked"):
            await ass.paper_marks(s, plain.id)
        with pytest.raises(Conflict, match="not linked"):
            await ass.enter_paper_marks(s, plain.id, [])
        with pytest.raises(Conflict, match="after the paper has been sat"):
            await ass.enter_paper_marks(s, later.id, [ass.PaperMarkIn(k[0], Decimal(30))])
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        before = await ass.paper_marks(s, paper.id)
        assert (before.component, before.out_of) == ("EXAM", 60)
        away = {ln.learner_id: ln.absent_at_register for ln in before.lines}
        assert [away[x] for x in k] == [False, False, True]
        v = await ass.enter_paper_marks(
            s,
            paper.id,
            [ass.PaperMarkIn(k[0], Decimal(50)), ass.PaperMarkIn(k[1], Decimal("45.5"))],
        )
        got = {ln.learner_id: (ln.score, ln.absent) for ln in v.lines}
        assert got == {k[0]: ("50.00", False), k[1]: ("45.50", False), k[2]: (None, True)}
        sheet = await ass.get_sheet(s, mth, a.term1.id)
        on = {ln.learner_id: ln.scores["EXAM"] for ln in sheet.lines}
        assert on[k[2]] == {"score": None, "absent": True}  # ABS on the result sheet
        # Marked once, Tobe's ABS stays unless a mark is entered; asking again changes nothing.
        again = await ass.enter_paper_marks(s, paper.id, [], absent_from_register=True)
        assert {ln.learner_id: ln.absent for ln in again.lines}[k[2]] is True
        with pytest.raises(ValidationFailed, match="out of 60"):
            await ass.enter_paper_marks(s, paper.id, [ass.PaperMarkIn(k[0], Decimal(61))])
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await ass.cancel_paper(s, paper.id)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Conflict, match="cancelled"):
            await ass.enter_paper_marks(s, paper.id, [])


async def test_publishing_report_cards_tells_families(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    k = a.kids
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        subjects = [o.id for o in await acad.class_offerings(s, a.p4a.id) if o.kind == "core"]
        await _score_all(s, a, subjects, [80, 70, 60])
        for oid in subjects:
            await ass.submit(s, oid, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        for oid in subjects:
            await ass.approve(s, oid, a.term1.id)
    mum = await _mother_account(sm, a, k[0], "mum.chidi@example.com")
    # A pupil with their own sign-in (from JSS 1 in practice; linked directly here).
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        from syntegra.iam.models import AppUser
        from syntegra.learners.models import Learner
        from tests.integration.test_learners import _user

        amaka = await _user(s, a, "amaka@example.org", "TCH", a.school)
        pid = (
            await s.execute(
                select(Learner.person_id)
                .where(Learner.id == k[1])
                .execution_options(syntegra_platform_bypass=True)
            )
        ).scalar_one()
        await s.execute(AppUser.__table__.update().where(AppUser.id == amaka).values(person_id=pid))
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await ass.publish_reports(s, a.p4a.id, a.term1.id)
    async with sm() as s:
        told = {
            (n.user_id, n.title, n.link)
            for n in (
                await s.execute(select(Notification).where(Notification.category == "results"))
            ).scalars()
        }
    titles = {(u, t) for u, t, _ in told}
    assert (mum, "Chidi's report card for First term is ready") in titles
    assert (amaka, "Your report card for First term is ready") in titles
    assert all(link and link.startswith("/report-cards/") for _, _, link in told)
    # A correction (the head's comment added) tells them again, saying so.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await ass.set_comment(s, k[0], a.term1.id, head="A fine term.")
        await ass.publish_reports(s, a.p4a.id, a.term1.id)
    async with sm() as s:
        again = [
            n.title
            for n in (
                await s.execute(
                    select(Notification).where(
                        Notification.category == "results", Notification.user_id == mum
                    )
                )
            ).scalars()
        ]
    assert "Chidi's report card for First term has been corrected" in again


async def test_online_tests_are_marked_and_post_to_the_sheet(sm, world, monkeypatch):
    a = await _course(sm, await _lms_world(sm, world))
    t1 = a.terms[0]
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        with pytest.raises(ValidationFailed, match="5 minutes to 4 hours"):
            await lms.create_assignment(s, a.course.id, _hw(time_limit_minutes=2))
        with pytest.raises(ValidationFailed, match="not a rubric"):
            await lms.create_assignment(s, a.course.id, _hw(time_limit_minutes=20, rubric_id=a.mth))
        plain = await lms.create_assignment(s, a.course.id, _hw(title="Homework"))
        with pytest.raises(Conflict, match="not an online test"):
            await ot.questions(s, plain.id)
        x = await lms.create_assignment(
            s, a.course.id,
            _hw(title="Test on indices", max_score=Decimal(6), time_limit_minutes=30,
                component="CA1", term_id=t1),
        )  # fmt: skip
        assert x.time_limit_minutes == 30
        with pytest.raises(ValidationFailed, match="add the test's questions"):
            await lms.set_assignment(s, x.id)
        for bad, why in (
            (dict(stem="?", options=["a", "b"], answer=0, marks=1), "write the question"),
            (dict(stem="2+2", options=["4"], answer=0, marks=1), "two to six options"),
            (dict(stem="2+2", options=["4", " 4 "], answer=0, marks=1), "must differ"),
            (dict(stem="2+2", options=["4", "5"], answer=2, marks=1), "which option is right"),
            (dict(stem="2+2", options=["4", "5"], answer=0, marks=0), "more than 0"),
            (dict(stem="2+2", options=["4", "5"], answer=0, marks="x"), "a number"),
        ):
            with pytest.raises(ValidationFailed, match=why):
                await ot.add_question(s, x.id, **bad)
        await ot.add_question(s, x.id, stem="What is 2 to the power 3?", options=["6", "8", "9"],
                              answer=1, marks=2)  # fmt: skip
        qs = await ot.add_question(s, x.id, stem="What is 10 to the power 0?",
                                   options=["0", "1", "10", "100"], answer=1, marks=2)  # fmt: skip
        with pytest.raises(ValidationFailed, match=r"worth 4\.00 marks in all"):
            await lms.set_assignment(s, x.id)
        extra = await ot.add_question(s, x.id, stem="A spare question", options=["a", "b"],
                                      answer=0, marks=1)  # fmt: skip
        await ot.remove_question(s, x.id, extra[-1].id)
        with pytest.raises(NotFound, match="question not found"):
            await ot.remove_question(s, x.id, extra[-1].id)
        monkeypatch.setattr(ot, "MAX_QUESTIONS", 2)
        with pytest.raises(Conflict, match="at most 2 questions"):
            await ot.add_question(s, x.id, stem="One too many", options=["a", "b"], answer=0,
                                  marks=1)  # fmt: skip
        monkeypatch.setattr(ot, "MAX_QUESTIONS", 100)
        await lms.update_assignment(
            s, x.id,
            _hw(title="Test on indices and powers", max_score=Decimal(6), time_limit_minutes=30,
                component="CA1", term_id=t1),
        )  # fmt: skip
        await ot.add_question(s, x.id, stem="What is 3 squared?", options=["6", "9"], answer=1,
                              marks=2)  # fmt: skip
        await lms.set_assignment(s, x.id)
        with pytest.raises(Conflict, match="added while the test is a draft"):
            await ot.add_question(s, x.id, stem="Late", options=["a", "b"], answer=0, marks=1)
        with pytest.raises(Conflict, match="fixed once the test is set"):
            await ot.remove_question(s, x.id, qs[0].id)
        with pytest.raises(Forbidden):
            await ot.start(s, x.id)  # only the learner sits it
    # Nneka sits the test: shuffled for her, never the answers; she gets them all right.
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        with pytest.raises(Forbidden):
            await ot.questions(s, x.id)
        with pytest.raises(Conflict, match="start the test first"):
            await ot.answer(s, x.id, qs[0].id, 0)
        with pytest.raises(Conflict, match="start the test first"):
            await ot.hand_in(s, x.id)
        with pytest.raises(Conflict, match="answer it on screen"):
            await lms.submit(s, x.id, text="my answers", files=[], store=None, scanner=None)
        paper = await ot.start(s, x.id)
        assert len(paper.questions) == 3 and not paper.submitted
        assert paper.deadline <= utcnow() + timedelta(minutes=30)
        assert not hasattr(paper.questions[0], "answer")
        teacher_view = {q.id: q for q in qs}
        async with sm() as s2, s2.begin(), as_(a, a.teacher, a.sec_scope):
            answers = {q.id: q for q in await ot.questions(s2, x.id)}
        for q in paper.questions:
            right = answers[q.id].options[answers[q.id].answer]
            paper = await ot.answer(s, x.id, q.id, q.options.index(right))
        with pytest.raises(ValidationFailed, match="one of the options"):
            await ot.answer(s, x.id, paper.questions[0].id, 9)
        with pytest.raises(NotFound, match="question not found"):
            await ot.answer(s, x.id, extra[-1].id, 0)
        done = await ot.hand_in(s, x.id)
        assert done.submitted and done.score == "6.00"
        assert (await ot.hand_in(s, x.id)).score == "6.00"  # handing in again changes nothing
        assert (await ot.start(s, x.id)).score == "6.00"  # one sitting only
        with pytest.raises(Conflict, match="handed in"):
            await ot.answer(s, x.id, paper.questions[0].id, 0)
        assert teacher_view  # (kept for readability above)
    # Kene starts, answers one wrongly, and runs out of time: the test hands itself in.
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        kp = await ot.start(s, x.id)
        q0 = kp.questions[0]
        right = answers[q0.id].options[answers[q0.id].answer]
        wrong = next(i for i, o in enumerate(q0.options) if o != right)
        await ot.answer(s, x.id, q0.id, wrong)
    later = utcnow() + timedelta(minutes=31)
    monkeypatch.setattr(ot, "utcnow", lambda: later)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        late = await ot.start(s, x.id)  # opening it after the time hands it in
        assert late.submitted and late.score == "0.00"
        with pytest.raises(Conflict, match="handed in"):
            await ot.answer(s, x.id, q0.id, 0)
    # The teacher sees the results and posts them to the result sheet's CA1.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        res = {r.learner_id: r for r in await ot.results(s, x.id)}
        assert (res[a.nn].state, res[a.nn].score, res[a.nn].right) == ("submitted", "6.00", 3)
        assert (res[a.kene].state, res[a.kene].score, res[a.kene].right) == ("submitted", "0.00", 0)
        v = await lms.get_assignment(s, x.id)
        grades = {ln.learner_id: ln.grade for ln in v.work}
        assert grades[a.nn].status == "released" and "Marked automatically" in grades[a.nn].feedback
        with pytest.raises(Conflict, match="marked automatically"):
            await lms.grade(s, x.id, a.nn, score=Decimal(1), levels=None, feedback=None)
        posted = await lms.post_to_results(s, x.id)
        assert posted.id == x.id
        sheet = await ass.get_sheet(s, a.mth, t1)
        ca1 = {ln.learner_id: ln.scores.get("CA1", {}).get("score") for ln in sheet.lines}
        assert ca1[a.nn] is not None and Decimal(ca1[a.nn]) > 0
    monkeypatch.setattr(ot, "utcnow", utcnow)
    # A second test: Nneka runs out of time while answering; Kene's sitting is handed in when
    # the teacher opens the results; a closed test cannot be started.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        w = await lms.create_assignment(
            s, a.course.id, _hw(title="Short test", max_score=Decimal(1), time_limit_minutes=5)
        )
        await ot.add_question(s, w.id, stem="One plus one", options=["2", "3"], answer=0, marks=1)
        await lms.set_assignment(s, w.id)
    for who in (a.nneka_u, a.kene_u):
        async with sm() as s, s.begin(), as_(a, who, a.sec_scope):
            wp = await ot.start(s, w.id)
    monkeypatch.setattr(ot, "utcnow", lambda: later)
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        with pytest.raises(Conflict, match="time is up"):
            await ot.answer(s, w.id, wp.questions[0].id, 0)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        assert {r.state for r in await ot.results(s, w.id)} == {"submitted"}
        await lms.close_assignment(s, w.id)
        z = await lms.create_assignment(
            s, a.course.id, _hw(title="Closed test", max_score=Decimal(1), time_limit_minutes=5)
        )
        await ot.add_question(s, z.id, stem="Two plus two", options=["4", "5"], answer=0, marks=1)
        await lms.set_assignment(s, z.id)
        await lms.close_assignment(s, z.id)
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        with pytest.raises(Conflict, match="not open"):
            await ot.start(s, z.id)
    # A test whose time has passed cannot be started.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        y = await lms.create_assignment(
            s, a.course.id, _hw(title="Old test", max_score=Decimal(1), time_limit_minutes=10,
                                due_at=_due(1)),
        )  # fmt: skip
        await ot.add_question(s, y.id, stem="One plus one", options=["2", "3"], answer=0, marks=1)
        await lms.set_assignment(s, y.id)
    monkeypatch.setattr(ot, "utcnow", lambda: utcnow() + timedelta(days=2))
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        with pytest.raises(Conflict, match="time for this test has passed"):
            await ot.start(s, y.id)


async def test_http_paper_marks_and_online_tests(client, sm, world, friday):  # noqa: F811
    a = await _class(sm, world, n=2)
    subjects = await _maths(sm, a)
    mth = subjects["MTH"]
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        paper = await ass.schedule_paper(
            s, ass.PaperIn(mth, a.term1.id, datetime(2026, 11, 20, 8), 60, component="EXAM")
        )

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    ada = await login("ada@central.example", a.school)
    other = await login("registrar@township.example", a.umu.scope_node_id)
    r = await client.get(f"/v1/exam-papers/{paper.id}/marks", headers=ada)
    assert r.status_code == 200 and r.json()["component"] == "EXAM", r.text
    r = await client.put(
        f"/v1/exam-papers/{paper.id}/marks",
        json={"marks": [{"learner_id": str(a.kids[0]), "score": "40"}]},
        headers=ada,
    )
    assert r.status_code == 200, r.text
    assert {ln["learner_id"]: ln["score"] for ln in r.json()["lines"]}[str(a.kids[0])] == "40.00"
    assert (await client.get(f"/v1/exam-papers/{paper.id}/marks", headers=other)).status_code == 404
    r = await client.post(
        "/v1/exam-papers",
        json={"offering_id": str(subjects["ENG"]), "term_id": str(a.term1.id),
              "starts_at": "2026-11-20T13:00:00", "duration_minutes": 60, "component": "EXAM"},
        headers=await login("head@central.example", a.school) | {"Idempotency-Key": "p1"},
    )  # fmt: skip
    assert r.status_code == 201 and r.json()["component"] == "EXAM", r.text


async def test_http_online_test_routes(client, sm, world):
    a = await _course(sm, await _lms_world(sm, world))

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.sec_scope),
        }

    uju = await login("uju@secondary.example")
    nneka = await login("nneka@example.org")
    r = await client.post(
        f"/v1/lms/courses/{a.course.id}/assignments",
        json={"title": "Quick test", "instructions": "Answer the two questions on screen.",
              "due_at": _due(2).isoformat() + "Z", "max_score": "2", "time_limit_minutes": 15},
        headers=uju,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    xid = r.json()["id"]
    for stem in ("One plus one", "Two plus two"):
        r = await client.post(
            f"/v1/lms/assignments/{xid}/questions",
            json={"stem": stem, "options": ["2", "4"], "answer": 0 if stem.startswith("One") else 1,
                  "marks": "1"},
            headers=uju,
        )  # fmt: skip
        assert r.status_code == 201, r.text
    qid = r.json()["items"][-1]["id"]
    assert (
        len((await client.get(f"/v1/lms/assignments/{xid}/questions", headers=uju)).json()["items"])
        == 2
    )
    r = await client.delete(f"/v1/lms/assignments/{xid}/questions/{qid}", headers=uju)
    assert len(r.json()["items"]) == 1
    await client.post(
        f"/v1/lms/assignments/{xid}/questions",
        json={"stem": "Two plus two", "options": ["2", "4"], "answer": 1, "marks": "1"},
        headers=uju,
    )
    assert (await client.post(f"/v1/lms/assignments/{xid}/set", headers=uju)).status_code == 200
    r = await client.post(f"/v1/lms/assignments/{xid}/test", headers=nneka)
    assert r.status_code == 200 and len(r.json()["questions"]) == 2, r.text
    q = r.json()["questions"][0]
    r = await client.put(
        f"/v1/lms/assignments/{xid}/test/answer",
        json={"question_id": q["id"], "option": 0},
        headers=nneka,
    )
    assert r.json()["questions"][0]["chosen"] == 0
    r = await client.post(f"/v1/lms/assignments/{xid}/test/hand-in", headers=nneka)
    assert r.json()["submitted"] is True and r.json()["score"] is not None
    r = await client.get(f"/v1/lms/assignments/{xid}/test/results", headers=uju)
    assert {x["state"] for x in r.json()["items"]} == {"submitted", "not_started"}
    assert (
        await client.get(f"/v1/lms/assignments/{xid}/test/results", headers=nneka)
    ).status_code == 403
