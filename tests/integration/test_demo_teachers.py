"""Demonstration teachers (ADR-061): a primary teacher, a secondary teacher and a university
lecturer with sign-ins, their subjects, and assignments run from setting to the result sheet;
the school's teaching summary on the head's dashboard; and adding institutions to a pilot file
that already has demonstration learners."""

import pytest
from sqlalchemy import select

from syntegra import cli
from syntegra.core.errors import Conflict
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.lms import api as lms
from syntegra.lms.models import Grade
from syntegra.pilot import api as pilot
from syntegra.pilot import teaching_demo
from tests.integration.test_pilot import PILOT
from tests.integration.test_staff import CRYPTO, _world, as_

UNIVERSITY = (
    "MIN-TERTIARY-EDUCATION,TEST Pilot University,University,Ikwuano,Degree,5 Rd,Umudike,"
    "440109,5.47,7.54\n"
)


async def _loaded(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=120, seed=5)
    async with sm() as s, s.begin():
        more = await pilot.load_institutions(s, a.tenant.id, PILOT + UNIVERSITY)
        with pytest.raises(Conflict, match="already loaded"):
            await pilot.load_demo(s, CRYPTO, a.tenant.id, more, learners_total=60)
        out = await pilot.load_demo(s, CRYPTO, a.tenant.id, more, learners_total=60, only_new=True)
        none = await pilot.load_demo(s, CRYPTO, a.tenant.id, more, learners_total=60, only_new=True)
    assert [x.name for x in out.schools] == ["TEST Pilot University"] and out.learners == 60
    assert none.learners == 0 and none.schools == []
    return a


async def test_three_teachers_from_assignment_to_result_sheet(sm, world):
    a = await _loaded(sm, world)
    async with sm() as s, s.begin():
        out = await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="TEST Pilot")
    by = {t.login: t for t in out.teachers}
    assert set(by) == {
        "teacher.primary@abia.example",
        "teacher.secondary@abia.example",
        "lecturer@abia.example",
    }
    prim, sec, lec = (
        by["teacher.primary@abia.example"],
        by["teacher.secondary@abia.example"],
        by["lecturer@abia.example"],
    )
    assert prim.institution == "TEST Pilot Primary School"
    assert [x.split(",")[0] for x in prim.subjects] == ["Mathematics", "English"]
    assert sec.institution == "TEST Pilot Girls Secondary School"
    assert all(x.startswith("Mathematics, JSS") for x in sec.subjects)
    assert lec.institution == "TEST Pilot University" and len(lec.subjects) == 2
    assert out.courses_offered >= 5 and out.registrations == 10
    # School set-up (ADR-068): each demonstration school's learners are in houses, once.
    assert prim.houses > 0 and sec.houses > 0 and lec.houses == 0
    for t in out.teachers:
        assert t.assignments == 3 and t.submissions > t.marked > t.posted > 0
    async with sm() as s, as_(a, scope=a.tenant.root_scope_node_id):
        users = (
            (await s.execute(select(AppUser).where(AppUser.login.in_(list(by))))).scalars().all()
        )
        assert len(users) == 3 and all(u.person_id for u in users)  # linked to the staff record
        grades = (await s.execute(select(Grade))).scalars().all()
        assert sum(1 for g in grades if g.posted_at) == sum(t.posted for t in out.teachers)
    async with sm() as s, s.begin():
        again = await teaching_demo.load_teachers(
            s, a.tenant.id, "abia.example", prefix="TEST Pilot"
        )
    assert [(t.assignments, t.submissions, t.houses) for t in again.teachers] == [(0, 0, 0)] * 3
    assert again.courses_offered == 0 and again.registrations == 0
    # The school's summary, for the head's dashboard.
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        u = await iam.user_by_login(s, a.tenant.id, "teacher.secondary@abia.example")
        grants = await iam.grants_for(s, u.id)
        scope = grants[0].scope_node_id
    async with sm() as s, as_(a, scope=scope):
        from syntegra.institutions.models import Institution

        inst = (
            await s.execute(select(Institution).where(Institution.scope_node_id == scope))
        ).scalar_one()
        summary = await lms.teaching_summary(s, inst.id)
    assert summary.courses == 1 and summary.teachers == 1 and summary.assignments_set == 3
    assert summary.open_now == 2 and summary.submissions == sec.submissions
    assert summary.marked == sec.marked and summary.posted_to_results == sec.posted
    assert summary.waiting_to_mark == sec.submissions - sec.marked
    assert summary.released == sec.posted and 0 < (summary.average_percent or 0) <= 100


async def test_nothing_to_do_without_demonstration_institutions(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        out = await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="NONE ")
    assert out == teaching_demo.TeachingDemo()


async def test_teaching_summary_over_http(client, sm, world):
    a = await _loaded(sm, world)
    async with sm() as s, s.begin():
        await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="TEST Pilot")
        await pilot.demo_logins(s, a.tenant.id, "abia.example")  # the busiest school's head

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    async with sm() as s, as_(a, scope=a.tenant.root_scope_node_id):
        u = await iam.user_by_login(s, a.tenant.id, "teacher.primary@abia.example")
        scope = (await iam.grants_for(s, u.id))[0].scope_node_id
        from syntegra.institutions.models import Institution

        inst = (
            await s.execute(select(Institution).where(Institution.scope_node_id == scope))
        ).scalar_one()
    url = f"/v1/lms/institutions/{inst.id}/teaching-summary"
    state = await login("dps@abia.example")
    r = await client.get(url, headers=state | {"X-Scope-Node-Id": str(a.tenant.root_scope_node_id)})
    assert r.status_code == 200 and r.json()["assignments_set"] == 3
    teacher = await login("teacher.primary@abia.example")
    r = await client.get(url, headers=teacher | {"X-Scope-Node-Id": str(scope)})
    assert r.status_code == 403


async def test_the_command(sm, world, engine, monkeypatch, capsys):
    from types import SimpleNamespace

    a = await _loaded(sm, world)
    monkeypatch.setattr(
        cli, "get_settings", lambda: SimpleNamespace(env="dev", database_url="unused")
    )
    monkeypatch.setattr(cli, "make_engine", lambda _url: engine)
    monkeypatch.setattr(teaching_demo, "load_teachers", _no_teachers)
    assert await cli.demo_teaching(a.tenant.code, "abia.example") == 0
    assert '"teachers": []' in capsys.readouterr().out
    with pytest.raises(SystemExit, match="not found"):
        await cli.demo_teaching("NOPE", "x.example")
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(env="prod"))
    with pytest.raises(SystemExit, match="never loaded in production"):
        await cli.demo_teaching(a.tenant.code, "abia.example")


async def _no_teachers(*_a, **_k):
    return teaching_demo.TeachingDemo()


async def test_what_the_demonstration_skips(sm, world, monkeypatch):
    """No learners in a course: no assignments; courses that cannot make a semester's units, no
    class teacher of Mathematics, or no semester under way: that teacher is left out."""
    from datetime import date

    from sqlalchemy import update

    from syntegra.academic.models import AcademicPeriod, ClassGroup
    from syntegra.learners import api as learners
    from syntegra.platform.session import PLATFORM_BYPASS

    a = await _loaded(sm, world)

    async def nobody(*_a, **_k):
        return []

    monkeypatch.setattr(lms, "_members", nobody)
    async with sm() as s, s.begin():
        out = await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="TEST Pilot")
    assert len(out.teachers) == 3 and all(t.assignments == 0 for t in out.teachers)
    monkeypatch.undo()
    monkeypatch.setattr(learners, "UNITS", (100, 2))
    async with sm() as s, s.begin():
        out = await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="TEST Pilot")
    assert "lecturer@abia.example" not in {t.login for t in out.teachers}
    monkeypatch.undo()
    bypass = {PLATFORM_BYPASS: True}
    async with sm() as s, s.begin():
        await s.execute(
            update(ClassGroup).values(class_teacher_staff_id=None).execution_options(**bypass)
        )
        await s.execute(
            update(AcademicPeriod)
            .where(AcademicPeriod.kind == "semester")
            .values(starts_on=date(2099, 1, 4), ends_on=date(2099, 6, 25))
            .execution_options(**bypass)
        )
    async with sm() as s, s.begin():
        out = await teaching_demo.load_teachers(s, a.tenant.id, "abia.example", prefix="TEST Pilot")
    assert out.teachers == []
