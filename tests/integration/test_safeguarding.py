"""Safeguarding: concerns, cases, break-glass and handover (CEDA §8.5, ADR-041)."""

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.notifications import api as notifications
from syntegra.platform.crypto import build_safeguarding_cipher
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.safeguarding import api as sg
from syntegra.safeguarding.models import BreakGlass, CaseEntry
from tests.integration.test_learners import _setup, _user, pupil
from tests.integration.test_staff import CRYPTO, as_

KEY = build_safeguarding_cipher(env="test", kek_b64=None)
BYPASS = {PLATFORM_BYPASS: True}
SAW = "Bruises on both arms; says an uncle did it."


async def _school(sm, world):
    """Two schools, a teacher and a DSL at each, a head, and a child in Primary 4 at Aba."""
    a = await _setup(sm, world)
    a.umu_scope = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.tch = await _user(s, a, "teacher@central.example", "TCH", a.school)
        a.dsl = await _user(s, a, "dsl@central.example", "DSL", a.school)
        a.dsl2 = await _user(s, a, "dsl2@central.example", "DSL", a.school)
        a.tch_umu = await _user(s, a, "teacher@township.example", "TCH", a.umu_scope)
        a.dsl_umu = await _user(s, a, "dsl@township.example", "DSL", a.umu_scope)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        a.enrolment = await lrn.register_direct(
            s, CRYPTO, a.aba.id, pupil(), lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id)
        )
        a.child = a.enrolment.learner_id
    return a


async def _concern(sm, a, what=SAW, danger=False, user=None, scope=None):
    async with sm() as s, s.begin(), as_(a, user or a.tch, scope or a.school):
        return await sg.raise_concern(
            s,
            KEY,
            learner_id=a.child,
            category="physical",
            what=what,
            immediate_danger=danger,
            context={"class_id": a.p4a.id, "offering_id": None},
            link="/safeguarding",
        )


def test_retention_date():
    assert sg.retention_date(date(2027, 5, 1), date(2017, 3, 1)) == date(2042, 3, 1)
    assert sg.retention_date(date(2027, 5, 1), None) == date(2052, 5, 1)
    assert sg.retention_date(date(2027, 5, 1), date(2016, 2, 29)) == date(2041, 2, 28)
    # A learner closed after their 25th birthday keeps the record until the closure.
    assert sg.retention_date(date(2027, 5, 1), date(1990, 1, 1)) == date(2027, 5, 1)


async def test_concerns_and_triage(sm, world):
    a = await _school(sm, world)
    receipt = await _concern(sm, a, danger=True)
    assert receipt.institution_name == "TEST Central School Aba"

    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        with pytest.raises(ValidationFailed, match="kind of concern"):
            await sg.raise_concern(s, KEY, learner_id=a.child, category="rumour", what=SAW)
        with pytest.raises(ValidationFailed, match="10 to"):
            await sg.raise_concern(s, KEY, learner_id=a.child, category="other", what="short")
        with pytest.raises(NotFound, match="not enrolled"):
            await sg.raise_concern(s, KEY, learner_id=uuid.uuid4(), category="other", what=SAW)
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu_scope):
        with pytest.raises(Forbidden, match="your own school"):
            await sg.raise_concern(s, KEY, learner_id=a.child, category="neglect", what=SAW)

    # The DSLs are told at once, with no detail; the reporter is not.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        mine = await notifications.my_notifications(s)
        [n] = mine["items"]
        assert n.emergency and "immediate danger" in n.title and SAW not in n.body
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        assert (await notifications.my_notifications(s))["items"] == []
        with pytest.raises(Forbidden, match="triage"):
            await sg.triage(s, KEY, receipt.id, decision="open", risk="high")

    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        [c] = await sg.concerns(s, KEY)
        assert (c.text, c.learner_name, c.reporter_name, c.context) == (
            SAW,
            "Chidi Eze",
            "teacher@central.example",
            {"class_id": str(a.p4a.id)},
        )
        with pytest.raises(ValidationFailed, match="risk"):
            await sg.triage(s, KEY, c.id, decision="open")
        with pytest.raises(ValidationFailed, match="decision"):
            await sg.triage(s, KEY, c.id, decision="ignore")
        with pytest.raises(ValidationFailed, match="name the case"):
            await sg.triage(s, KEY, c.id, decision="add")
        with pytest.raises(NotFound):
            await sg.triage(s, KEY, uuid.uuid4(), decision="no_further_action", reason="none")
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        opened = await sg.triage(s, KEY, c.id, decision="open", risk="high")
        assert opened.status == "linked" and opened.case_reference == f"SG-{today().year}-0001"
        with pytest.raises(Conflict, match="triaged"):
            await sg.triage(s, KEY, c.id, decision="no_further_action", reason="none at all")
    case_id = (await _case_ids(sm, a, a.dsl))[0]

    second = await _concern(sm, a, what="Came to school hungry again today.")
    third = await _concern(sm, a, what="Pushed in the playground, no injury.")
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        assert {c.id for c in await sg.concerns(s, KEY)} == {second.id, third.id}
        added = await sg.triage(
            s, KEY, second.id, decision="add", case_id=case_id, reason="Same child, same worry"
        )
        assert added.case_reference == opened.case_reference
        assert added.triage_reason == "Same child, same worry"
        nfa = await sg.triage(
            s, KEY, third.id, decision="no_further_action", reason="Ordinary play"
        )
        assert (nfa.status, nfa.case_reference) == ("no_further_action", None)
        assert await sg.concerns(s, KEY) == []
        assert len(await sg.concerns(s, KEY, waiting_only=False)) == 3
        view = await sg.get_case(s, KEY, case_id)
        assert [e.kind for e in view.entries] == ["concern", "concern"]
        assert view.entries[0].text.startswith("Concern (physical, immediate danger): ")
        assert all(e.intact for e in view.entries)

    # A concern is added only to the same child's case, and not to a closed one.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        other = await lrn.register_direct(
            s,
            CRYPTO,
            a.aba.id,
            pupil("Ada", "Obi", born=date(2017, 6, 1)),
            lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id),
        )
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        stranger = await sg.raise_concern(
            s, KEY, learner_id=other.learner_id, category="online", what="Shared an image online."
        )
    fourth = await _concern(sm, a, what="Says she is scared to go home.")
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        with pytest.raises(ValidationFailed, match="same child"):
            await sg.triage(s, KEY, stranger.id, decision="add", case_id=case_id)
        await sg.close(s, KEY, case_id, reason="Family supported; no further worries")
        with pytest.raises(Conflict, match="closed"):
            await sg.triage(s, KEY, fourth.id, decision="add", case_id=case_id)


async def _case_ids(sm, a, user, scope=None):
    async with sm() as s, s.begin(), as_(a, user, scope or a.school):
        return [c.id for c in await sg.cases(s, include_closed=True)]


async def _open_case(sm, a):
    c = await _concern(sm, a)
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        await sg.triage(s, KEY, c.id, decision="open", risk="medium")
    return (await _case_ids(sm, a, a.dsl))[0]


async def test_who_may_open_a_case(sm, world):
    a = await _school(sm, world)
    case_id = await _open_case(sm, a)

    # A teacher neither sees nor opens it.
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        assert await sg.cases(s) == []
        with pytest.raises(Forbidden) as err:
            await sg.get_case(s, KEY, case_id)
        assert "break-glass" in (err.value.next_action or "")
        with pytest.raises(Forbidden, match="cannot open"):
            await sg.break_glass(s, KEY, case_id, reason="I would like to see it, please.")
        with pytest.raises(NotFound):
            await sg.get_case(s, KEY, uuid.uuid4())

    # The head knows a case exists, and no more.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        [row] = await sg.cases(s)
        assert (row.access, row.learner_name, row.risk) == ("exists", None, None)
        with pytest.raises(Forbidden):
            await sg.get_case(s, KEY, case_id)
        with pytest.raises(Forbidden, match="team"):
            await sg.add_entry(s, KEY, case_id, kind="note", text="A note")
        with pytest.raises(ValidationFailed, match="20 to"):
            await sg.break_glass(s, KEY, case_id, reason="need it")
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        v = await sg.break_glass(
            s, KEY, case_id, reason="The police are at the gate asking about this child."
        )
        assert v.case.access == "break_glass" and v.case.learner_name == "Chidi Eze"
        assert v.access_log is None and v.break_glass is None and not v.can_manage
        with pytest.raises(Conflict, match="already open"):
            await sg.break_glass(s, KEY, case_id, reason="The police are at the gate again.")
        assert (await sg.get_case(s, KEY, case_id)).case.access == "break_glass"
        [row] = await sg.cases(s)
        assert row.learner_name == "Chidi Eze"
        with pytest.raises(Forbidden, match="team"):
            await sg.add_entry(s, KEY, case_id, kind="note", text="A note")

    # The DSLs are told; the lead sees the log and reviews the break-glass.
    async with sm() as s, s.begin(), as_(a, a.dsl2, a.school):
        titles = [n.title for n in (await notifications.my_notifications(s))["items"]]
        assert any(t.startswith("Break-glass access to case SG-") for t in titles)
        v = await sg.get_case(s, KEY, case_id)
        assert v.can_manage and v.case.access == "team"
        assert [x.action for x in v.access_log] == ["view", "view", "break_glass"]
        [g] = v.break_glass
        assert (g.user_name, g.overdue, g.reviewed_at) == ("head@central.example", False, None)
        with pytest.raises(ValidationFailed):
            await sg.review_break_glass(s, KEY, g.id, note="ok")
        with pytest.raises(NotFound):
            await sg.review_break_glass(s, KEY, uuid.uuid4(), note="Not a real one")
    async with sm() as s, s.begin():
        await s.execute(
            update(BreakGlass)
            .where(BreakGlass.id == g.id)
            .values(opened_at=utcnow() - timedelta(days=2), expires_at=utcnow() - timedelta(days=1))
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        assert (await sg.get_case(s, KEY, case_id)).break_glass[0].overdue
        assert (await sg.summary(s, [a.aba.id])).break_glass_to_review == 1
        v = await sg.review_break_glass(s, KEY, g.id, note="Checked with the head; justified.")
        assert v.break_glass[0].review_note == "Checked with the head; justified."
        assert not v.break_glass[0].overdue
        with pytest.raises(Conflict, match="already reviewed"):
            await sg.review_break_glass(s, KEY, g.id, note="Checked twice.")
    async with sm() as s, s.begin(), as_(a, a.head, a.school):  # access has expired
        with pytest.raises(Forbidden):
            await sg.get_case(s, KEY, case_id)
        with pytest.raises(Forbidden, match="leads"):
            await sg.review_break_glass(s, KEY, g.id, note="Reviewing myself.")


async def test_a_dsl_does_not_review_their_own_break_glass(sm, world):
    a = await _school(sm, world)
    case_id = await _open_case(sm, a)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        # The head is also a DSL at another school, and so may know of the case only.
        from syntegra.iam import api as iam

        await iam.grant_role(s, user_id=a.head, role_code="DSL", scope_node_id=a.umu_scope)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        v = await sg.break_glass(s, KEY, case_id, reason="Urgent call from social welfare now.")
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        g = (await sg.get_case(s, KEY, case_id)).break_glass[0]
    # Make the head a DSL here too: they now manage, but still cannot review their own.
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        from syntegra.iam import api as iam

        await iam.grant_role(s, user_id=a.head, role_code="DSL", scope_node_id=a.school)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Forbidden, match="someone else"):
            await sg.review_break_glass(s, KEY, g.id, note="Reviewing my own access.")
    assert v.case.reference.startswith("SG-")


async def test_chronology_team_and_decisions(sm, world):
    a = await _school(sm, world)
    case_id = await _open_case(sm, a)
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        when = datetime(2026, 11, 2, 9, 30)
        v = await sg.add_entry(
            s, KEY, case_id, kind="meeting", text="Met the mother at school.", occurred_at=when
        )
        meeting = next(e for e in v.entries if e.kind == "meeting")
        assert (meeting.occurred_at, meeting.recorded_by_name) == (when, "dsl@central.example")
        v = await sg.add_entry(
            s,
            KEY,
            case_id,
            kind="note",
            text="Correction: met the father, not the mother.",
            occurred_at=datetime.fromisoformat("2026-11-02T10:30:00+01:00"),
            corrects_id=meeting.id,
        )
        fix = next(e for e in v.entries if e.corrects_id == meeting.id)
        assert fix.occurred_at == when
        with pytest.raises(ValidationFailed, match="kind of entry"):
            await sg.add_entry(s, KEY, case_id, kind="gossip", text="x")
        with pytest.raises(ValidationFailed, match="has happened"):
            await sg.add_entry(
                s, KEY, case_id, kind="note", text="x", occurred_at=utcnow() + timedelta(days=1)
            )
        with pytest.raises(ValidationFailed, match="same case"):
            await sg.add_entry(s, KEY, case_id, kind="note", text="x", corrects_id=uuid.uuid4())
        with pytest.raises(ValidationFailed, match="1 to"):
            await sg.add_entry(s, KEY, case_id, kind="note", text="   ")

    # Status and risk.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        v = await sg.update_case(
            s, KEY, case_id, status="monitoring", risk="low", note="Home visit went well"
        )
        assert (v.case.status, v.case.risk) == ("monitoring", "low")
        assert (
            v.entries[-1].text
            == "Status open → monitoring; risk medium → low: Home visit went well"
        )
        with pytest.raises(ValidationFailed, match="nothing changed"):
            await sg.update_case(s, KEY, case_id, status="monitoring", note="Still the same")
        with pytest.raises(ValidationFailed, match="close it instead"):
            await sg.update_case(s, KEY, case_id, status="closed", note="All done now")
        with pytest.raises(ValidationFailed, match="risk is one of"):
            await sg.update_case(
                s, KEY, case_id, status="open", risk="extreme", note="Very worried"
            )
        v = await sg.get_case(s, KEY, case_id)  # a refused change leaves nothing half-done
        assert (v.case.status, v.case.risk) == ("monitoring", "low")
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        with pytest.raises(Forbidden, match="leads"):
            await sg.update_case(s, KEY, case_id, risk="high", note="I think so")

    # The team: the head as deputy, not a teacher.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        with pytest.raises(ValidationFailed, match="deputy"):
            await sg.add_member(s, KEY, case_id, a.tch)
        v = await sg.add_member(s, KEY, case_id, a.head)
        assert [(m.name, m.role) for m in v.team] == [
            ("dsl@central.example", "lead"),
            ("head@central.example", "deputy"),
        ]
        with pytest.raises(Conflict, match="already"):
            await sg.add_member(s, KEY, case_id, a.head)
        with pytest.raises(Conflict, match="lead stays"):
            await sg.remove_member(s, KEY, case_id, a.dsl)
        with pytest.raises(NotFound):
            await sg.remove_member(s, KEY, case_id, a.tch)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):  # a deputy works the case
        v = await sg.add_entry(s, KEY, case_id, kind="contact", text="Phoned the aunt.")
        assert v.case.access == "team" and not v.can_manage and v.access_log is None
        assert [r.access for r in await sg.cases(s)] == ["team"]
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        v = await sg.remove_member(s, KEY, case_id, a.head)
        assert [m.role for m in v.team] == ["lead"]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Forbidden):
            await sg.get_case(s, KEY, case_id)

    # Referral, outcome, disclosure.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        sent = today() - timedelta(days=3)
        with pytest.raises(ValidationFailed, match="agency is one of"):
            await sg.refer(s, KEY, case_id, agency="army", agency_name="Army", sent_on=sent)
        with pytest.raises(ValidationFailed, match="once it is made"):
            await sg.refer(
                s,
                KEY,
                case_id,
                agency="police",
                agency_name="Aba Police",
                sent_on=today() + timedelta(days=1),
            )
        v = await sg.refer(
            s,
            KEY,
            case_id,
            agency="social_welfare",
            agency_name="Abia Social Welfare",
            sent_on=sent,
            their_reference="  SW/2026/41  ",
        )
        [r] = v.referrals
        assert (v.case.status, r.their_reference, r.outcome) == ("referred", "SW/2026/41", None)
        assert v.entries[-1].text == "Referred to Abia Social Welfare (social welfare)"
        assert (await sg.summary(s, [a.aba.id])).open_referrals == 1
        with pytest.raises(ValidationFailed, match="after the referral"):
            await sg.record_outcome(
                s, KEY, r.id, outcome="Visited", outcome_on=sent - timedelta(days=1)
            )
        with pytest.raises(NotFound):
            await sg.record_outcome(s, KEY, uuid.uuid4(), outcome="Visited", outcome_on=sent)
        v = await sg.record_outcome(
            s, KEY, r.id, outcome="Home visit; plan agreed", outcome_on=sent
        )
        assert v.referrals[0].outcome_on == sent
        with pytest.raises(ValidationFailed, match="recipient"):
            await sg.disclose(
                s, KEY, case_id, recipient_kind="press", recipient="News", decision="release",
                what="All", reason="Asked",
            )  # fmt: skip
        with pytest.raises(ValidationFailed, match="release or withhold"):
            await sg.disclose(
                s, KEY, case_id, recipient_kind="parent", recipient="Mother", decision="maybe",
                what="All", reason="Asked",
            )  # fmt: skip
        v = await sg.disclose(
            s,
            KEY,
            case_id,
            recipient_kind="parent",
            recipient="Mrs Eze",
            decision="withhold",
            what="The chronology",
            reason="Would place the child at risk",
        )
        [d] = v.disclosures
        assert (d.decision, d.decided_by_name) == ("withhold", "dsl@central.example")
        assert v.entries[-1].text.startswith("Withheld to Mrs Eze: The chronology.")
        v = await sg.disclose(
            s, KEY, case_id, recipient_kind="court", recipient="Aba Family Court",
            decision="release", what="Chronology", reason="Court order 14/2026",
        )  # fmt: skip
        assert v.entries[-1].text.startswith("Released to Aba Family Court")

    # Tampering with an entry shows on the next read.
    async with sm() as s, s.begin():
        await s.execute(
            update(CaseEntry)
            .where(CaseEntry.case_id == case_id, CaseEntry.kind == "contact")
            .values(content_sha256="0" * 64)
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        v = await sg.get_case(s, KEY, case_id)
        assert [e.kind for e in v.entries if not e.intact] == ["contact"]

    # Closing, retention and legal hold.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        with pytest.raises(ValidationFailed, match="10 to"):
            await sg.close(s, KEY, case_id, reason="done")
        v = await sg.close(s, KEY, case_id, reason="Plan complete; child settled at home")
        assert (v.case.status, v.retain_until) == ("closed", date(2042, 3, 1))
        assert v.closure_reason == "Plan complete; child settled at home"
        with pytest.raises(Conflict, match="closed"):
            await sg.add_entry(s, KEY, case_id, kind="note", text="late")
        assert await sg.cases(s) == []
        assert [c.status for c in await sg.cases(s, include_closed=True)] == ["closed"]
        v = await sg.set_legal_hold(s, KEY, case_id, hold=True, reason="Court proceedings")
        assert (v.legal_hold, v.legal_hold_reason) == (True, "Court proceedings")
        with pytest.raises(Conflict, match="already under"):
            await sg.set_legal_hold(s, KEY, case_id, hold=True, reason="Court proceedings")
        v = await sg.set_legal_hold(s, KEY, case_id, hold=False, reason="Proceedings ended")
        assert (v.legal_hold, v.legal_hold_reason) == (False, None)
        with pytest.raises(Conflict, match="free of"):
            await sg.set_legal_hold(s, KEY, case_id, hold=False, reason="Proceedings ended")
        rows = (
            await s.execute(
                select(CaseEntry.kind)
                .where(CaseEntry.case_id == case_id)
                .execution_options(**BYPASS)
            )
        ).scalars()
        assert "status" in set(rows)


async def test_handover_to_the_new_school(sm, world):
    a = await _school(sm, world)
    case_id = await _open_case(sm, a)
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        with pytest.raises(Conflict, match="not transferred"):
            await sg.send_handover(s, KEY, case_id)
        assert (await sg.get_case(s, KEY, case_id)).transferred_to is None

    # The child moves to Umuahia.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await lrn.request_transfer(s, a.enrolment.id, a.umu.id, reason="Family moved")
    async with sm() as s, s.begin(), as_(a, a.head, a.umu_scope):
        p4 = await acad.create_class(s, a.umu.id, acad.ClassIn(a.s1.id, "P4", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu_scope):
        [t] = await lrn.transfers(s, a.umu.id)
        await lrn.decide_transfer(s, t.id, accept=True, class_id=p4.id)

    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        v = await sg.get_case(s, KEY, case_id)
        assert v.transferred_to == "TEST Township School Umuahia"
        v = await sg.send_handover(s, KEY, case_id, link="/safeguarding")
        [h] = v.handovers
        assert (h.status, h.to_institution_name, v.transferred_to) == (
            "sent",
            "TEST Township School Umuahia",
            None,
        )
        with pytest.raises(Conflict, match="already waiting"):
            await sg.send_handover(s, KEY, case_id)
        with pytest.raises(Conflict, match="withdraw it first"):
            await sg.close(s, KEY, case_id, reason="Child has left the school")
        v = await sg.withdraw_handover(s, KEY, h.id)
        assert v.handovers[0].status == "withdrawn"
        with pytest.raises(Conflict, match="withdrawn"):
            await sg.withdraw_handover(s, KEY, h.id)
        with pytest.raises(NotFound):
            await sg.withdraw_handover(s, KEY, uuid.uuid4())
        v = await sg.send_handover(s, KEY, case_id)
        h = next(x for x in v.handovers if x.status == "sent")
        with pytest.raises(Forbidden, match="receiving school"):
            await sg.accept_handover(s, KEY, h.id)

    async with sm() as s, s.begin(), as_(a, a.dsl_umu, a.umu_scope):
        titles = [n.title for n in (await notifications.my_notifications(s))["items"]]
        assert titles.count(f"Safeguarding handover: case {v.case.reference}") == 2
        [waiting] = await sg.incoming_handovers(s)
        assert (waiting.id, waiting.learner_name) == (h.id, "Chidi Eze")
        assert (await sg.summary(s, [a.umu.id])).handovers_waiting == 1
        assert await sg.cases(s) == []  # not theirs until accepted
        v = await sg.accept_handover(s, KEY, h.id)
        assert v.case.institution_name == "TEST Township School Umuahia"
        assert [(m.name, m.role) for m in v.team] == [("dsl@township.example", "lead")]
        assert v.entries[-1].text == "Handover from TEST Central School Aba accepted"
        assert len(v.entries) >= 4  # the chronology came with it
        assert all(e.intact for e in v.entries)
        with pytest.raises(Conflict, match="accepted"):
            await sg.accept_handover(s, KEY, h.id)
        assert [c.id for c in await sg.cases(s)] == [case_id]
        assert await sg.incoming_handovers(s) == []

    # The sending school's DSL has lost it.
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        assert await sg.cases(s, include_closed=True) == []
        with pytest.raises(Forbidden):
            await sg.get_case(s, KEY, case_id)
        assert (await sg.summary(s, [a.aba.id])).open_cases == 0
    async with sm() as s, s.begin(), as_(a, a.dsl_umu, a.umu_scope):
        s_ = await sg.summary(s, [a.umu.id])
        assert (s_.open_cases, s_.handovers_waiting) == (1, 0)
        v = await sg.close(s, KEY, case_id, reason="Settled well at the new school")
        assert v.case.status == "closed"


async def test_summary(sm, world):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        assert await sg.summary(s, []) == sg.Summary(0, 0, 0, 0, 0, 0)
    await _open_case(sm, a)
    await _concern(sm, a, what="Another worry about the same child.")
    async with sm() as s, s.begin(), as_(a, a.dsl, a.school):
        got = await sg.summary(s, [a.aba.id, a.umu.id])
        assert (got.open_cases, got.new_concerns, got.concerns_30_days) == (1, 1, 2)


async def test_http(client, sm, world):
    a = await _school(sm, world)
    n = iter(range(200))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, r.text
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    tch = await login("teacher@central.example", a.school)
    dsl = await login("dsl@central.example", a.school)
    dsl2 = await login("dsl2@central.example", a.school)
    head = await login("head@central.example", a.school)
    umu = await login("dsl@township.example", a.umu_scope)

    body = {
        "learner_id": str(a.child),
        "category": "neglect",
        "what": "Comes to school without food most days.",
        "class_id": str(a.p4a.id),
    }
    r = await client.post("/v1/safeguarding/concerns", json=body, headers=k(tch))
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"id", "raised_at", "institution_name"}
    assert (await client.get("/v1/safeguarding/concerns", headers=tch)).status_code == 403
    assert (await client.get("/v1/safeguarding/cases", headers=tch)).status_code == 403
    r = await client.get("/v1/safeguarding/concerns", headers=dsl)
    [c] = r.json()["items"]
    r = await client.get("/v1/safeguarding/concerns?status=all", headers=dsl)
    assert len(r.json()["items"]) == 1
    r = await client.post(
        f"/v1/safeguarding/concerns/{c['id']}/triage",
        json={"decision": "open", "risk": "high"},
        headers=k(dsl),
    )
    assert r.status_code == 200, r.text
    [row] = (await client.get("/v1/safeguarding/cases", headers=dsl)).json()["items"]
    cid = row["id"]
    assert (await client.get("/v1/safeguarding/cases?status=all", headers=dsl)).status_code == 200
    r = await client.get(f"/v1/safeguarding/cases/{cid}", headers=dsl)
    assert r.status_code == 200 and r.json()["can_manage"]

    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/entries",
        json={"kind": "note", "text": "Spoke to the class teacher."},
        headers=k(dsl),
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/update",
        json={"risk": "medium", "note": "Breakfast club arranged"},
        headers=k(dsl),
    )
    assert r.json()["case"]["risk"] == "medium"
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/members", json={"user_id": str(a.head)}, headers=k(dsl)
    )
    assert r.status_code == 200 and len(r.json()["team"]) == 2
    r = await client.delete(f"/v1/safeguarding/cases/{cid}/members/{a.head}", headers=k(dsl))
    assert r.status_code == 200 and len(r.json()["team"]) == 1
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/referrals",
        json={
            "agency": "social_welfare",
            "agency_name": "Abia Social Welfare",
            "sent_on": str(today()),
        },
        headers=k(dsl),
    )
    assert r.status_code == 201, r.text
    ref = r.json()["referrals"][0]["id"]
    r = await client.post(
        f"/v1/safeguarding/referrals/{ref}/outcome",
        json={"outcome": "Family supported", "outcome_on": str(today())},
        headers=k(dsl),
    )
    assert r.json()["referrals"][0]["outcome"] == "Family supported"
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/disclosures",
        json={
            "recipient_kind": "parent",
            "recipient": "Mrs Eze",
            "decision": "release",
            "what": "The plan",
            "reason": "Parent asked; no risk",
        },
        headers=k(dsl),
    )
    assert r.status_code == 201, r.text

    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/break-glass",
        json={"reason": "Ministry inspector asking about this child today."},
        headers=k(head),
    )
    assert r.status_code == 200 and r.json()["case"]["access"] == "break_glass"
    glass = (await client.get(f"/v1/safeguarding/cases/{cid}", headers=dsl2)).json()["break_glass"]
    r = await client.post(
        f"/v1/safeguarding/break-glass/{glass[0]['id']}/review",
        json={"note": "Confirmed with the head."},
        headers=k(dsl2),
    )
    assert r.json()["break_glass"][0]["review_note"] == "Confirmed with the head."

    # Transfer, then hand over.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await lrn.request_transfer(s, a.enrolment.id, a.umu.id, reason="Family moved")
    async with sm() as s, s.begin(), as_(a, a.head, a.umu_scope):
        p4 = await acad.create_class(s, a.umu.id, acad.ClassIn(a.s1.id, "P4", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu_scope):
        [t] = await lrn.transfers(s, a.umu.id)
        await lrn.decide_transfer(s, t.id, accept=True, class_id=p4.id)
    r = await client.post(f"/v1/safeguarding/cases/{cid}/handover", headers=k(dsl))
    assert r.status_code == 200, r.text
    hid = r.json()["handovers"][0]["id"]
    r = await client.post(f"/v1/safeguarding/handovers/{hid}/withdraw", headers=k(dsl))
    assert r.json()["handovers"][0]["status"] == "withdrawn"
    r = await client.post(f"/v1/safeguarding/cases/{cid}/handover", headers=k(dsl))
    assert (await client.get("/v1/safeguarding/handovers", headers=tch)).status_code == 403
    [w] = (await client.get("/v1/safeguarding/handovers", headers=umu)).json()["items"]
    r = await client.post(f"/v1/safeguarding/handovers/{w['id']}/accept", headers=k(umu))
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/legal-hold",
        json={"hold": True, "reason": "Court case"},
        headers=k(umu),
    )
    assert r.json()["legal_hold"] is True
    r = await client.post(
        f"/v1/safeguarding/cases/{cid}/close",
        json={"reason": "Settled at the new school"},
        headers=k(umu),
    )
    assert r.json()["case"]["status"] == "closed" and r.json()["retain_until"] == "2042-03-01"
    assert (await client.get(f"/v1/safeguarding/cases/{cid}", headers=dsl)).status_code == 403


async def test_a_system_context_reaches_no_case(sm, world):
    a = await _school(sm, world)
    await _open_case(sm, a)
    async with sm() as s, s.begin(), as_(a, scope=a.school):  # no user: a background job
        assert await sg.cases(s) == []
        with pytest.raises(NotFound, match="institution"):
            await sg._institution(s, uuid.uuid4())


def test_the_safeguarding_key():
    import base64

    with pytest.raises(RuntimeError, match="SAFEGUARDING_KEK"):
        build_safeguarding_cipher(env="production", kek_b64=None)
    key = build_safeguarding_cipher(env="production", kek_b64=base64.b64encode(b"k" * 32).decode())
    t, r = uuid.uuid4(), uuid.uuid4()
    sealed = key.encrypt("x", tenant_id=t, table="sg.case_entry", column="body", row_id=r)
    assert key.decrypt(sealed, tenant_id=t, table="sg.case_entry", column="body", row_id=r) == "x"
    with pytest.raises(Exception):  # the main test key cannot open it
        KEY.decrypt(sealed, tenant_id=t, table="sg.case_entry", column="body", row_id=r)
