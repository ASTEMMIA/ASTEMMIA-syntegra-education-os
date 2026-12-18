"""Pilot institutions, demonstration data and the monitoring dashboard (ADR-031).

The real pilot list is confidential and never in the repository: these tests use made-up
institutions in the same shape.
"""

from datetime import date

import pytest
from sqlalchemy import func, select, update

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, ValidationFailed
from syntegra.iam.models import AppUser
from syntegra.learners import api as lrn
from syntegra.mdm import api as mdm
from syntegra.mdm.models import Person
from syntegra.monitoring import api as mon
from syntegra.pilot import api as pilot
from syntegra.pilot.names import PHONE_PREFIX, Names
from syntegra.platform.session import PLATFORM_BYPASS
from tests.audit_helpers import verify_all_days
from tests.integration.test_staff import CRYPTO, _world, as_

PILOT = """board,name,type,lga,levels,address_line1,town,postcode,latitude,longitude
ASUBEB,TEST Pilot Primary School,,Aba North,Primary,1 Rd,Aba,450101,5.1200,7.3700
ASUBEB,TEST Pilot Girls Secondary School,,Umuahia North,JSS; SSS,2 Rd,Umuahia,440236,5.52,7.49
MIN-TERTIARY-EDUCATION,TEST Pilot Technical College,Technical college,Umuahia South,Technical,3 Rd,Umuahia,440236,5.47,7.49
MIN-TERTIARY-EDUCATION,TEST Pilot Polytechnic,Poly,Osisioma,ND/HND,4 Rd,Aba,450102,5.145,7.335
"""  # noqa: E501
ABA_CENTRAL = PILOT.replace("Aba North,Primary", "Aba Central,Primary")


def test_allocation_and_names():
    assert pilot.allocate(2500, [6, 6, 6, 6, 6, 3, 4]) == [406, 406, 405, 405, 405, 203, 270]
    assert sum(pilot.allocate(7, [1, 1, 1])) == 7 and pilot.allocate(5, [0, 0]) == [0, 0]
    assert pilot.single_sex("TEST Girls Secondary School") == "F"
    assert pilot.single_sex("Boys' High School") == "M"
    assert pilot.single_sex("TEST High School") is None
    names = Names(1)
    kids = [names.child(9, date(2026, 9, 14)) for _ in range(300)]
    assert len({(k.given, k.family, k.born) for k in kids}) == 300  # all different
    assert all(k.guardian_phone.startswith(PHONE_PREFIX) for k in kids)  # never a mobile
    assert all(date(2016, 9, 15) <= k.born <= date(2017, 9, 14) for k in kids)  # age 9 at start
    assert {k.sex for k in (names.child(14, date(2026, 9, 14), "F") for _ in range(50))} == {"F"}
    same = Names(1)  # the same seed makes the same people
    assert [same.child(9, date(2026, 9, 14)).given for _ in range(3)] == [k.given for k in kids[:3]]


async def test_pilot_institutions_load_all_or_nothing(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        with pytest.raises(ValidationFailed, match="nothing was registered") as e:
            await pilot.load_institutions(s, a.tenant.id, ABA_CENTRAL)
        assert "Aba Central" in (e.value.next_action or "")
        with pytest.raises(ValidationFailed, match="'board' column"):
            await pilot.load_institutions(s, a.tenant.id, "name,lga\nX,Aba North\n")
    async with sm() as s, s.begin():
        first = await pilot.load_institutions(s, a.tenant.id, PILOT)
    assert [(p.board, p.lga, p.created) for p in first] == [
        ("ASUBEB", "Aba North", True),
        ("ASUBEB", "Umuahia North", True),
        ("MIN-TERTIARY-EDUCATION", "Umuahia South", True),
        ("MIN-TERTIARY-EDUCATION", "Osisioma", True),
    ]
    async with sm() as s, s.begin():
        again = await pilot.load_institutions(s, a.tenant.id, PILOT)
    assert [p.id for p in again] == [p.id for p in first] and not any(p.created for p in again)


async def test_demonstration_data_and_monitoring(sm, world, client):
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        out = await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=150, seed=7)
    by = {x.name: x for x in out.schools}
    assert out.learners == 150 and sum(x.learners for x in out.schools) == 150
    assert by["TEST Pilot Polytechnic"].classes == 0  # tertiary learners take courses
    assert by["TEST Pilot Polytechnic"].teachers >= 1
    assert all(x.teachers >= x.classes for x in out.schools)
    async with sm() as s, s.begin():
        with pytest.raises(Conflict, match="already loaded"):
            await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=10)
        assert await pilot.demo_loaded(s, a.tenant.id) == 150
        # Every person made is marked: each learner, their guardian, each teacher.
        demo_people = (
            await s.execute(
                select(func.count(Person.id))
                .where(Person.source_system == mdm.DEMO_SOURCE)
                .execution_options(**pilot.BYPASS)
            )
        ).scalar_one()
        assert demo_people == 150 + 150 + out.teachers
    girls = next(p for p in pilots if "Girls" in p.name)
    primary = next(p for p in pilots if "Primary" in p.name)
    async with sm() as s, s.begin(), as_(a, scope=girls.scope_node_id):
        found = await lrn.find_learners(s, "DEMO/", institution_id=girls.id)
        assert found and all(e.demo for e in found)
        sexes = {(await lrn.get_learner(s, e.learner_id)).sex for e in found}
        assert sexes == {"F"}  # a girls' school
    # A real child with exactly a demo child's name and birthday is not matched with it.
    async with sm() as s, s.begin(), as_(a, scope=primary.scope_node_id):
        demo_kid = (await lrn.find_learners(s, "DEMO/", institution_id=primary.id))[0]
        k = await lrn.get_learner(s, demo_kid.learner_id)
        assert k.demo and k.guardians[0].phone.startswith("+234700")
        sess = demo_kid.session_id
        real = await lrn.register_direct(
            s,
            CRYPTO,
            primary.id,
            lrn.PupilIn(
                given_name=k.first_name,
                family_name=k.surname,
                other_names=k.other_names,
                date_of_birth=k.date_of_birth,
                sex=k.sex,
                guardian_name="Real Parent",
                guardian_phone="08031230000",
                guardian_relationship="mother",
            ),
            lrn.EnrolIn(sess, demo_kid.year_code),
        )
        assert real.learner_id != k.id and not real.demo
    # The State's dashboard: everything beneath it, demonstration data counted apart.
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.tenant.root_scope_node_id, a.sta)):
            o = await mon.overview(s)
    assert (o.institutions, o.learners, o.demo_learners) == (6, 151, 150)  # + 2 in the world
    assert o.girls + o.boys == 151 and o.teachers == out.teachers == o.demo_teachers
    assert o.classes == out.classes and o.pupil_teacher_ratio == round(151 / out.teachers, 1)
    assert {a.lga for a in o.by_lga} >= {"Aba North", "Umuahia North", "Umuahia South", "Osisioma"}
    assert o.infrastructure and o.infrastructure.institutions == 6
    assert o.infrastructure.surveyed == 0 and o.infrastructure.uptime_30d is None
    assert o.inspection and o.inspection.inspected_12_months == 0 and o.inspection.planned == 0
    assert o.attendance_rate is None and o.results == 0  # no registers or results yet
    assert next(x for x in o.schools if x.id == girls.id).boys == 0
    assert all(x.latitude and x.longitude for x in o.schools if x.id in {p.id for p in pilots})
    # A school sees only itself.
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, primary.scope_node_id, None, system=True)):
            mine = await mon.overview(s)
    assert [x.id for x in mine.schools] == [primary.id] and mine.learners == by[
        primary.name
    ].learners + 1

    # Over HTTP: the state officer may look; the HR officer may not.
    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.get("/v1/monitoring/overview", headers=await login("dps@abia.example"))
    assert r.status_code == 200 and r.json()["demo_learners"] == 150, r.text
    assert "Real Parent" not in r.text and k.first_name not in r.text  # counts, not names
    r = await client.get("/v1/monitoring/overview", headers=await login("hr@asubeb.example"))
    assert r.status_code == 403
    async with sm() as s:
        assert await verify_all_days(s, a.tenant.id)


async def test_demonstration_activity(sm, world, monkeypatch):
    from datetime import datetime

    from syntegra.attendance import api as attendance

    monkeypatch.setattr(
        attendance, "local_now", lambda: datetime(2026, 11, 20, 10, 0, tzinfo=attendance.LOCAL)
    )
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        out = await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=60, seed=3)
        act = await pilot.load_activity(s, a.tenant.id, pilots, days=3)
    assert act.days == [date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)]
    assert act.registers == out.classes * 3 * 2
    assert (
        act.marks == sum(x.learners for x in out.schools if x.classes) * 3 * 2
    )  # everyone in a class, twice a day
    assert act.staff_days > 0 and act.scores > 0
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.tenant.root_scope_node_id, a.sta)):
            o = await mon.overview(s)
    assert o.attendance_rate is not None and 0.8 < o.attendance_rate <= 1
    assert o.registers_today == out.classes and o.results == 0  # tests only, nothing approved


async def test_attendance_top_up(sm, world, engine, monkeypatch):
    """The daily top-up adds only what is missing, leaves taken registers alone, and is safe to
    run again; the command refuses production."""
    from datetime import datetime
    from types import SimpleNamespace

    from syntegra import cli
    from syntegra.attendance import api as attendance
    from syntegra.attendance.models import LearnerMark, Register

    now = {"t": datetime(2026, 11, 18, 10, 0, tzinfo=attendance.LOCAL)}
    monkeypatch.setattr(attendance, "local_now", lambda: now["t"])
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        out = await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=60, seed=3)
        await pilot.load_activity(s, a.tenant.id, pilots, days=1)
    raw = {PLATFORM_BYPASS: True}
    async with sm() as s:
        first = {
            (m.learner_id, m.register_id): m.status
            for m in (await s.execute(select(LearnerMark).execution_options(**raw))).scalars()
        }
    # Two school days later (a Friday), with the last three school days asked for.
    now["t"] = datetime(2026, 11, 20, 10, 0, tzinfo=attendance.LOCAL)
    async with sm() as s, s.begin():
        top = await pilot.top_up_attendance(s, days=3)
    assert top.registers == out.classes * 2 * 2 and top.tenants == 1  # Thursday and Friday
    assert top.staff_days > 0 and top.schools >= 1
    async with sm() as s:
        days = (
            await s.execute(select(Register.on_date).distinct().execution_options(**raw))
        ).scalars()
        assert sorted(days) == [date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)]
        again = {
            (m.learner_id, m.register_id): m.status
            for m in (await s.execute(select(LearnerMark).execution_options(**raw))).scalars()
        }
    assert all(again[k] == v for k, v in first.items())  # Wednesday as it was taken
    # Run again: nothing left to add.
    monkeypatch.setattr(cli, "make_engine", lambda url: engine)
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x", env="dev"))
    assert await cli.demo_attendance(3) == 0
    async with sm() as s, s.begin():
        assert (await pilot.top_up_attendance(s, days=3)).registers == 0
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x", env="prod"))
    with pytest.raises(SystemExit, match="never loaded in production"):
        await cli.demo_attendance(3)


async def test_demo_logins(sm, world, engine, monkeypatch, capsys):
    """Works officer and inspector over the tenant, and the head of the busiest government
    school; again adds nothing; the command refuses production and unknown tenants."""
    from types import SimpleNamespace

    from syntegra import cli
    from syntegra.iam import api as iam

    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=60, seed=3)
        added = await pilot.demo_logins(s, a.tenant.id, "abia.example")
    assert added == ["works@abia.example (WRK)", "inspector@abia.example (INSP)",
                     "certificates@abia.example (CERT)", "head@abia.example (HEAD)",
                     "education.admin@abia.example (EDA)",
                     "bursar@abia.example (FINO)"]  # fmt: skip
    async with sm() as s:
        head = await iam.user_by_login(s, a.tenant.id, "head@abia.example")
        assert head is not None and head.display_name.startswith("Head, ")
    monkeypatch.setattr(cli, "make_engine", lambda url: engine)
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x", env="dev"))
    assert await cli.demo_logins(a.tenant.code, "abia.example") == 0
    assert '"added": []' in capsys.readouterr().out
    with pytest.raises(SystemExit, match="NOPE not found"):
        await cli.demo_logins("NOPE", "x.example")
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x", env="prod"))
    with pytest.raises(SystemExit, match="never loaded in production"):
        await cli.demo_logins(a.tenant.code, "abia.example")
    # A tenant with no school classes yet: the officers only.
    async with sm() as s, s.begin():
        from syntegra.academic.models import ClassGroup

        await s.execute(
            update(ClassGroup).values(status="closed").execution_options(**{PLATFORM_BYPASS: True})
        )
        await s.execute(
            update(AppUser)
            .where(AppUser.login.like("%@abia.example"), AppUser.tenant_id == a.tenant.id)
            .values(login=AppUser.login + ".old")
            .execution_options(**{PLATFORM_BYPASS: True})
        )
        again = await pilot.demo_logins(s, a.tenant.id, "abia.example")
    assert again == ["works@abia.example (WRK)", "inspector@abia.example (INSP)",
                     "certificates@abia.example (CERT)"]  # fmt: skip
