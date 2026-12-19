"""Lesson registers, absence requests and absence alerts (ADR-035)."""

from datetime import date

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.attendance import absence, lessons
from syntegra.attendance import api as att
from syntegra.attendance.models import (
    AbsenceAlert,
    AttendanceCorrection,
    LessonCorrection,
)
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.learners import api as lrn
from syntegra.learners.models import ClassMembership
from syntegra.notifications.models import Notification
from syntegra.platform.models import OutboundSms
from tests.integration.test_attendance_exams import _class, friday, marks  # noqa: F401
from tests.integration.test_learners import TERM1_START
from tests.integration.test_staff import as_

FRI, THU, MON = date(2026, 11, 20), date(2026, 11, 19), date(2026, 11, 23)


async def _titles(sm, user):
    async with sm() as s:
        rows = await s.execute(
            select(Notification.title)
            .where(Notification.user_id == user)
            .order_by(Notification.title)
        )
        return list(rows.scalars())


async def _texts(sm):
    async with sm() as s:
        rows = await s.execute(
            select(OutboundSms.to_number, OutboundSms.body).where(
                OutboundSms.purpose == "absence_alert"
            )
        )
        return rows.all()


async def _maths(sm, a):
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        offered = await acad.class_offerings(s, a.p4a.id)
        subjects = {o.subject.code: o.id for o in offered if o.kind == "core"}
        # From the first day of term, so the tests do not depend on the date they run.
        await acad.assign_teacher(s, subjects["MTH"], a.t1.id, starts_on=TERM1_START)
    return subjects


async def _mother_account(sm, a, kid, email):
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        mother = (await lrn.get_learner(s, kid)).guardians[0].person_id
        return (
            await lrn.give_guardian_account(s, kid, mother, email, sign_in_url="http://t/app/")
        ).user_id


async def test_lesson_registers_and_missed_lessons(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    k = a.kids
    subjects = await _maths(sm, a)
    mth = subjects["MTH"]
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, FRI, "am", marks(k, "present", "present", "absent"))
        empty = await lessons.get_lesson(s, mth, FRI, 2)
        assert (
            not empty.taken and empty.subject == "Mathematics" and empty.class_name == "Primary 4A"
        )
        assert [{m.learner_id: m.at_registration for m in empty.marks}[x] for x in k] == [
            "present",
            "present",
            "absent",
        ]
        for day, period, why in (
            (date(2026, 11, 14), 1, "weekend"),
            (MON, 1, "has not come"),
            (FRI, 13, "period is 1 to 12"),
            (date(2026, 8, 3), 1, "not in a term"),
        ):
            with pytest.raises(ValidationFailed, match=why):
                await lessons.take_lesson(
                    s, mth, day, period, marks(k, "present", "present", "present")
                )
        with pytest.raises(ValidationFailed, match="1 not marked"):
            await lessons.take_lesson(s, mth, FRI, 2, marks(k[:2], "present", "present"))
        with pytest.raises(ValidationFailed, match="needs a reason"):
            await lessons.take_lesson(s, mth, FRI, 2, marks(k, "present", "present", "excused"))
        with pytest.raises(ValidationFailed, match="status is one of"):
            await lessons.take_lesson(s, mth, FRI, 2, marks(k, "present", "present", "away"))
        with pytest.raises(ValidationFailed, match="do not take"):
            await lessons.take_lesson(
                s,
                mth,
                FRI,
                2,
                [*marks(k, "present", "present", "absent"), att.MarkIn(a.t1.id, "present")],
            )
        with pytest.raises(NotFound):
            await lessons.get_lesson(s, a.p4a.id, FRI, 2)
        # Amaka was at registration but not at the lesson; Tobe was absent all day.
        v = await lessons.take_lesson(s, mth, FRI, 2, marks(k, "present", "absent", "absent"))
        assert v.taken and v.counts == {"present": 1, "late": 0, "absent": 2, "excused": 0}
        # Retaken on the day: Chidi late. Nobody newly missing, nobody told again.
        await lessons.take_lesson(s, mth, FRI, 2, marks(k, "late", "absent", "absent"))
        # Yesterday's lesson, taken late; then not changed without the head.
        await lessons.take_lesson(s, mth, THU, 1, marks(k, "present", "present", "present"))
        with pytest.raises(Forbidden, match="after the day"):
            await lessons.take_lesson(s, mth, THU, 1, marks(k, "present", "absent", "present"))
        with pytest.raises(Forbidden, match="7 days late"):
            await lessons.take_lesson(
                s, mth, date(2026, 11, 9), 1, marks(k, "present", "present", "present")
            )
        [slot] = [x for x in await lessons.my_lessons(s, [a.t1.id], FRI) if x.offering_id == mth]
        assert slot.periods_taken == [2] and slot.class_name == "Primary 4A"
        assert await lessons.my_lessons(s, [], FRI) == []
    assert await _titles(sm, a.ada) == ["Amaka Obi missed Mathematics, period 2"]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="say why"):
            await lessons.take_lesson(
                s, mth, THU, 1, marks(k, "present", "absent", "present"), may_amend=True
            )
        await lessons.take_lesson(
            s,
            mth,
            THU,
            1,
            marks(k, "present", "absent", "present"),
            may_amend=True,
            amend_reason="She left at break with her aunt",
        )
        [c] = (await s.execute(select(LessonCorrection))).scalars().all()
        assert (c.old_status, c.new_status) == ("present", "absent")
        lines = await lessons.learner_lessons(s, k[1], THU, FRI)
        assert [(x.on_date, x.period_no, x.status) for x in lines] == [
            (FRI, 2, "absent"),
            (THU, 1, "absent"),
        ]
    # Two learners missing the same lesson are told in one notification.
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await lessons.take_lesson(s, mth, FRI, 3, marks(k, "absent", "absent", "absent"))
    assert "2 learners missed Mathematics, period 3" in await _titles(sm, a.ada)
    # Tobe moves out of the class; the lesson is retaken without him.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await s.execute(
            update(ClassMembership).where(ClassMembership.learner_id == k[2]).values(valid_to=THU)
        )
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        v = await lessons.take_lesson(s, mth, FRI, 3, marks(k[:2], "present", "present"))
        assert v.counts["present"] == 2 and len(v.marks) == 2


async def test_absence_alerts(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    k = a.kids
    mum = await _mother_account(sm, a, k[0], "mum@example.com")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        # A register taken late is not alerted: the day has gone.
        await att.take_register(s, a.p4a.id, THU, "am", marks(k, "absent", "absent", "present"))
        await att.take_register(s, a.p4a.id, FRI, "am", marks(k, "absent", "absent", "present"))
        # The afternoon register does not alert the same learners again.
        await att.take_register(s, a.p4a.id, FRI, "pm", marks(k, "absent", "absent", "absent"))
        alerts = (await s.execute(select(AbsenceAlert))).scalars().all()
    assert sorted((x.in_app, x.texts) for x in alerts) == [(0, 1), (0, 1), (1, 0)]
    assert await _titles(sm, mum) == ["Chidi is absent from school today"]
    texts = await _texts(sm)
    # Amaka's and Tobe's mothers have no account: their main contact gets a text.
    assert sorted(t for t, _ in texts) == ["+2348031110002", "+2348031110003"]
    assert all("morning" in b or "afternoon" in b for _, b in texts)
    assert any("Amaka was marked absent at the morning register" in b for _, b in texts)
    # A school can turn alerts off.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert await absence.alerts_on(s, a.school)
        await governance.set_config(
            s, scope_node_id=a.school, key=absence.ALERT_SETTING, value="off"
        )
        assert not await absence.alerts_on(s, a.school)


async def test_absence_requests(sm, world, friday):  # noqa: F811
    a = await _class(sm, world)
    k = a.kids
    mum = await _mother_account(sm, a, k[0], "mum@example.com")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, THU, "am", marks(k, "absent", "present", "present"))
    children = {k[0]}
    async with sm() as s, s.begin(), as_(a, mum, a.school):
        for args, why in (
            ((k[1], THU, FRI, "illness", None), NotFound),
            ((k[0], FRI, THU, "illness", None), "before the first"),
            ((k[0], FRI, date(2026, 12, 31), "illness", None), "at most 30 days"),
            ((k[0], date(2026, 11, 2), THU, "illness", None), "back at most 7"),
            ((k[0], date(2027, 3, 1), date(2027, 3, 2), "illness", None), "90 days ahead"),
            ((k[0], FRI, FRI, "other", " "), "say what"),
            ((k[0], FRI, FRI, "holiday", None), "the reason is one of"),
        ):
            with pytest.raises(why if isinstance(why, type) else ValidationFailed) as e:
                await absence.request_absence(s, *args, children=children)
            if isinstance(why, str):
                assert why in str(e.value)
        r = await absence.request_absence(
            s, k[0], THU, FRI, "illness", "  Malaria,  on treatment ", children=children
        )
        assert (r.status, r.days, r.note, r.class_name, r.mine) == (
            "requested",
            2,
            "Malaria, on treatment",
            "Primary 4A",
            True,
        )
        with pytest.raises(Conflict, match="already a request"):
            await absence.request_absence(s, k[0], FRI, MON, "family", None, children=children)
        later = await absence.request_absence(
            s, k[0], MON, date(2026, 11, 24), "religious_observance", None, children=children
        )
    assert await _titles(sm, a.ada) == ["Absence request for Chidi Eze"] * 2
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        reg = await att.get_register(s, a.p4a.id, FRI, "am")
        assert reg.marks[0].request == "Illness (requested)"
        assert [x.id for x in await absence.for_staff(s, {a.p4a.id}, "requested")] == [
            later.id,
            r.id,
        ]
        assert await absence.for_staff(s, set(), None) == []
        assert await absence.class_teacher_of(s, [a.t1.id]) == {a.p4a.id}
        assert await absence.class_teacher_of(s, []) == set()
        with pytest.raises(Forbidden, match="class teacher or the head"):
            await absence.decide(s, r.id, True, None, any_class=False, staff_ids=[])
        with pytest.raises(ValidationFailed, match="say why"):
            await absence.decide(s, later.id, False, "", any_class=False, staff_ids=[a.t1.id])
        declined = await absence.decide(
            s, later.id, False, "Exams that week", any_class=False, staff_ids=[a.t1.id]
        )
        assert declined.status == "declined" and declined.decided_by
        ok = await absence.decide(s, r.id, True, None, any_class=False, staff_ids=[a.t1.id])
        assert ok.status == "approved"
        with pytest.raises(Conflict, match="already approved"):
            await absence.decide(s, r.id, True, None, any_class=True, staff_ids=[])
        # Thursday's absence, already recorded, is now excused, with the correction kept.
        thu = await att.get_register(s, a.p4a.id, THU, "am")
        assert (thu.marks[0].status, thu.marks[0].reason) == (
            "excused",
            "Illness (absence request approved)",
        )
        [c] = (await s.execute(select(AttendanceCorrection))).scalars().all()
        assert c.reason == "absence request approved"
        # Today Ada marks Chidi absent: recorded as excused, and his mother is not alerted.
        fri = await att.take_register(
            s, a.p4a.id, FRI, "am", marks(k, "absent", "present", "present")
        )
        assert fri.marks[0].status == "excused" and fri.marks[0].request == "Illness (approved)"
        assert not (await s.execute(select(AbsenceAlert))).scalars().all()
    assert sorted(await _titles(sm, mum)) == [
        "Absence request approved",
        "Absence request declined",
    ]
    async with sm() as s, s.begin(), as_(a, mum, a.school):
        with pytest.raises(Conflict, match="has started"):
            await absence.withdraw(s, r.id, children=children)
        with pytest.raises(Conflict, match="already declined"):
            await absence.withdraw(s, later.id, children=children)
        with pytest.raises(NotFound):
            await absence.withdraw(s, r.id, children=set())
        nxt = await absence.request_absence(
            s, k[0], MON, MON, "medical_appointment", None, children=children
        )
        assert (await absence.withdraw(s, nxt.id, children=children)).status == "withdrawn"
        mine = await absence.for_parent(s, children)
        assert [x.status for x in mine] == ["withdrawn", "declined", "approved"]
        assert await absence.for_parent(s, set()) == []


async def test_requested_absences_on_lessons(sm, world, friday):  # noqa: F811
    """An approved request also excuses lessons, past and present."""
    a = await _class(sm, world, n=2)
    k = a.kids
    mth = (await _maths(sm, a))["MTH"]
    mum = await _mother_account(sm, a, k[0], "mum@example.com")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await lessons.take_lesson(s, mth, THU, 1, marks(k, "absent", "present"))
    async with sm() as s, s.begin(), as_(a, mum, a.school):
        r = await absence.request_absence(s, k[0], THU, FRI, "bereavement", None, children={k[0]})
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await absence.decide(s, r.id, True, None, any_class=True, staff_ids=[])
        [c] = (await s.execute(select(LessonCorrection))).scalars().all()
        assert (c.old_status, c.new_status) == ("absent", "excused")
        with pytest.raises(ValidationFailed, match="not this subject's teacher"):
            await lessons.take_lesson(s, mth, FRI, 4, marks(k, "absent", "present"))
        v = await lessons.take_lesson(
            s, mth, FRI, 4, marks(k, "absent", "present"), cover_reason="Ada is on a course"
        )
        assert v.cover_reason == "Ada is on a course" and not v.assigned
        assert (v.marks[0].status, v.marks[0].request) == ("excused", "Bereavement (approved)")


async def test_http(client, sm, world, friday):  # noqa: F811
    a = await _class(sm, world, n=2)
    mth = (await _maths(sm, a))["MTH"]
    await _mother_account(sm, a, a.kids[0], "mum@example.com")

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.school),
        }

    ada, head, mum = (
        await login("ada@central.example"),
        await login("head@central.example"),
        await login("mum@example.com"),
    )
    r = await client.get(
        f"/v1/offerings/{mth}/lesson-register",
        params={"on": "2026-11-20", "period": 1},
        headers=ada,
    )
    assert r.status_code == 200 and len(r.json()["marks"]) == 2
    body = {
        "on": "2026-11-20",
        "period": 1,
        "marks": [
            {"learner_id": str(a.kids[0]), "status": "present"},
            {"learner_id": str(a.kids[1]), "status": "late"},
        ],
    }
    r = await client.put(f"/v1/offerings/{mth}/lesson-register", json=body, headers=ada)
    assert r.status_code == 200 and r.json()["counts"]["late"] == 1
    r = await client.get("/v1/me/lessons", params={"on": "2026-11-20"}, headers=ada)
    assert [i["periods_taken"] for i in r.json()["items"] if i["offering_id"] == str(mth)] == [[1]]
    r = await client.get(
        f"/v1/learners/{a.kids[1]}/lessons",
        params={"start": "2026-11-16", "end": "2026-11-20"},
        headers=mum,
    )
    assert r.status_code == 404  # not her child
    r = await client.get(
        f"/v1/learners/{a.kids[0]}/lessons",
        params={"start": "2026-11-16", "end": "2026-11-20"},
        headers=mum,
    )
    assert [i["subject"] for i in r.json()["items"]] == ["Mathematics"]
    # Ada teaches Mathematics, not English, though she is the class teacher, so she may.
    eng = next(o.id for o in await _offerings(sm, a) if o.subject.code == "ENG")
    r = await client.get(
        f"/v1/offerings/{eng}/lesson-register",
        params={"on": "2026-11-20", "period": 1},
        headers=ada,
    )
    assert r.status_code == 200
    # Parents ask; staff decide.
    req = {"from_date": "2026-11-23", "to_date": "2026-11-23", "category": "medical_appointment"}
    r = await client.post(
        f"/v1/learners/{a.kids[0]}/absence-requests",
        json=req,
        headers={**mum, "Idempotency-Key": "k-1"},
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    again = await client.post(
        f"/v1/learners/{a.kids[0]}/absence-requests",
        json=req,
        headers={**mum, "Idempotency-Key": "k-1"},
    )
    assert again.status_code == 201 and again.json()["id"] == rid
    assert (
        await client.post(f"/v1/learners/{a.kids[0]}/absence-requests", json=req, headers=ada)
    ).status_code == 403
    assert (await client.get("/v1/absence-requests", headers=mum)).status_code == 403
    r = await client.get("/v1/absence-requests", params={"status": "requested"}, headers=ada)
    assert [i["id"] for i in r.json()["items"]] == [rid]
    r = await client.get("/v1/absence-requests", headers=head)
    assert [i["id"] for i in r.json()["items"]] == [rid]
    r = await client.post(
        f"/v1/absence-requests/{rid}/decide", json={"approve": True}, headers=head
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    r = await client.get("/v1/me/absence-requests", headers=mum)
    assert [i["status"] for i in r.json()["items"]] == ["approved"]
    r = await client.post(f"/v1/absence-requests/{rid}/withdraw", headers=mum)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    r = await client.get(
        f"/v1/offerings/{mth}/lesson-register",
        params={"on": "2026-11-20", "period": 13},
        headers=ada,
    )
    assert r.status_code == 422


async def _offerings(sm, a):
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        return await acad.class_offerings(s, a.p4a.id)
