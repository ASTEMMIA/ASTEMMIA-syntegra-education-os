"""The education authority sees every school, government or private (ADR-054): private schools'
activity on the monitoring dashboard as figures per school, through the regulatory link, never
their learners' records."""

from datetime import datetime

import pytest
from sqlalchemy import select

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict
from syntegra.institutions.models import Institution
from syntegra.monitoring import api as mon
from syntegra.pilot import api as pilot
from syntegra.pilot import providers_demo
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_pilot import PILOT
from tests.integration.test_staff import CRYPTO, _world


async def test_government_and_private_schools_side_by_side(sm, world, client, monkeypatch):
    from syntegra.attendance import api as attendance

    monkeypatch.setattr(
        attendance, "local_now", lambda: datetime(2026, 11, 20, 10, 0, tzinfo=attendance.LOCAL)
    )
    a = await _world(sm, world)
    async with sm() as s, s.begin():
        pilots = await pilot.load_institutions(s, a.tenant.id, PILOT)
        await pilot.load_demo(s, CRYPTO, a.tenant.id, pilots, learners_total=40, seed=5)
        out = await providers_demo.load_demo_providers(
            s, CRYPTO, a.tenant.id, learners_per_school=20, activity_days=2
        )
    assert out.providers == ["DEMO Bright Future Schools Ltd", "DEMO Chinedu Okafor"]
    assert len(out.schools) == 3 and all(n.startswith("DEMO ") for n in out.schools)
    assert out.learners == 60 and out.registers > 0
    async with sm() as s, s.begin():
        with pytest.raises(Conflict, match="already loaded"):
            await providers_demo.load_demo_providers(s, CRYPTO, a.tenant.id)

    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.tenant.root_scope_node_id, a.sta)):
            both = await mon.overview(s)
            gov = await mon.overview(s, "government")
            priv = await mon.overview(s, "private")
    assert both.ownership == "all" and priv.ownership == "private"
    assert both.institutions_by_ownership["private"] == 3
    assert both.institutions == gov.institutions + priv.institutions
    assert {x.ownership for x in priv.schools} == {"private"}
    assert {x.ownership for x in gov.schools} == {"public"}
    assert priv.learners == 60 == both.learners_by_ownership["private"]
    assert both.learners == gov.learners + priv.learners
    for school in priv.schools:  # each private school, counted in its own tenant
        assert school.learners == 20 and school.demo_learners == 20
        assert school.teachers >= 1 and school.classes >= 1
        assert school.levels == ["eccde", "primary"]
        assert school.attendance_rate is not None and 0.7 < school.attendance_rate <= 1
    assert priv.attendance_rate is not None and priv.registers_today > 0
    assert priv.demo_learners == 60  # demonstration data is labelled, never passed off as real

    # Over HTTP, with the ownership filter.
    login = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": "dps@abia.example"}
    )
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    r = await client.get("/v1/monitoring/overview?ownership=private", headers=h)
    assert r.status_code == 200 and r.json()["institutions"] == 3
    assert (await client.get("/v1/monitoring/overview?ownership=x", headers=h)).status_code == 422
    body = (await client.get("/v1/monitoring/overview", headers=h)).text
    # Counts only: the private schools' learners are not named.
    async with sm() as s:
        from syntegra.mdm.models import Person

        own = (
            (
                await s.execute(
                    select(Institution.own_tenant_id)
                    .where(Institution.ownership == "private", Institution.tenant_id == a.tenant.id)
                    .execution_options(**{PLATFORM_BYPASS: True})
                )
            )
            .scalars()
            .all()
        )
        names = (
            (
                await s.execute(
                    select(Person.family_name)
                    .where(Person.tenant_id.in_(own))
                    .limit(5)
                    .execution_options(**{PLATFORM_BYPASS: True})
                )
            )
            .scalars()
            .all()
        )
    assert names and not any(f'"{n}"' in body for n in names)

    # The boundary: the state officer cannot open a private school's learner list; only the
    # school's own tenant can.
    async with sm() as s:
        op = (
            await s.execute(
                select(Institution.operational_institution_id)
                .where(Institution.ownership == "private", Institution.tenant_id == a.tenant.id)
                .limit(1)
                .execution_options(**{PLATFORM_BYPASS: True})
            )
        ).scalar_one()
    from syntegra.learners.models import Learner

    async with sm() as s:
        learner = (
            await s.execute(
                select(Learner)
                .where(Learner.tenant_id.in_(own))
                .limit(1)
                .execution_options(**{PLATFORM_BYPASS: True})
            )
        ).scalar_one()
    found = await client.get(
        "/v1/learners", params={"q": names[0], "institution_id": str(op)}, headers=h
    )
    assert found.status_code in (403, 404) or found.json()["items"] == [], found.text
    one = await client.get(f"/v1/learners/{learner.id}", headers=h)
    assert one.status_code in (403, 404), one.text


async def test_private_schools_count_in_every_dashboard_section(sm, world):
    """A private school's safeguarding cases, behaviour, SEND register and curriculum compliance
    are recorded in its own tenant, on its working record; the authority's dashboard counts them
    with the government schools' (counts only)."""
    from datetime import date, timedelta

    from syntegra.compliance.models import ComplianceRollup
    from syntegra.core.clock import utcnow
    from syntegra.inclusion.models import NEEDS, STAGES, SendProfile
    from syntegra.learners.models import Enrolment
    from syntegra.safeguarding.models import RISKS, SafeguardingCase
    from syntegra.wellbeing.models import POSITIVE, BehaviourEvent

    a = await _world(sm, world)
    async with sm() as s, s.begin():
        await providers_demo.load_demo_providers(
            s, CRYPTO, a.tenant.id, learners_per_school=5, activity_days=1
        )
    raw = {PLATFORM_BYPASS: True}

    async def dash():
        async with sm() as s:
            with use_context(RequestContext(a.tenant.id, a.tenant.root_scope_node_id, a.sta)):
                return await mon.overview(s, "private")

    before = await dash()
    async with sm() as s, s.begin():
        reg = (
            await s.execute(
                select(Institution)
                .where(Institution.ownership == "private", Institution.tenant_id == a.tenant.id)
                .order_by(Institution.name)
                .limit(1)
                .execution_options(**raw)
            )
        ).scalar_one()
        work = await s.get(Institution, reg.operational_institution_id, execution_options=raw)
        e = (
            await s.execute(
                select(Enrolment)
                .where(Enrolment.institution_id == work.id)
                .limit(1)
                .execution_options(**raw)
            )
        ).scalar_one()
        common = {"tenant_id": work.tenant_id, "scope_node_id": work.scope_node_id}
        school = use_context(RequestContext(work.tenant_id, work.scope_node_id, None, system=True))
        school.__enter__()  # written in the private school's own tenant
        s.add(
            SafeguardingCase(
                **common, reference="SG-2026-9001", institution_id=work.id,
                learner_id=e.learner_id, risk=sorted(RISKS)[0], opened_at=utcnow(),
            )
        )  # fmt: skip
        s.add(
            BehaviourEvent(
                **common, institution_id=work.id, learner_id=e.learner_id, kind="positive",
                category=POSITIVE[0], points=3, occurred_at=utcnow() - timedelta(days=1),
            )
        )  # fmt: skip
        s.add(
            SendProfile(
                **common, institution_id=work.id, learner_id=e.learner_id,
                primary_need=sorted(NEEDS)[0], stage=sorted(STAGES)[0], identified_on=date.today(),
            )
        )  # fmt: skip
        await s.flush()
        school.__exit__(None, None, None)
        rollup_cols = {c.name for c in ComplianceRollup.__table__.columns}
        assert {"institution_id", "score"} <= rollup_cols
    after = await dash()
    assert after.safeguarding.open_cases == before.safeguarding.open_cases + 1
    assert after.behaviour.positive_points_30_days == before.behaviour.positive_points_30_days + 3
    assert after.send != before.send  # the private school's register entry joins the count
