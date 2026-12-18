"""Attendance, complete (ADR-063): the school day, codes and lateness, follow-up, early
leavers, the fire roll, off-site registers, persistent absence and interventions, missing
registers, analytics, the State's return, and isolation between schools."""

from datetime import date, time, timedelta

import pytest
from sqlalchemy import select

from syntegra.attendance import api as att
from syntegra.attendance import smis
from syntegra.attendance.models import AttendanceCorrection
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.notifications.models import Notification
from tests.audit_helpers import verify_all_days
from tests.integration.test_attendance_exams import FRIDAY, _class
from tests.integration.test_staff import as_

THURSDAY = date(2026, 11, 19)


@pytest.fixture
def friday(monkeypatch):
    monkeypatch.setattr(att, "local_now", lambda: FRIDAY)


def P(kind, code, label, a, b, closes=None):
    return smis.PeriodView(
        kind,
        code,
        label,
        time.fromisoformat(a),
        time.fromisoformat(b),
        time.fromisoformat(closes) if closes else None,
    )


async def test_school_day_and_codes(sm, world, friday):
    a = await _class(sm, world, n=1)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        plan = await smis.day_plan(s, a.aba.id)
        assert plan.default and plan.session("am").register_closes_at == time(8, 30)
        with pytest.raises(ValidationFailed, match="morning \\(am\\) and an afternoon"):
            await smis.set_day_plan(
                s,
                a.aba.id,
                [
                    P("session", "am", "AM", "07:45", "12:00", "08:15"),
                    P("lesson", "P1", "One", "08:00", "08:40"),
                ],
            )
        with pytest.raises(ValidationFailed, match="register closes during the session"):
            await smis.set_day_plan(
                s,
                a.aba.id,
                [
                    P("session", "am", "AM", "07:45", "12:00", "12:30"),
                    P("session", "pm", "PM", "12:30", "14:00", "12:40"),
                ],
            )
        with pytest.raises(ValidationFailed, match="Period 1 and Period 2 overlap"):
            await smis.set_day_plan(
                s,
                a.aba.id,
                [
                    P("session", "am", "AM", "07:45", "12:00", "08:15"),
                    P("session", "pm", "PM", "12:30", "14:00", "12:40"),
                    P("lesson", "P1", "Period 1", "08:00", "08:45"),
                    P("lesson", "P2", "Period 2", "08:40", "09:20"),
                ],
            )
        mine = await smis.set_day_plan(
            s,
            a.aba.id,
            [
                P("session", "pm", "Afternoon", "12:30", "14:00", "12:40"),
                P("session", "am", "Morning", "07:45", "12:00", "08:15"),
                P("lesson", "P1", "Period 1", "08:00", "08:40"),
                P("break", "B1", "Break", "10:00", "10:30"),
            ],
        )
        assert not mine.default and [p.code for p in mine.periods] == ["am", "P1", "B1", "pm"]
        codes = {c.code: c for c in await smis.codes(s, a.aba.id)}
        assert (codes["I"].status, codes["B"].status, codes["U"].status) == (
            "excused",
            "present",
            "absent",
        )
        w = await smis.set_code(s, a.aba.id, "w", "Work experience", "off_site")
        assert (w.code, w.status) == ("W", "present")
        with pytest.raises(Conflict, match="the code / is fixed"):
            await smis.set_code(s, a.aba.id, "/", "Here", "late")
        with pytest.raises(ValidationFailed, match="one or two letters"):
            await smis.set_code(s, a.aba.id, "ABC", "x", "present")


async def test_codes_lateness_and_followup(sm, world, friday):
    a = await _class(sm, world, n=3)
    k0, k1, k2 = a.kids
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        # Thursday: k1 arrived after the register closed (08:30 by default).
        await att.take_register(
            s,
            a.p4a.id,
            THURSDAY,
            "am",
            [
                att.MarkIn(k0, "present", code="/"),
                att.MarkIn(k1, "late", arrived_at=time(8, 45)),
                att.MarkIn(k2, "present"),
            ],
        )
        # Friday: k1 twenty minutes late; k2 absent with no reason; k0 at a medical appointment.
        reg = await att.take_register(
            s,
            a.p4a.id,
            FRIDAY.date(),
            "am",
            [
                att.MarkIn(k0, "absent", code="M"),
                att.MarkIn(k1, "late", arrived_at=time(8, 20)),
                att.MarkIn(k2, "absent"),
            ],
        )
        by = {m.learner_id: m for m in reg.marks}
        assert (by[k0].status, by[k0].code, by[k0].reason) == (
            "excused",
            "M",
            "Medical or dental appointment",
        )
        assert (by[k1].status, by[k1].code, by[k1].minutes_late) == ("late", "L", 20)
        assert (by[k2].status, by[k2].code) == ("absent", None)
        thu = await att.get_register(s, a.p4a.id, THURSDAY, "am")
        late = next(m for m in thu.marks if m.learner_id == k1)
        assert (late.status, late.code, late.minutes_late) == ("absent", "U", 45)
        with pytest.raises(ValidationFailed, match="XX is not one of the school's codes"):
            await att.take_register(
                s,
                a.p4a.id,
                FRIDAY.date(),
                "pm",
                [
                    att.MarkIn(k0, "present", code="XX"),
                    att.MarkIn(k1, "present"),
                    att.MarkIn(k2, "present"),
                ],
            )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert await smis.chase(s, a.aba.id) == 1  # only k2: the others have a reason
        assert await smis.chase(s, a.aba.id) == 0  # safe to run again
        [f] = await smis.followups(s, a.aba.id)
        assert (f.learner_id, f.status, f.guardian_phone) == (k2, "open", "+2348031110003")
        with pytest.raises(ValidationFailed, match="say how"):
            await smis.contact(s, f.id, "x")
        f = await smis.contact(s, f.id, "Rang mother, no answer")
        f = await smis.contact(s, f.id, "Mother says he had a fever")
        assert (f.status, f.attempts) == ("contacted", 2)
        with pytest.raises(ValidationFailed, match="choose the reason"):
            await smis.resolve(s, f.id, code="N", note=None)
        done = await smis.resolve(s, f.id, code="I", note="Fever")
        assert (done.status, done.resolution_code) == ("resolved", "I")
        fri = await att.get_register(s, a.p4a.id, FRIDAY.date(), "am")
        m2 = next(m for m in fri.marks if m.learner_id == k2)
        assert (m2.status, m2.code, m2.reason) == ("excused", "I", "Fever")
        [corr] = (await s.execute(select(AttendanceCorrection))).scalars().all()
        assert (corr.old_status, corr.new_status, corr.reason) == (
            "absent",
            "excused",
            "follow-up: Illness",
        )
        with pytest.raises(Conflict, match="resolved"):
            await smis.contact(s, f.id, "again")
        assert await verify_all_days(s, a.tenant.id)


async def test_early_leavers_fire_roll_and_offsite(sm, world, friday):
    a = await _class(sm, world, n=3)
    k0, k1, k2 = a.kids
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(
            s,
            a.p4a.id,
            FRIDAY.date(),
            "am",
            [att.MarkIn(k0, "present"), att.MarkIn(k1, "present"), att.MarkIn(k2, "absent")],
        )
        out = await smis.sign_out(
            s, k0, left_at=time(10, 0), reason="Dentist", collected_by="Ngozi Eze (mother)"
        )
        with pytest.raises(Conflict, match="already signed out"):
            await smis.sign_out(s, k0, left_at=time(10, 5), reason="Again", collected_by=None)
        trip = await smis.create_offsite(
            s,
            a.aba.id,
            kind="trip",
            title="Museum visit",
            on=FRIDAY.date(),
            location="National Museum, Umuahia",
            learner_ids=[k1],
        )
        roll = await smis.fire_roll(s, a.aba.id)
        [cls] = roll.classes
        st = {x.learner_id: x.status for x in cls.learners}
        assert st == {k0: "left", k1: "off site"}  # k2 is absent today: not on site
        assert roll.on_site == 0 and roll.session == "am"
        taken = await smis.take_offsite(s, trip.id, {k1})
        assert [x["status"] for x in taken.learners] == ["present"]
        back = await smis.sign_back(s, out.id, time(11, 15))
        assert back.returned_at == time(11, 15)
        roll = await smis.fire_roll(s, a.aba.id)
        assert {x.learner_id: x.status for x in roll.classes[0].learners}[k0] == "on site"
        assert [x.name for x in await smis.early_leavers(s, a.aba.id, FRIDAY.date())] == [
            "Eze, Chidi"
        ]
    umu = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg_umu, umu):
        with pytest.raises(NotFound):
            await smis.sign_out(s, k1, left_at=time(12, 0), reason="Peek", collected_by=None)
        for call in (
            smis.fire_roll(s, a.aba.id),
            smis.followups(s, a.aba.id),
            smis.sign_back(s, out.id, time(12, 0)),
            smis.take_offsite(s, trip.id, set()),
        ):
            with pytest.raises(NotFound):
                await call


async def test_persistent_absence_and_interventions(sm, world, monkeypatch):
    monkeypatch.setattr(att, "local_now", lambda: FRIDAY)
    a = await _class(sm, world, n=3)
    k0, k1, k2 = a.kids
    days = att.school_days_back(FRIDAY.date(), 6)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await smis.set_policy(s, a.aba.id, 90, 4)
        for i, d in enumerate(days):
            st2 = "absent" if i % 2 else "present"  # k2 misses three of six
            await att.take_register(
                s,
                a.p4a.id,
                d,
                "am",
                [att.MarkIn(k0, "present"), att.MarkIn(k1, "present"), att.MarkIn(k2, st2)],
                may_amend=True,
            )
        [pa] = await smis.persistent_absentees(s, a.aba.id, days[0], days[-1])
        assert (pa.learner_id, pa.registers, pa.rate, pa.unauthorised) == (k2, 6, 0.5, 3)
        assert pa.open_intervention is None
        with pytest.raises(ValidationFailed, match="write the plan"):
            await smis.open_intervention(
                s, k2, kind="meeting", plan="Talk", review_on=FRIDAY.date() + timedelta(days=14)
            )
        iv = await smis.open_intervention(
            s,
            k2,
            kind="attendance_plan",
            plan="Daily check-in with the class teacher; call home by 9:00 on any absence.",
            review_on=FRIDAY.date() + timedelta(days=14),
        )
        assert str(iv.rate_at_start) == "50.00" and not iv.review_due
        [pa] = await smis.persistent_absentees(s, a.aba.id, days[0], days[-1])
        assert pa.open_intervention.id == iv.id
        await smis.set_policy(s, a.aba.id, 50, 4)  # 50% is not below 50%
        assert await smis.persistent_absentees(s, a.aba.id, days[0], days[-1]) == []
        with pytest.raises(ValidationFailed, match="next review"):
            await smis.review_intervention(s, iv.id, outcome="Some improvement", close=False)
        done = await smis.review_intervention(s, iv.id, outcome="Attending every day", close=True)
        assert done.status == "closed" and done.rate_at_review is not None
        assert await smis.interventions(s, a.aba.id) == []


async def test_missing_registers_analytics_and_return(sm, world, friday):
    a = await _class(sm, world, n=3)
    k0, k1, k2 = a.kids
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        [m] = await smis.missing_registers(s, a.aba.id, FRIDAY.date())
        assert (m.class_name, m.session, m.teacher) == ("Primary 4A", "am", "Ada Okeke")
        # Before the register closes nothing is missing yet.
        early = await smis.missing_registers(s, a.aba.id, FRIDAY.date(), now=time(8, 10))
        assert early == []
        assert await smis.remind_missing(s, a.aba.id, FRIDAY.date()) == 1
        [n] = (
            (await s.execute(select(Notification).where(Notification.user_id == a.ada)))
            .scalars()
            .all()
        )
        assert n.title == "Register not taken" and "Primary 4A (AM)" in n.body
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(
            s,
            a.p4a.id,
            THURSDAY,
            "am",
            [
                att.MarkIn(k0, "present"),
                att.MarkIn(k1, "late", arrived_at=time(8, 10)),
                att.MarkIn(k2, "absent", code="O"),
            ],
        )
        await att.take_register(
            s,
            a.p4a.id,
            FRIDAY.date(),
            "am",
            [att.MarkIn(k0, "present"), att.MarkIn(k1, "present"), att.MarkIn(k2, "present")],
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        an = await smis.analytics(s, a.aba.id, THURSDAY, FRIDAY.date())
        assert (an.registers, an.rate, an.counts) == (
            2,
            0.8333,
            {"present": 4, "late": 1, "absent": 1},
        )
        wd = {x["day"]: x["rate"] for x in an.by_weekday}
        assert (wd["Thursday"], wd["Friday"], wd["Monday"]) == (0.6667, 1.0, None)
        codes = {x["code"]: x["marks"] for x in an.by_code}
        assert codes == {"/": 4, "L": 1, "O": 1}
        assert an.average_minutes_late == 10.0 and an.late_marks == 1
        assert [x["class_name"] for x in an.by_class] == ["Primary 4A"]
    # The board's officer: one line per school beneath ASUBEB.
    async with sm() as s, s.begin(), as_(a, None, a.asubeb):
        lines = {x.institution: x for x in await smis.attendance_return(s, THURSDAY, FRIDAY.date())}
        aba = lines["TEST Central School Aba"]
        assert (aba.registers, aba.possible, aba.attended, aba.unauthorised, aba.rate) == (
            2,
            6,
            5,
            1,
            0.8333,
        )
        assert lines["TEST Township School Umuahia"].possible == 0


async def test_http(client, sm, world, friday):
    a = await _class(sm, world, n=2)

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    head = await login("head@central.example", a.school)
    ada = await login("ada@central.example", a.school)
    other = await login("registrar@township.example", a.umu.scope_node_id)
    n = iter(range(1000))

    def k(h):
        return h | {"Idempotency-Key": f"k{next(n)}"}

    base = f"/v1/institutions/{a.aba.id}"
    day = (await client.get(f"{base}/school-day", headers=ada)).json()
    assert day["default"] and day["periods"][0]["code"] == "am"
    plan = {
        "periods": [
            {
                "kind": "session",
                "code": "am",
                "label": "Morning",
                "starts_at": "07:45",
                "ends_at": "12:00",
                "register_closes_at": "08:15",
            },
            {
                "kind": "session",
                "code": "pm",
                "label": "Afternoon",
                "starts_at": "12:30",
                "ends_at": "14:00",
                "register_closes_at": "12:40",
            },
        ]
    }
    assert (await client.put(f"{base}/school-day", json=plan, headers=ada)).status_code == 403
    r = await client.put(f"{base}/school-day", json=plan, headers=head)
    assert r.status_code == 200 and not r.json()["default"], r.text
    codes = (await client.get(f"{base}/attendance-codes", headers=ada)).json()["items"]
    assert {
        "code": "M",
        "label": "Medical or dental appointment",
        "meaning": "authorised",
        "status": "excused",
        "active": True,
    } in codes
    # Ada takes the register with a code and a late arrival.
    r = await client.put(
        f"/v1/classes/{a.p4a.id}/register",
        json={
            "on": str(FRIDAY.date()),
            "session": "am",
            "marks": [
                {"learner_id": str(a.kids[0]), "status": "late", "arrived_at": "08:05"},
                {"learner_id": str(a.kids[1]), "status": "absent"},
            ],
        },
        headers=ada,
    )
    assert r.status_code == 200, r.text
    marks = {m["learner_id"]: m for m in r.json()["marks"]}
    assert (marks[str(a.kids[0])]["code"], marks[str(a.kids[0])]["minutes_late"]) == ("L", 20)
    # Chasing and resolving is the office's work.
    r = await client.post(f"{base}/absence-followups/chase", json={}, headers=k(ada))
    assert r.status_code == 403
    r = await client.post(f"{base}/absence-followups/chase", json={}, headers=k(head))
    assert r.json() == {"opened": 1}
    [f] = (await client.get(f"{base}/absence-followups", headers=head)).json()["items"]
    r = await client.post(
        f"/v1/absence-followups/{f['id']}/resolve", json={"code": "R"}, headers=k(head)
    )
    assert r.status_code == 200 and r.json()["resolution_code"] == "R"
    # Another school cannot reach any of it.
    for path in (
        f"{base}/fire-roll",
        f"{base}/absence-followups",
        f"{base}/attendance-analytics",
        f"{base}/school-day",
        f"/v1/learners/{a.kids[0]}/attendance-overview",
    ):
        assert (await client.get(path, headers=other)).status_code in (403, 404), path
    r = await client.post(
        "/v1/early-leavers",
        json={"learner_id": str(a.kids[0]), "left_at": "11:00", "reason": "Peek"},
        headers=k(other),
    )
    assert r.status_code in (403, 404)
    r = await client.post(
        "/v1/early-leavers",
        json={"learner_id": str(a.kids[0]), "left_at": "11:00", "reason": "Dentist"},
        headers=k(ada),
    )
    assert r.status_code == 201 and r.json()["class_name"] == "Primary 4A", r.text
    roll = (await client.get(f"{base}/fire-roll", headers=ada)).json()
    assert roll["classes"][0]["learners"][0]["status"] == "left"
    ov = (await client.get(f"/v1/learners/{a.kids[0]}/attendance-overview", headers=head)).json()
    assert ov["rate"] == 1.0 and ov["recent"][0]["minutes_late"] == 20
    csv_text = (
        await client.get(f"{base}/attendance-analytics", params={"format": "csv"}, headers=head)
    ).text
    assert csv_text.splitlines()[0] == "class_id,class_name,marks,rate"
    assert (await client.get("/v1/attendance-return", headers=ada)).status_code == 403
