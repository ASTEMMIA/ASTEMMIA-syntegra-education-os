"""Infrastructure register and telemetry (CEDA §28, ADR-040)."""

import dataclasses
import hashlib
import hmac
from datetime import datetime, timedelta

import orjson
import pytest
from pydantic import SecretStr

from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.infrastructure import api as infra
from syntegra.infrastructure.models import SiteHour
from syntegra.monitoring import api as mon
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import as_

NOW = datetime(2026, 12, 5, 10, 30)


def _h(hour, up=60, grid=0, solar=0, battery=0):
    return SiteHour(
        hour=hour,
        link_up_minutes=up,
        grid_minutes=grid,
        solar_minutes=solar,
        battery_minutes=battery,
    )


def test_status_rules():
    fresh = datetime(2026, 12, 5, 9)
    assert infra.network_status(False, None, NOW) == "no_link"
    assert infra.network_status(True, None, NOW) == "no_telemetry"
    assert infra.network_status(True, _h(fresh, up=60), NOW) == "connected"
    assert infra.network_status(True, _h(fresh, up=57), NOW) == "connected"
    assert infra.network_status(True, _h(fresh, up=30), NOW) == "degraded"
    assert infra.network_status(True, _h(fresh, up=0), NOW) == "offline"
    stale = datetime(2026, 12, 5, 7)  # ended 08:00, 2.5 hours ago
    assert infra.network_status(True, _h(stale, up=60), NOW) == "offline"

    assert infra.power_source(False, None, NOW) == "no_system"
    assert infra.power_source(True, None, NOW) == "no_telemetry"
    assert infra.power_source(True, _h(stale, solar=60), NOW) == "no_telemetry"
    assert infra.power_source(True, _h(fresh, grid=20, solar=40), NOW) == "solar"
    assert infra.power_source(True, _h(fresh, grid=30, solar=30), NOW) == "grid"  # tie: grid
    assert infra.power_source(True, _h(fresh, solar=10, battery=50), NOW) == "battery"
    assert infra.power_source(True, _h(fresh), NOW) == "none"

    assert infra.uptime([]) == (None, 0)
    assert infra.uptime([_h(fresh, up=60), _h(fresh, up=30)]) == (0.75, 2)


def test_telemetry_values():
    now = datetime(2026, 12, 5, 10, 30)
    good = infra._values({"hour": "2026-12-05T09:00:00Z", "link_up_minutes": 60}, now)
    assert good["hour"] == datetime(2026, 12, 5, 9) and good["grid_minutes"] == 0
    assert good["latency_ms"] is None
    lagos = infra._values({"hour": "2026-12-05T10:00:00+01:00", "link_up_minutes": 5}, now)
    assert lagos["hour"] == datetime(2026, 12, 5, 9)  # stored as UTC
    for row, reason in (
        ({"hour": 5, "link_up_minutes": 1}, "ISO 8601"),
        ({"hour": "yesterday", "link_up_minutes": 1}, "ISO 8601"),
        ({"hour": "2026-12-05T09:00:00", "link_up_minutes": 1}, "time zone"),
        ({"hour": "2026-12-05T09:30:00Z", "link_up_minutes": 1}, "on the hour"),
        ({"hour": "2026-12-05T10:00:00Z", "link_up_minutes": 1}, "not finished"),
        ({"hour": "2025-10-01T09:00:00Z", "link_up_minutes": 1}, "too old"),
        ({"hour": "2026-12-05T09:00:00Z"}, "link_up_minutes"),
        ({"hour": "2026-12-05T09:00:00Z", "link_up_minutes": 61}, "link_up_minutes"),
        ({"hour": "2026-12-05T09:00:00Z", "link_up_minutes": True}, "link_up_minutes"),
        (
            {"hour": "2026-12-05T09:00:00Z", "link_up_minutes": 1, "grid_minutes": 40,
             "solar_minutes": 30},
            "more than 60",
        ),
    ):  # fmt: skip
        with pytest.raises(ValueError, match=reason):
            infra._values(row, now)


def _hours_ago(n):
    top = utcnow().replace(minute=0, second=0, microsecond=0)
    return top - timedelta(hours=n)


def _iso(d):
    return d.isoformat() + "Z"


async def _infra_world(sm, world):
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.state = await _user(s, a, "infra@abia.example", "STA", root)
        a.tch = await _user(s, a, "tch@central.example", "TCH", a.school)
    return a


async def test_register_telemetry_and_incidents(sm, world):
    a = await _infra_world(sm, world)
    root = a.tenant.root_scope_node_id
    d = today()

    # The head surveys the school.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        bad = infra.SurveyIn(d, 10, 8, 40, 5, "grid", "mobile")
        for change, reason in (
            ({"surveyed_on": d + timedelta(days=1)}, "future"),
            ({"usable_classrooms": 11}, "usable classrooms"),
            ({"electricity": "wind"}, "electricity"),
            ({"internet": "carrier pigeon"}, "internet"),
            ({"note": "x" * 1001}, "1,000"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await infra.record_survey(s, a.aba.id, dataclasses.replace(bad, **change))
        first = await infra.record_survey(
            s, a.aba.id, infra.SurveyIn(d - timedelta(days=30), 12, 9, 0, 2, "none", "none")
        )
        latest = await infra.record_survey(
            s, a.aba.id, infra.SurveyIn(d, 12, 10, 40, 6, "grid", "mobile", note="  Roof fixed ")
        )
        assert latest.note == "Roof fixed" and first.classrooms == 12
        with pytest.raises(NotFound):  # another school is out of the head's scope
            await infra.record_survey(s, a.umu.id, bad)
        assert [r.name for r in await infra.sites(s)] == [a.aba.name]

    # The State installs broadband and solar, and replaces the link.
    async with sm() as s, s.begin(), as_(a, a.state, root):
        with pytest.raises(ValidationFailed, match="backhaul"):
            await infra.install_link(s, a.aba.id, infra.LinkIn("cable", 10, 2, d))
        with pytest.raises(ValidationFailed, match="future"):
            await infra.install_link(s, a.aba.id, infra.LinkIn("fibre", 10, 2, d + timedelta(1)))
        with pytest.raises(ValidationFailed, match="bandwidth"):
            await infra.install_link(s, a.aba.id, infra.LinkIn("fibre", 0, 2, d))
        old = await infra.install_link(
            s, a.aba.id, infra.LinkIn("microwave", 20, 2, d - timedelta(days=20))
        )
        with pytest.raises(Conflict, match="before the one it replaces"):
            await infra.install_link(
                s, a.aba.id, infra.LinkIn("fibre", 100, 4, d - timedelta(days=21))
            )
        new = await infra.install_link(
            s, a.aba.id, infra.LinkIn("fibre", 100, 4, d - timedelta(days=10))
        )
        with pytest.raises(ValidationFailed, match="future"):
            await infra.install_power(
                s, a.aba.id, infra.PowerIn(5000, 10000, 5000, d + timedelta(1))
            )
        power = await infra.install_power(
            s, a.aba.id, infra.PowerIn(5000, 10000, 5000, d - timedelta(days=10))
        )
        with pytest.raises(NotFound):
            await infra.retire(s, "link", a.aba.id, d)
        with pytest.raises(Conflict, match="already"):
            await infra.retire(s, "link", old.id, d)
        with pytest.raises(ValidationFailed, match="between"):
            await infra.retire(s, "power", power.id, d - timedelta(days=11))
        # Township gets a link that is later taken out.
        umu = await infra.install_link(s, a.umu.id, infra.LinkIn("satellite", 10, 1, d))
        await infra.retire(s, "link", umu.id, d)
        v = await infra.site(s, a.aba.id)
        assert v.link and v.link.id == new.id and v.power and v.power.id == power.id
        assert v.row.network == "no_telemetry" and v.row.power == "no_telemetry"
        assert v.survey and v.survey.id == latest.id and len(v.surveys) == 2
        assert v.row.bandwidth_mbps == 100 and v.row.pv_watts == 5000

    # Telemetry: a good hour, a whole hour down (incidents open), then back (they close).
    code = a.aba.institution_code
    sys = as_(a, None, root)
    async with sm() as s, s.begin(), sys:
        with pytest.raises(ValidationFailed, match="at most"):
            await infra.ingest(s, "not a list")
        r = await infra.ingest(
            s,
            [
                {"site": code, "hour": _iso(_hours_ago(4)), "link_up_minutes": 60,
                 "grid_minutes": 60},
                {"site": code, "hour": _iso(_hours_ago(3)), "link_up_minutes": 0},
                {"site": "NOPE", "hour": _iso(_hours_ago(3)), "link_up_minutes": 0},
                "junk",
                {"site": a.umu.institution_code, "hour": _iso(_hours_ago(3)), "link_up_minutes": 0},
            ],
        )  # fmt: skip
        assert r.accepted == 3 and r.incidents_opened == 2
        assert [x["reason"] for x in r.rejected] == ["unknown site code", "each hour is an object"]
        r = await infra.ingest(
            s,
            [
                {"site": code, "hour": _iso(_hours_ago(2)), "link_up_minutes": 0},  # still down
                {"site": code, "hour": _iso(_hours_ago(1)), "link_up_minutes": 30,
                 "solar_minutes": 59, "battery_soc_min": 80, "latency_ms": 40},
            ],
        )  # fmt: skip
        assert r.incidents_opened == 0 and r.incidents_resolved == 1  # power back, link not
        v = await infra.site(s, a.aba.id)
        assert v.row.network == "degraded" and v.row.power == "solar"
        assert v.row.network_label == "Degraded" and v.row.power_label == "Solar"
        assert v.row.hours_30d == 4 and v.row.uptime_30d == round(90 / 240, 4)
        assert v.row.open_incidents == 1 and len(v.last_24h) == 4
        # The hour sent again with a correction replaces the one held, and closes the outage.
        again = {
            "site": code,
            "hour": _iso(_hours_ago(1)),
            "link_up_minutes": 60,
            "grid_minutes": 60,
        }
        r = await infra.ingest(s, [again])
        assert r.accepted == 1 and r.incidents_resolved == 1
        v = await infra.site(s, a.aba.id)
        assert v.row.network == "connected" and v.row.power == "grid" and v.row.hours_30d == 4
        assert v.row.open_incidents == 0
        auto = [x for x in v.incidents if x.source == "telemetry"]
        assert {x.kind for x in auto} == {"network", "power"}
        assert all(x.resolved_at for x in auto)

    # The head reports an outage and resolves it; everyone at the State sees it meanwhile.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert await infra.incidents(s) == []
        with pytest.raises(ValidationFailed, match="network or power"):
            await infra.report_incident(s, a.aba.id, "water", "No water")
        with pytest.raises(ValidationFailed, match="5 to 500"):
            await infra.report_incident(s, a.aba.id, "power", "off")
        inc = await infra.report_incident(s, a.aba.id, "power", "  Inverter tripped at noon ")
        assert inc.summary == "Inverter tripped at noon" and inc.source == "reported"
    async with sm() as s, s.begin(), as_(a, a.state, root):
        assert [x.id for x in await infra.incidents(s)] == [inc.id]
        assert len(await infra.incidents(s, open_only=False)) == 3
        with pytest.raises(ValidationFailed, match="3 to 500"):
            await infra.resolve_incident(s, inc.id, "ok")
        done = await infra.resolve_incident(s, inc.id, "Breaker reset")
        assert done.resolved_at and done.institution_name == a.aba.name
        with pytest.raises(Conflict):
            await infra.resolve_incident(s, inc.id, "Again")
        with pytest.raises(NotFound):
            await infra.resolve_incident(s, a.aba.id, "Nothing")
        rows = {r.institution_id: r for r in await infra.sites(s)}
        assert rows[a.umu.id].network == "no_link"  # its link was retired
        assert rows[a.sec.id].surveyed_on is None and rows[a.sec.id].network == "no_link"
        o = await mon.overview(s)
        x = o.infrastructure
        assert x and (x.surveyed, x.classrooms, x.usable_classrooms) == (1, 12, 10)
        assert (x.learner_devices, x.staff_devices) == (40, 6)
        assert (x.with_link, x.connected, x.degraded, x.offline) == (1, 1, 0, 0)
        assert (x.with_power, x.on_solar, x.open_incidents) == (1, 0, 0)
        # Aba up 120 of 240 minutes, Umuahia down for its one hour.
        assert x.uptime_30d == round(120 / 300, 4) and x.institutions == o.institutions


async def test_http(client, app, sm, world):
    a = await _infra_world(sm, world)
    root = a.tenant.root_scope_node_id
    n = iter(range(100))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    head = await login("head@central.example", a.school)
    state = await login("infra@abia.example", root)
    tch = await login("tch@central.example", a.school)
    base = f"/v1/infrastructure/sites/{a.aba.id}"
    survey = {
        "surveyed_on": str(today()),
        "classrooms": 12,
        "usable_classrooms": 10,
        "learner_devices": 40,
        "staff_devices": 6,
        "electricity": "grid",
        "internet": "mobile",
    }
    assert (await client.post(f"{base}/surveys", json=survey, headers=k(tch))).status_code == 403
    r = await client.post(f"{base}/surveys", json=survey, headers=k(head))
    assert r.status_code == 201, r.text
    link = {
        "backhaul": "fibre",
        "bandwidth_mbps": 100,
        "access_points": 4,
        "installed_on": str(today()),
    }
    assert (await client.post(f"{base}/link", json=link, headers=k(head))).status_code == 403
    r = await client.post(f"{base}/link", json=link, headers=k(state))
    assert r.status_code == 201, r.text
    link_id = r.json()["id"]
    power = {
        "pv_watts": 5000,
        "battery_wh": 10000,
        "inverter_va": 5000,
        "installed_on": str(today()),
    }
    r = await client.post(f"{base}/power", json=power, headers=k(state))
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/v1/infrastructure/link/{link_id}/retire", json={"on": str(today())}, headers=k(state)
    )
    assert r.status_code == 200 and r.json() == {"retired": True}
    r = await client.post(
        f"{base}/incidents", json={"kind": "network", "summary": "Router dead"}, headers=k(head)
    )
    assert r.status_code == 201, r.text
    inc = r.json()["id"]
    r = await client.get("/v1/infrastructure/incidents", headers=state)
    assert [x["id"] for x in r.json()["items"]] == [inc]
    r = await client.post(
        f"/v1/infrastructure/incidents/{inc}/resolve",
        json={"resolution": "Replaced"},
        headers=k(head),
    )
    assert r.status_code == 200 and r.json()["resolution"] == "Replaced"
    r = await client.get("/v1/infrastructure/incidents?status=all", headers=head)
    assert len(r.json()["items"]) == 1
    r = await client.get("/v1/infrastructure/sites", headers=head)
    assert [x["name"] for x in r.json()["items"]] == [a.aba.name]
    assert (await client.get("/v1/infrastructure/sites", headers=tch)).status_code == 403
    r = await client.get(base, headers=state)
    assert r.status_code == 200 and r.json()["row"]["network"] == "no_link", r.text

    # Telemetry: absent without a secret; then signed posts only.
    url = "/v1/infrastructure/telemetry"
    body = orjson.dumps(
        {
            "tenant": "NG-AB",
            "hours": [
                {"site": a.aba.institution_code, "hour": _iso(_hours_ago(1)), "link_up_minutes": 60}
            ],
        }
    )
    assert (await client.post(url, content=body)).status_code == 404
    app.state.settings = app.state.settings.model_copy(
        update={"telemetry_secret": SecretStr("pipeline-secret")}
    )

    def sign(raw):
        return {
            "X-Syntegra-Signature": hmac.new(b"pipeline-secret", raw, hashlib.sha256).hexdigest()
        }

    assert (await client.post(url, content=body)).status_code == 403
    assert (
        await client.post(url, content=body, headers={"X-Syntegra-Signature": "00"})
    ).status_code == 403
    r = await client.post(url, content=body, headers=sign(body))
    assert r.status_code == 200 and r.json()["accepted"] == 1, r.text
    for raw, status in (
        (b"{not json", 422),
        (orjson.dumps(["a list"]), 422),
        (orjson.dumps({"tenant": "XX-NONE", "hours": []}), 404),
    ):
        assert (await client.post(url, content=raw, headers=sign(raw))).status_code == status
