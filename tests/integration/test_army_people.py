"""Army education for the Army's own people (ADR-051): wards of personnel and their verification,
fee concessions through the fees module with four eyes, transfers driven by a posting, the
Education Corps' courses and personnel course records, and the Army College of Education's
programmes, intakes and students."""

import json
from datetime import date

import pytest

from syntegra.academic import api as acad
from syntegra.billing import api as billing
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import NotFound
from syntegra.defence import api as defence
from syntegra.defence import courses as courses_
from syntegra.defence import operations as ops
from syntegra.defence import people_demo
from syntegra.defence import personnel as army
from syntegra.defence import rules as dom
from syntegra.iam import api as iam
from syntegra.learners import api as lrn
from tests.integration.test_defence import DEPOT, _army, _as
from tests.integration.test_staff import CRYPTO

MOKOLA = "Command Children School, Mokola Barracks, Ibadan"
NACOE = "Nigerian Army College of Education"


async def _loaded(sm, world, *, ready=False):
    """The Army with the Depot school running and the demonstration loaded. ``ready``: the
    Education Corps officer's account and the College's session were set before it."""
    a = await _army(sm, world)
    async with sm() as s, s.begin():
        with pytest.raises(NotFound, match="load its operations first"):
            await people_demo.load_people(s, CRYPTO, a.tenant.id, a.bodies)
    base = json.loads(ops.OPERATIONS.read_text(encoding="utf-8"))
    base["learners_per_class"] = dict.fromkeys(base["learners_per_class"], 2)
    async with sm() as s, s.begin():
        await ops.load_operations(s, CRYPTO, a.tenant.id, a.bodies, doc=base, activity_days=0)
        if ready:
            with _as(a, a.root):
                u = await iam.create_user(
                    s, tenant_id=a.tenant.id, login="eco.naec@army.example", display_name="ECO"
                )
                await iam.grant_role(s, user_id=u.id, role_code="AEO", scope_node_id=a.root)
                nacoe = next(x for x in await defence.schools(s) if x.name == NACOE)
                scope = (await acad.institution(s, nacoe.institution_id)).scope_node_id
            with _as(a, scope):
                await acad.create_session(
                    s,
                    acad.SessionIn(
                        "2026/2027",
                        [
                            (date(2026, 10, 5), date(2027, 2, 26)),
                            (date(2027, 3, 15), date(2027, 7, 30)),
                        ],
                        tertiary=True,
                    ),
                )
        a.summary = await people_demo.load_people(s, CRYPTO, a.tenant.id, a.bodies)
        with _as(a, a.root):
            a.schools = {x.name: x for x in await defence.schools(s)}
            a.depot_scope = (
                await acad.institution(s, a.schools[DEPOT].institution_id)
            ).scope_node_id
    return a


async def _h(client, a, login, scope):
    r = await client.post("/v1/auth/dev-login", json={"tenant_code": a.tenant.code, "login": login})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(scope)}


async def test_the_demonstration_is_loaded_once(sm, world):
    a = await _loaded(sm, world)
    s_ = a.summary
    assert not s_.skipped and s_.personnel == 7 and s_.wards == 5 and s_.verified == 4
    assert s_.rules == 4 and s_.concessions == {"approved": 3, "proposed": 1}
    assert s_.transfers == 1 and s_.courses == 7 and s_.course_results == 2
    assert s_.programmes == 9 and s_.students == 5
    assert s_.officers == [
        "eco.naec@army.example",
        "deputy.dcss@army.example",
        "registrar.nacoe@army.example",
    ]
    async with sm() as s, s.begin():
        again = await people_demo.load_people(s, CRYPTO, a.tenant.id, a.bodies)
        assert again.skipped and again.personnel == 0
        with _as(a, a.root):
            ws = await army.wards(s)
            assert {w.sponsor.army_number for w in ws} == {f"DEMO/NA/000{i}" for i in range(1, 6)}
            assert all(w.demo and w.sponsor.demo for w in ws)
            killed = next(w for w in ws if w.sponsor.killed_in_service)
            assert killed.concessions[0].percent_bp == 10_000
            assert killed.concessions[0].status == "approved" and killed.concessions[0].award_id
            awards = await billing.awards(s, killed.learner_id)
            assert [(x.source, x.percent_bp) for x in awards] == [("employer", 10_000)]
            assert awards[0].funder.startswith("Nigerian Army: Children of personnel killed")


async def test_wards_are_recorded_verified_and_seen_by_the_right_people(sm, world, client):
    a = await _loaded(sm, world)
    reg = await _h(client, a, "registrar.depot@army.example", a.depot_scope)
    eco = await _h(client, a, "eco.naec@army.example", a.root)
    parent = await _h(client, a, "parent1.depot@example.com", a.depot_scope)
    teacher = await _h(client, a, "teacher.p4a.depot@army.example", a.depot_scope)

    r = await client.get("/v1/defence/wards", headers=reg)
    assert r.status_code == 200 and len(r.json()) == 5
    assert all(w["institution_name"] == DEPOT for w in r.json())
    r = await client.get(
        "/v1/defence/wards",
        headers=reg,
        params={"status": "pending", "institution_id": str(a.schools[DEPOT].institution_id)},
    )
    [pending] = r.json()
    assert pending["sponsor"]["rank_name"] == "Lance Corporal"
    assert (await client.get("/v1/defence/wards", headers=teacher)).status_code == 403
    r = await client.get("/v1/defence/wards", headers=reg, params={"status": "lost"})
    assert r.status_code == 422

    # The parent sees only their own child's record, with the sponsor's service details.
    r = await client.get("/v1/defence/wards", headers=parent)
    [own] = r.json()
    assert own["sponsor"]["army_number"] == "DEMO/NA/0001" and own["sponsor"]["linked_to_parent"]
    assert (await client.get(f"/v1/defence/wards/{own['id']}", headers=parent)).status_code == 200
    r = await client.get(f"/v1/defence/wards/{pending['id']}", headers=parent)
    assert r.status_code == 404
    r = await client.get(f"/v1/defence/wards/{pending['id']}", headers=reg)
    assert r.json()["trail"][0]["action"] == "recorded"

    # The registrar records a new member and a ward; an Education Corps officer verifies it.
    r = await client.post(
        "/v1/defence/personnel",
        headers=reg,
        json={
            "army_number": "demo/na 0100",
            "rank_code": "ssgt",
            "name": "Ngozi Demo-Uche",
            "unit": "Depot Nigerian Army, Osogbo",
            "formation": "2 Division",
        },
    )
    assert r.status_code == 201, r.text
    member = r.json()
    assert member["army_number"] == "DEMO/NA0100" and member["rank_group"] == "soldiers"
    r = await client.get(
        "/v1/defence/personnel", headers=reg, params={"army_number": "DEMO/NA0100"}
    )
    assert r.json()[0]["id"] == member["id"]
    r = await client.get("/v1/defence/personnel", headers=reg)
    assert [p["army_number"] for p in r.json()] == ["DEMO/NA0100"]  # the school's own record
    r = await client.get("/v1/defence/personnel", headers=reg, params={"army_number": "X/1"})
    assert r.status_code == 404
    learner = next(
        w["learner_id"]
        for w in (await client.get("/v1/defence/wards", headers=reg)).json()
        if w["id"] != pending["id"]
    )
    body = {"learner_id": learner, "sponsor_id": member["id"], "relationship": "ward"}
    r = await client.post("/v1/defence/wards", headers=reg, json=body)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    new = r.json()["id"]
    assert r.json()["trail"][0]["action"] == "recorded"
    assert (await client.post("/v1/defence/wards", headers=reg, json=body)).status_code == 409
    r = await client.post(f"/v1/defence/wards/{new}/verify", headers=reg, json={"accept": True})
    assert r.status_code == 403  # not an Education Corps officer
    other = {"learner_id": learner, "sponsor_id": pending["sponsor"]["id"], "note": "By the Corps"}
    r = await client.post("/v1/defence/wards", headers=eco, json=other)
    r = await client.post(
        f"/v1/defence/wards/{r.json()['id']}/verify", headers=eco, json={"accept": True}
    )
    assert r.status_code == 403  # recorded by the same officer
    r = await client.post(f"/v1/defence/wards/{new}/verify", headers=eco, json={"accept": False})
    assert r.status_code == 422  # a rejection says why
    r = await client.post(
        f"/v1/defence/wards/{new}/verify", headers=eco, json={"accept": True, "note": "Seen"}
    )
    assert r.status_code == 200 and r.json()["status"] == "verified"
    assert r.json()["verified_by"] == "Education Corps officer (verification)"
    assert [e["action"] for e in r.json()["trail"]] == ["recorded", "verified"]
    r = await client.post(f"/v1/defence/wards/{new}/verify", headers=eco, json={"accept": True})
    assert r.status_code == 409
    r = await client.post(
        f"/v1/defence/wards/{pending['id']}/verify",
        headers=eco,
        json={"accept": False, "note": "Not on the nominal roll"},
    )
    assert r.json()["status"] == "rejected"
    r = await client.get("/v1/defence/wards", headers=parent)
    assert len(r.json()) == 1  # still only the parent's own

    # A member's status changes; a ward ends with the reason.
    r = await client.post(
        f"/v1/defence/personnel/{member['id']}/status",
        headers=reg,
        json={"service_status": "retired", "note": "Retired on 1 December"},
    )
    assert r.json()["service_status"] == "retired"
    r = await client.post(
        f"/v1/defence/personnel/{member['id']}/status",
        headers=reg,
        json={"service_status": "serving", "killed_in_service": True},
    )
    assert r.status_code == 422
    r = await client.post(f"/v1/defence/wards/{new}/end", headers=reg, json={"note": "Left"})
    assert r.json()["status"] == "ended"
    r = await client.post(f"/v1/defence/wards/{new}/end", headers=reg, json={"note": "Left"})
    assert r.status_code == 409
    r = await client.get("/v1/defence/army/reference", headers=reg)
    assert (
        r.json()["ranks_verification"] == "to_confirm"
        and "killed_in_service" in r.json()["concession_bases"]
    )


async def test_concessions_are_approved_by_a_second_officer_and_priced_by_the_fees_module(
    sm, world, client
):
    a = await _loaded(sm, world)
    director = await _h(client, a, "director.dcss@army.example", a.bodies["DCSS"])
    deputy = await _h(client, a, "deputy.dcss@army.example", a.bodies["DCSS"])
    reg = await _h(client, a, "registrar.depot@army.example", a.depot_scope)

    r = await client.get("/v1/defence/concession-rules", headers=reg)
    assert len(r.json()) == 4 and all(x["status"] == "active" for x in r.json())
    assert {x["verification"] for x in r.json()} == {"to_confirm"}
    r = await client.post(
        "/v1/defence/concession-rules",
        headers=director,
        json={"name": "Both", "basis": "serving", "percent_bp": 100, "amount_minor": 100},
    )
    assert r.status_code == 422
    r = await client.post(
        "/v1/defence/concession-rules",
        headers=director,
        json={"name": "Odd", "basis": "serving", "percent_bp": 100, "charges": ["NOPE"]},
    )
    assert r.status_code == 422
    r = await client.post(
        "/v1/defence/concession-rules",
        headers=director,
        json={"name": "Wards of discharged personnel", "basis": "discharged",
              "amount_minor": 500_000, "charges": ["tuition"]},
    )  # fmt: skip
    assert r.status_code == 201 and r.json()["status"] == "proposed"
    assert r.json()["charges"] == ["TUITION"]
    rule = r.json()["id"]
    path = f"/v1/defence/concession-rules/{rule}/decide"
    assert (await client.post(path, headers=director, json={"approve": True})).status_code == 403
    assert (await client.post(path, headers=reg, json={"approve": True})).status_code == 403
    assert (await client.post(path, headers=deputy, json={"approve": False})).status_code == 422
    r = await client.post(path, headers=deputy, json={"approve": True})
    assert r.json()["status"] == "active" and r.json()["approved_by"].startswith("Deputy")
    assert (await client.post(path, headers=deputy, json={"approve": True})).status_code == 409
    r = await client.post(
        f"/v1/defence/concession-rules/{rule}/retire", headers=director, json={"note": "Replaced"}
    )
    assert r.json()["status"] == "retired" and [e["action"] for e in r.json()["trail"]] == [
        "proposed",
        "approved",
        "retired",
    ]
    r = await client.post(
        f"/v1/defence/concession-rules/{rule}/retire", headers=director, json={"note": "Again"}
    )
    assert r.status_code == 409

    # The proposed demonstration concession: the proposer cannot approve it; the deputy can.
    ws = (await client.get("/v1/defence/wards", headers=director)).json()
    sgt = next(w for w in ws if w["sponsor"]["army_number"] == "DEMO/NA/0002")
    [c] = sgt["concessions"]
    assert c["status"] == "proposed" and c["award_id"] is None
    path = f"/v1/defence/concessions/{c['id']}/decide"
    assert (await client.post(path, headers=director, json={"approve": True})).status_code == 403
    assert (await client.post(path, headers=deputy, json={"approve": False})).status_code == 422
    r = await client.post(path, headers=deputy, json={"approve": True, "note": "Checked"})
    assert r.status_code == 200, r.text
    [c] = r.json()["concessions"]
    assert c["status"] == "approved" and c["award_id"]
    assert [e["action"] for e in r.json()["trail"]][-2:] == [
        "concession proposed",
        "concession approved",
    ]
    assert (await client.post(path, headers=deputy, json={"approve": True})).status_code == 409
    r = await client.get(f"/v1/defence/concessions/{c['id']}/trail", headers=reg)
    assert [e["action"] for e in r.json()] == ["proposed", "approved"]

    # The fees module prices it: the Depot's billing run shows the Army's funding.
    async with sm() as s, s.begin():
        with _as(a, a.depot_scope):
            sess = next(x for x in await acad.sessions(s) if x.name == "2026/2027")
            preview, _, totals = await billing._price(
                s,
                await acad.institution(s, a.schools[DEPOT].institution_id),
                await billing._period(s, sess.parts[0].id),
            )
    lines = {p["learner_id"]: p for p in preview}
    assert lines[sgt["learner_id"]]["funded"] > 0
    assert any(f["source"] == "employer" for x in lines[sgt["learner_id"]]["lines"]
               for f in x["funding"])  # fmt: skip
    assert totals["funded"] >= lines[sgt["learner_id"]]["funded"]

    # Only one live concession a ward; a second one waits until the first is ended.
    r = await client.get(f"/v1/defence/wards/{sgt['id']}/rules", headers=director)
    serving = [x["id"] for x in r.json()]
    assert len(serving) == 1
    r = await client.post(
        f"/v1/defence/wards/{sgt['id']}/concessions", headers=director, json={"rule_id": serving[0]}
    )
    assert r.status_code == 409
    r = await client.post(
        f"/v1/defence/concessions/{c['id']}/end", headers=director, json={"note": "Sponsor died"}
    )
    assert r.json()["concessions"][0]["status"] == "ended"
    assert (
        await client.post(
            f"/v1/defence/concessions/{c['id']}/end", headers=director, json={"note": "Again"}
        )
    ).status_code == 409
    async with sm() as s, s.begin():
        with _as(a, a.root):
            [award] = await billing.awards(s, sgt["learner_id"])
    assert award.status == "ended"
    # The sponsor was killed in service: the ward now qualifies for the full concession.
    r = await client.post(
        f"/v1/defence/personnel/{sgt['sponsor']['id']}/status",
        headers=director,
        json={"service_status": "deceased", "killed_in_service": True},
    )
    assert r.json()["killed_in_service"]
    r = await client.get(f"/v1/defence/wards/{sgt['id']}/rules", headers=director)
    assert [x["basis"] for x in r.json()] == ["killed_in_service", "deceased"]
    full = r.json()[0]["id"]
    r = await client.post(
        f"/v1/defence/wards/{sgt['id']}/concessions",
        headers=director,
        json={"rule_id": serving[0]},
    )
    assert r.status_code == 422  # no longer serving
    r = await client.post(
        f"/v1/defence/wards/{sgt['id']}/concessions",
        headers=director,
        json={"rule_id": full, "starts_on": "2027-01-11", "note": "Killed in service"},
    )
    proposed = r.json()["concessions"][-1]
    r = await client.post(
        f"/v1/defence/concessions/{proposed['id']}/decide",
        headers=deputy,
        json={"approve": False, "note": "Await the casualty report"},
    )
    assert r.json()["concessions"][-1]["status"] == "rejected"
    # A rule retired after a concession was proposed cannot be approved under.
    r = await client.post(
        f"/v1/defence/wards/{sgt['id']}/concessions", headers=director, json={"rule_id": full}
    )
    again = r.json()["concessions"][-1]["id"]
    await client.post(
        f"/v1/defence/concession-rules/{full}/retire", headers=director, json={"note": "Revised"}
    )
    r = await client.post(
        f"/v1/defence/concessions/{again}/decide", headers=deputy, json={"approve": True}
    )
    assert r.status_code == 409
    # Ending the ward ends its live concession too.
    r = await client.post(
        f"/v1/defence/wards/{sgt['id']}/end", headers=director, json={"note": "Left the school"}
    )
    assert r.json()["status"] == "ended"
    assert r.json()["concessions"][-1]["status"] == "ended"
    # A pending ward has no concession.
    pending = next(w for w in ws if w["status"] == "pending")
    r = await client.post(
        f"/v1/defence/wards/{pending['id']}/concessions", headers=director, json={"rule_id": full}
    )
    assert r.status_code == 409


async def test_a_posting_moves_the_ward_to_a_command_school_near_the_new_posting(sm, world, client):
    a = await _loaded(sm, world)
    director = await _h(client, a, "director.dcss@army.example", a.bodies["DCSS"])
    mokola = a.schools[MOKOLA].institution_id

    [p] = (await client.get("/v1/defence/postings", headers=director)).json()
    assert p["order_ref"] == "DEMO/MS/2026/014" and p["status"] == "actioned"
    assert p["from_unit"] == "Depot Nigerian Army, Osogbo" and p["sponsor"]["unit"].startswith(
        "Mokola"
    )
    p = (await client.get(f"/v1/defence/postings/{p['id']}", headers=director)).json()
    [w] = p["wards"]
    assert w["transfer_status"] == "requested" and w["to_institution"] == MOKOLA
    assert any(c["name"] == MOKOLA and c["why"] == "same state" for c in w["choices"])
    assert [e["action"] for e in p["trail"]] == ["recorded", "transfer started"]
    r = await client.post(
        f"/v1/defence/postings/{p['id']}/transfers",
        headers=director,
        json={"choices": [{"ward_id": w["ward_id"], "institution_id": str(mokola)}]},
    )
    assert r.status_code == 409  # already started

    # The receiving school sees the transfer with the posting's reason.
    r = await client.get(f"/v1/defence/schools/{mokola}/posting-transfers", headers=director)
    [t] = r.json()
    assert t["order_ref"] == "DEMO/MS/2026/014" and t["sponsor_rank"] == "Captain"
    assert t["posting_reason"].startswith("Posted to 2 Division Headquarters")
    async with sm() as s, s.begin():
        with _as(a, a.root):
            [lt] = await lrn.transfers(s, mokola)
            assert lt.reason.startswith("Posting: Captain") and "DEMO/MS/2026/014" in lt.reason
            assert "Army posting order" in (lt.handover_note or "")
        sess = next(x for x in await _sessions(s, a) if x.name == "2026/2027")
        with use_context(RequestContext(a.tenant.id, a.bodies["DCSS"], None, system=True)):
            await lrn.decide_transfer(s, t["transfer_id"], accept=True, session_id=sess.id)

    # The ward's record follows the learner to the new school.
    ws = (await client.get("/v1/defence/wards", headers=director)).json()
    moved = next(x for x in ws if x["id"] == w["ward_id"])
    assert moved["institution_name"] == MOKOLA
    r = await client.get("/v1/defence/army/welfare", headers=director)
    d = r.json()
    assert d["posting_transfers"] == {"accepted": 1} and d["transfers_by_formation"] == {
        "2 Division": 1
    }
    assert d["wards"] == {"verified": 4, "pending": 1} and d["concessions"]["approved"] == 3
    assert d["personnel"]["killed_in_service"] == 1 and d["postings"] == {"actioned": 1}

    # A second posting: no wards started yet, so it can be cancelled; the unit goes back.
    ws_ = {x["sponsor"]["army_number"]: x for x in ws}
    sgt = ws_["DEMO/NA/0002"]["sponsor"]
    body = {
        "sponsor_id": sgt["id"],
        "order_ref": "DEMO/MS/2026/020",
        "to_formation": "2 Division",
        "to_unit": "Ojo Cantonment",
        "to_state": "lagos",
        "effective_on": "2027-02-01",
        "reason": "Posted (demonstration)",
    }
    r = await client.post("/v1/defence/postings", headers=director, json=body)
    assert r.status_code == 201 and r.json()["to_state"] == "Lagos"
    second = r.json()
    assert (
        await client.post("/v1/defence/postings", headers=director, json=body)
    ).status_code == 409
    r = await client.post(
        "/v1/defence/postings",
        headers=director,
        json=body | {"order_ref": "XY", "to_state": "Gotham"},
    )
    assert r.status_code == 422
    [sw] = second["wards"]
    assert sw["transfer_id"] is None
    assert any(c["why"] == "same formation" for c in sw["choices"]) is False
    path = f"/v1/defence/postings/{second['id']}"
    r = await client.post(f"{path}/transfers", headers=director, json={"choices": [
        {"ward_id": ws_["DEMO/NA/0005"]["id"], "institution_id": str(mokola)}]})  # fmt: skip
    assert r.status_code == 404  # not a verified ward of the posted member
    r = await client.post(f"{path}/cancel", headers=director, json={"note": "Order withdrawn"})
    assert r.json()["status"] == "cancelled" and r.json()["sponsor"]["unit"] == sgt["unit"]
    r = await client.post(f"{path}/cancel", headers=director, json={"note": "Again"})
    assert r.status_code == 409
    r = await client.post(f"{path}/transfers", headers=director, json={"choices": [
        {"ward_id": ws_["DEMO/NA/0002"]["id"], "institution_id": str(mokola)}]})  # fmt: skip
    assert r.status_code == 409  # cancelled
    # A retired member is not posted.
    r = await client.post(
        "/v1/defence/postings",
        headers=director,
        json=body | {"sponsor_id": ws_["DEMO/NA/0003"]["sponsor"]["id"], "order_ref": "YZ"},
    )
    assert r.status_code == 422


async def _sessions(s, a):
    with _as(a, a.bodies["DCSS"]):
        return await acad.sessions(s)


async def test_naec_courses_and_personnel_course_records(sm, world, client):
    a = await _loaded(sm, world)
    eco = await _h(client, a, "eco.naec@army.example", a.root)
    reg = await _h(client, a, "registrar.depot@army.example", a.depot_scope)
    naiset = a.schools["Nigerian Army Institute of Science, Education and Technology"]

    r = await client.get("/v1/defence/naec/courses", headers=eco)
    cs = {c["code"]: c for c in r.json()}
    assert len(cs) == 7 and all(c["verification"] == "to_confirm" for c in cs.values())
    assert cs["SLC"]["sittings"] == 1 and cs["SLC"]["trained"] == 1
    assert (await client.get("/v1/defence/naec/courses", headers=reg)).status_code == 403
    course = {"code": "NA-GIS", "title": "Map reading and GIS", "category": "ict",
              "course_for": "all", "weeks": 4}  # fmt: skip
    r = await client.post("/v1/defence/naec/courses", headers=eco, json=course)
    assert r.status_code == 201 and r.json()["verification"] == "to_confirm"
    assert (
        await client.post("/v1/defence/naec/courses", headers=eco, json=course)
    ).status_code == 409
    bad = course | {"code": "!!"}
    assert (await client.post("/v1/defence/naec/courses", headers=eco, json=bad)).status_code == 422
    bad = course | {"code": "NA-X", "category": "cooking"}
    assert (await client.post("/v1/defence/naec/courses", headers=eco, json=bad)).status_code == 422

    sittings = (await client.get("/v1/defence/naec/sittings", headers=eco)).json()
    closed = next(x for x in sittings if x["course_code"] == "SLC")
    assert closed["status"] == "closed" and closed["results"] == {"passed": 1, "failed": 1}
    r = await client.get(
        "/v1/defence/naec/sittings", headers=eco, params={"course_id": cs["AE-YOC"]["id"]}
    )
    [yoc] = r.json()
    yoc = (await client.get(f"/v1/defence/naec/sittings/{yoc['id']}", headers=eco)).json()
    [line] = yoc["students"]
    assert line["result"] == "enrolled" and line["person"]["rank_code"] == "LT"
    soldier = next(x["person"] for x in (await client.get(
        f"/v1/defence/naec/sittings/{closed['id']}", headers=eco)).json()["students"])  # fmt: skip
    r = await client.post(
        f"/v1/defence/naec/sittings/{yoc['id']}/enrol",
        headers=eco,
        json={"person_id": soldier["id"]},
    )
    assert r.status_code == 422  # the course is for officers
    r = await client.post(
        f"/v1/defence/naec/sittings/{yoc['id']}/enrol",
        headers=eco,
        json={"person_id": line["person"]["id"]},
    )
    assert r.status_code == 409  # already on it
    r = await client.post(f"/v1/defence/naec/sittings/{yoc['id']}/close", headers=eco)
    assert r.status_code == 409  # a result is missing
    path = f"/v1/defence/naec/enrolments/{line['id']}/result"
    assert (await client.post(path, headers=eco, json={})).status_code == 422
    r = await client.post(path, headers=eco, json={"score": 71, "remarks": "Good"})
    assert r.json()["results"] == {"passed": 1}
    r = await client.post(f"/v1/defence/naec/sittings/{yoc['id']}/close", headers=eco)
    assert r.json()["status"] == "closed"
    assert (await client.post(path, headers=eco, json={"withdrawn": True})).status_code == 409
    r = await client.post(f"/v1/defence/naec/sittings/{yoc['id']}/close", headers=eco)
    assert r.status_code == 409
    r = await client.post(
        f"/v1/defence/naec/sittings/{yoc['id']}/enrol",
        headers=eco,
        json={"person_id": soldier["id"]},
    )
    assert r.status_code == 409  # closed

    # A new sitting of the new course, with room for one.
    gis_id = next(
        c["id"]
        for c in (await client.get("/v1/defence/naec/courses", headers=eco)).json()
        if c["code"] == "NA-GIS"
    )
    body = {"course_id": gis_id, "institution_id": str(naiset.institution_id), "name": "2027/1",
            "starts_on": "2027-01-11", "ends_on": "2027-02-05", "capacity": 1}  # fmt: skip
    r = await client.post("/v1/defence/naec/sittings", headers=eco, json=body)
    assert r.status_code == 201, r.text
    gis = r.json()
    assert (
        await client.post("/v1/defence/naec/sittings", headers=eco, json=body)
    ).status_code == 409
    bad = body | {"name": "2027/2", "ends_on": "2027-01-01"}
    assert (
        await client.post("/v1/defence/naec/sittings", headers=eco, json=bad)
    ).status_code == 422
    bad = body | {"name": "2027/2", "institution_id": str(a.root)}
    assert (
        await client.post("/v1/defence/naec/sittings", headers=eco, json=bad)
    ).status_code == 404
    gpath = f"/v1/defence/naec/sittings/{gis['id']}/enrol"
    r = await client.post(gpath, headers=eco, json={"person_id": soldier["id"]})
    assert r.json()["enrolled"] == 1
    r = await client.post(gpath, headers=eco, json={"person_id": line["person"]["id"]})
    assert r.status_code == 409  # full
    [g] = (await client.get(f"/v1/defence/naec/sittings/{gis['id']}", headers=eco)).json()[
        "students"
    ]
    r = await client.post(
        f"/v1/defence/naec/enrolments/{g['id']}/result", headers=eco, json={"withdrawn": True}
    )
    assert r.json()["results"] == {"withdrawn": 1}

    # The member's course record, every sitting they were on.
    r = await client.get(f"/v1/defence/personnel/{soldier['id']}/courses", headers=eco)
    rec = r.json()
    assert [(x["course_code"], x["result"]) for x in rec["courses"]] == [
        ("SLC", rec["courses"][0]["result"]),
        ("NA-GIS", "withdrawn"),
    ]
    # A member who is no longer serving is not put on a course.
    retired = next(
        w["sponsor"] for w in (await client.get("/v1/defence/wards", headers=eco)).json()
        if w["sponsor"]["service_status"] == "retired"
    )  # fmt: skip
    r = await client.post(
        f"/v1/defence/naec/sittings/{gis['id']}/enrol",
        headers=eco,
        json={"person_id": retired["id"]},
    )
    assert r.status_code == 422


async def test_nacoe_programmes_intakes_and_students(sm, world, client):
    a = await _loaded(sm, world, ready=True)
    assert a.summary.officers == ["deputy.dcss@army.example", "registrar.nacoe@army.example"]
    nacoe = a.schools[NACOE].institution_id
    async with sm() as s, s.begin():
        with _as(a, a.root):
            scope = (await acad.institution(s, nacoe)).scope_node_id
    reg = await _h(client, a, "registrar.nacoe@army.example", scope)
    depot_reg = await _h(client, a, "registrar.depot@army.example", a.depot_scope)

    r = await client.get(f"/v1/defence/nacoe/{nacoe}/programmes", headers=reg)
    ps = {p["code"]: p for p in r.json()}
    assert len(ps) == 9 and ps["BSCED-MTH"]["affiliate"] == "Tai Solarin University of Education"
    assert ps["NCE-ENG-SOS"]["entry_year"] == "NCE1" and ps["BSCED-MTH"]["entry_year"] == "100L"
    assert ps["NCE-ENG-SOS"]["students"] == 3 and ps["NCE-ENG-SOS"]["intakes"][0]["quota"] == 120
    r = await client.get(f"/v1/defence/nacoe/{a.schools[DEPOT].institution_id}/programmes",
                         headers=depot_reg)  # fmt: skip
    assert r.status_code == 404  # not a college of education
    prog = {"institution_id": str(nacoe), "code": "BED-SOS", "name": "B.Ed. Social Studies",
            "award": "B.Ed.", "level": "degree", "years": 4}  # fmt: skip
    assert (
        await client.post("/v1/defence/nacoe/programmes", headers=reg, json=prog)
    ).status_code == 422
    prog["affiliate"] = "Tai Solarin University of Education"
    r = await client.post("/v1/defence/nacoe/programmes", headers=reg, json=prog)
    assert r.status_code == 201 and r.json()["intakes"] == []
    pid = r.json()["id"]
    assert (
        await client.post("/v1/defence/nacoe/programmes", headers=reg, json=prog)
    ).status_code == 409
    bad = prog | {"code": "??"}
    assert (
        await client.post("/v1/defence/nacoe/programmes", headers=reg, json=bad)
    ).status_code == 422

    students = (await client.get("/v1/defence/nacoe/students", headers=reg)).json()
    assert len(students) == 5 and all(x["demo"] for x in students)
    serving = [x for x in students if x["service"]]
    assert len(serving) == 1 and serving[0]["service"]["rank_code"] == "PTE"
    assert serving[0]["matric_number"] == "NACOE/2026/NCE-ENG-SOS/001"
    assert serving[0]["year_name"] == "NCE 1"

    sess = ps["NCE-ENG-SOS"]["intakes"][0]["session_id"]
    r = await client.post(
        f"/v1/defence/nacoe/programmes/{pid}/intakes",
        headers=reg,
        json={"session_id": sess, "quota": 1},
    )
    assert r.status_code == 201
    intake = r.json()["intakes"][0]["id"]
    r = await client.post(
        f"/v1/defence/nacoe/programmes/{pid}/intakes",
        headers=reg,
        json={"session_id": sess, "quota": 1},
    )
    assert r.status_code == 409
    async with sm() as s, s.begin():
        dcss_session = next(x for x in await _sessions(s, a) if len(x.parts) == 3)
    r = await client.post(
        f"/v1/defence/nacoe/programmes/{pid}/intakes",
        headers=await _h(client, a, "eco.naec@army.example", a.root),
        json={"session_id": str(dcss_session.id), "quota": 5},
    )
    assert r.status_code == 422  # a school session of three terms
    student = {"given_name": "Ada", "family_name": "Demo-Obi", "date_of_birth": "2001-04-02",
               "sex": "F", "guardian_name": "Obi Demo-Obi", "guardian_phone": "+2348030000001",
               "guardian_relationship": "father"}  # fmt: skip
    r = await client.post(f"/v1/defence/nacoe/intakes/{intake}/students", headers=reg, json=student)
    assert r.status_code == 201, r.text
    ada = r.json()
    assert ada["matric_number"] == "NACOE/2026/BED-SOS/001" and ada["year_name"] == "100 Level"
    other = student | {"given_name": "Bisi", "guardian_phone": "+2348030000002"}
    r = await client.post(f"/v1/defence/nacoe/intakes/{intake}/students", headers=reg, json=other)
    assert r.status_code == 409  # the quota is one
    r = await client.post(
        f"/v1/defence/nacoe/students/{ada['id']}/status",
        headers=reg,
        json={"status": "withdrawn", "reason": "Moved away"},
    )
    assert r.json()["status"] == "withdrawn" and r.json()["enrolment_status"] == "withdrawn"
    r = await client.post(
        f"/v1/defence/nacoe/students/{ada['id']}/status",
        headers=reg,
        json={"status": "graduated", "reason": "Not so"},
    )
    assert r.status_code == 409
    r = await client.post(f"/v1/defence/nacoe/intakes/{intake}/students", headers=reg, json=other)
    assert r.status_code == 201 and r.json()["matric_number"] == "NACOE/2026/BED-SOS/002"
    r = await client.get("/v1/defence/nacoe/students", headers=reg, params={"programme_id": pid})
    assert [x["status"] for x in r.json()] == ["withdrawn", "admitted"]
    r = await client.post(f"/v1/defence/nacoe/intakes/{intake}/close", headers=reg)
    assert r.json()["intakes"][0]["status"] == "closed"
    assert (
        await client.post(f"/v1/defence/nacoe/intakes/{intake}/close", headers=reg)
    ).status_code == 409
    r = await client.post(f"/v1/defence/nacoe/intakes/{intake}/students", headers=reg, json=other)
    assert r.status_code == 409


def test_the_rules_for_the_armys_own_people():
    assert dom.army_number(" n/ 12345 ") == "N/12345" and dom.army_number("a") is None
    assert dom.code("na gis") == "NAGIS" and dom.code("!") is None
    assert dom.rank("MAJ").group == "officers" and dom.rank("PTE").order == 0
    assert dom.rank("ADMIRAL") is None
    assert dom.may_attend("all", "soldiers") and not dom.may_attend("officers", "soldiers")
    assert dom.check_concession("pets", 1, None).startswith("a concession is for")
    assert dom.check_concession("serving", None, None).startswith("give a percentage")
    assert dom.check_concession("serving", 0, None).startswith("a percentage")
    assert dom.check_concession("serving", None, -1).startswith("a fixed amount")
    assert dom.check_concession("serving", None, 100) is None
    rules = [
        dom.Concession(1, "serving", 2500, None),
        dom.Concession(2, "serving", None, 100_000),
        dom.Concession(3, "serving", 5000, None),
        dom.Concession(4, "killed_in_service", 10_000, None),
        dom.Concession(5, "deceased", 5000, None),
    ]
    assert [r.id for r in dom.eligible(rules, "serving", False)] == [3, 1, 2]
    assert [r.id for r in dom.eligible(rules, "deceased", True)] == [4, 5]
    assert dom.eligible(rules, "retired", False) == []
    c = [
        dom.Candidate("a", "Zaria school", "1 Division", "Kaduna", frozenset({"primary"})),
        dom.Candidate("b", "Kaduna school", "1 Division", "Kaduna", frozenset({"jss"})),
        dom.Candidate("c", "Kano school", "3 Division", "Kaduna", frozenset({"primary"})),
    ]
    near = dom.schools_near(c, formation="1 division", state="Kaduna", level="primary")
    assert [(x.id, x.why) for x in near] == [("a", "same formation"), ("c", "same state")]
    assert dom.schools_near(c, formation="9 Division", state=None, level="primary") == []
    assert dom.course_result(50, 50) == "passed" and dom.course_result(49, 50) == "failed"
    assert dom.course_result(None, 50, withdrawn=True) == "withdrawn"
    with pytest.raises(ValueError, match="0 to 100"):
        dom.course_result(101, 50)
    assert dom.matric_number("2026/2027", "NCE-X", 7) == "NACOE/2026/NCE-X/007"


async def test_errors_outside_the_screens(sm, world):
    a = await _loaded(sm, world)
    async with sm() as s, s.begin():
        with _as(a, a.bodies["DCSS"]):
            for bad, match in (
                (army.PersonIn("!", "MAJ", "Name One", "U", "F"), "Army number"),
                (army.PersonIn("N/1", "ADM", "Name One", "U", "F"), "rank must be"),
                (army.PersonIn("N/1", "MAJ", "N", "U", "F"), "give the name"),
                (army.PersonIn("DEMO/NA/0001", "MAJ", "Name One", "U", "F"), "already recorded"),
                (army.PersonIn("N/1", "MAJ", "Name One", "U", "F", "pensioned"), "service status"),
            ):
                with pytest.raises(Exception, match=match):
                    await army.record_person(s, bad)
            with pytest.raises(NotFound, match="guardian record"):
                await army.record_person(
                    s, army.PersonIn("N/2", "MAJ", "Name One", "U", "F", person_id=a.root)
                )
            with pytest.raises(NotFound):
                await army.set_status(s, a.root, "retired")
            with pytest.raises(NotFound):
                await army.ward(s, a.root)
            with pytest.raises(NotFound):
                await army.end_concession(s, a.root, note="x")
            with pytest.raises(NotFound):
                await army.record_ward(s, a.root, a.root)
            with pytest.raises(NotFound, match="member of the Army"):
                ws = await army.wards(s)
                await army.record_ward(s, ws[0].learner_id, a.root)
            sgt = next(w.sponsor.id for w in ws if w.sponsor.army_number == "DEMO/NA/0002")
            with pytest.raises(Exception, match="relationship"):
                await army.record_ward(s, ws[0].learner_id, ws[1].sponsor.id, "cousin")
            with pytest.raises(Exception, match="give the reason"):
                await army.end_ward(s, ws[0].id, " ")
            with pytest.raises(Exception, match="give the reason"):
                await army.end_concession(s, ws[0].concessions[0].id, note=" ")
            with pytest.raises(Exception, match="name"):
                await army.propose_rule(s, army.RuleIn("x", "serving", 100))
            with pytest.raises(Exception, match="verification"):
                await army.propose_rule(
                    s, army.RuleIn("Good name", "serving", 100, None, None, "x")
                )
            with pytest.raises(NotFound):
                await army.decide_rule(s, a.root, approve=True)
            with pytest.raises(Exception, match="give the order"):
                await army.record_posting(
                    s, army.PostingIn(sgt, " ", "F", "U", date(2027, 1, 1), "R")
                )
            with pytest.raises(NotFound):
                await army.posting(s, a.root)
            [p] = await army.postings(s)
            with pytest.raises(Exception, match="at least one"):
                await army.start_transfers(s, p.id, {})
            with pytest.raises(Exception, match="give the reason"):
                second = await army.record_posting(
                    s,
                    army.PostingIn(
                        sgt,
                        "R-2", "3 Division", "Jos", date(2027, 1, 1), "Posted",
                    ),
                )  # fmt: skip
                await army.cancel_posting(s, second.id, " ")
            assert await army.wards_of_parent(s, None) == []
            assert await army._views(s, []) == []
            assert await courses_._sviews(s, []) == [] and await courses_._stviews(s, []) == []
            assert await army.wards_of_parent(s, a.root) == []
            with pytest.raises(NotFound):
                await army.find_person(s, "!")
            # A ward not enrolled anywhere has no school choices and no transfer.
            [sw] = second.wards
            enrolment = sw.enrolment_id
            await lrn.end_enrolment(s, enrolment, status="withdrawn", reason="Left")
            v = await army.posting(s, second.id)
            assert v.wards[0].enrolment_id is None and v.wards[0].choices == []
            with pytest.raises(Exception, match="not enrolled"):
                await army.start_transfers(s, second.id, {sw.ward_id: a.root})
        with use_context(RequestContext(a.tenant.id, a.root, None, system=True)):
            from syntegra.defence import courses

            for bad, match in (
                (courses.CourseIn("X1", "x", "ict", "all", 1), "title"),
                (courses.CourseIn("X1", "Title", "ict", "all", 0), "weeks"),
                (courses.CourseIn("X1", "Title", "ict", "all", 1, 101), "pass mark"),
            ):
                with pytest.raises(Exception, match=match):
                    await courses.add_course(s, bad)
            with pytest.raises(NotFound):
                await courses.sitting(s, a.root)
            with pytest.raises(NotFound):
                await courses.record_result(s, a.root, score=1)
            yoc = next(c for c in await courses.courses(s) if c.code == "AE-YOC")
            inst = next(iter(a.schools.values())).institution_id
            d1, d2 = date(2027, 1, 1), date(2027, 2, 1)
            for sit, match in (
                (courses.SittingIn(yoc.id, inst, " ", d1, d2, 5), "name"),
                (courses.SittingIn(yoc.id, inst, "9", d1, d2, 0), "1 to 500"),
                (courses.SittingIn(a.root, inst, "9", d1, d2, 5), "course"),
            ):
                with pytest.raises(Exception, match=match):
                    await courses.open_sitting(s, sit)
            nacoe = a.schools[NACOE].institution_id
            for prog, match in (
                (courses.ProgrammeIn(nacoe, "P-1", "N", "NCE", "jss", 3), "level"),
                (courses.ProgrammeIn(nacoe, "P-1", " ", "NCE", "nce", 3), "name and award"),
                (courses.ProgrammeIn(nacoe, "P-1", "Name", "NCE", "nce", 9), "1 to 6"),
                (courses.ProgrammeIn(nacoe, "P-1", "Name", "NCE", "nce", 3, None, "x"), "verif"),
            ):
                with pytest.raises(Exception, match=match):
                    await courses.add_programme(s, prog)
            depot = a.schools[DEPOT].institution_id
            with pytest.raises(NotFound, match="college of education"):
                await courses.programmes(s, depot)
            # A college that does not run degrees yet cannot offer one.
            await acad_levels(s, nacoe)
            with pytest.raises(Exception, match="does not offer"):
                await courses.add_programme(
                    s, courses.ProgrammeIn(nacoe, "B-2", "Name", "B.Ed.", "degree", 4, "Uni")
                )
            for fn in (courses.close_intake, courses._programme):
                with pytest.raises(NotFound):
                    await fn(s, a.root)
            with pytest.raises(NotFound):
                await courses.set_student_status(s, a.root, "withdrawn", "x")
            ps = await courses.programmes(s, nacoe)
            sess = next(p.intakes[0].session_id for p in ps if p.intakes)
            with pytest.raises(Exception, match="quota"):
                p = next(p for p in ps if not p.intakes)
                await courses.open_intake(s, p.id, sess, 0)
            with pytest.raises(Exception, match="status"):
                st = (await courses.students(s))[0]
                await courses.set_student_status(s, st.id, "expelled", "x")
            assert (await courses.load_programmes(s, nacoe)) == []
            assert (await courses.load_catalogue(s)) == []


async def acad_levels(s, institution_id):
    """Take degrees off the college's levels, as if it had not started them yet."""
    from sqlalchemy import delete

    from syntegra.institutions.models import InstitutionLevel

    await s.execute(
        delete(InstitutionLevel).where(
            InstitutionLevel.institution_id == institution_id, InstitutionLevel.level == "degree"
        )
    )
