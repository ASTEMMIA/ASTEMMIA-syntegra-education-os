"""Curriculum delivery: schemes of work, lesson plans, cover, oversight and sign-off (ADR-037)."""

from datetime import date

import pytest
from sqlalchemy import select

from syntegra.academic import scheme
from syntegra.academic.models import AcademicPeriod, Offering
from syntegra.attendance import lessons
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.curriculum import api as cur
from syntegra.curriculum.models import LessonPlanEvent, TermReview
from syntegra.notifications.models import Notification
from tests.integration.test_attendance_exams import _class, friday, marks  # noqa: F401
from tests.integration.test_learners import _user
from tests.integration.test_lessons_absence import _maths
from tests.integration.test_staff import as_

FRI, THU = date(2026, 11, 20), date(2026, 11, 19)
TOPICS = (
    (2, "Whole numbers to 10,000"),
    (4, "Addition and subtraction"),
    (6, "Fractions"),
    (8, "Measurement of length"),
)
PLAN = cur.PlanIn(
    "Learners read and write numbers to 10,000.",
    "Place-value cards in pairs; class game; worked examples on the board.",
    "Place-value cards",
    "Five questions at the end of the lesson",
)


async def _titles(sm, user):
    async with sm() as s:
        rows = await s.execute(select(Notification.title).where(Notification.user_id == user))
        return sorted(rows.scalars())


async def _scheme(sm, a):
    """Primary 4 Mathematics gets four topics in the first term, written by the State's
    curriculum authority; Ada teaches Primary 4A's Mathematics."""
    subjects = await _maths(sm, a)
    a.mth = subjects["MTH"]
    a.eng = subjects["ENG"]
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.cura = await _user(s, a, "curriculum@state.example", "CURA", root)
    async with sm() as s, s.begin(), as_(a, a.cura, root):
        o = (await s.execute(select(Offering).where(Offering.id == a.mth))).scalar_one()
        e = (await s.execute(select(Offering).where(Offering.id == a.eng))).scalar_one()
        entry = await scheme.entry_for_offering(s, o)
        a.entry = entry.id
        a.topics = [await scheme.add_topic(s, entry.id, 1, w, t) for w, t in TOPICS]
        english = await scheme.entry_for_offering(s, e)
        a.english_topic = await scheme.add_topic(s, english.id, 1, 1, "Phonics: blends")
    return a


async def test_schemes_of_work(sm, world):
    a = await _class(sm, world)
    a = await _scheme(sm, a)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.cura, root):
        for args, match in (
            ((4, 1, "Algebra"), "term is 1 to 3"),
            ((1, 17, "Algebra"), "week is 1 to 16"),
            ((1, 2, "Ab"), "3 to 200 characters"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await scheme.add_topic(s, a.entry, *args)
        with pytest.raises(ValidationFailed, match="at most 1,000"):
            await scheme.add_topic(s, a.entry, 1, 2, "Place value", "x" * 1001)
        with pytest.raises(NotFound):
            await scheme.add_topic(s, a.english_topic.id, 1, 2, "Place value")
        # A second topic in week 2 goes after the first; moving it gives it the next place.
        extra = await scheme.add_topic(s, a.entry, 1, 2, "  Place   value ", "Read  numbers")
        assert (extra.week_no, extra.position, extra.title) == (2, 2, "Place value")
        moved = await scheme.edit_topic(s, extra.id, week=4, title="Place value", outcomes="")
        assert (moved.week_no, moved.position, moved.outcomes) == (4, 2, None)
        same = await scheme.edit_topic(s, extra.id, week=4, title="Place value again")
        assert same.position == 2
        assert [t.title for t in await scheme.topics(s, a.entry, 1)][:3] == [
            "Whole numbers to 10,000",
            "Addition and subtraction",
            "Place value again",
        ]
        await scheme.remove_topic(s, extra.id)
        with pytest.raises(NotFound):
            await scheme.get_topic(s, extra.id)
        listing = {x.subject_code: x for x in await scheme.entries(s, a.version, "P4")}
        assert listing["MTH"].topics_by_term == [4, 0, 0]
        assert listing["ENG"].topics_by_term == [1, 0, 0]
        with pytest.raises(NotFound):
            await scheme.entries(s, a.entry, "P4")
        assert await scheme.entry_scope(s, a.entry) == root
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        o = (await s.execute(select(Offering).where(Offering.id == a.mth))).scalar_one()
        t1 = (
            await s.execute(
                select(AcademicPeriod)
                .where(AcademicPeriod.id == a.term1.id)
                .execution_options(**scheme.BYPASS)
            )
        ).scalar_one()
        view = await scheme.offering_scheme(s, o, t1, FRI)
        assert (view.term_no, view.week_now, len(view.topics)) == (1, 10, 4)
        assert scheme.week_of(t1, date(2026, 9, 1)) is None
        assert scheme.week_of(t1, date(2027, 1, 30)) == scheme.weeks_in(t1)


async def test_lesson_plans_are_vetted(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    a = await _scheme(sm, a)
    first, second, third, _fourth = a.topics
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        [mine] = [x for x in await cur.my_subjects(s, [a.t1.id], FRI) if x.offering_id == a.mth]
        assert mine.in_curriculum and mine.week_now == 10 and mine.term_name == a.term1.name
        assert [(t.topic.title, t.status) for t in mine.topics][:2] == [
            ("Whole numbers to 10,000", None),
            ("Addition and subtraction", None),
        ]
        assert await cur.my_subjects(s, [], FRI) == []
        assert await cur.plan_for(s, a.mth, first.id) is None
        with pytest.raises(Forbidden, match="assigned teacher"):
            await cur.save_plan(s, [a.t2.id], a.mth, first.id, PLAN)
        with pytest.raises(ValidationFailed, match="not in this subject's scheme"):
            await cur.save_plan(s, [a.t1.id], a.mth, a.english_topic.id, PLAN)
        with pytest.raises(ValidationFailed, match="objectives: 10 to 2,000"):
            await cur.save_plan(s, [a.t1.id], a.mth, first.id, cur.PlanIn("Short", "x" * 20))
        with pytest.raises(ValidationFailed, match="resources: at most 1,000"):
            await cur.save_plan(
                s, [a.t1.id], a.mth, first.id, cur.PlanIn("x" * 20, "y" * 20, "z" * 1001)
            )
        p = await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        assert (p.status, p.topic, p.week_no, p.subject) == (
            "draft",
            "Whole numbers to 10,000",
            2,
            "Mathematics",
        )
        p = await cur.submit_plan(s, [a.t1.id], p.id)
        assert p.status == "submitted" and p.submitted_at is not None
        with pytest.raises(Conflict, match="is submitted, so it cannot"):
            await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        with pytest.raises(Conflict, match="only a draft"):
            await cur.submit_plan(s, [a.t1.id], p.id)
        with pytest.raises(Forbidden, match="someone else decides"):
            await cur.decide_plan(s, p.id, approve=True)
    assert await _titles(sm, a.head) == ["Lesson plan to approve: Mathematics, Primary 4A"]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        [waiting] = await cur.to_approve(s)
        assert waiting.id == p.id and waiting.author == "ada@central.example"
        with pytest.raises(ValidationFailed, match="say what to change"):
            await cur.decide_plan(s, p.id, approve=False, note="no")
        with pytest.raises(ValidationFailed, match="at most 500"):
            await cur.decide_plan(s, p.id, approve=False, note="x" * 501)
        p = await cur.decide_plan(s, p.id, approve=False, note="Add a starter activity.")
        assert p.status == "returned" and p.decided_by == "head@central.example"
        with pytest.raises(Conflict, match="only a submitted"):
            await cur.decide_plan(s, p.id, approve=True)
        with pytest.raises(Conflict, match="only an approved"):
            await cur.reopen_plan(s, [], p.id, "Change it", may_approve=True)
    assert await _titles(sm, a.ada) == ["Lesson plan returned: Mathematics, Primary 4A"]
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        p = await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        assert p.status == "draft"
        p = await cur.submit_plan(s, [a.t1.id], p.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        p = await cur.decide_plan(s, p.id, approve=True)
        assert p.status == "approved" and p.decision_note is None
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Conflict, match="is approved, so it cannot"):
            await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        with pytest.raises(Forbidden):
            await cur.reopen_plan(s, [a.t2.id], p.id, "Change it", may_approve=False)
        with pytest.raises(ValidationFailed, match="the reason"):
            await cur.reopen_plan(s, [a.t1.id], p.id, "no", may_approve=False)
        p = await cur.reopen_plan(s, [a.t1.id], p.id, "Adding homework", may_approve=False)
        assert p.status == "draft"
        p = await cur.submit_plan(s, [a.t1.id], p.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        p = await cur.decide_plan(s, p.id, approve=True, note="Good.")
        assert [e.action for e in p.events] == [
            "saved",
            "submitted",
            "returned",
            "saved",
            "submitted",
            "approved",
            "reopened",
            "submitted",
            "approved",
        ]
        assert p.events[2].note == "Add a starter activity." and p.events[2].by == (
            "head@central.example"
        )
        assert len({e.content_sha256 for e in p.events}) > 3
        assert (await cur.plan_for(s, a.mth, first.id)) == await cur.get_plan(s, p.id)
        assert await cur.to_approve(s) == []
        with pytest.raises(NotFound):
            await cur.get_plan(s, a.mth)
    async with sm() as s:
        count = (
            await s.execute(select(LessonPlanEvent.id).where(LessonPlanEvent.plan_id == p.id))
        ).all()
        assert len(count) == 9
    del second, third


async def test_oversight_and_sign_off(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    a = await _scheme(sm, a)
    k = a.kids
    first, second, third, _fourth = a.topics
    everyone = marks(k, "present", "present", "present")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        p = await cur.save_plan(s, [a.t1.id], a.mth, first.id, PLAN)
        await cur.submit_plan(s, [a.t1.id], p.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await cur.decide_plan(s, p.id, approve=True)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(ValidationFailed, match="which topic of the scheme"):
            await lessons.take_lesson(s, a.mth, FRI, 1, everyone)
        with pytest.raises(ValidationFailed, match="not in this subject's scheme"):
            await lessons.take_lesson(s, a.mth, FRI, 1, everyone, topic_id=a.english_topic.id)
        v = await lessons.take_lesson(s, a.mth, FRI, 1, everyone, topic_id=first.id)
        assert v.topic == "Whole numbers to 10,000" and v.assigned and v.cover_reason is None
        # Fractions on Thursday, with no plan at all; topics 2 was skipped.
        await lessons.take_lesson(s, a.mth, THU, 2, everyone, topic_id=third.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        v = await lessons.take_lesson(
            s, a.mth, FRI, 3, everyone, topic_id=first.id, cover_reason="Ada at a workshop"
        )
        assert not v.assigned and v.cover_reason == "Ada at a workshop"
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        p2 = await cur.save_plan(s, [a.t1.id], a.mth, second.id, PLAN)
        await cur.submit_plan(s, [a.t1.id], p2.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        view = await cur.oversight(s, a.aba.id, a.term1.id, FRI)
        assert (view.week_now, view.term_name) == (10, a.term1.name)
        rows = {r.offering_id: r for r in view.rows}
        m = rows[a.mth]
        assert m.teachers == ["Ada Okeke"] and m.in_curriculum
        assert (m.topics, m.due, m.taught, m.registers, m.cover, m.unplanned) == (4, 4, 2, 3, 1, 1)
        assert m.untaught_due == ["Addition and subtraction", "Measurement of length"]
        assert m.plans == {"approved": 1, "submitted": 1} and m.last_register == FRI
        assert m.flags == ["behind", "skipped", "unplanned", "cover"]
        e = rows[a.eng]
        assert "no_teacher" in e.flags and "quiet" in e.flags and "no_scheme" not in e.flags
        others = [r for r in view.rows if r.subject not in (m.subject, e.subject)]
        assert others and all("no_scheme" in r.flags for r in others if r.in_curriculum)
        [c] = view.cover_lessons
        assert (c.on_date, c.period_no, c.taken_by, c.reason) == (
            FRI,
            3,
            "head@central.example",
            "Ada at a workshop",
        )
        [w] = view.waiting
        assert (w.topic, w.overdue, w.author) == (
            "Addition and subtraction",
            False,
            "ada@central.example",
        )
        assert view.findings == sum(len(r.flags) for r in view.rows)
        assert view.flag_labels["quiet"].startswith("no lesson register")
        with pytest.raises(Conflict, match="1 lesson plan"):
            await cur.sign_off(s, a.aba.id, a.term1.id, "Teaching reviewed.", FRI)
        await cur.decide_plan(s, p2.id, approve=True)
        with pytest.raises(ValidationFailed, match="statement"):
            await cur.sign_off(s, a.aba.id, a.term1.id, "OK", FRI)
        r = await cur.sign_off(
            s, a.aba.id, a.term1.id, "Mathematics to catch up on topic 2 next week.", FRI
        )
        assert r.by == "head@central.example" and r.findings == view.findings
        again = await cur.oversight(s, a.aba.id, a.term1.id, FRI)
        assert [x.id for x in again.reviews] == [r.id] and again.waiting == []
        with pytest.raises(NotFound):
            await cur.oversight(s, a.aba.id, a.mth, FRI)
        # A term not yet started: nothing is due and nothing is quiet.
        later = await cur.oversight(s, a.aba.id, a.term2.id, FRI)
        assert later.week_now is None and all(r.due == 0 for r in later.rows)
        assert all("quiet" not in r.flags for r in later.rows)
    async with sm() as s:
        [saved] = (await s.execute(select(TermReview))).scalars().all()
        assert '"flags": ["behind", "skipped", "unplanned", "cover"]' in saved.snapshot


async def test_http(client, sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    a = await _scheme(sm, a)
    root = a.tenant.root_scope_node_id
    n = iter(range(100))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"c{next(n)}"}

    cura = await login("curriculum@state.example", root)
    head = await login("head@central.example", a.school)
    ada = await login("ada@central.example", a.school)
    # Schemes: written by the curriculum authority, read by teachers and heads.
    r = await client.get(f"/v1/curricula/{a.version}/years/p4/scheme", headers=ada)
    assert r.status_code == 200 and any(x["subject_code"] == "MTH" for x in r.json()["items"])
    r = await client.get(f"/v1/curriculum-entries/{a.entry}/topics?term=1", headers=head)
    assert [t["week_no"] for t in r.json()["items"]] == [2, 4, 6, 8]
    topic = {"term": 1, "week": 9, "title": "Revision", "outcomes": "Recall the term's work"}
    r = await client.post(f"/v1/curriculum-entries/{a.entry}/topics", json=topic, headers=k(head))
    assert r.status_code == 403  # the State's scheme is written at the State
    r = await client.post(f"/v1/curriculum-entries/{a.entry}/topics", json=topic, headers=k(cura))
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    r = await client.put(
        f"/v1/scheme-topics/{tid}", json={"week": 10, "title": "Revision"}, headers=k(cura)
    )
    assert r.status_code == 200 and r.json()["week_no"] == 10
    r = await client.delete(f"/v1/scheme-topics/{tid}", headers=k(head))
    assert r.status_code == 403
    assert (await client.delete(f"/v1/scheme-topics/{tid}", headers=k(cura))).status_code == 204
    # Plans: the teacher writes and submits; the head decides.
    r = await client.get("/v1/me/lesson-plans", params={"on": "2026-11-20"}, headers=ada)
    [mine] = [x for x in r.json()["items"] if x["offering_id"] == str(a.mth)]
    first = mine["topics"][0]["topic"]["id"]
    path = f"/v1/offerings/{a.mth}/topics/{first}/plan"
    assert (await client.get(path, headers=ada)).json() is None
    body = {"objectives": "Read numbers to 10,000.", "activities": "Place-value cards in pairs."}
    r = await client.put(path, json=body, headers=k(ada))
    assert r.status_code == 200 and r.json()["status"] == "draft", r.text
    pid = r.json()["id"]
    assert (await client.put(path, json=body, headers=k(head))).status_code == 403
    r = await client.post(f"/v1/lesson-plans/{pid}/submit", headers=k(ada))
    assert r.json()["status"] == "submitted"
    assert (await client.get("/v1/lesson-plans", headers=ada)).status_code == 403
    r = await client.get("/v1/lesson-plans", headers=head)
    assert [x["id"] for x in r.json()["items"]] == [pid]
    r = await client.post(
        f"/v1/lesson-plans/{pid}/decision", json={"approve": True}, headers=k(ada)
    )
    assert r.status_code == 403
    r = await client.post(
        f"/v1/lesson-plans/{pid}/decision", json={"approve": True}, headers=k(head)
    )
    assert r.json()["status"] == "approved"
    r = await client.post(
        f"/v1/lesson-plans/{pid}/reopen", json={"reason": "Add homework"}, headers=k(ada)
    )
    assert r.json()["status"] == "draft"
    await client.post(f"/v1/lesson-plans/{pid}/submit", headers=k(ada))
    r = await client.post(
        f"/v1/lesson-plans/{pid}/decision", json={"approve": True}, headers=k(head)
    )
    r = await client.post(
        f"/v1/lesson-plans/{pid}/reopen", json={"reason": "Head's change"}, headers=k(head)
    )
    assert r.json()["status"] == "draft"
    r = await client.get(f"/v1/lesson-plans/{pid}", headers=head)
    assert len(r.json()["events"]) == 7
    # Oversight and sign-off are the head's.
    url = f"/v1/institutions/{a.aba.id}/curriculum-oversight"
    assert (
        await client.get(url, params={"term_id": str(a.term1.id)}, headers=ada)
    ).status_code == 403
    r = await client.get(url, params={"term_id": str(a.term1.id)}, headers=head)
    assert r.status_code == 200 and r.json()["findings"] > 0
    review = {"term_id": str(a.term1.id), "statement": "Teaching reviewed with the staff."}
    r = await client.post(f"/v1/institutions/{a.aba.id}/term-reviews", json=review, headers=k(ada))
    assert r.status_code == 403
    r = await client.post(f"/v1/institutions/{a.aba.id}/term-reviews", json=review, headers=k(head))
    assert r.status_code == 201 and r.json()["by"] == "head@central.example", r.text
