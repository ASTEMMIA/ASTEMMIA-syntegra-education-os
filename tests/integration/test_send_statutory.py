"""SEND open items (ADR-044): statutory assessment, exam boards, parents' responses and the
learner's own view."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from syntegra.assessment.models import ExamEntry, ExamSeries
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam.models import AppUser
from syntegra.inclusion import api as send
from syntegra.inclusion.models import (
    ProfileAccess,
    StatutoryAdvice,
    StatutoryRequest,
    SupportPlan,
)
from syntegra.institutions import bodies as eb
from syntegra.institutions.body_rules import load_catalogue
from syntegra.institutions.models import EducationBody
from syntegra.learners.models import Learner
from tests.integration.test_inclusion import (
    BYPASS,
    DAY,
    KEY,
    NOW,
    _approved_plan,
    _inbox,
    _open,
    _school,
)
from tests.integration.test_learners import _user
from tests.integration.test_staff import as_


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(send, "utcnow", lambda: NOW)
    monkeypatch.setattr(send, "today", lambda: DAY)


REASON = "Two IEP cycles with daily reading support; still reads three years behind his class."
EVIDENCE = ["IEP reviews, March and July 2026", "Reading age report, October 2026"]
PLAN = ["Reads a Primary 3 book on his own", "Writes three sentences without help"]


async def _state(sm, world):
    """The school from the SEND tests, a State SEND officer, and Chidi's support plan."""
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.ssen = await _user(s, a, "send@abia.example", "SSEN", a.tenant.root_scope_node_id)
    a.profile = (await _open(sm, a)).id
    await _approved_plan(sm, a, a.profile)
    return a


def at_state(a):
    return as_(a, a.ssen, a.tenant.root_scope_node_id)


async def _request(sm, a):
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.request_statutory(
            s,
            KEY,
            a.profile,
            reason=REASON,
            evidence=EVIDENCE,
            parent_consent_on=DAY - timedelta(days=3),
            link="/send/statutory",
        )
    return v.statutory[0].id


async def test_statutory_assessment(sm, world, clock):
    a = await _state(sm, world)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.get_profile(s, KEY, a.profile)
        assert v.can_request_statutory and v.statutory == []
        for kw, err in (
            ({"reason": "too short"}, "the reason"),
            ({"evidence": []}, "evidence"),
            ({"evidence": ["  "]}, "evidence"),
            ({"evidence": ["x" * 301]}, "evidence"),
            ({"evidence": ["x"] * 11}, "evidence"),
            ({"parent_consent_on": DAY + timedelta(days=1)}, "future"),
        ):
            args = {"reason": REASON, "evidence": EVIDENCE, "parent_consent_on": DAY} | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.request_statutory(s, KEY, a.profile, **args)
    for user in (a.head, a.ada):
        async with sm() as s, s.begin(), as_(a, user, a.school):
            with pytest.raises(Forbidden):
                await send.request_statutory(
                    s, KEY, a.profile, reason=REASON, evidence=EVIDENCE, parent_consent_on=DAY
                )

    rid = await _request(sm, a)
    assert "A statutory assessment request" in await _inbox(
        sm, a, a.ssen, a.tenant.root_scope_node_id
    )
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.get_profile(s, KEY, a.profile)
        [row] = v.statutory
        assert (row.status, row.evidence, row.requested_by, row.advice) == (
            "requested",
            EVIDENCE,
            "senco@central.example",
            0,
        )
        assert (row.decide_by, row.issue_by, row.overdue) == (
            DAY + timedelta(weeks=6),
            DAY + timedelta(weeks=20),
            False,
        )
        assert not v.can_request_statutory
        with pytest.raises(Conflict, match="already with the State"):
            await send.request_statutory(
                s, KEY, a.profile, reason=REASON, evidence=EVIDENCE, parent_consent_on=DAY
            )
        # The reason is stored encrypted.
        stored = (
            await s.execute(
                select(StatutoryRequest)
                .where(StatutoryRequest.id == rid)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        assert REASON.encode() not in stored.reason_enc
    # The mother's portal shows the request is with the State.
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [fam] = await send.family_send(s, [a.chidi])
        assert fam.statutory == "requested" and fam.can_respond

    # Only the State decides; other people find nothing.
    for user, scope in ((a.senco, a.school), (a.head, a.school), (a.senco_umu, a.umu_scope)):
        async with sm() as s, s.begin(), as_(a, user, scope):
            assert await send.statutory_queue(s) == []
            with pytest.raises(NotFound):
                await send.get_statutory(s, KEY, rid)
            with pytest.raises(NotFound):
                await send.decide_statutory(s, KEY, rid, assess=True)
    async with sm() as s, s.begin(), at_state(a):
        with pytest.raises(NotFound):
            await send.get_statutory(s, KEY, uuid.uuid4())
        [q] = await send.statutory_queue(s)
        assert (q.learner_name, q.school, q.status) == (
            "Chidi Eze",
            "TEST Central School Aba",
            "requested",
        )
        v = await send.get_statutory(s, KEY, rid)
        assert v.reason == REASON and v.can_decide and not v.can_issue
        assert v.profile.access == "state" and v.profile.access_log == []
        with pytest.raises(Conflict, match="requested"):
            await send.add_advice(
                s, KEY, rid, agency="doctor", professional="Dr Obi", summary="Hearing is normal."
            )
        with pytest.raises(Conflict, match="requested"):
            await send.issue_statutory_plan(s, KEY, rid, outcomes=PLAN, provision="Daily support")
        with pytest.raises(ValidationFailed, match="the reason"):
            await send.decide_statutory(s, KEY, rid, assess=False, note="no")
        v = await send.decide_statutory(
            s, KEY, rid, assess=True, note="Agreed at the panel", link="/send", family_link="/f"
        )
        assert v.request.status == "assessing" and v.request.decided_by == "send@abia.example"
        assert v.request.decision_note == "Agreed at the panel" and not v.can_decide
        with pytest.raises(Conflict, match="assessing"):
            await send.decide_statutory(s, KEY, rid, assess=True)
        with pytest.raises(Conflict, match="advice before"):
            await send.issue_statutory_plan(s, KEY, rid, outcomes=PLAN, provision="Daily support")
        for kw, err in (
            ({"agency": "witch_doctor"}, "the agency"),
            ({"professional": "x"}, "the professional"),
            ({"summary": "short"}, "the summary"),
            ({"received_on": DAY + timedelta(days=1)}, "future"),
        ):
            args = {
                "agency": "educational_psychologist",
                "professional": "Mrs Adaeze Nwankwo",
                "summary": "Cognitive assessment shows a specific learning difficulty.",
            } | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.add_advice(s, KEY, rid, **args)
        v = await send.add_advice(
            s,
            KEY,
            rid,
            agency="educational_psychologist",
            professional="Mrs Adaeze Nwankwo",
            summary="Cognitive assessment shows a specific learning difficulty.",
            received_on=DAY - timedelta(days=1),
        )
        [adv] = v.advice
        assert (adv.agency, adv.professional, adv.recorded_by) == (
            "educational_psychologist",
            "Mrs Adaeze Nwankwo",
            "send@abia.example",
        )
        assert v.can_issue and v.request.advice == 1
        stored = (await s.execute(select(StatutoryAdvice).execution_options(**BYPASS))).scalar_one()
        assert b"specific learning" not in stored.summary_enc
    assert "Statutory assessment agreed" in await _inbox(sm, a, a.senco)
    assert "Chidi's needs will be assessed" in await _inbox(sm, a, a.mother)

    # A draft the SENCO started meanwhile stays a draft.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.write_plan(
            s, KEY, a.profile, kind="iep", outcomes=PLAN, provision="Reading daily"
        )
    # The State issues the plan: it replaces the school's, and the stage becomes statutory.
    async with sm() as s, s.begin(), at_state(a):
        with pytest.raises(ValidationFailed, match="outcomes"):
            await send.issue_statutory_plan(s, KEY, rid, outcomes=[], provision="Daily support")
        v = await send.issue_statutory_plan(
            s,
            KEY,
            rid,
            outcomes=PLAN,
            provision="A teaching assistant for literacy, one hour each day.",
            link="/send",
            family_link="/my-send",
        )
        assert v.request.status == "issued" and v.request.plan_id is not None
        assert not v.can_issue and v.profile.stage == "statutory_plan"
        [new, draft, old] = v.profile.plans
        assert (new.kind, new.status, new.version, new.outcomes) == (
            "statutory",
            "active",
            3,
            PLAN,
        )
        assert (draft.status, old.status) == ("draft", "superseded")
        with pytest.raises(Conflict, match="issued"):
            await send.add_advice(
                s, KEY, rid, agency="doctor", professional="Dr Obi", summary="Hearing is normal."
            )
        assert await send.statutory_queue(s) == []
        [closed] = await send.statutory_queue(s, include_closed=True)
        assert closed.status == "issued"
    assert "A statutory plan has been issued" in await _inbox(sm, a, a.senco)
    assert "Chidi's statutory plan" in await _inbox(sm, a, a.mother)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.get_profile(s, KEY, a.profile)
        assert not v.can_request_statutory  # the learner has a statutory plan
        with pytest.raises(Conflict, match="already has a statutory plan"):
            await send.request_statutory(
                s, KEY, a.profile, reason=REASON, evidence=EVIDENCE, parent_consent_on=DAY
            )
        with pytest.raises(Conflict, match="issued"):
            await send.withdraw_statutory(s, KEY, rid, reason="No longer needed")
        modes = {e.mode for e in v.access_log}
        assert "state" in modes


async def test_declined_withdrawn_and_overdue(sm, world, clock):
    a = await _state(sm, world)
    rid = await _request(sm, a)
    async with sm() as s, s.begin(), at_state(a):
        v = await send.decide_statutory(
            s, KEY, rid, assess=False, note="Needs can be met at school support for now."
        )
        assert v.request.status == "declined" and not v.can_decide
    assert "Statutory assessment declined" in await _inbox(sm, a, a.senco)
    assert "Chidi's statutory assessment" in await _inbox(sm, a, a.mother)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.get_profile(s, KEY, a.profile)
        assert v.can_request_statutory
    # A second request, withdrawn by the SENCO.
    rid2 = await _request(sm, a)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Forbidden):
            await send.withdraw_statutory(s, KEY, rid2, reason="Changed our mind")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        with pytest.raises(NotFound):
            await send.withdraw_statutory(s, KEY, uuid.uuid4(), reason="Changed our mind")
        with pytest.raises(ValidationFailed, match="the reason"):
            await send.withdraw_statutory(s, KEY, rid2, reason="no")
        v = await send.withdraw_statutory(s, KEY, rid2, reason="Parents withdrew consent")
        assert [r.status for r in v.statutory] == ["withdrawn", "declined"]
    # Overdue: a request not decided within six weeks, and one not issued within twenty.
    rid3 = await _request(sm, a)
    async with sm() as s, s.begin():
        await s.execute(
            update(StatutoryRequest)
            .where(StatutoryRequest.id == rid3)
            .values(decide_by=DAY - timedelta(days=1))
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), at_state(a):
        [q] = await send.statutory_queue(s)
        assert q.overdue
        await send.decide_statutory(s, KEY, rid3, assess=True)
    async with sm() as s, s.begin():
        await s.execute(
            update(StatutoryRequest)
            .where(StatutoryRequest.id == rid3)
            .values(issue_by=DAY - timedelta(days=1))
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), at_state(a):
        [q] = await send.statutory_queue(s)
        assert q.overdue and q.status == "assessing"
        everything = await send.statutory_queue(s, include_closed=True)
        assert everything[0].status == "assessing"  # open first
        assert {x.status for x in everything[1:]} == {"withdrawn", "declined"}
        await send.add_advice(
            s,
            KEY,
            rid3,
            agency="doctor",
            professional="Dr Obi",
            summary="Hearing and vision are normal.",
        )
    # A profile closed while the State assesses cannot be given a plan.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.close_profile(s, KEY, a.profile, reason="Family moved abroad")
    async with sm() as s, s.begin(), at_state(a):
        with pytest.raises(Conflict, match="closed"):
            await send.issue_statutory_plan(s, KEY, rid3, outcomes=PLAN, provision="Daily support")


async def test_a_first_plan_from_the_state(sm, world, clock):
    """Amaka has no school plan and no parent account: the statutory plan is version 1."""
    a = await _state(sm, world)
    pid = (await _open(sm, a, a.amaka)).id
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.request_statutory(
            s, KEY, pid, reason=REASON, evidence=EVIDENCE, parent_consent_on=DAY
        )
        rid = v.statutory[0].id
    async with sm() as s, s.begin(), at_state(a):
        await send.decide_statutory(s, KEY, rid, assess=True)
        await send.add_advice(
            s, KEY, rid, agency="audiologist", professional="Mr Ude", summary="Mild hearing loss."
        )
        v = await send.issue_statutory_plan(s, KEY, rid, outcomes=PLAN, provision="Hearing aid use")
        [plan] = v.profile.plans
        assert (plan.version, plan.kind) == (1, "statutory")
    async with sm() as s, s.begin():
        stored = (
            await s.execute(
                select(SupportPlan).where(SupportPlan.id == plan.id).execution_options(**BYPASS)
            )
        ).scalar_one()
        assert stored.parents_told_at is None


async def _series(sm, a, *, status="open"):
    """An NCEE series at Aba with Chidi entered (inserted directly: NCEE is for Primary 6)."""
    async with sm() as s, s.begin():
        await eb.seed_catalogue(s, load_catalogue("ng"))
    async with sm() as s, s.begin(), as_(a):
        neco = (
            await s.execute(select(EducationBody).where(EducationBody.code == "NECO"))
        ).scalar_one()
        sid = uuid.uuid4()
        s.add(
            ExamSeries(
                id=sid,
                tenant_id=a.tenant.id,
                scope_node_id=a.school,
                institution_id=a.aba.id,
                body_id=neco.id,
                exam_code="NCEE",
                year=2027 if status == "open" else 2026,
                sitting="Main",
                entry="centre",
                centre_number="AB0123",
                status=status,
            )
        )
        await s.flush()
        s.add(
            ExamEntry(
                tenant_id=a.tenant.id,
                scope_node_id=a.school,
                series_id=sid,
                learner_id=a.chidi,
                candidate_number=f"NC{str(sid)[:6]}",
            )
        )
        await s.flush()
    return sid


async def test_exam_boards(sm, world, clock):
    a = await _state(sm, world)
    sid = await _series(sm, a)
    closed = await _series(sm, a, status="results")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.add_arrangement(
            s, KEY, a.profile, kind="extra_time", extra_time_percent=25, evidence="EP report 2026"
        )
        arr = v.arrangements[0].id
        [opt] = v.exam_entries
        assert (opt.series_id, opt.series_name) == (sid, "NECO NCEE Main 2027")
        for series, err in ((closed, "not entered"), (uuid.uuid4(), "not entered")):
            with pytest.raises(ValidationFailed, match=err):
                await send.apply_to_board(s, KEY, arr, series)
        v = await send.apply_to_board(s, KEY, arr, sid)
        [app] = v.arrangements[0].applications
        assert (app.series_name, app.status) == ("NECO NCEE Main 2027", "applied")
        with pytest.raises(Conflict, match="already been applied"):
            await send.apply_to_board(s, KEY, arr, sid)
        boards = await send.board_arrangements(s)
        by_id = {b.series_id: b for b in boards}
        assert set(by_id) == {sid}  # the closed series has no applications
        [x] = by_id[sid].applications
        assert (x.learner_name, x.kind, x.extra_time_percent, x.evidence) == (
            "Chidi Eze",
            "extra_time",
            25,
            "EP report 2026",
        )
        assert by_id[sid].school == "TEST Central School Aba"
        csv_text = await send.arrangements_csv(s, sid)
        lines = csv_text.splitlines()
        assert lines[0].startswith("centre_number,candidate_number,candidate_name")
        assert lines[1].startswith("AB0123,NC") and "Chidi Eze,extra_time,25" in lines[1]

        for kw, err in (
            ({"approved": False}, "the board's reason"),
            ({"approved": True, "decided_on": DAY + timedelta(days=1)}, "future"),
            ({"approved": True, "body_reference": "x" * 61}, "reference"),
        ):
            with pytest.raises(ValidationFailed, match=err):
                await send.record_board_decision(s, x.id, **kw)
        with pytest.raises(NotFound):
            await send.record_board_decision(s, uuid.uuid4(), approved=True)
        v2 = await send.record_board_decision(s, x.id, approved=True, body_reference="NECO/AA/77")
        [y] = v2.applications
        assert (y.status, y.body_reference, y.decided_on) == ("approved", "NECO/AA/77", DAY)
        with pytest.raises(Conflict, match="approved"):
            await send.record_board_decision(s, x.id, approved=True)
        with pytest.raises(ValidationFailed, match="the reason"):
            await send.withdraw_application(s, x.id, reason="no")
        v2 = await send.withdraw_application(s, x.id, reason="No longer sitting the exam")
        assert v2.applications[0].status == "withdrawn"
        with pytest.raises(Conflict, match="withdrawn"):
            await send.withdraw_application(s, x.id, reason="No longer sitting the exam")
        assert len((await send.arrangements_csv(s, sid)).splitlines()) == 1
        # Apply again after withdrawing; the board declines it this time.
        v = await send.apply_to_board(s, KEY, arr, sid)
        app2 = v.arrangements[0].applications[0].id
        v2 = await send.record_board_decision(
            s, app2, approved=False, note="Evidence older than two years"
        )
        assert [p.status for p in v2.applications] == ["declined", "withdrawn"]
        assert (await send.board_series(s, sid)).series_id == sid
        assert "declined" in await send.arrangements_csv(s, sid)
        # An arrangement that has ended cannot be applied for.
        await send.end_arrangement(s, KEY, arr, reason="Reassessed in November")
        with pytest.raises(Conflict, match="not in place"):
            await send.apply_to_board(s, KEY, arr, sid)
    # Other staff find nothing.
    for user, scope in ((a.ada, a.school), (a.head, a.school), (a.senco_umu, a.umu_scope)):
        async with sm() as s, s.begin(), as_(a, user, scope):
            with pytest.raises(NotFound):
                await send.board_series(s, sid)
            assert await send.board_arrangements(s) == []
        async with sm() as s, s.begin(), as_(a, user, scope):
            with pytest.raises(NotFound):
                await send.withdraw_application(s, app2, reason="Not mine to withdraw")
    # A closed profile cannot apply.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.add_arrangement(s, KEY, a.profile, kind="reader", evidence="Reads slowly")
        reader = v.arrangements[0].id
        await send.close_profile(s, KEY, a.profile, reason="Family moved abroad")
        with pytest.raises(Conflict, match="closed"):
            await send.apply_to_board(s, KEY, reader, sid)


async def test_parents_respond_and_learners_read(sm, world, clock):
    a = await _state(sm, world)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [fam] = await send.family_send(s, [a.chidi])
        assert fam.can_respond and fam.statutory is None and fam.plan.responses == []
        plan_id = fam.plan.id
        with pytest.raises(NotFound):
            await send.respond_to_plan(s, plan_id, [a.amaka], agree=True)
        with pytest.raises(ValidationFailed, match="why"):
            await send.respond_to_plan(s, plan_id, [a.chidi], agree=False, comment="no")
        [fam] = await send.respond_to_plan(
            s, plan_id, [a.chidi], agree=False, comment="We want more reading time.", link="/send"
        )
        [r] = fam.plan.responses
        assert (r.response, r.comment, r.mine, r.who) == (
            "disagreed",
            "We want more reading time.",
            True,
            "Ngozi Eze",
        )
        [fam] = await send.respond_to_plan(s, plan_id, [a.chidi], agree=True)
        assert [x.response for x in fam.plan.responses] == ["agreed", "disagreed"]
    assert "A parent disagreed with Chidi's plan" in await _inbox(sm, a, a.senco)
    assert "A parent agreed with Chidi's plan" in await _inbox(sm, a, a.senco)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.get_profile(s, KEY, a.profile)
        assert [(x.response, x.mine) for x in v.plans[0].responses] == [
            ("agreed", False),
            ("disagreed", False),
        ]
        # A plan that is no longer active cannot be answered.
        await send.close_profile(s, KEY, a.profile, reason="Needs met; off the register")
    async with sm() as s, s.begin():
        await s.execute(
            update(SupportPlan)
            .where(SupportPlan.id == plan_id)
            .values(status="ended")
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        with pytest.raises(Conflict, match="ended"):
            await send.respond_to_plan(s, plan_id, [a.chidi], agree=True)


async def test_learner_reads_own(sm, world, clock):
    a = await _state(sm, world)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        [fam] = await send.family_send(s, [a.chidi], mode="learner")
        assert not fam.can_respond and fam.plan is not None
        modes = (
            await s.execute(
                select(ProfileAccess.mode)
                .where(ProfileAccess.profile_id == a.profile)
                .execution_options(**BYPASS)
            )
        ).scalars()
        assert "learner" in set(modes)


async def test_http(client, sm, world, clock):
    a = await _state(sm, world)
    sid = await _series(sm, a)
    # Chidi signs in as a learner (his own person).
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        u = await _user(s, a, "chidi@example.org", "STU", a.school)
        person = (
            await s.execute(
                select(Learner.person_id).where(Learner.id == a.chidi).execution_options(**BYPASS)
            )
        ).scalar_one()
        await s.execute(
            update(AppUser)
            .where(AppUser.id == u)
            .values(person_id=person)
            .execution_options(**BYPASS)
        )
    n = iter(range(200))

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    senco = await login("senco@central.example", a.school)
    state = await login("send@abia.example", a.tenant.root_scope_node_id)
    mum = await login("ngozi@example.org")
    chidi = await login("chidi@example.org", a.school)
    ada = await login("ada@central.example", a.school)
    pid = str(a.profile)

    body = {"reason": REASON, "evidence": EVIDENCE, "parent_consent_on": DAY.isoformat()}
    r = await client.post(f"/v1/send/profiles/{pid}/statutory", json=body, headers=k(senco))
    assert r.status_code == 201, r.text
    first = r.json()["statutory"][0]["id"]
    r = await client.post(
        f"/v1/send/statutory/{first}/withdraw", json={"reason": "Sent too early"}, headers=k(senco)
    )
    assert r.json()["statutory"][0]["status"] == "withdrawn"
    r = await client.post(f"/v1/send/profiles/{pid}/statutory", json=body, headers=k(senco))
    rid = r.json()["statutory"][0]["id"]
    [q] = (await client.get("/v1/send/statutory", headers=state)).json()["items"]
    assert q["id"] == rid
    r = await client.get(f"/v1/send/statutory/{rid}", headers=state)
    assert r.json()["reason"] == REASON
    r = await client.post(
        f"/v1/send/statutory/{rid}/decide", json={"assess": True}, headers=k(state)
    )
    assert r.json()["request"]["status"] == "assessing"
    advice = {"agency": "doctor", "professional": "Dr Obi", "summary": "Hearing is normal."}
    r = await client.post(f"/v1/send/statutory/{rid}/advice", json=advice, headers=k(state))
    assert r.status_code == 201 and r.json()["can_issue"] is True
    issue = {"outcomes": PLAN, "provision": "A teaching assistant each day."}
    r = await client.post(f"/v1/send/statutory/{rid}/issue", json=issue, headers=k(state))
    assert r.json()["request"]["status"] == "issued"
    r = await client.get("/v1/send/statutory", params={"include_closed": True}, headers=state)
    assert len(r.json()["items"]) == 2

    # Once issued, the request cannot be withdrawn.
    r = await client.post(
        f"/v1/send/statutory/{rid}/withdraw", json={"reason": "Not needed"}, headers=k(senco)
    )
    assert r.status_code == 409

    arr = {"kind": "extra_time", "extra_time_percent": 25, "evidence": "Assessed in October."}
    r = await client.post(f"/v1/send/profiles/{pid}/arrangements", json=arr, headers=k(senco))
    arr_id = r.json()["arrangements"][0]["id"]
    assert r.json()["exam_entries"][0]["series_id"] == str(sid)
    r = await client.post(
        f"/v1/send/arrangements/{arr_id}/applications",
        json={"series_id": str(sid)},
        headers=k(senco),
    )
    assert r.status_code == 201
    [board] = (await client.get("/v1/send/exam-arrangements", headers=senco)).json()["items"]
    app_id = board["applications"][0]["id"]
    r = await client.get(f"/v1/send/exam-arrangements/{sid}", headers=senco)
    assert r.json()["series_name"] == "NECO NCEE Main 2027"
    r = await client.get(f"/v1/send/exam-arrangements/{sid}/arrangements.csv", headers=senco)
    assert r.headers["content-type"].startswith("text/csv") and "extra_time" in r.text
    r = await client.post(
        f"/v1/send/applications/{app_id}/decision",
        json={"approved": True, "body_reference": "NECO/1"},
        headers=k(senco),
    )
    assert r.json()["applications"][0]["status"] == "approved"
    r = await client.post(
        f"/v1/send/applications/{app_id}/withdraw",
        json={"reason": "No longer sitting"},
        headers=k(senco),
    )
    assert r.json()["applications"][0]["status"] == "withdrawn"

    # The parent answers the statutory plan; the learner reads their own.
    r = await client.get("/v1/my/send", headers=mum)
    [fam] = r.json()["items"]
    assert fam["plan"]["kind"] == "statutory" and fam["can_respond"] is True
    r = await client.post(
        f"/v1/my/send/plans/{fam['plan']['id']}/response",
        json={"agree": True},
        headers=k(mum),
    )
    assert r.json()["items"][0]["plan"]["responses"][0]["response"] == "agreed"
    r = await client.get("/v1/my/send", headers=chidi)
    assert r.json()["learner"] is True
    [mine] = r.json()["items"]
    assert mine["can_respond"] is False and mine["plan"]["responses"][0]["mine"] is False
    r = await client.post(
        f"/v1/my/send/plans/{fam['plan']['id']}/response", json={"agree": True}, headers=k(chidi)
    )
    assert r.status_code == 403
    assert (await client.get("/v1/my/send", headers=ada)).status_code == 403
