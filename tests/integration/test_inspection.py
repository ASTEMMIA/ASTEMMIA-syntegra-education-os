"""Inspection and quality assurance (CEDA §29.2, ADR-040)."""

import dataclasses
import uuid
from datetime import UTC, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.inspection import api as insp
from syntegra.inspection.models import ImprovementAction, InspectionEvidence
from syntegra.notifications.models import Notification
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import as_

AREAS = [("LEAD", "Leadership and management"), ("TEACH", "Teaching and learning")]
GRADES = [("OUT", "Outstanding"), ("GOOD", "Good"), ("RI", "Requires improvement")]
FW = insp.FrameworkIn("SQA", "School quality framework", "Abia SUBEB", AREAS, GRADES)


async def _world(sm, world):
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.state = await _user(s, a, "qa@abia.example", "STA", root)
        a.insp = await _user(s, a, "inspector@abia.example", "INSP", root)
        a.insp2 = await _user(s, a, "inspector2@abia.example", "INSP", root)
    return a


async def _framework(sm, a):
    async with sm() as s, s.begin(), as_(a, a.state, a.tenant.root_scope_node_id):
        f = await insp.create_framework(s, FW)
        return await insp.publish_framework(s, f.id)


def test_evidence_digest():
    at = utcnow().replace(microsecond=0)
    one = insp.evidence_digest("LEAD", "Seen", 5.5, 7.5, at)
    assert len(one) == 64 and one == insp.evidence_digest("LEAD", "Seen", 5.5, 7.5, at)
    assert one != insp.evidence_digest("LEAD", "Seen.", 5.5, 7.5, at)


async def test_frameworks(sm, world):
    a = await _world(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.state, root):
        for change, reason in (
            ({"code": "bad code!"}, "framework code"),
            ({"name": "x"}, "name and an authority"),
            ({"authority": ""}, "name and an authority"),
            ({"areas": []}, "1 to 20 areas"),
            ({"grades": [("A", "Only")]}, "2 to 8 grades"),
            ({"areas": [("no way", "Leadership")]}, "areas codes"),
            ({"grades": [("A", "Good"), ("a", "Also good")]}, "grades code A is used twice"),
            ({"areas": [("LEAD", "L")]}, "name each of the areas"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.create_framework(s, dataclasses.replace(FW, **change))
        f = await insp.create_framework(s, dataclasses.replace(FW, code=" sqa "))
        assert f.code == "SQA" and f.version == 1 and f.status == "draft"
        assert f.areas[0] == insp.Area("LEAD", "Leadership and management")
        assert f.grades[-1] == insp.Grade("RI", "Requires improvement")
        with pytest.raises(Conflict, match="draft"):
            await insp.create_framework(s, FW)
        p = await insp.publish_framework(s, f.id)
        assert p.status == "published" and p.published_at
        with pytest.raises(Conflict, match="only a draft"):
            await insp.publish_framework(s, f.id)
        with pytest.raises(NotFound):
            await insp.publish_framework(s, uuid.uuid4())
        v2 = await insp.create_framework(s, dataclasses.replace(FW, name="School quality v2"))
        assert v2.version == 2
        await insp.publish_framework(s, v2.id)
        rows = await insp.frameworks(s)
        assert [(x.version, x.status) for x in rows] == [(2, "published"), (1, "retired")]


async def test_inspection_lifecycle(sm, world):
    a = await _world(sm, world)
    root = a.tenant.root_scope_node_id
    fw = await _framework(sm, a)
    d = today()

    async with sm() as s, s.begin(), as_(a, a.state, root):
        draft = await insp.create_framework(s, dataclasses.replace(FW, code="DRAFT"))

    async with sm() as s, s.begin(), as_(a, a.insp, root):
        assert await insp.inspections(s) == []
        plan = (a.aba.id, fw.id, "full", d + timedelta(days=1), d + timedelta(days=2))
        for args, err, reason in (
            ((uuid.uuid4(), *plan[1:]), NotFound, "institution"),
            ((a.aba.id, uuid.uuid4(), *plan[2:]), NotFound, "framework"),
            ((a.aba.id, draft.id, *plan[2:]), ValidationFailed, "published framework"),
            ((*plan[:2], "spot", *plan[3:]), ValidationFailed, "kind"),
            (
                (*plan[:3], d + timedelta(days=3), d + timedelta(days=2)),
                ValidationFailed,
                "1 to 31",
            ),
            ((*plan[:3], d, d + timedelta(days=40)), ValidationFailed, "1 to 31"),
            ((*plan[:3], d - timedelta(days=1), d), ValidationFailed, "from today"),
            ((*plan[:2], "follow_up", *plan[3:]), ValidationFailed, "follow-up names"),
        ):
            with pytest.raises(err, match=reason):
                await insp.plan(s, *args)
        with pytest.raises(ValidationFailed, match="follow-up names"):
            await insp.plan(s, *plan, follows_id=uuid.uuid4())
        row = await insp.plan(s, a.aba.id, fw.id, "full", d, d + timedelta(days=1))
        assert row.status == "planned" and row.lead_user_id == a.insp
        assert row.institution_name == a.aba.name and row.framework.endswith("(v1)")
        with pytest.raises(Conflict, match="under way"):
            await insp.plan(s, *plan)
        with pytest.raises(Conflict, match="is planned"):
            await insp.record_finding(s, row.id, insp.FindingIn("LEAD", "GOOD", "x" * 20))
        with pytest.raises(NotFound):
            await insp.start(s, uuid.uuid4())

    # Only the lead inspector conducts it.
    async with sm() as s, s.begin(), as_(a, a.insp2, root):
        with pytest.raises(Forbidden, match="lead inspector"):
            await insp.start(s, row.id)

    async with sm() as s, s.begin(), as_(a, a.insp, root):
        started = await insp.start(s, row.id)
        assert started.status == "in_progress"
        with pytest.raises(Conflict, match="in progress"):
            await insp.start(s, row.id)
        now = utcnow()
        for args, reason in (
            (("NOPE", "Seen", now), "not an area"),
            (("LEAD", "x", now), "3 to 2,000"),
            (("LEAD", "Seen", now + timedelta(hours=1)), "during the inspection"),
            (("LEAD", "Seen", now - timedelta(days=3)), "during the inspection"),
            (("LEAD", "Seen", now, 5.0), "both latitude"),
            (("LEAD", "Seen", now, 95.0, 7.0), "not on the map"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.add_evidence(s, row.id, *args)
        ev = await insp.add_evidence(
            s, row.id, "LEAD", "  Development plan seen ", now.replace(tzinfo=UTC), 5.52, 7.49
        )
        assert ev.note == "Development plan seen" and ev.intact
        assert ev.recorded_by == "inspector@abia.example"
        await insp.add_evidence(s, row.id, "TEACH", "Observed SS1 maths lesson", now)

        due = d + timedelta(days=60)
        good = insp.FindingIn("LEAD", "GOOD", "Clear plan, staff know the priorities.")
        for change, reason in (
            ({"area_code": "NOPE"}, "not an area"),
            ({"judgement": "AWFUL"}, "not a grade"),
            ({"note": "Too short"}, "10 to 2,000"),
            ({"severity": "huge"}, "severity"),
            ({"required_action": "Write a plan for the year"}, "no weakness"),
            ({"due_on": due}, "no weakness"),
            ({"severity": "major"}, "what the school must do"),
            ({"severity": "major", "required_action": "Fix it"}, "what the school must do"),
            ({"severity": "major", "required_action": "Write a plan for the year"}, "due date"),
            (
                {"severity": "major", "required_action": "Write a plan for the year", "due_on": d},
                "due date",
            ),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.record_finding(s, row.id, dataclasses.replace(good, **change))
        f1 = await insp.record_finding(s, row.id, good)
        assert f1.area == "Leadership and management" and f1.judgement_label == "Good"
        with pytest.raises(ValidationFailed, match="missing TEACH"):
            await insp.submit(s, row.id, "GOOD", "A school that is improving steadily.")
        weak = insp.FindingIn(
            "TEACH",
            "GOOD",
            "Some lessons lack checks on understanding.",
            "minor",
            "Train staff in questioning",
            due,
        )
        await insp.record_finding(s, row.id, weak)
        # Recording an area again replaces its finding.
        weak = dataclasses.replace(weak, judgement="RI", severity="major")
        f2 = await insp.record_finding(s, row.id, weak)
        assert f2.judgement_label == "Requires improvement" and f2.severity == "major"
        for args, reason in (
            (("AWFUL", "A school that is improving steadily."), "not a grade"),
            (("GOOD", "Too short"), "20 to 4,000"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.submit(s, row.id, *args)
        sub = await insp.submit(s, row.id, "GOOD", "  A school that is improving steadily. ")
        assert sub.status == "submitted" and sub.overall_label == "Good"
        with pytest.raises(Conflict, match="is submitted"):
            await insp.record_finding(s, row.id, good)
    with pytest.raises(Conflict, match="submitted"):
        async with sm() as s, s.begin(), as_(a, a.insp, root):
            await insp.cancel(s, row.id, "Changed our minds")

    # The school sees nothing until it is published.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert await insp.inspections(s, published_only=True) == []
        with pytest.raises(NotFound):
            await insp.get(s, row.id, published_only=True)

    async with sm() as s, s.begin(), as_(a, a.insp, root):
        pub = await insp.publish(s, row.id, link="/inspections/x")
        assert pub.status == "published" and pub.published_at
        with pytest.raises(Conflict):
            await insp.publish(s, row.id)
        v = await insp.get(s, row.id)
        assert [x.area_code for x in v.findings] == ["LEAD", "TEACH"]
        assert len(v.evidence) == 2 and all(e.intact for e in v.evidence)
        assert [x.area_code for x in v.actions] == ["TEACH"]
        assert v.summary == "A school that is improving steadily."
        told = (
            await s.execute(select(Notification.user_id).where(Notification.source_id == row.id))
        ).scalars()
        assert set(told) == {a.head}

    # Tampering with stored evidence shows.
    async with sm() as s, s.begin():
        await s.execute(
            update(InspectionEvidence)
            .where(InspectionEvidence.area_code == "TEACH")
            .values(note="Something else")
            .execution_options(**{PLATFORM_BYPASS: True})
        )

    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        v = await insp.get(s, row.id, published_only=True)
        assert v.evidence == [] and len(v.findings) == 2  # the evidence stays with inspectors
        assert [x.id for x in await insp.inspections(s, published_only=True)] == [row.id]
        assert await insp.inspections(s, institution_id=a.umu.id) == []
        (act,) = await insp.actions(s)
        assert act.status == "open" and not act.overdue and act.institution_name == a.aba.name
        for kw, reason in (
            ({"owner": "x" * 121, "response": None, "done": False}, "owner to 120"),
            ({"owner": None, "response": "x" * 2001, "done": False}, "2,000"),
            ({"owner": None, "response": "Done", "done": True}, "say what was done"),
            ({"owner": None, "response": None, "done": True}, "say what was done"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.respond(s, act.id, **kw)
        r = await insp.respond(s, act.id, owner=" Mrs Eze ", response=None, done=False)
        assert r.owner == "Mrs Eze" and r.status == "open"
        with pytest.raises(Conflict, match="marked done"):
            await insp.verify(s, act.id, accepted=True, note=None)
        r = await insp.respond(
            s, act.id, owner="Mrs Eze", response="Two training days held in January.", done=True
        )
        assert r.status == "done" and r.done_at
        with pytest.raises(Conflict, match="already"):
            await insp.respond(s, act.id, owner=None, response=None, done=False)
        with pytest.raises(NotFound):
            await insp.respond(s, uuid.uuid4(), owner=None, response=None, done=False)

    async with sm() as s, s.begin(), as_(a, a.insp, root):
        v = await insp.get(s, row.id)
        assert [e.intact for e in v.evidence] == [True, False]
        for kw, reason in (
            ({"accepted": False, "note": "No"}, "why it is sent back"),
            ({"accepted": True, "note": "x" * 1001}, "1,000"),
        ):
            with pytest.raises(ValidationFailed, match=reason):
                await insp.verify(s, act.id, **kw)
        back = await insp.verify(s, act.id, accepted=False, note="Show the training records.")
        assert back.status == "open" and back.done_at is None
        assert back.verify_note == "Show the training records."
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await insp.respond(
            s, act.id, owner="Mrs Eze", response="Registers attached for both days.", done=True
        )
    async with sm() as s, s.begin(), as_(a, a.insp, root):
        ok = await insp.verify(s, act.id, accepted=True, note=None)
        assert ok.status == "verified" and ok.verified_at
        assert await insp.actions(s, open_only=True) == []

        # A follow-up of the published inspection, then a focused one that is cancelled.
        with pytest.raises(ValidationFailed, match="same place"):
            await insp.plan(s, a.umu.id, fw.id, "follow_up", d, d, follows_id=row.id)
        fu = await insp.plan(s, a.aba.id, fw.id, "follow_up", d, d, follows_id=row.id)
        await insp.start(s, fu.id)
        with pytest.raises(ValidationFailed, match="at least one finding"):
            await insp.submit(s, fu.id, "GOOD", "Progress since the last inspection is good.")
        with pytest.raises(ValidationFailed, match="5 to 500"):
            await insp.cancel(s, fu.id, "No")
        gone = await insp.cancel(s, fu.id, "  School closed for flooding ")
        assert gone.status == "cancelled"
        assert (await insp.get(s, fu.id)).cancelled_reason == "School closed for flooding"
        foc = await insp.plan(s, a.umu.id, fw.id, "focused", d, d)
        await insp.start(s, foc.id)
        await insp.record_finding(
            s,
            foc.id,
            insp.FindingIn(
                "TEACH", "RI", "Too few textbooks in use.", "critical", "Issue textbooks", due
            ),
        )
        await insp.submit(s, foc.id, "RI", "Teaching needs urgent support at this school.")
        await insp.publish(s, foc.id)
        plan3 = await insp.plan(s, a.sec.id, fw.id, "full", d + timedelta(days=5), d + timedelta(5))
        assert plan3.status == "planned"

    # An action past its due date shows as overdue; the dashboard counts.
    async with sm() as s, s.begin():
        await s.execute(
            update(ImprovementAction)
            .where(ImprovementAction.institution_id == a.umu.id)
            .values(due_on=d - timedelta(days=1))
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    async with sm() as s, s.begin(), as_(a, a.insp, root):
        (late,) = await insp.actions(s, open_only=True)
        assert late.overdue and late.severity == "critical"
        sm_ = await insp.summary(s, [a.aba.id, a.umu.id, a.sec.id])
        assert sm_ == insp.Summary(
            inspected_12_months=2,
            institutions=3,
            latest_grades={"Good": 1, "Requires improvement": 1},
            open_actions=1,
            overdue_actions=1,
            planned=1,
        )
        assert await insp.summary(s, []) == insp.Summary(0, 0, {}, 0, 0, 0)


async def test_http(client, sm, world):
    a = await _world(sm, world)
    n = iter(range(100))
    root = a.tenant.root_scope_node_id

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    state = await login("qa@abia.example", root)
    inspector = await login("inspector@abia.example", root)
    head = await login("head@central.example", a.school)
    fw = {
        "code": "SQA",
        "name": "School quality framework",
        "authority": "Abia SUBEB",
        "areas": [{"code": c, "name": x} for c, x in AREAS],
        "grades": [{"code": c, "name": x} for c, x in GRADES],
    }
    assert (
        await client.post("/v1/inspection/frameworks", json=fw, headers=k(head))
    ).status_code == 403
    r = await client.post("/v1/inspection/frameworks", json=fw, headers=k(state))
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    r = await client.post(f"/v1/inspection/frameworks/{fid}/publish", headers=k(state))
    assert r.status_code == 200 and r.json()["status"] == "published"
    r = await client.get("/v1/inspection/frameworks", headers=head)
    assert [x["code"] for x in r.json()["items"]] == ["SQA"]

    d = today()
    body = {
        "institution_id": str(a.aba.id),
        "framework_id": fid,
        "kind": "full",
        "planned_start": str(d),
        "planned_end": str(d),
    }
    assert (await client.post("/v1/inspections", json=body, headers=k(head))).status_code == 403
    r = await client.post("/v1/inspections", json=body, headers=k(inspector))
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    base = f"/v1/inspections/{iid}"
    assert (await client.post(f"{base}/start", headers=k(inspector))).status_code == 200
    r = await client.post(
        f"{base}/evidence",
        json={"area_code": "LEAD", "note": "Plan seen", "captured_at": utcnow().isoformat() + "Z"},
        headers=k(inspector),
    )
    assert r.status_code == 201 and r.json()["intact"], r.text
    due = str(d + timedelta(days=30))
    for area, sev in (("LEAD", "none"), ("TEACH", "minor")):
        f = {"area_code": area, "judgement": "GOOD", "note": "Seen in three lessons.",
             "severity": sev}  # fmt: skip
        if sev != "none":
            f |= {"required_action": "Share the good practice", "due_on": due}
        r = await client.post(f"{base}/findings", json=f, headers=k(inspector))
        assert r.status_code == 200, r.text
    r = await client.post(
        f"{base}/submit",
        json={"overall_grade": "GOOD", "summary": "A good school with clear direction."},
        headers=k(inspector),
    )
    assert r.status_code == 200, r.text
    r = await client.get("/v1/inspections", headers=head)
    assert r.json()["items"] == []
    assert (await client.get(base, headers=head)).status_code == 404
    assert (await client.get(base, headers=inspector)).json()["row"]["status"] == "submitted"
    r = await client.post(f"{base}/publish", headers=k(inspector))
    assert r.status_code == 200 and r.json()["status"] == "published"
    r = await client.get(f"/v1/inspections?institution_id={a.aba.id}", headers=head)
    assert [x["id"] for x in r.json()["items"]] == [iid]
    assert (await client.get(base, headers=head)).json()["evidence"] == []

    r = await client.get("/v1/inspection/actions", headers=head)
    (act,) = r.json()["items"]
    r = await client.post(
        f"/v1/inspection/actions/{act['id']}/respond",
        json={"owner": "Mr Obi", "response": "Shared at the staff meeting.", "done": True},
        headers=k(head),
    )
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    r = await client.post(
        f"/v1/inspection/actions/{act['id']}/verify", json={"accepted": True}, headers=k(head)
    )
    assert r.status_code == 403
    r = await client.post(
        f"/v1/inspection/actions/{act['id']}/verify", json={"accepted": True}, headers=k(inspector)
    )
    assert r.status_code == 200 and r.json()["status"] == "verified"
    r = await client.get("/v1/inspection/actions?status=all", headers=inspector)
    assert len(r.json()["items"]) == 1

    # A second inspection, cancelled.
    body |= {"institution_id": str(a.umu.id), "kind": "focused"}
    r = await client.post("/v1/inspections", json=body, headers=k(inspector))
    r = await client.post(
        f"/v1/inspections/{r.json()['id']}/cancel",
        json={"reason": "Road washed away"},
        headers=k(inspector),
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
