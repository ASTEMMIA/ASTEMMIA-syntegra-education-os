"""Behaviour, wellbeing checks and interventions (CEDA §8.6, ADR-042)."""

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import update

from syntegra.attendance import api as att
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.notifications import api as notifications
from syntegra.wellbeing import api as well
from syntegra.wellbeing.models import Intervention
from tests.integration.test_attendance_exams import FRIDAY, _class, marks
from tests.integration.test_learners import _user, pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_portal import _secondary
from tests.integration.test_staff import CRYPTO, as_

NOW = datetime(2026, 11, 23, 9, 0)  # the Monday after the register was taken
DAY = NOW.date()
FRI = FRIDAY.date()


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(well, "utcnow", lambda: NOW)
    monkeypatch.setattr(well, "today", lambda: DAY)
    monkeypatch.setattr(att, "local_now", lambda: FRIDAY)


async def _school(sm, world):
    """Primary 4A at Aba (Ada is class teacher; Chidi, Amaka and Tobe), the head, a pastoral
    lead, a DSL, a teacher at Umuahia, and Chidi's mother with a parent account."""
    a = await _class(sm, world)
    a.chidi, a.amaka, a.tobe = a.kids
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.past = await _user(s, a, "pastoral@central.example", "PAST", a.school)
        a.dsl = await _user(s, a, "dsl@central.example", "DSL", a.school)
        a.tch_umu = await _user(s, a, "teacher@township.example", "TCH", a.umu.scope_node_id)
    a.mother = await _mother_account(sm, a, a.chidi, "ngozi@example.org")
    return a


async def _event(sm, a, learner, kind="negative", category="disruption", points=1, user=None):
    async with sm() as s, s.begin(), as_(a, user or a.ada, a.school):
        return await well.record_event(
            s, learner_id=learner, kind=kind, category=category, points=points, link="/behaviour"
        )


async def _inbox(sm, a, user):
    async with sm() as s, s.begin(), as_(a, user, a.school):
        return [n.title for n in (await notifications.my_notifications(s))["items"]]


async def test_behaviour_events(sm, world, clock):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        for kw, err in (
            ({"kind": "neutral", "category": "effort"}, "positive or negative"),
            ({"kind": "positive", "category": "lateness"}, "a positive event is one of"),
            ({"kind": "negative", "category": "kindness"}, "a negative event is one of"),
            ({"kind": "positive", "category": "effort", "points": 6}, "1 to 5"),
            (
                {"kind": "positive", "category": "effort", "occurred_at": NOW + timedelta(hours=1)},
                "future",
            ),
            ({"kind": "positive", "category": "effort", "note": "x" * 501}, "at most 500"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await well.record_event(s, learner_id=a.chidi, **kw)
        with pytest.raises(NotFound, match="not enrolled"):
            await well.record_event(s, learner_id=uuid.uuid4(), kind="negative", category="damage")
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu.scope_node_id):
        with pytest.raises(Forbidden, match="your own school"):
            await well.record_event(s, learner_id=a.chidi, kind="positive", category="effort")

    # Ten five-point rewards: Chidi's mother is told once, as he passes 50.
    for _ in range(10):
        v = await _event(sm, a, a.chidi, "positive", "effort", 5)
    assert (v.class_name, v.recorded_by_name, v.points) == ("Primary 4A", "ada@central.example", 5)
    assert await _inbox(sm, a, a.mother) == ["Chidi has reached 50 reward points"]

    # A third incident in a week tells the intervention leads (not the teacher who recorded it).
    first = await _event(sm, a, a.chidi)
    await _event(sm, a, a.chidi, category="homework")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        third = await well.record_event(
            s,
            learner_id=a.chidi,
            kind="negative",
            category="other",
            note="  Threw a chair.  ",
            class_group_id=a.p4a.id,
            occurred_at=NOW - timedelta(hours=1),
        )
    assert third.note == "Threw a chair."
    assert await _inbox(sm, a, a.past) == ["Chidi Eze has had 3 behaviour incidents this week"]
    assert await _inbox(sm, a, a.ada) == []
    await _event(sm, a, a.chidi, category="lateness")  # the fourth does not tell them again
    assert len(await _inbox(sm, a, a.past)) == 1
    # Recorded by the pastoral lead, the class teacher is told instead.
    for _ in range(3):
        await _event(sm, a, a.amaka, user=a.past)
    assert await _inbox(sm, a, a.ada) == ["Amaka Obi has had 3 behaviour incidents this week"]

    # Withdrawn by whoever recorded it, or the head; never deleted.
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        with pytest.raises(Forbidden, match="who recorded it"):
            await well.withdraw_event(s, first.id, reason="Not him; it was Tobe.")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(ValidationFailed, match="reason"):
            await well.withdraw_event(s, first.id, reason="no")
        with pytest.raises(NotFound):
            await well.withdraw_event(s, uuid.uuid4(), reason="Not him at all.")
        gone = await well.withdraw_event(s, first.id, reason="Not him; it was Tobe.")
        assert gone.withdrawn and not gone.can_withdraw
        with pytest.raises(Conflict, match="already withdrawn"):
            await well.withdraw_event(s, first.id, reason="Not him; it was Tobe.")
        view = await well.learner_behaviour(s, a.chidi)
        assert (view.totals.positive, view.totals.negative) == (50, 3)
        assert view.totals.negative_30_days == 3 and view.class_name == "Primary 4A"
        assert view.checks is None and view.interventions is None and not view.can_exclude
        assert len(view.events) == 14 and sum(e.withdrawn for e in view.events) == 1
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        head = await well.withdraw_event(s, third.id, reason="Recorded twice by mistake.")
        assert head.withdrawn
        view = await well.learner_behaviour(s, a.chidi)
        assert view.can_exclude and view.checks == [] and view.interventions == []
        assert all(e.can_withdraw for e in view.events if not e.withdrawn)
        school = await well.school_behaviour(s)
        assert len(school.recent) == 17
        assert [(w.learner_name, w.negative_events) for w in school.watch] == [("Amaka Obi", 3)]
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu.scope_node_id):
        with pytest.raises(Forbidden):
            await well.learner_behaviour(s, a.chidi)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        [fam] = await well.family_behaviour(s, [a.chidi])
        assert fam.learner_name == "Chidi Eze" and len(fam.events) == 12
        assert not any(e.withdrawn for e in fam.events)
        # A learner not yet in a class: no class teacher to tell, only the intervention leads.
        new = await lrn.register_direct(
            s, CRYPTO, a.aba.id, pupil("Uche", "Kalu"), lrn.EnrolIn(a.s1.id, "P4")
        )
    for _ in range(3):
        v = await _event(sm, a, new.learner_id)
    assert v.class_name is None
    assert (await _inbox(sm, a, a.past))[0] == "Uche Kalu has had 3 behaviour incidents this week"
    # Without a signed-in user (a system job), nobody holds a right.
    async with sm() as s, s.begin():
        with (
            use_context(RequestContext(a.tenant.id, a.school, None, system=True)),
            pytest.raises(Forbidden),
        ):
            await well.learner_behaviour(s, a.chidi)


async def test_sanctions(sm, world, clock):
    a = await _school(sm, world)
    incident = await _event(sm, a, a.chidi)
    reward = await _event(sm, a, a.chidi, "positive", "effort")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        for kw, err in (
            ({"kind": "expulsion"}, "a sanction is a warning"),
            ({"kind": "warning", "reason": "no"}, "reason"),
            ({"kind": "warning", "on_date": DAY - timedelta(days=1)}, "in the past"),
            ({"kind": "detention"}, "10 to 180 minutes"),
            ({"kind": "detention", "minutes": 240}, "10 to 180 minutes"),
            ({"kind": "suspension"}, "1 to 20 school days"),
            ({"kind": "warning", "event_id": reward.id}, "follow one of"),
        ):
            kw.setdefault("reason", "Disrupted the lesson")
            with pytest.raises(ValidationFailed, match=err):
                await well.set_sanction(s, learner_id=a.chidi, **kw)
        with pytest.raises(ValidationFailed, match="follow one of"):
            await well.set_sanction(
                s, learner_id=a.amaka, kind="warning", reason="Not hers", event_id=incident.id
            )
        with pytest.raises(Forbidden, match="only the head"):
            await well.set_sanction(
                s, learner_id=a.chidi, kind="suspension", reason="Fighting", days=2
            )
        warning = await well.set_sanction(
            s, learner_id=a.chidi, kind="warning", reason="Disrupted the lesson"
        )
        assert (warning.status, warning.parents_told, warning.minutes) == ("set", False, None)
        detention = await well.set_sanction(
            s,
            learner_id=a.chidi,
            kind="detention",
            reason="Disrupted the lesson again",
            minutes=30,
            days=9,
            event_id=incident.id,
        )
        assert (detention.minutes, detention.days, detention.parents_told) == (30, None, True)
        later = await well.set_sanction(
            s,
            learner_id=a.chidi,
            kind="detention",
            reason="Homework not done",
            minutes=20,
            on_date=DAY + timedelta(days=2),
        )
        amaka = await well.set_sanction(
            s, learner_id=a.amaka, kind="detention", reason="Late three times", minutes=15
        )
        assert not amaka.parents_told  # no parent account to tell
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        susp = await well.set_sanction(
            s,
            learner_id=a.chidi,
            kind="suspension",
            reason="Fighting in the playground",
            days=3,
            on_date=DAY + timedelta(days=1),
        )
        assert susp.days == 3 and susp.decided_by_name == "head@central.example"
    assert await _inbox(sm, a, a.mother) == [
        "Chidi has a suspension of 3 school days from 24 November",
        "Chidi has a 20-minute detention on 25 November",
        "Chidi has a 30-minute detention on 23 November",
    ]

    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        with pytest.raises(ValidationFailed, match="served, missed or cancelled"):
            await well.close_sanction(s, detention.id, status="forgiven")
        with pytest.raises(ValidationFailed, match="note"):
            await well.close_sanction(s, detention.id, status="missed")
        with pytest.raises(NotFound):
            await well.close_sanction(s, uuid.uuid4(), status="served")
        with pytest.raises(ValidationFailed, match="only be cancelled"):
            await well.close_sanction(s, warning.id, status="served")
        with pytest.raises(ValidationFailed, match="on or after"):
            await well.close_sanction(s, later.id, status="served")
        with pytest.raises(Forbidden, match="who set it"):
            await well.close_sanction(s, later.id, status="cancelled", note="Homework found")
        served = await well.close_sanction(s, detention.id, status="served")
        assert served.status == "served" and served.closing_note is None
        with pytest.raises(Conflict, match="already served"):
            await well.close_sanction(s, detention.id, status="missed", note="Went home early")
        missed = await well.close_sanction(s, amaka.id, status="missed", note="Went home early")
        assert missed.closing_note == "Went home early"
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        gone = await well.close_sanction(s, later.id, status="cancelled", note="Homework found")
        assert gone.status == "cancelled"
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await well.close_sanction(s, warning.id, status="cancelled", note="Apologised in class")
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu.scope_node_id):
        with pytest.raises(Forbidden, match="learner's school"):
            await well.close_sanction(s, susp.id, status="served")
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        [fam] = await well.family_behaviour(s, [a.chidi])
        # Warnings and cancelled sanctions are not shown to the family.
        assert [x.kind for x in fam.sanctions] == ["suspension", "detention"]


async def test_wellbeing_checks(sm, world, clock):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(ValidationFailed, match="1 to 5"):
            await well.check_in(s, learner_id=a.chidi, mood=0, by_learner=True)
        with pytest.raises(NotFound, match="not enrolled"):
            await well.check_in(s, learner_id=uuid.uuid4(), mood=3, by_learner=True)
        low = await well.check_in(s, learner_id=a.chidi, mood=2, by_learner=True, link="/w")
        assert low.flagged and low.given_by == "learner" and low.recorded_by_name is None
        with pytest.raises(Conflict, match="already checked in"):
            await well.check_in(s, learner_id=a.chidi, mood=4, by_learner=True)
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu.scope_node_id):
        with pytest.raises(Forbidden):
            await well.check_in(s, learner_id=a.chidi, mood=3)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        fine = await well.check_in(s, learner_id=a.chidi, mood=4, note="  Cheerful  ")
        assert not fine.flagged and fine.recorded_by_name == "ada@central.example"
        talk = await well.check_in(
            s, learner_id=a.amaka, mood=4, wants_to_talk=True, note="Asked to see someone"
        )
        assert talk.flagged
    assert await _inbox(sm, a, a.past) == [
        "Amaka Obi would like to talk to someone",
        "Chidi Eze is not feeling good today",
    ]
    assert await _inbox(sm, a, a.ada) == []  # teachers record; pastoral staff follow up

    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Forbidden, match="pastoral staff"):
            await well.follow_up(s, low.id, note="Spoke with him at break")
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        assert [c.learner_name for c in await well.checks_to_follow_up(s)] == [
            "Chidi Eze",
            "Amaka Obi",
        ]
        with pytest.raises(ValidationFailed, match="what you did"):
            await well.follow_up(s, low.id, note="ok")
        with pytest.raises(NotFound):
            await well.follow_up(s, uuid.uuid4(), note="Spoke with him at break")
        done = await well.follow_up(s, low.id, note="Spoke with him at break")
        assert done.followed_up_by_name == "pastoral@central.example"
        with pytest.raises(Conflict, match="already been followed up"):
            await well.follow_up(s, low.id, note="Spoke with him again")
        assert [c.learner_name for c in await well.checks_to_follow_up(s)] == ["Amaka Obi"]
        view = await well.learner_behaviour(s, a.chidi)
        assert [c.mood for c in view.checks] == [4, 2]
        [mine] = await well.my_checks(s, a.chidi)
        assert mine.mood == 2 and mine.follow_up_note is None and mine.followed_up_at


async def test_interventions(sm, world, clock):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, FRI, "am", marks(a.kids, "present", "late", "absent"))
        await att.take_register(
            s, a.p4a.id, FRI, "pm", marks(a.kids, "present", "absent", "absent")
        )
    await _event(sm, a, a.chidi, points=2)
    await _event(sm, a, a.chidi, points=3)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await well.check_in(s, learner_id=a.amaka, mood=2, by_learner=True)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await well.check_in(s, learner_id=a.amaka, mood=3)
        assert await well.measure_value(s, a.tobe, "attendance_rate", DAY) == 0.0
        assert await well.measure_value(s, a.amaka, "attendance_rate", DAY) == 0.5
        assert await well.measure_value(s, a.chidi, "negative_points", DAY) == 5.0
        assert await well.measure_value(s, a.amaka, "wellbeing_mood", DAY) == 2.5
        assert await well.measure_value(s, a.chidi, "wellbeing_mood", DAY) is None
        assert await well.measure_value(s, a.chidi, "none", DAY) is None
        with pytest.raises(Forbidden, match="your own school"):
            await well.start_intervention(
                s,
                learner_id=a.tobe,
                area="attendance",
                reason="Absent all day Friday",
                plan="Daily phone call home",
                measure="none",
            )

    base = {
        "learner_id": a.tobe,
        "area": "attendance",
        "reason": "Absent all day Friday",
        "plan": "Morning check-in with the pastoral lead; call home on any absence.",
        "measure": "attendance_rate",
        "target": 0.95,
    }
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        for kw, err in (
            ({"area": "sport"}, "the area is one of"),
            ({"measure": "height"}, "the measure is one of"),
            ({"reason": "no"}, "reason"),
            ({"plan": "call"}, "plan"),
            ({"target": None}, "aims for"),
            ({"target": 1.5}, "0 to 1"),
            ({"measure": "wellbeing_mood", "target": 6}, "1 to 5"),
            ({"owner_id": a.ada}, "owner must be"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await well.start_intervention(s, **(base | kw))
        tobe = await well.start_intervention(s, **base, owner_id=a.past, link="/wellbeing")
        row = tobe.intervention
        assert (row.baseline, row.target, row.owner_name) == (0.0, 0.95, "pastoral@central.example")
        assert row.review_due == DAY + timedelta(days=42) and not row.overdue
        chidi = await well.start_intervention(
            s,
            **(
                base
                | {
                    "learner_id": a.chidi,
                    "area": "behaviour",
                    "measure": "negative_points",
                    "target": 0,
                }
            ),
        )
        assert chidi.intervention.baseline == 5.0 and chidi.current == 5.0
        plain = await well.start_intervention(
            s, **(base | {"learner_id": a.amaka, "area": "learning", "measure": "none"})
        )
        assert plain.intervention.baseline is None and plain.intervention.target is None
    assert await _inbox(sm, a, a.past) == [
        "You are the lead for an intervention for Tobe Nwosu",
        "Amaka Obi is not feeling good today",
    ]
    # With a behaviour intervention open, more incidents do not raise the alarm again.
    for _ in range(3):
        await _event(sm, a, a.chidi)
    assert len(await _inbox(sm, a, a.past)) == 2

    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Forbidden, match="run interventions"):
            await well.get_intervention(s, row.id)
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        with pytest.raises(NotFound):
            await well.get_intervention(s, uuid.uuid4())
        for kw, err in (
            ({"kind": "chat"}, "a note is one of"),
            ({"text": "x"}, "2 to 2000"),
            ({"on_date": DAY + timedelta(days=1)}, "future"),
            ({"on_date": DAY - timedelta(days=1)}, "before the intervention"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await well.add_note(s, row.id, **({"kind": "session", "text": "Met"} | kw))
        v = await well.add_note(s, row.id, kind="session", text="Met Tobe at the gate")
        v = await well.add_note(s, row.id, kind="review", text="Called home twice this week")
        assert [(n.kind, n.value) for n in v.notes] == [("review", 0.0), ("session", None)]
        assert v.notes[0].recorded_by_name == "pastoral@central.example"
        await s.execute(
            update(Intervention)
            .where(Intervention.id == chidi.intervention.id)
            .values(review_due=DAY - timedelta(days=1))
        )
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        rows = await well.interventions(s)
        assert (rows[0].learner_name, rows[0].overdue) == ("Chidi Eze", True)
        assert len(rows) == 3
        with pytest.raises(ValidationFailed, match="outcome is one of"):
            await well.close_intervention(s, row.id, outcome="done", note="All good now")
        with pytest.raises(ValidationFailed, match="what came of it"):
            await well.close_intervention(s, row.id, outcome="met", note="ok")
        closed = await well.close_intervention(s, row.id, outcome="not_met", note="Still absent")
        assert closed.intervention.status == "closed" and closed.closed_on == DAY
        assert closed.current == 0.0 and closed.intervention.outcome_value == 0.0
        with pytest.raises(Conflict, match="already closed"):
            await well.close_intervention(s, row.id, outcome="met", note="Changed my mind")
        with pytest.raises(Conflict, match="closed"):
            await well.add_note(s, row.id, kind="note", text="Too late")
        await well.close_intervention(s, plain.intervention.id, outcome="met", note="Caught up")
        assert len(await well.interventions(s)) == 1
        assert len(await well.interventions(s, include_closed=True)) == 3
        assert len((await well.learner_behaviour(s, a.chidi)).interventions) == 1

        got = await well.summary(s, [a.aba.id, a.umu.id])
        assert (got.positive_points_30_days, got.negative_points_30_days) == (0, 8)
        assert (got.checks_30_days, got.checks_to_follow_up) == (2, 1)
        assert (got.open_interventions, got.reviews_overdue) == (1, 1)
        assert (got.closed_90_days, got.met_90_days) == (2, 1)
        assert await well.summary(s, []) == well.Summary(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


async def test_http(client, sm, world, clock):
    a = await _school(sm, world)
    n = iter(range(200))

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    ada = await login("ada@central.example", a.school)
    head = await login("head@central.example", a.school)
    past = await login("pastoral@central.example", a.school)
    mum = await login("ngozi@example.org")

    ev = {"learner_id": str(a.chidi), "kind": "negative", "category": "disruption"}
    r = await client.post("/v1/behaviour/events", json=ev, headers=k(ada))
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    r = await client.post(
        f"/v1/behaviour/events/{eid}/withdraw", json={"reason": "Wrong child"}, headers=k(ada)
    )
    assert r.json()["withdrawn"] is True
    r = await client.post("/v1/behaviour/events", json=ev, headers=k(ada))
    sanction = {"learner_id": str(a.chidi), "kind": "detention", "reason": "Talking", "minutes": 20}
    r = await client.post("/v1/behaviour/sanctions", json=sanction, headers=k(ada))
    assert r.status_code == 201 and r.json()["parents_told"] is True
    sid = r.json()["id"]
    r = await client.post(
        f"/v1/behaviour/sanctions/{sid}/close", json={"status": "served"}, headers=k(ada)
    )
    assert r.json()["status"] == "served"
    assert (await client.get("/v1/behaviour", headers=mum)).status_code == 403
    r = await client.get("/v1/behaviour", headers=head)
    assert len(r.json()["recent"]) == 2
    r = await client.get(f"/v1/behaviour/learners/{a.chidi}", headers=head)
    assert r.json()["totals"]["negative"] == 1
    r = await client.get("/v1/my/behaviour", headers=mum)
    [fam] = r.json()["items"]
    assert fam["learner_name"] == "Chidi Eze" and len(fam["events"]) == 1
    assert (await client.get("/v1/my/behaviour", headers=ada)).status_code == 403
    assert (await client.get("/v1/my/wellbeing", headers=ada)).status_code == 403

    r = await client.post("/v1/wellbeing/checks", json={"mood": 3}, headers=k(ada))
    assert r.status_code == 404
    r = await client.post(
        "/v1/wellbeing/checks", json={"learner_id": str(a.chidi), "mood": 1}, headers=k(ada)
    )
    assert r.status_code == 201 and r.json()["flagged"] is True
    assert (await client.get("/v1/wellbeing/checks", headers=ada)).status_code == 403
    [c] = (await client.get("/v1/wellbeing/checks", headers=past)).json()["items"]
    r = await client.post(
        f"/v1/wellbeing/checks/{c['id']}/follow-up",
        json={"note": "Talked at lunch"},
        headers=k(past),
    )
    assert r.json()["follow_up_note"] == "Talked at lunch"

    body = {
        "learner_id": str(a.chidi),
        "area": "wellbeing",
        "reason": "Low mood this week",
        "plan": "Weekly check-in with the pastoral lead",
        "measure": "wellbeing_mood",
        "target": 4,
    }
    assert (await client.get("/v1/interventions", headers=ada)).status_code == 403
    r = await client.post("/v1/interventions", json=body, headers=k(past))
    assert r.status_code == 201, r.text
    iid = r.json()["intervention"]["id"]
    assert r.json()["intervention"]["baseline"] == 1.0
    r = await client.post(
        f"/v1/interventions/{iid}/notes", json={"kind": "session", "text": "Met"}, headers=k(past)
    )
    assert r.status_code == 201
    assert (await client.get(f"/v1/interventions/{iid}", headers=past)).json()["plan"]
    r = await client.get("/v1/interventions?status=all", headers=past)
    assert len(r.json()["items"]) == 1
    r = await client.post(
        f"/v1/interventions/{iid}/close",
        json={"outcome": "partly_met", "note": "Better most days"},
        headers=k(past),
    )
    assert r.json()["intervention"]["outcome"] == "partly_met"
    r = await client.get("/v1/monitoring/overview", headers=head)
    assert r.json()["behaviour"]["detentions_30_days"] == 1


async def test_a_learner_checks_in(client, sm, world, clock):
    a = await _secondary(sm, world)
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec.scope_node_id):
        await lrn.give_student_account(
            s, a.nneka.learner_id, "nneka@example.org", sign_in_url="http://t/app/"
        )
        other = await lrn.register_direct(
            s,
            CRYPTO,
            a.sec.id,
            pupil("Ify", "Ude", date(2011, 1, 1), guardian_phone="08035550009"),
            lrn.EnrolIn(a.s1.id, "SSS1", class_id=a.ss1.id),
        )
    r = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": "nneka@example.org"}
    )
    me = {"Authorization": f"Bearer {r.json()['access_token']}", "Idempotency-Key": "c1"}
    r = await client.post(
        "/v1/wellbeing/checks", json={"mood": 3, "learner_id": str(other.learner_id)}, headers=me
    )
    assert r.status_code == 404
    r = await client.post(
        "/v1/wellbeing/checks",
        json={"mood": 2, "wants_to_talk": True},
        headers=me | {"Idempotency-Key": "c2"},
    )
    assert r.status_code == 201 and r.json()["given_by"] == "learner"
    [mine] = (await client.get("/v1/my/wellbeing", headers=me)).json()["items"]
    assert mine["mood"] == 2
    [own] = (await client.get("/v1/my/behaviour", headers=me)).json()["items"]
    assert own["learner_name"] == "Nneka Agu" and own["events"] == []
