"""Lecture delivery from the classroom to online (ADR-050): scheduling in the classroom, online
or both, going live, joining online, the classroom register, ending with a recording,
cancelling, who may see and do what, and the figures the Army dashboard reads."""

import dataclasses
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from syntegra.core.clock import utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.lms import lectures as lec
from syntegra.lms.models import Course, Lecture
from syntegra.notifications.models import Notification
from tests.integration.test_lms import _course, _world
from tests.integration.test_staff import as_


def _at(minutes):
    return (utcnow() + timedelta(minutes=minutes)).replace(microsecond=0)


def _talk(**kw):
    return dataclasses.replace(
        lec.LectureIn("Completing the square", _at(10), _at(70), "classroom", "SS1 Science"), **kw
    )


async def _titles(s, user):
    rows = await s.execute(select(Notification.title).where(Notification.user_id == user))
    return [t for (t,) in rows]


async def test_scheduling_and_who_may_see(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        assert await lec.my_lectures(s) == []  # the course is not open yet
    a = await _course(sm, a)
    cid = a.course.id
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        bad = [
            (_talk(title="  "), "a title of 3 to 200"),
            (_talk(delivery="radio"), "classroom, online or hybrid"),
            (_talk(ends_at=_at(10)), "end after it starts"),
            (_talk(ends_at=_at(10 + 7 * 60)), "at most 6 hours"),
            (_talk(starts_at=_at(-90), ends_at=_at(-30)), "already ended"),
            (_talk(provider="zoom"), "no online room"),
            (_talk(delivery="online", provider="skype"), "choose the online provider"),
            (_talk(delivery="hybrid", provider="platform", room=" "), "needs its classroom"),
            (_talk(delivery="online", provider="other", join_url="http://x.example"), "https"),
            (_talk(delivery="online", provider="other", join_url="https://"), "https"),
            (_talk(delivery="online", provider="zoom", join_url="https://zoom.evil.example/j/1"), "zoom.us"),  # noqa: E501
            (_talk(delivery="online", provider="meet", join_url="https://meet.google.com.evil.io/a"), "meet.google.com"),  # noqa: E501
        ]  # fmt: skip
        for data, message in bad:
            with pytest.raises(ValidationFailed, match=message):
                await lec.schedule_lecture(s, cid, data)
        room = await lec.schedule_lecture(s, cid, _talk(note=" Bring a calculator "))
        assert room.delivery == "classroom" and room.join_url is None and room.provider is None
        assert room.note == "Bring a calculator" and room.status == "scheduled"
        assert room.expected == 2 and room.attended == 0 and room.role == "teacher"
        zoom = await lec.schedule_lecture(
            s,
            cid,
            _talk(
                title="Revision clinic",
                delivery="online",
                room=None,
                provider="zoom",
                join_url=" https://us02web.zoom.us/j/123456 ",
            ),
        )
        assert zoom.join_url == "https://us02web.zoom.us/j/123456"
        hybrid = await lec.schedule_lecture(
            s, cid, _talk(title="Graphs of quadratics", delivery="hybrid", provider="platform")
        )
        assert hybrid.join_url.startswith(lec.ROOM_BASE + "Syntegra-") and hybrid.room
        assert len(hybrid.join_url) > len(lec.ROOM_BASE) + 20
        later = await lec.schedule_lecture(
            s,
            cid,
            _talk(title="Next week", starts_at=_at(3 * 24 * 60), ends_at=_at(3 * 24 * 60 + 40)),
        )
        assert {v.id for v in await lec.lectures(s, cid)} == {room.id, zoom.id, hybrid.id, later.id}
        mine = await lec.my_lectures(s)
        assert [v.title for v in mine][-1] == "Next week"
        assert "Next week" not in [v.title for v in await lec.my_lectures(s, days=1)]
        await s.execute(update(Course).where(Course.id == cid).values(status="archived"))
        with pytest.raises(Conflict, match="archived"):
            await lec.schedule_lecture(s, cid, _talk())
        await s.execute(update(Course).where(Course.id == cid).values(status="active"))
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        assert "Lecture scheduled: Graphs of quadratics" in await _titles(s, a.nneka_u)
        v = await lec.get_lecture(s, hybrid.id)
        assert v.role == "learner" and v.join_url is None and v.can_join  # starts in 10 minutes
        assert v.register == [] and v.mine == [
            {"learner_id": a.nn, "name": "Nneka Agu", "attended": False, "mode": None}
        ]
        assert not (await lec.get_lecture(s, later.id)).can_join
        assert not (await lec.get_lecture(s, room.id)).can_join
        with pytest.raises(Forbidden, match="subject's teacher"):
            await lec.schedule_lecture(s, cid, _talk())
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        assert "Lecture scheduled: Completing the square" in await _titles(s, a.mum)
        v = await lec.get_lecture(s, zoom.id)
        assert v.role == "parent" and v.join_url is None and not v.can_join
        with pytest.raises(Forbidden, match="only a learner"):
            await lec.join_lecture(s, zoom.id)
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        v = await lec.get_lecture(s, zoom.id)
        assert v.role == "head" and v.join_url and len(v.register) == 2
        with pytest.raises(Forbidden):
            await lec.start_lecture(s, zoom.id)
    async with sm() as s, s.begin(), as_(a, a.obi_u, a.sec_scope):
        with pytest.raises(NotFound, match="course not found"):
            await lec.get_lecture(s, zoom.id)
        with pytest.raises(NotFound, match="lecture not found"):
            await lec.get_lecture(s, cid)


async def test_a_lecture_from_the_classroom_to_online(sm, world):
    a = await _course(sm, await _world(sm, world))
    cid = a.course.id
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        x = await lec.schedule_lecture(
            s, cid, _talk(title="Graphs of quadratics", delivery="hybrid", provider="platform")
        )
        online = await lec.schedule_lecture(
            s, cid, _talk(title="Online only", delivery="online", room=None, provider="platform")
        )
        early = await lec.schedule_lecture(
            s,
            cid,
            _talk(
                title="Tomorrow",
                starts_at=_at(1440),
                ends_at=_at(1480),
                delivery="online",
                provider="platform",
            ),
        )
        gone = await lec.schedule_lecture(
            s, cid, _talk(title="Missed", delivery="online", room=None, provider="platform")
        )
        with pytest.raises(Conflict, match="30 minutes before"):
            await lec.start_lecture(s, early.id)
        with pytest.raises(Conflict, match="once the lecture has started"):
            await lec.mark_in_room(s, x.id, [a.nn])
        with pytest.raises(Conflict, match="no classroom register"):
            await lec.mark_in_room(s, online.id, [a.nn])
        with pytest.raises(Conflict, match="only a live lecture"):
            await lec.end_lecture(s, x.id)
        with pytest.raises(Conflict, match="once the lecture has ended"):
            await lec.add_recording(s, x.id, "https://video.example/1")
        await s.execute(
            update(Lecture)
            .where(Lecture.id == gone.id)
            .values(starts_at=_at(-120), ends_at=_at(-60))
        )
        with pytest.raises(Conflict, match="time has passed"):
            await lec.start_lecture(s, gone.id)
        with pytest.raises(ValidationFailed, match="say why"):
            await lec.cancel_lecture(s, gone.id, "  ")
        v = await lec.cancel_lecture(s, gone.id, "The class is on an excursion.")
        assert v.status == "cancelled" and v.cancel_reason == "The class is on an excursion."
        with pytest.raises(Conflict, match="only a scheduled"):
            await lec.cancel_lecture(s, gone.id, "Again")
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        assert "Lecture cancelled: Missed" in await _titles(s, a.nneka_u)
        with pytest.raises(Conflict, match="cancelled"):
            await lec.join_lecture(s, gone.id)
        with pytest.raises(Conflict, match="opens 15 minutes before"):
            await lec.join_lecture(s, early.id)
        with pytest.raises(Conflict, match="have not joined"):
            await lec.leave_lecture(s, x.id)
        # Joining before it goes live: within 15 minutes of the start.
        v = await lec.join_lecture(s, x.id)
        assert v.join_url == x.join_url and v.mine[0]["attended"] and v.mine[0]["mode"] == "online"
        v = await lec.leave_lecture(s, x.id)
        left = (await lec.get_lecture(s, x.id)).mine[0]
        assert left["attended"] and v.join_url  # can come back in
        v = await lec.leave_lecture(s, x.id)  # leaving twice changes nothing
        v = await lec.join_lecture(s, x.id)  # back in after a dropped connection
        assert v.online == 1
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        v = await lec.start_lecture(s, x.id)
        assert v.status == "live" and v.started_at is not None
        with pytest.raises(Conflict, match="the lecture is live"):
            await lec.start_lecture(s, x.id)
        await lec.start_lecture(s, online.id)
        with pytest.raises(ValidationFailed, match="who take the subject"):
            await lec.mark_in_room(s, x.id, [a.obi.learner_id])
        v = await lec.mark_in_room(s, x.id, [a.kene, a.nn])  # Nneka is already in, online
        modes = {r["learner_id"]: r["mode"] for r in v.register}
        assert modes == {a.kene: "in_room", a.nn: "online"} and v.attended == 2
        v = await lec.mark_in_room(s, x.id, [a.kene])  # marking again adds nobody
        assert v.attended == 2
        with pytest.raises(Forbidden, match="only a learner who joined"):
            await lec.leave_lecture(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        v = await lec.join_lecture(s, x.id)  # in the room already: the link, no second mark
        assert v.join_url and v.mine[0]["mode"] == "in_room"
        with pytest.raises(Conflict, match="have not joined this lecture online"):
            await lec.leave_lecture(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        with pytest.raises(ValidationFailed, match="https"):
            await lec.end_lecture(s, x.id, "ftp://video.example/1")
        v = await lec.end_lecture(s, x.id, "https://video.example/graphs")
        assert v.status == "ended" and v.recording_url == "https://video.example/graphs"
        nn = next(r for r in v.register if r["learner_id"] == a.nn)
        assert nn["left_at"] is not None and nn["minutes"] == 0
        kene = next(r for r in v.register if r["learner_id"] == a.kene)
        assert kene["left_at"] is None and kene["minutes"] == 0  # until the end
        v = await lec.add_recording(s, x.id, " https://video.example/graphs-v2 ")
        assert v.recording_url == "https://video.example/graphs-v2"
        v = await lec.end_lecture(s, online.id)
        assert v.recording_url is None and v.attended == 0
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        assert "Live now: Graphs of quadratics" in await _titles(s, a.nneka_u)
        v = await lec.get_lecture(s, x.id)
        assert v.join_url is None and not v.can_join and v.recording_url  # watch it again
        with pytest.raises(Conflict, match="ended"):
            await lec.join_lecture(s, x.id)


async def test_classroom_only_and_the_figures(sm, world):
    a = await _course(sm, await _world(sm, world))
    cid = a.course.id
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        room = await lec.schedule_lecture(s, cid, _talk())
        await lec.start_lecture(s, room.id)
        await lec.mark_in_room(s, room.id, [a.nn])
        await lec.end_lecture(s, room.id)
        hy = await lec.schedule_lecture(
            s, cid, _talk(title="Hybrid", delivery="hybrid", provider="platform")
        )
        await lec.start_lecture(s, hy.id)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        with pytest.raises(Conflict, match="classroom only"):
            await lec.join_lecture(s, room.id)
        await lec.join_lecture(s, hy.id)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        await lec.end_lecture(s, hy.id, "https://video.example/hybrid")
        await lec.schedule_lecture(s, cid, _talk(title="Still to come"))
        nope = await lec.schedule_lecture(s, cid, _talk(title="Off"))
        await lec.cancel_lecture(s, nope.id, "Public holiday")
        await lec.schedule_lecture(
            s,
            cid,
            _talk(title="Far off", starts_at=_at(9 * 24 * 60), ends_at=_at(9 * 24 * 60 + 30)),
        )
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        assert await lec.delivery(s, _at(-60 * 24), _at(-60)) == {}
        ahead = (await lec.delivery(s, _at(8 * 24 * 60), _at(10 * 24 * 60)))[a.sec.id]
        assert (ahead.scheduled, ahead.delivered, ahead.attendance_rate) == (1, 0, None)
        stats = await lec.delivery(s, _at(-60 * 24), _at(60 * 24))
        st = stats[a.sec.id]
        assert (st.delivered, st.scheduled, st.cancelled) == (2, 1, 1)
        assert (st.classroom, st.hybrid, st.online, st.recorded) == (1, 1, 0, 1)
        assert (st.expected, st.attended, st.attended_online) == (4, 2, 1)
        assert st.attendance_rate == 0.5 and st.online_share == 0.5
        assert lec.LectureStat().attendance_rate is None and lec.LectureStat().online_share is None


async def test_http(client, sm, world):
    a = await _course(sm, await _world(sm, world))

    async def login(name):
        r = await client.post(
            "/v1/auth/dev-login", json={"tenant_code": a.tenant.code, "login": name}
        )
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.sec_scope),
        }

    t = await login("uju@secondary.example")
    nn = await login("nneka@example.org")
    cid = a.course.id
    body = {
        "title": "Factorising",
        "starts_at": _at(5).isoformat() + "Z",
        "ends_at": _at(50).isoformat() + "+00:00",
        "delivery": "hybrid",
        "room": "SS1 Science",
        "provider": "teams",
        "join_url": "https://teams.microsoft.com/l/meetup-join/abc",
    }
    r = await client.post(f"/v1/lms/courses/{cid}/lectures", json=body, headers=t)
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    r = await client.post(
        f"/v1/lms/courses/{cid}/lectures", json={**body, "provider": "webex"}, headers=t
    )
    assert r.status_code == 422
    r = await client.get(f"/v1/lms/courses/{cid}/lectures", headers=nn)
    assert [x["title"] for x in r.json()["items"]] == ["Factorising"]
    r = await client.get("/v1/lms/lectures", headers=nn)
    assert r.json()["items"][0]["can_join"] is True
    r = await client.post(f"/v1/lms/lectures/{lid}/join", headers=nn)
    assert r.json()["join_url"].startswith("https://teams.microsoft.com/"), r.text
    r = await client.post(f"/v1/lms/lectures/{lid}/leave", headers=nn)
    assert r.status_code == 200
    r = await client.post(f"/v1/lms/lectures/{lid}/start", headers=t)
    assert r.json()["status"] == "live"
    r = await client.post(
        f"/v1/lms/lectures/{lid}/register", json={"learner_ids": [str(a.kene)]}, headers=t
    )
    assert r.json()["attended"] == 2
    r = await client.post(f"/v1/lms/lectures/{lid}/end", json={}, headers=t)
    assert r.json()["status"] == "ended"
    r = await client.put(
        f"/v1/lms/lectures/{lid}/recording", json={"url": "https://video.example/f"}, headers=t
    )
    assert r.json()["recording_url"] == "https://video.example/f"
    r = await client.get(f"/v1/lms/lectures/{lid}", headers=t)
    assert len(r.json()["register"]) == 2
    r = await client.post(
        f"/v1/lms/courses/{cid}/lectures", json={**body, "title": "Again"}, headers=t
    )
    r = await client.post(
        f"/v1/lms/lectures/{r.json()['id']}/cancel", json={"note": "Staff training"}, headers=t
    )
    assert r.json()["status"] == "cancelled"
