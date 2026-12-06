"""SEND and inclusion: profiles, plans, reviews, adjustments and handover (CEDA §23.2, ADR-043)."""

import base64
import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.inclusion import api as send
from syntegra.inclusion.models import PlanReview, ProfileAccess, SendProfile, SupportPlan
from syntegra.learners import api as lrn
from syntegra.notifications import api as notifications
from syntegra.platform.crypto import build_send_cipher
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_attendance_exams import TERM_START, _class
from tests.integration.test_learners import _user, pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import CRYPTO, as_

KEY = build_send_cipher(env="test", kek_b64=None)
BYPASS = {PLATFORM_BYPASS: True}
NOW = datetime(2026, 11, 23, 9, 0)
DAY = NOW.date()
BACKGROUND = "Assessed by the State educational psychologist in Year 2; reads two years behind."
OUTCOMES = ["Reads a Primary 2 book aloud with support", "Copies the board with fewer errors"]


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(send, "utcnow", lambda: NOW)
    monkeypatch.setattr(send, "today", lambda: DAY)


async def _school(sm, world):
    """Primary 4A at Aba (Ada is class teacher; Chidi, Amaka and Tobe), the head, a SENCO, a DSL,
    a pastoral lead, a SENCO and a teacher at Umuahia, and Chidi's mother with an account."""
    a = await _class(sm, world)
    a.chidi, a.amaka, a.tobe = a.kids
    a.umu_scope = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.senco = await _user(s, a, "senco@central.example", "SENCO", a.school)
        a.dsl = await _user(s, a, "dsl@central.example", "DSL", a.school)
        a.past = await _user(s, a, "pastoral@central.example", "PAST", a.school)
        a.senco_umu = await _user(s, a, "senco@township.example", "SENCO", a.umu_scope)
        a.tch_umu = await _user(s, a, "teacher@township.example", "TCH", a.umu_scope)
    a.mother = await _mother_account(sm, a, a.chidi, "ngozi@example.org")
    return a


async def _open(sm, a, learner=None, **kw):
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        return await send.open_profile(
            s,
            KEY,
            learner or a.chidi,
            primary_need=kw.pop("primary_need", "specific_learning"),
            stage=kw.pop("stage", "school_support"),
            **kw,
        )


async def _approved_plan(sm, a, profile_id):
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        v = await send.write_plan(
            s, KEY, profile_id, kind="iep", outcomes=OUTCOMES, provision="Daily reading, 20 minutes"
        )
        v = await send.submit_plan(s, KEY, v.plans[0].id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        return await send.decide_plan(s, KEY, v.plans[0].id, approve=True)


async def _inbox(sm, a, user, scope=None):
    async with sm() as s, s.begin(), as_(a, user, scope or a.school):
        return [n.title for n in (await notifications.my_notifications(s))["items"]]


async def test_profiles_and_who_reads_them(sm, world, clock):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        for kw, err in (
            ({"primary_need": "naughty"}, "the primary need is one of"),
            ({"other_needs": ["x"]}, "each other need"),
            ({"stage": "ehcp"}, "the stage is one of"),
            ({"identified_on": DAY + timedelta(days=1)}, "future"),
            ({"background": "x" * 4001}, "background"),
        ):
            args = {"primary_need": "autism", "stage": "monitoring"} | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.open_profile(s, KEY, a.chidi, **args)
        with pytest.raises(NotFound, match="not enrolled"):
            await send.open_profile(s, KEY, uuid.uuid4(), primary_need="autism", stage="monitoring")
    for user in (a.ada, a.head):
        async with sm() as s, s.begin(), as_(a, user, a.school):
            with pytest.raises(Forbidden, match="SEND coordinator"):
                await send.open_profile(s, KEY, a.chidi, primary_need="autism", stage="monitoring")

    v = await _open(
        sm,
        a,
        other_needs=["speech_language", "specific_learning", "speech_language"],
        background=f"  {BACKGROUND}  ",
        identified_on=date(2025, 3, 1),
    )
    assert (v.learner_name, v.class_name, v.school) == (
        "Chidi Eze",
        "Primary 4A",
        "TEST Central School Aba",
    )
    assert (v.primary_need, v.other_needs, v.stage, v.status) == (
        "specific_learning",
        ["speech_language"],
        "school_support",
        "open",
    )
    assert v.background == BACKGROUND and v.access == "manage" and not v.can_hand_over
    assert v.opened_by == "senco@central.example"
    with pytest.raises(Conflict, match="already has an open"):
        await _open(sm, a)
    # The background is stored encrypted, under the SEND key.
    async with sm() as s, s.begin():
        row = (
            await s.execute(
                select(SendProfile).where(SendProfile.id == v.id).execution_options(**BYPASS)
            )
        ).scalar_one()
        assert BACKGROUND.encode() not in row.background_enc

    # The head and the DSL say why; teachers, parents and other schools find nothing.
    for user in (a.head, a.dsl):
        async with sm() as s, s.begin(), as_(a, user, a.school):
            with pytest.raises(Forbidden, match="say why"):
                await send.get_profile(s, KEY, v.id)
            with pytest.raises(ValidationFailed, match="10 to 500"):
                await send.get_profile(s, KEY, v.id, purpose="checking")
            seen = await send.get_profile(
                s, KEY, v.id, purpose="Preparing the meeting with Chidi's mother"
            )
            assert seen.access == "purpose" and seen.background == BACKGROUND
            assert seen.access_log == [] and not seen.can_hand_over
    for user, scope in ((a.ada, a.school), (a.mother, a.school), (a.tch_umu, a.umu_scope)):
        async with sm() as s, s.begin(), as_(a, user, scope):
            with pytest.raises(NotFound):
                await send.get_profile(s, KEY, v.id, purpose="Just looking at the record here")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        with pytest.raises(NotFound):
            await send.get_profile(s, KEY, uuid.uuid4())
        seen = await send.get_profile(s, KEY, v.id)
        log = [(e.who, e.mode, e.purpose) for e in seen.access_log]
        assert log[0] == ("senco@central.example", "senco", None)
        assert (
            "head@central.example",
            "purpose",
            "Preparing the meeting with Chidi's mother",
        ) in log
        assert (
            "dsl@central.example",
            "purpose",
            "Preparing the meeting with Chidi's mother",
        ) in log
        assert len(log) == 4  # opened, the head, the DSL, and this reading

        # Changes by the SENCO only.
        u = await send.update_profile(
            s,
            KEY,
            v.id,
            primary_need="speech_language",
            other_needs=["learning"],
            stage="statutory_plan",
        )
        assert (u.primary_need, u.other_needs, u.stage) == (
            "speech_language",
            ["learning"],
            "statutory_plan",
        )
        u = await send.update_profile(s, KEY, v.id, background="")
        assert u.background is None and u.primary_need == "speech_language"
        u = await send.update_profile(s, KEY, v.id, background="Seen again in 2026.")
        assert u.background == "Seen again in 2026."
        reg = await send.register(s)
        assert reg.may_open and reg.handovers == []
        [row] = reg.profiles
        assert (row.learner_name, row.class_name, row.stage, row.plan_status, row.adjustments) == (
            "Chidi Eze",
            "Primary 4A",
            "statutory_plan",
            None,
            0,
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Forbidden, match="SEND coordinator"):
            await send.update_profile(s, KEY, v.id, stage="monitoring")
        reg = await send.register(s)
        assert not reg.may_open and [r.learner_name for r in reg.profiles] == ["Chidi Eze"]
    for user, scope in ((a.ada, a.school), (a.mother, a.school), (a.senco_umu, a.umu_scope)):
        async with sm() as s, s.begin(), as_(a, user, scope):
            assert (await send.register(s)).profiles == []

    # Closing ends what is in place; the profile is kept.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.add_adjustment(
            s, KEY, v.id, category="seating", teacher_text="Seat Chidi near the board."
        )
        with pytest.raises(ValidationFailed, match="reason"):
            await send.close_profile(s, KEY, v.id, reason="no")
        closed = await send.close_profile(s, KEY, v.id, reason="Caught up with his class")
        assert (closed.status, closed.closed_on, closed.closed_reason) == (
            "closed",
            DAY,
            "Caught up with his class",
        )
        assert closed.adjustments[0].ended
        assert closed.adjustments[0].end_reason == "The profile was closed"
        for call in (
            send.close_profile(s, KEY, v.id, reason="Again and again"),
            send.update_profile(s, KEY, v.id, stage="monitoring"),
        ):
            with pytest.raises(Conflict, match="closed"):
                await call
        assert (await send.register(s)).profiles == []
        assert [r.status for r in (await send.register(s, include_closed=True)).profiles] == [
            "closed"
        ]
    # A new profile may be opened once the old one is closed.
    again = await _open(sm, a)
    assert again.id != v.id


async def test_plans_and_reviews(sm, world, clock):
    a = await _school(sm, world)
    v = await _open(sm, a)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        for kw, err in (
            ({"outcomes": []}, "1 to 8 outcomes"),
            ({"outcomes": ["x" * 4] * 9}, "1 to 8 outcomes"),
            ({"outcomes": ["tiny"]}, "each outcome"),
            ({"provision": "short"}, "the provision"),
            ({"kind": "ehcp"}, "the kind of plan"),
            ({"review_due": DAY}, "after the plan starts"),
            ({"review_due": DAY + timedelta(days=400)}, "once a year"),
        ):
            args = {"kind": "iep", "outcomes": OUTCOMES, "provision": "Daily reading support"} | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.write_plan(s, KEY, v.id, **args)
        w = await send.write_plan(
            s,
            KEY,
            v.id,
            kind="iep",
            outcomes=[" Reads aloud with support ", "  "],
            provision="Daily reading support",
        )
        [plan] = w.plans
        assert (plan.version, plan.status, plan.outcomes, plan.review_due) == (
            1,
            "draft",
            ["Reads aloud with support"],
            DAY + timedelta(weeks=12),
        )
        assert plan.can_edit and not plan.can_decide
        with pytest.raises(Conflict, match="in progress"):
            await send.write_plan(
                s, KEY, v.id, kind="iep", outcomes=OUTCOMES, provision="Another plan"
            )
        e = await send.edit_plan(
            s,
            KEY,
            plan.id,
            kind="isp",
            outcomes=OUTCOMES,
            provision="Daily reading, 20 minutes, with the teaching assistant",
            review_due=DAY + timedelta(days=60),
        )
        assert (e.plans[0].kind, e.plans[0].outcomes, e.plans[0].starts_on) == (
            "isp",
            OUTCOMES,
            DAY,
        )
        sub = await send.submit_plan(s, KEY, plan.id, link="/send/approvals/x")
        assert sub.plans[0].status == "submitted" and not sub.plans[0].can_edit
        for call in (
            send.submit_plan(s, KEY, plan.id),
            send.edit_plan(
                s, KEY, plan.id, kind="iep", outcomes=OUTCOMES, provision="Changed after"
            ),
        ):
            with pytest.raises(Conflict, match="submitted"):
                await call
        with pytest.raises(Forbidden, match="only the head"):
            await send.decide_plan(s, KEY, plan.id, approve=True)
        assert await send.plans_to_approve(s) == []
        with pytest.raises(NotFound):
            await send.plan_for_approval(s, KEY, plan.id)
        with pytest.raises(NotFound, match="plan not found"):
            await send.submit_plan(s, KEY, uuid.uuid4())
    assert await _inbox(sm, a, a.head) == ["A support plan to approve"]

    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        [row] = await send.plans_to_approve(s)
        assert (row.learner_name, row.version, row.kind, row.written_by) == (
            "Chidi Eze",
            1,
            "isp",
            "senco@central.example",
        )
        seen = await send.plan_for_approval(s, KEY, plan.id)
        assert seen.plans[0].can_decide and seen.access == "purpose"
        with pytest.raises(ValidationFailed, match="the note"):
            await send.decide_plan(s, KEY, plan.id, approve=False)
        back = await send.decide_plan(
            s, KEY, plan.id, approve=False, note="Add how progress will be measured."
        )
        assert (back.plans[0].status, back.plans[0].decision_note) == (
            "returned",
            "Add how progress will be measured.",
        )
        with pytest.raises(Conflict, match="returned"):
            await send.decide_plan(s, KEY, plan.id, approve=True)
    assert await _inbox(sm, a, a.senco) == ["Support plan returned"]

    # Resent; whoever wrote a plan cannot decide it.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.submit_plan(s, KEY, plan.id)
    async with sm() as s, s.begin():
        await s.execute(
            update(SupportPlan)
            .where(SupportPlan.id == plan.id)
            .values(written_by=a.head)
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert not (await send.plan_for_approval(s, KEY, plan.id)).plans[0].can_decide
        with pytest.raises(Forbidden, match="wrote a plan"):
            await send.decide_plan(s, KEY, plan.id, approve=True)
    async with sm() as s, s.begin():
        await s.execute(
            update(SupportPlan)
            .where(SupportPlan.id == plan.id)
            .values(written_by=a.senco)
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        ok = await send.decide_plan(
            s, KEY, plan.id, approve=True, note="Agreed.", link="/send", family_link="/my-send"
        )
        assert (ok.plans[0].status, ok.plans[0].decided_by) == ("active", "head@central.example")
    assert await _inbox(sm, a, a.mother) == ["Chidi's support plan"]
    assert await _inbox(sm, a, a.senco) == ["Support plan approved", "Support plan returned"]
    async with sm() as s, s.begin():
        stored = (
            await s.execute(
                select(SupportPlan).where(SupportPlan.id == plan.id).execution_options(**BYPASS)
            )
        ).scalar_one()
        assert stored.content_sha256 == send.plan_digest(stored) and stored.parents_told_at == NOW

    # Reviews: against every outcome, never changed; the next review moves on.
    progress = [{"progress": "progressing", "comment": "Reads with help"}, {"progress": "achieved"}]
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        for kw, err in (
            ({"held_on": DAY + timedelta(days=1)}, "between the plan's start"),
            ({"held_on": DAY - timedelta(days=1)}, "between the plan's start"),
            ({"next_review_due": DAY}, "within a year"),
            ({"next_review_due": DAY + timedelta(days=400)}, "within a year"),
            ({"progress": progress[:1]}, "every outcome"),
            ({"progress": [{"progress": "great"}, {"progress": "achieved"}]}, "progress is one of"),
        ):
            args = {
                "held_on": DAY,
                "progress": progress,
                "next_review_due": DAY + timedelta(days=84),
            } | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.record_review(s, KEY, plan.id, **args)
        r = await send.record_review(
            s,
            KEY,
            plan.id,
            held_on=DAY,
            progress=progress,
            next_review_due=DAY + timedelta(days=84),
            parent_views="Happier about school.",
            learner_views="I like the reading club.",
            notes="Mother asked about a hearing test.",
            family_link="/my-send",
        )
        p = r.plans[0]
        assert p.review_due == DAY + timedelta(days=84)
        [rv] = p.reviews
        assert rv.progress == [
            {"outcome": OUTCOMES[0], "progress": "progressing", "comment": "Reads with help"},
            {"outcome": OUTCOMES[1], "progress": "achieved", "comment": None},
        ]
        assert (rv.notes, rv.recorded_by) == (
            "Mother asked about a hearing test.",
            "senco@central.example",
        )
        # A second version replaces the first when approved.
        w = await send.write_plan(
            s,
            KEY,
            v.id,
            kind="statutory",
            outcomes=OUTCOMES,
            provision="Teaching assistant every morning",
        )
        draft = w.plans[0]
        assert (draft.version, draft.status, w.plans[1].status) == (2, "draft", "active")
        with pytest.raises(Conflict, match="only the active plan"):
            await send.record_review(
                s,
                KEY,
                draft.id,
                held_on=DAY,
                progress=progress,
                next_review_due=DAY + timedelta(days=30),
            )
        await send.submit_plan(s, KEY, draft.id)
    assert "Chidi's support plan was reviewed" in await _inbox(sm, a, a.mother)
    async with sm() as s, s.begin():
        review = (await s.execute(select(PlanReview).execution_options(**BYPASS))).scalar_one()
        assert review.content_sha256 == send.review_digest(
            plan.id, DAY, review.progress, "Mother asked about a hearing test."
        )
        assert b"hearing" not in review.notes_enc
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        ok = await send.decide_plan(s, KEY, draft.id, approve=True)
        assert [x.status for x in ok.plans] == ["active", "superseded"]
        # The head reads the reviews' notes too: an approval reading.
        assert ok.plans[1].reviews[0].notes == "Mother asked about a hearing test."
    async with sm() as s, s.begin():
        modes = [
            m
            for (m,) in (
                await s.execute(select(ProfileAccess.mode).execution_options(**BYPASS))
            ).all()
        ]
        assert modes.count("approval") == 5  # two approval reads, three decisions

    # The register shows the active plan and its review date.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        [row] = (await send.register(s)).profiles
        assert (row.plan_status, row.review_due, row.review_overdue) == (
            "active",
            DAY + timedelta(weeks=12),
            False,
        )
    async with sm() as s, s.begin():
        await s.execute(
            update(SupportPlan)
            .where(SupportPlan.id == draft.id)
            .values(review_due=DAY - timedelta(days=1))
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        assert (await send.register(s)).profiles[0].review_overdue
        await send.close_profile(s, KEY, v.id, reason="Left for a special school")
        assert [x.status for x in (await send.get_profile(s, KEY, v.id)).plans] == [
            "ended",
            "superseded",
        ]
        with pytest.raises(Conflict, match="closed"):
            await send.write_plan(
                s, KEY, v.id, kind="iep", outcomes=OUTCOMES, provision="Too late now"
            )


async def test_adjustments_for_teachers_and_parents(sm, world, clock):
    a = await _school(sm, world)
    v = await _open(sm, a)
    tobe = await _open(sm, a, a.tobe, primary_need="hearing", stage="monitoring")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        with pytest.raises(ValidationFailed, match="kind of adjustment"):
            await send.add_adjustment(
                s, KEY, v.id, category="magic", teacher_text="Seat him at the front."
            )
        with pytest.raises(ValidationFailed, match="what to do"):
            await send.add_adjustment(s, KEY, v.id, category="seating", teacher_text="Front")
        with pytest.raises(ValidationFailed, match="on or after"):
            await send.add_adjustment(
                s,
                KEY,
                v.id,
                category="seating",
                teacher_text="Seat Chidi near the board.",
                starts_on=DAY,
                ends_on=DAY - timedelta(days=1),
            )
        w = await send.add_adjustment(
            s,
            KEY,
            v.id,
            category="seating",
            teacher_text="Seat Chidi near the board.",
            link="/adjustments",
        )
        seat = w.adjustments[0]
        assert (seat.category, seat.added_by, seat.ended) == (
            "seating",
            "senco@central.example",
            False,
        )
        await send.add_adjustment(
            s,
            KEY,
            v.id,
            category="time",
            teacher_text="Give ten more minutes for written work.",
            starts_on=DAY + timedelta(days=7),
        )
        await send.add_adjustment(
            s, KEY, tobe.id, category="communication", teacher_text="Face Tobe when you speak."
        )
        for kw, err in (
            ({"kind": "rest"}, "the arrangement"),
            ({"kind": "extra_time"}, "extra time is 5% to 100%"),
            ({"kind": "extra_time", "extra_time_percent": 150}, "extra time is 5% to 100%"),
            ({"kind": "reader", "evidence": "no"}, "the evidence"),
        ):
            args = {"evidence": "Reading age 7; assessed in October."} | kw
            with pytest.raises(ValidationFailed, match=err):
                await send.add_arrangement(s, KEY, v.id, **args)
        w = await send.add_arrangement(
            s,
            KEY,
            v.id,
            kind="extra_time",
            extra_time_percent=25,
            evidence="Reading age 7; assessed in October.",
        )
        w = await send.add_arrangement(
            s,
            KEY,
            v.id,
            kind="reader",
            extra_time_percent=25,
            evidence="Reading age 7; assessed in October.",
        )
        assert [(x.kind, x.extra_time_percent) for x in w.arrangements] == [
            ("extra_time", 25),
            ("reader", None),
        ] or sorted((x.kind, x.extra_time_percent or 0) for x in w.arrangements) == [
            ("extra_time", 25),
            ("reader", 0),
        ]
        with pytest.raises(ValidationFailed, match="the agency"):
            await send.add_involvement(s, KEY, v.id, agency="witch_doctor", professional="Mr A")
        with pytest.raises(ValidationFailed, match="has started"):
            await send.add_involvement(
                s,
                KEY,
                v.id,
                agency="speech_therapist",
                professional="Mrs B",
                started_on=DAY + timedelta(days=1),
            )
        w = await send.add_involvement(
            s,
            KEY,
            v.id,
            agency="speech_therapist",
            professional="Mrs Okafor, Abia Specialist Hospital",
            started_on=date(2026, 9, 1),
            note="Fortnightly sessions",
        )
        [inv] = w.involvement
        assert (inv.agency, inv.professional, inv.note) == (
            "speech_therapist",
            "Mrs Okafor, Abia Specialist Hospital",
            "Fortnightly sessions",
        )
    assert await _inbox(sm, a, a.ada) == [
        "An adjustment for Tobe Nwosu",
        "An adjustment for Chidi Eze",
        "An adjustment for Chidi Eze",
    ]

    # Ada sees what to do for her class; not the needs.
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        staff = await acad.staff_of_person(s, a.t1.person_id)
        [cls] = await send.adjustments_for_me(s, staff)
        assert (cls.class_name, [x.learner_name for x in cls.learners]) == (
            "Primary 4A",
            ["Chidi Eze", "Tobe Nwosu"],
        )
        chidi = cls.learners[0]
        assert [x.teacher_text for x in chidi.adjustments] == [
            "Seat Chidi near the board."
        ]  # not yet
        assert chidi.adjustments[0].added_by is None
        assert all(x.evidence is None for x in chidi.arrangements) and len(chidi.arrangements) == 2
        assert not hasattr(chidi, "primary_need")
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu_scope):
        assert await send.adjustments_for_me(s, []) == []
    # The pastoral lead sees the whole school's.
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        [cls] = await send.adjustments_for_me(s, [])
        assert cls.class_name == "Primary 4A" and len(cls.learners) == 2

    # A learner with no class shows under "No class".
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        nwa = await lrn.register_direct(
            s,
            CRYPTO,
            a.aba.id,
            pupil("Nwa", "Uba", guardian_phone="08031110009"),
            lrn.EnrolIn(a.s1.id, "P4", starts_on=TERM_START),
        )
    nv = await _open(sm, a, nwa.learner_id, primary_need="physical", stage="monitoring")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.add_adjustment(
            s, KEY, nv.id, category="movement", teacher_text="Let Nwa leave two minutes early."
        )
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        got = await send.adjustments_for_me(s, [])
        assert [(c.class_id is None, c.class_name) for c in got] == [
            (False, "Primary 4A"),
            (True, "No class"),
        ]

    # The mother sees Chidi's needs, plan and adjustments; no staff notes or names.
    await _approved_plan(sm, a, v.id)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [fam] = await send.family_send(s, {a.chidi, a.amaka})
        assert (fam.learner_name, fam.primary_need, fam.stage) == (
            "Chidi Eze",
            "specific_learning",
            "school_support",
        )
        assert (
            fam.plan is not None and fam.plan.outcomes == OUTCOMES and fam.plan.status == "active"
        )
        assert [x.teacher_text for x in fam.adjustments] == ["Seat Chidi near the board."]
        assert [(i.agency, i.professional, i.note) for i in fam.involvement] == [
            ("speech_therapist", None, None)
        ]
    async with sm() as s, s.begin():
        assert (
            await s.execute(
                select(ProfileAccess.mode)
                .where(ProfileAccess.mode == "parent")
                .execution_options(**BYPASS)
            )
        ).scalars().all() == ["parent"]

    # Ending things, with reasons.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        with pytest.raises(ValidationFailed, match="reason"):
            await send.end_adjustment(s, KEY, seat.id, reason="no")
        w = await send.end_adjustment(s, KEY, seat.id, reason="Moved to a new seat plan")
        assert next(x for x in w.adjustments if x.id == seat.id).ended
        with pytest.raises(Conflict, match="has ended"):
            await send.end_adjustment(s, KEY, seat.id, reason="Moved to a new seat plan")
        arr = w.arrangements[0]
        w = await send.end_arrangement(s, KEY, arr.id, reason="Reassessed in November")
        assert (
            next(x for x in w.arrangements if x.id == arr.id).end_reason == "Reassessed in November"
        )
        with pytest.raises(Conflict, match="has ended"):
            await send.end_arrangement(s, KEY, arr.id, reason="Reassessed in November")
        with pytest.raises(ValidationFailed, match="between its start"):
            await send.end_involvement(s, KEY, inv.id, ended_on=date(2026, 8, 1))
        w = await send.end_involvement(s, KEY, inv.id)
        assert w.involvement[0].ended_on == DAY
        with pytest.raises(Conflict, match="has ended"):
            await send.end_involvement(s, KEY, inv.id)
        with pytest.raises(NotFound):
            await send.end_adjustment(s, KEY, uuid.uuid4(), reason="Moved to a new seat plan")
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Forbidden, match="SEND coordinator"):
            await send.end_adjustment(s, KEY, seat.id, reason="Moved to a new seat plan")
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [fam] = await send.family_send(s, {a.chidi})
        assert fam.adjustments == [] and fam.involvement == []


async def test_handover_to_the_new_school(sm, world, clock):
    a = await _school(sm, world)
    v = await _open(sm, a)
    await _approved_plan(sm, a, v.id)
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.add_adjustment(
            s, KEY, v.id, category="seating", teacher_text="Seat Chidi near the board."
        )
        with pytest.raises(Conflict, match="not transferred"):
            await send.send_handover(s, KEY, v.id)

    # Chidi moves to Umuahia.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        enrolment = (await lrn.get_learner(s, a.chidi)).current
        await lrn.request_transfer(s, enrolment.id, a.umu.id, reason="Family moved")
    async with sm() as s, s.begin(), as_(a, a.head, a.umu_scope):
        p4 = await acad.create_class(s, a.umu.id, acad.ClassIn(a.s1.id, "P4", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu_scope):
        [t] = await lrn.transfers(s, a.umu.id)
        await lrn.decide_transfer(s, t.id, accept=True, class_id=p4.id)

    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        assert (await send.get_profile(s, KEY, v.id)).can_hand_over
        w = await send.send_handover(s, KEY, v.id, note="Responds well to praise.", link="/send")
        assert w.handover is not None and w.handover.to_school == "TEST Township School Umuahia"
        assert not w.can_hand_over
        with pytest.raises(Conflict, match="already waiting"):
            await send.send_handover(s, KEY, v.id)
        h = w.handover
        w = await send.withdraw_handover(s, KEY, h.id)
        assert w.handover is None
        with pytest.raises(Conflict, match="withdrawn"):
            await send.withdraw_handover(s, KEY, h.id)
        with pytest.raises(NotFound):
            await send.withdraw_handover(s, KEY, uuid.uuid4())
        h = (await send.send_handover(s, KEY, v.id)).handover
        with pytest.raises(Forbidden, match="receiving school"):
            await send.accept_handover(s, KEY, h.id)
    assert await _inbox(sm, a, a.senco_umu, a.umu_scope) == ["A SEND profile to accept"] * 2

    async with sm() as s, s.begin(), as_(a, a.senco_umu, a.umu_scope):
        reg = await send.register(s)
        assert reg.profiles == [] and [x.learner_name for x in reg.handovers] == ["Chidi Eze"]
        got = await send.accept_handover(s, KEY, h.id)
        assert (got.school, got.class_name, got.plans[0].status) == (
            "TEST Township School Umuahia",
            "Primary 4A",
            "active",
        )
        assert [x.teacher_text for x in got.adjustments] == ["Seat Chidi near the board."]
        assert any(e.mode == "handover" for e in got.access_log)
        with pytest.raises(Conflict, match="accepted"):
            await send.accept_handover(s, KEY, h.id)
        assert [r.learner_name for r in (await send.register(s)).profiles] == ["Chidi Eze"]
        assert (await send.register(s)).handovers == []
    # The sending school has lost it.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        assert (await send.register(s, include_closed=True)).profiles == []
        with pytest.raises(NotFound):
            await send.get_profile(s, KEY, v.id)


async def test_summary_suppresses_small_numbers(sm, world, clock):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        empty = await send.summary(s, [])
        assert (
            empty.learners_enrolled,
            empty.learners_with_profile,
            empty.identification_rate,
        ) == (0, 0, None)
    await _approved_plan(sm, a, (await _open(sm, a)).id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        got = await send.summary(s, [a.aba.id])
        assert (got.learners_enrolled, got.learners_with_profile, got.identification_rate) == (
            3,
            None,
            None,
        )
        assert got.by_stage == {"monitoring": 0, "school_support": None, "statutory_plan": 0}
        assert got.by_need == {"specific_learning": None} and got.active_plans is None
    # Five more learners on the register: now the counts are shown.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        extra = [
            (
                await lrn.register_direct(
                    s,
                    CRYPTO,
                    a.aba.id,
                    pupil(f"Kid{i}", "Test", guardian_phone=f"0803222000{i}"),
                    lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id, starts_on=TERM_START),
                )
            ).learner_id
            for i in range(4)
        ]
    for kid in [a.amaka, *extra]:
        p = await _open(sm, a, kid)
        async with sm() as s, s.begin(), as_(a, a.senco, a.school):
            await send.add_adjustment(
                s, KEY, p.id, category="time", teacher_text="Ten more minutes on tests."
            )
            await send.add_arrangement(
                s,
                KEY,
                p.id,
                kind="extra_time",
                extra_time_percent=25,
                evidence="Assessed in October.",
            )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        got = await send.summary(s, [a.aba.id])
        assert (got.learners_enrolled, got.learners_with_profile, got.identification_rate) == (
            7,
            6,
            85.7,
        )
        assert got.by_stage["school_support"] == 6 and got.by_need == {"specific_learning": 6}
        assert (got.adjustments_in_place, got.access_arrangements, got.active_plans) == (5, 5, None)
        assert got.reviews_overdue == 0
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        assert len((await send.register(s)).profiles) == 6


async def test_edges(sm, world, clock):
    a = await _school(sm, world)
    # Ada teaches Primary 4A; with nothing adjusted yet her list is empty, and a teacher from
    # another school passing her staff record sees nothing of Aba's.
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        staff = await acad.staff_of_person(s, a.t1.person_id)
        assert await send.adjustments_for_me(s, staff) == []
    async with sm() as s, s.begin(), as_(a, a.tch_umu, a.umu_scope):
        assert await send.adjustments_for_me(s, staff) == []

    # Amaka has no parent account: approving her plan tells nobody at home.
    amaka = await _open(sm, a, a.amaka)
    done = await _approved_plan(sm, a, amaka.id)
    assert done.plans[0].status == "active"
    async with sm() as s, s.begin():
        plan = (
            await s.execute(
                select(SupportPlan)
                .where(SupportPlan.profile_id == amaka.id)
                .execution_options(**BYPASS)
            )
        ).scalar_one()
        assert plan.parents_told_at is None

    # A plan whose writer's account has gone still gets decided, with nobody to tell.
    tobe = await _open(sm, a, a.tobe, primary_need="hearing")
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        w = await send.write_plan(
            s, KEY, tobe.id, kind="iep", outcomes=OUTCOMES, provision="Hearing aid checked daily"
        )
        await send.submit_plan(s, KEY, w.plans[0].id)
    async with sm() as s, s.begin():
        await s.execute(
            update(SupportPlan)
            .where(SupportPlan.id == w.plans[0].id)
            .values(written_by=None)
            .execution_options(**BYPASS)
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        back = await send.decide_plan(s, KEY, w.plans[0].id, approve=False, note="Needs dates.")
        assert back.plans[0].status == "returned"

    # An arrangement that starts next month is on the profile but not yet in the classroom.
    async with sm() as s, s.begin(), as_(a, a.senco, a.school):
        await send.add_arrangement(
            s,
            KEY,
            amaka.id,
            kind="reader",
            evidence="Reading age 7; assessed in October.",
            starts_on=DAY + timedelta(days=30),
        )
    async with sm() as s, s.begin(), as_(a, a.past, a.school):
        assert await send.adjustments_for_me(s, []) == []

    # The register for a caller with no scope chosen offers no "open a profile".
    ctx = RequestContext(tenant_id=a.tenant.id, scope_node_id=None, user_id=a.senco)
    async with sm() as s, s.begin():
        with use_context(ctx):
            assert not (await send.register(s)).may_open


async def test_a_system_context_reaches_nothing(sm, world):
    a = await _school(sm, world)
    v = await _open(sm, a)
    ctx = RequestContext(tenant_id=a.tenant.id, scope_node_id=a.school, user_id=None)
    async with sm() as s, s.begin():
        with use_context(ctx):
            with pytest.raises(NotFound):
                await send.get_profile(s, KEY, v.id, purpose="An automated job reading it")
            assert (await send.register(s)).profiles == []


def test_the_send_key():
    with pytest.raises(RuntimeError, match="SEND_KEK"):
        build_send_cipher(env="production", kek_b64=None)
    key = build_send_cipher(env="production", kek_b64=base64.b64encode(b"k" * 32).decode())
    blob = key.encrypt("x", tenant_id=uuid.uuid4(), table="t", column="c", row_id=uuid.uuid4())
    assert blob != b"x"


async def test_http(client, sm, world, clock):
    a = await _school(sm, world)
    n = iter(range(200))

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    def k(h):
        return h | {"Idempotency-Key": f"i{next(n)}"}

    senco = await login("senco@central.example", a.school)
    head = await login("head@central.example", a.school)
    ada = await login("ada@central.example", a.school)
    mum = await login("ngozi@example.org")
    senco_umu = await login("senco@township.example", a.umu_scope)

    body = {
        "learner_id": str(a.chidi),
        "primary_need": "specific_learning",
        "other_needs": ["speech_language"],
        "stage": "school_support",
        "background": BACKGROUND,
    }
    r = await client.post("/v1/send/profiles", json=body, headers=k(senco))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert (await client.post("/v1/send/profiles", json=body, headers=k(ada))).status_code == 403
    r = await client.patch(
        f"/v1/send/profiles/{pid}", json={"stage": "statutory_plan"}, headers=k(senco)
    )
    assert r.json()["stage"] == "statutory_plan"
    assert (await client.get(f"/v1/send/profiles/{pid}", headers=head)).status_code == 403
    r = await client.get(
        f"/v1/send/profiles/{pid}", params={"purpose": "Meeting the mother today"}, headers=head
    )
    assert r.status_code == 200 and r.json()["background"] == BACKGROUND
    r = await client.get("/v1/send", headers=senco)
    assert [p["learner_name"] for p in r.json()["profiles"]] == ["Chidi Eze"]

    plan = {"kind": "iep", "outcomes": OUTCOMES, "provision": "Daily reading support"}
    r = await client.post(f"/v1/send/profiles/{pid}/plans", json=plan, headers=k(senco))
    assert r.status_code == 201
    plan_id = r.json()["plans"][0]["id"]
    r = await client.put(f"/v1/send/plans/{plan_id}", json=plan | {"kind": "isp"}, headers=k(senco))
    assert r.json()["plans"][0]["kind"] == "isp"
    r = await client.post(f"/v1/send/plans/{plan_id}/submit", headers=k(senco))
    assert r.json()["plans"][0]["status"] == "submitted"
    [row] = (await client.get("/v1/send/approvals", headers=head)).json()["items"]
    assert row["plan_id"] == plan_id
    r = await client.get(f"/v1/send/plans/{plan_id}/approval", headers=head)
    assert r.json()["plans"][0]["can_decide"] is True
    r = await client.post(
        f"/v1/send/plans/{plan_id}/decide", json={"approve": True}, headers=k(head)
    )
    assert r.json()["plans"][0]["status"] == "active"
    review = {
        "held_on": DAY.isoformat(),
        "progress": [{"progress": "progressing"}, {"progress": "achieved", "comment": "Well done"}],
        "next_review_due": (DAY + timedelta(days=84)).isoformat(),
        "parent_views": "Pleased",
    }
    r = await client.post(f"/v1/send/plans/{plan_id}/reviews", json=review, headers=k(senco))
    assert r.status_code == 201 and len(r.json()["plans"][0]["reviews"]) == 1

    adj = {"category": "seating", "teacher_text": "Seat Chidi near the board."}
    r = await client.post(f"/v1/send/profiles/{pid}/adjustments", json=adj, headers=k(senco))
    assert r.status_code == 201
    adj_id = r.json()["adjustments"][0]["id"]
    arr = {"kind": "extra_time", "extra_time_percent": 25, "evidence": "Assessed in October."}
    r = await client.post(f"/v1/send/profiles/{pid}/arrangements", json=arr, headers=k(senco))
    arr_id = r.json()["arrangements"][0]["id"]
    inv = {"agency": "speech_therapist", "professional": "Mrs Okafor", "started_on": "2026-09-01"}
    r = await client.post(f"/v1/send/profiles/{pid}/involvement", json=inv, headers=k(senco))
    inv_id = r.json()["involvement"][0]["id"]

    [cls] = (await client.get("/v1/send/adjustments", headers=ada)).json()["items"]
    assert cls["learners"][0]["adjustments"][0]["teacher_text"] == "Seat Chidi near the board."
    assert (await client.get("/v1/send/adjustments", headers=mum)).status_code == 403
    [fam] = (await client.get("/v1/my/send", headers=mum)).json()["items"]
    assert fam["plan"]["outcomes"] == OUTCOMES and fam["plan"]["reviews"][0]["notes"] is None
    assert (await client.get("/v1/my/send", headers=ada)).status_code == 403

    r = await client.post(
        f"/v1/send/adjustments/{adj_id}/end", json={"reason": "Not needed now"}, headers=k(senco)
    )
    assert r.json()["adjustments"][0]["ended"] is True
    r = await client.post(
        f"/v1/send/arrangements/{arr_id}/end", json={"reason": "Reassessed"}, headers=k(senco)
    )
    assert r.json()["arrangements"][0]["ended"] is True
    r = await client.post(f"/v1/send/involvement/{inv_id}/end", json={}, headers=k(senco))
    assert r.json()["involvement"][0]["ended_on"] == DAY.isoformat()

    # The dashboard: one child with a profile is fewer than five, so it is not shown.
    r = await client.get("/v1/monitoring/overview", headers=head)
    got = r.json()["send"]
    assert (got["learners_with_profile"], got["identification_rate"]) == (None, None)
    assert got["by_stage"]["statutory_plan"] is None and got["by_stage"]["monitoring"] == 0

    # Handover after a transfer.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        enrolment = (await lrn.get_learner(s, a.chidi)).current
        await lrn.request_transfer(s, enrolment.id, a.umu.id, reason="Family moved")
    async with sm() as s, s.begin(), as_(a, a.head, a.umu_scope):
        p4 = await acad.create_class(s, a.umu.id, acad.ClassIn(a.s1.id, "P4", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu_scope):
        [t] = await lrn.transfers(s, a.umu.id)
        await lrn.decide_transfer(s, t.id, accept=True, class_id=p4.id)
    r = await client.post(
        f"/v1/send/profiles/{pid}/handover", json={"note": "Kind boy"}, headers=k(senco)
    )
    hid = r.json()["handover"]["id"]
    r = await client.post(f"/v1/send/handovers/{hid}/withdraw", headers=k(senco))
    assert r.json()["handover"] is None
    r = await client.post(f"/v1/send/profiles/{pid}/handover", json={}, headers=k(senco))
    hid = r.json()["handover"]["id"]
    r = await client.post(f"/v1/send/handovers/{hid}/accept", headers=k(senco_umu))
    assert r.json()["school"] == "TEST Township School Umuahia"
    r = await client.post(
        f"/v1/send/profiles/{pid}/close", json={"reason": "Caught up now"}, headers=k(senco_umu)
    )
    assert r.json()["status"] == "closed"
