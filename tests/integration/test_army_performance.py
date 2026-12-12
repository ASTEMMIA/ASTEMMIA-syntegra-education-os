"""The Army performance dashboard (ADR-049): every Army school from attendance to
examinations, rolled up by body and school type, with the schools that need attention."""

import json
from datetime import date

from sqlalchemy import select

from syntegra.attendance import api as attendance
from syntegra.compliance import api as compliance
from syntegra.defence import operations as ops
from syntegra.defence import performance as army
from syntegra.iam import api as iam
from syntegra.lms import demo as lms_demo
from syntegra.lms.models import Course
from tests.integration.test_defence import DEPOT, _army, _as
from tests.integration.test_staff import CRYPTO

KADUNA = "Command Secondary School, Kaduna"


async def test_the_army_sees_every_school_from_attendance_to_examinations(sm, world, client):
    a = await _army(sm, world)
    small = [  # the demo file's schools, with three learners a class to keep the test quick
        {**x, "learners_per_class": dict.fromkeys(x["learners_per_class"], 3)}
        for x in json.loads(ops.DEMO_SCHOOLS.read_text(encoding="utf-8"))["schools"]
    ]
    async with sm() as s, s.begin():
        demo = await ops.load_demo_schools(
            s, CRYPTO, a.tenant.id, a.bodies, activity_days=2, schools=small
        )
        base = json.loads(ops.OPERATIONS.read_text(encoding="utf-8"))
        base["learners_per_class"] = dict.fromkeys(base["learners_per_class"], 2)
        depot = await ops.load_operations(
            s, CRYPTO, a.tenant.id, a.bodies, doc=base, activity_days=2
        )
    assert [d.school for d in demo] == [
        KADUNA,
        "Command Day Secondary School, Abeokuta",
        "Command Children School, Mokola Barracks, Ibadan",
        "NAOWA Nursery and Primary School, Ikeja",
    ]
    assert all(d.learners and d.approved_sheets and d.registers for d in demo)
    assert all(d.lectures > 0 for d in demo)
    kaduna = demo[0]
    assert kaduna.learners == 6 * 2 * 3  # JSS 1 to SSS 3, two arms each
    assert kaduna.accounts == ["principal.css-kaduna@army.example"] and not kaduna.parents
    assert depot.approved_sheets == 0 and depot.learners > 0  # no examinations asked for
    assert depot.lectures == 0  # no lectures asked for
    assert kaduna.lectures == 12 * 3 * 2  # 12 classes, 3 subjects, 2 school days
    assert all(d.lesson_registers > 0 for d in demo) and depot.lesson_registers == 0
    async with sm() as s, s.begin():
        again = await ops.load_demo_schools(s, CRYPTO, a.tenant.id, a.bodies)
        assert all(d.skipped for d in again)
        # Curriculum compliance (ADR-052): the nightly snapshot of the whole Army.
        snap = await compliance.scheduled(s, a.tenant.id, attendance.local_now().date())
        assert snap.institutions == 5 and snap.classes > 0
        with _as(a, a.root):
            p = await army.performance(s)

    assert p.service == "Nigerian Army" and p.days == 30
    assert p.total.schools == 143 and p.total.reporting == 5
    assert p.total.learners == sum(x.learners for x in p.schools)
    assert p.total.attendance_rate is not None and p.total.results > 0
    assert p.total.average_score is not None and p.total.pass_rate is not None
    assert [g.code for g in p.by_body] == ["NAEC", "DCSS", "TRADOC", "MOD-ESD"]
    dcss = next(g for g in p.by_body if g.code == "DCSS")
    assert dcss.schools == 107 and dcss.reporting == 5 and dcss.learners == p.total.learners
    tradoc = next(g for g in p.by_body if g.code == "TRADOC")
    assert tradoc.reporting == 0 and tradoc.attendance_rate is None and tradoc.results == 0
    assert {g.code for g in p.by_type} >= {"CSS", "CDSS", "CCS", "NAOWA", "NAPS", "TRG"}
    assert [x.reporting for x in p.schools[:5]] == [True] * 5  # reporting schools first
    css = next(x for x in p.schools if x.name == KADUNA)
    assert css.demo and css.teachers > 12 and css.learners_per_teacher is not None
    assert css.attendance_rate is not None and css.staff_attendance_rate is not None
    assert css.results > 0 and css.average_score is not None and css.pass_rate is not None
    assert css.lectures == 72 and css.online_lectures > 0
    assert 0 < css.lecture_attendance_rate <= 1
    assert p.total.lectures == sum(d.lectures for d in demo) and p.total.online_lectures > 0
    assert p.total.recorded_lectures > 0 and p.total.lecture_attendance_rate is not None
    assert dcss.lectures == p.total.lectures and tradoc.lectures == 0
    d = next(x for x in p.schools if x.name == DEPOT)
    assert d.results == 0 and d.average_score is None and d.pass_rate is None
    assert d.lectures == 0 and d.lecture_attendance_rate is None
    css = next(x for x in p.schools if x.name == KADUNA)
    assert css.compliance_score is not None and css.compliance_status is not None
    assert css.topic_coverage is not None and 0 <= css.topic_coverage <= 1
    assert p.total.compliance_score is not None and p.total.topic_coverage is not None
    assert next(g for g in p.by_body if g.code == "TRADOC").compliance_score is None
    off = [x for x in p.schools if x.compliance_status == "off_track" and x.learners]
    assert all("Curriculum compliance off track" in x.attention for x in off)
    quiet = next(x for x in p.schools if x.school_type == "TRG")
    assert not quiet.reporting and quiet.attention == [] and quiet.attendance_rate is None
    assert all(x.attention for x in p.attention)

    async with sm() as s, s.begin():
        with _as(a, a.root):
            u = await iam.user_by_login(s, a.tenant.id, "commander.naec@army.example")
    assert u is not None
    r = await client.post(
        "/v1/auth/dev-login",
        json={"tenant_code": a.tenant.code, "login": "commander.naec@army.example"},
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(a.root)}
    r = await client.get("/v1/defence/performance", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["total"]["reporting"] == 5 and len(r.json()["schools"]) == 143


def test_why_a_school_needs_attention():
    assert army._attention(0, 0, 0, 0, 0, 0, 0) == []  # not yet reporting
    assert army._attention(30, 0, 0, 0, 0, 0, 0) == ["No class registers in the last 30 days"]
    assert army._attention(30, 100, 95, 20, 20, 10, 9) == []
    assert army._attention(30, 100, 80, 20, 15, 10, 4) == [
        "Learner attendance below 90%",
        "Staff attendance below 90%",
        "Pass rate below 50%",
    ]


async def test_demonstration_lectures_run_once(sm, world):
    """Loading the lectures again writes nothing more; a course already open is reused."""
    a = await _army(sm, world)
    small = [
        {**x, "learners_per_class": dict.fromkeys(x["learners_per_class"], 2)}
        for x in json.loads(ops.DEMO_SCHOOLS.read_text(encoding="utf-8"))["schools"][2:3]
    ]
    async with sm() as s, s.begin():
        [ccs] = await ops.load_demo_schools(
            s, CRYPTO, a.tenant.id, a.bodies, activity_days=1, examinations=False, schools=small
        )
        assert ccs.lectures > 0
        with _as(a, a.root):
            [course] = (await s.execute(select(Course).limit(1))).scalars()
            first = await lms_demo.load_lectures(
                s, [course.offering_id], today=date.today(), days=1, seed=1
            )
    assert (first.courses, first.delivered, first.scheduled, first.attendance) == (0, 0, 0, 0)


def test_demonstration_school_days_skip_weekends() -> None:
    # Monday 14 December 2026: the three school days before it are Wed-Fri.
    assert lms_demo._school_days(date(2026, 12, 14), 3) == [
        date(2026, 12, 9),
        date(2026, 12, 10),
        date(2026, 12, 11),
    ]
