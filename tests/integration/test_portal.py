"""Transfer records, accounts that follow the child, and the learner portal (ADR-039)."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.assessment import api as ass
from syntegra.attendance import api as att
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.curriculum import api as cur
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.institutions import api as inst
from syntegra.learners import api as lrn
from syntegra.learners import record
from syntegra.learners.models import LearnerTransferRecord
from syntegra.portal import api as portal
from tests.integration.test_attendance_exams import _class, _score_all, friday, marks  # noqa: F401
from tests.integration.test_curriculum import PLAN, _scheme
from tests.integration.test_learners import TERM1_START, _setup, _user, pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import CRYPTO, as_

FRI, HOLIDAY = date(2026, 11, 20), date(2026, 12, 25)
SECOND_SCHOOLS = """name,lga,levels,government_code,address_line1,town,postcode
TEST Model Secondary School Umuahia,Umuahia North,JSS; SSS,UMN/MS/004,4 Rd,Umuahia,440001
"""


def test_plain_and_digest():
    from dataclasses import dataclass

    @dataclass
    class X:
        n: Decimal
        at: datetime
        ids: tuple[UUID, ...]

    x = X(Decimal("1.50"), datetime(2026, 1, 2, 3, 4), (UUID(int=1),))
    assert record._plain({"x": x, 1: [date(2026, 1, 2)]}) == {
        "x": {
            "n": "1.50",
            "at": "2026-01-02T03:04:00",
            "ids": ["00000000-0000-0000-0000-000000000001"],
        },
        "1": ["2026-01-02"],
    }
    assert record.digest({"b": 1, "a": "é"}) == record.digest({"a": "é", "b": 1})


async def _grants(sm, user, role):
    async with sm() as s:
        return {g.scope_node_id for g in await iam.grants_for(s, user) if g.role_code == role}


async def _published_world(sm, world):
    """Primary 4A at Central School Aba: an approved Mathematics plan, a register, published
    report cards; Chidi's mother has a parent account."""
    a = await _class(sm, world)
    a = await _scheme(sm, a)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        p = await cur.save_plan(s, [a.t1.id], a.mth, a.topics[0].id, PLAN)
        await cur.submit_plan(s, [a.t1.id], p.id)
        await att.take_register(
            s, a.p4a.id, FRI, "am", marks(a.kids, "present", "present", "absent")
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await cur.decide_plan(s, p.id, approve=True)
        offered = [o.id for o in await acad.class_offerings(s, a.p4a.id) if o.kind == "core"]
        await _score_all(s, a, offered, [70, 60, 50])
        for oid in offered:
            await ass.submit(s, oid, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        for oid in offered:
            await ass.approve(s, oid, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await ass.publish_reports(s, a.p4a.id, a.term1.id)
        a.paper = await ass.schedule_paper(
            s, ass.PaperIn(a.mth, a.term1.id, datetime(2026, 12, 7, 9, tzinfo=att.LOCAL), 60)
        )
    a.mother = await _mother_account(sm, a, a.kids[0], "ngozi@example.org")
    return a


async def test_the_record_and_the_accounts_follow_the_learner(sm, world, friday):  # noqa: F811
    a = await _published_world(sm, world)
    chidi, amaka = a.kids[0], a.kids[1]
    umu = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        # What Chidi's mother (and Chidi) see this term: the approved plan, the exam paper.
        lessons = await portal.lessons(s, chidi, FRI)
        assert lessons.term == "First term"
        [note] = lessons.items
        assert (note.subject, note.topic, note.week_no, note.objectives) == (
            "Mathematics",
            "Whole numbers to 10,000",
            2,
            PLAN.objectives,
        )
        assert (await portal.lessons(s, chidi, HOLIDAY)).items == []
        mine = await portal.my_learning(s, chidi, FRI)
        assert mine.class_name == "Primary 4A" and mine.attendance["present"] == 1
        assert [p.subject for p in mine.exam_timetable] == ["Mathematics"]
        assert "Mathematics" in {x.name for x in mine.subjects}
        assert [c.term for c in mine.report_cards] == ["First term"]
        # Chidi's brother joins the same class; the same mother.
        kele = await lrn.register_direct(
            s,
            CRYPTO,
            a.aba.id,
            pupil("Kelechi", "Eze", date(2016, 6, 1), guardian_phone="08031110001"),
            lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id),
        )
        assert (await lrn.get_learner(s, kele.learner_id)).guardians[0].has_account
        e = (await lrn.get_learner(s, chidi)).current.id
        with pytest.raises(ValidationFailed, match="2,000"):
            await lrn.request_transfer(
                s, e, a.umu.id, reason="Family moved", handover_note="x" * 2001
            )
        t = await lrn.request_transfer(
            s,
            e,
            a.umu.id,
            reason="Family moved to Umuahia",
            handover_note="  Reading support twice a week; strong at number work. ",
        )
        assert t.handover_note == "Reading support twice a week; strong at number work."
        amaka_t = await lrn.request_transfer(
            s, (await lrn.get_learner(s, amaka)).current.id, a.umu.id, reason="Moving"
        )
        kele_t = await lrn.request_transfer(s, kele.id, a.umu.id, reason="Moving with Chidi")
        amaka_mum = (await lrn.get_learner(s, amaka)).guardians[0].person_id
    # Amaka's mother is a teacher at Aba, with no parent account: her staff access stays.
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.amaka_mum = await _user(s, a, "amaka.mum@central.example", "TCH", a.school)
        await s.execute(
            update(AppUser).where(AppUser.id == a.amaka_mum).values(person_id=amaka_mum)
        )
    async with sm() as s, s.begin(), as_(a, a.head, umu):
        p4 = await acad.create_class(s, a.umu.id, acad.ClassIn(a.s1.id, "P4", "A"))
    async with sm() as s, s.begin(), as_(a, a.reg_umu, umu):
        with pytest.raises(NotFound, match="not accepted"):
            await record.record_of_transfer(s, t.id)
        await lrn.decide_transfer(s, t.id, accept=True, class_id=p4.id)
        r = await record.record_of_transfer(s, t.id)
        assert r.intact and r.content_sha256 == record.digest(r.content)
        c = r.content
        assert (c["learner"]["name"], c["from_school"]["name"], c["to_school"]["name"]) == (
            "Chidi Eze",
            "TEST Central School Aba",
            "TEST Township School Umuahia",
        )
        assert c["transfer"]["handover_note"].startswith("Reading support")
        assert c["transfer"]["year"] == "Primary 4"
        assert [(x["session"], x["year"], x["status"]) for x in c["enrolments"]] == [
            ("2026/2027", "Primary 4", "active")
        ]
        assert c["attendance"] == [
            {
                "session": "2026/2027",
                "term": "First term",
                "opened": 1,
                "present": 1,
                "late": 0,
                "absent": 0,
                "excused": 0,
                "rate": 1.0,
            }
        ]
        [card] = c["report_cards"]
        assert card["term"] == "First term" and card["content"]["class"]["name"] == "Primary 4A"
        assert c["guardians"] == [
            {
                "name": "Ngozi Eze",
                "relationship": "mother",
                "parental_responsibility": True,
                "court_order": False,
            }
        ]
        assert (c["subjects"], c["external_exams"]) == ([], [])
        assert [x.id for x in await record.records_for(s, chidi)] == [r.id]
    # Chidi's mother now follows him at Umuahia, and keeps Aba while his brother is there.
    assert await _grants(sm, a.mother, "PAR") == {a.school, umu}
    async with sm() as s, s.begin(), as_(a, a.reg_umu, umu):
        await lrn.decide_transfer(s, kele_t.id, accept=True, class_id=p4.id)
        await lrn.decide_transfer(s, amaka_t.id, accept=True, class_id=p4.id)
    assert await _grants(sm, a.mother, "PAR") == {umu}
    assert await _grants(sm, a.amaka_mum, "TCH") == {a.school}
    assert await _grants(sm, a.amaka_mum, "PAR") == set()
    async with sm() as s:
        rows = (await s.execute(select(LearnerTransferRecord.learner_id))).scalars().all()
        assert sorted(rows) == sorted([chidi, amaka, kele.learner_id])


async def _secondary(sm, world):
    """Nneka in SSS 1 Science at the secondary school, with her electives; Obi admitted to JSS 1
    but not yet in a class. A second secondary school at Umuahia."""
    a = await _setup(sm, world)
    sec = a.sec.scope_node_id
    async with sm() as s, s.begin(), as_(a):
        await inst.commit_import(
            s,
            await inst.preview_import(s, SECOND_SCHOOLS, source_name=None),
            managing_body="ASUBEB",
        )
        a.model = next(
            v for v in await inst.list_institutions(s) if v.government_code == "UMN/MS/004"
        )
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.reg_sec = await _user(s, a, "registrar@secondary.example", "REG", sec)
        a.reg_model = await _user(s, a, "registrar@model.example", "REG", a.model.scope_node_id)
    async with sm() as s, s.begin(), as_(a, a.reg_sec, sec):
        a.ss1 = await acad.create_class(s, a.sec.id, acad.ClassIn(a.s1.id, "SSS1", "Science"))
        a.nneka = await lrn.register_direct(
            s,
            CRYPTO,
            a.sec.id,
            pupil("Nneka", "Agu", date(2011, 4, 4), sex="F", guardian_phone="08035550001"),
            lrn.EnrolIn(a.s1.id, "SSS1", class_id=a.ss1.id, starts_on=TERM1_START),
        )
        a.offered = {o.subject.code: o.id for o in await acad.class_offerings(s, a.ss1.id)}
        await lrn.register_subjects(
            s, a.nneka.id, [a.offered[c] for c in ("BIO", "CHE", "PHY", "AGR", "DPR")]
        )
        a.obi = await lrn.register_direct(
            s,
            CRYPTO,
            a.sec.id,
            pupil("Obi", "Nnaji", date(2014, 2, 2), guardian_phone="08035550002"),
            lrn.EnrolIn(a.s1.id, "JSS1", starts_on=TERM1_START),
        )
    return a


async def test_student_accounts_and_the_portal(sm, world):
    a = await _secondary(sm, world)
    sec = a.sec.scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        small = await lrn.register_direct(
            s, CRYPTO, a.aba.id, pupil(), lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id)
        )
        assert not (await lrn.get_learner(s, small.learner_id)).student_account_allowed
        with pytest.raises(ValidationFailed, match="from JSS 1"):
            await lrn.give_student_account(
                s, small.learner_id, "chidi@example.org", sign_in_url="http://t/app/"
            )
    async with sm() as s, s.begin(), as_(a, a.reg_sec, sec):
        with pytest.raises(ValidationFailed, match="not valid"):
            await lrn.give_student_account(
                s, a.nneka.learner_id, "not-an-email", sign_in_url="http://t/app/"
            )
        acct = await lrn.give_student_account(
            s, a.nneka.learner_id, " Nneka@Example.org ", sign_in_url="http://t/app/"
        )
        assert acct.created and acct.login == "nneka@example.org"
        again = await lrn.give_student_account(
            s, a.nneka.learner_id, "nneka@example.org", sign_in_url="http://t/app/"
        )
        assert not again.created and again.user_id == acct.user_id
        with pytest.raises(Conflict, match="another account"):
            await lrn.give_student_account(
                s, a.obi.learner_id, "nneka@example.org", sign_in_url="http://t/app/"
            )
        v = await lrn.get_learner(s, a.nneka.learner_id)
        assert v.student_login == "nneka@example.org" and v.student_account_allowed
        assert await portal.learner_of(s, v.person_id) == a.nneka.learner_id
        assert await portal.learner_of(s, None) is None
        mine = await portal.my_learning(s, a.nneka.learner_id, FRI)
        names = {x.code for x in mine.subjects}
        assert {"BIO", "CHE", "PHY", "AGR", "DPR", "MTH"} <= names
        assert set(a.offered) - names  # the electives she did not choose are not hers
        assert (mine.year, mine.term, mine.exam_timetable) == ("SSS 1", "First term", [])
        obi = await portal.my_learning(s, a.obi.learner_id, FRI)
        assert (obi.class_name, obi.subjects) == ("JSS 1", [])
        assert (await portal.lessons(s, a.obi.learner_id, FRI)).items == []
        gone = await lrn.end_enrolment(s, a.obi.id, status="withdrawn", reason="Left the state")
        assert gone.status == "withdrawn"
        left = await portal.my_learning(s, a.obi.learner_id, FRI)
        assert (left.school, left.term, left.subjects) == (None, None, [])
        assert (await portal.lessons(s, a.obi.learner_id, FRI)).term is None
        with pytest.raises(Conflict, match="not enrolled"):
            await lrn.give_student_account(
                s, a.obi.learner_id, "obi@example.org", sign_in_url="http://t/app/"
            )
        t = await lrn.request_transfer(s, a.nneka.id, a.model.id, reason="Family moved")
    assert await _grants(sm, acct.user_id, "STU") == {sec}
    async with sm() as s, s.begin(), as_(a, a.reg_model, a.model.scope_node_id):
        await lrn.decide_transfer(s, t.id, accept=True, session_id=a.s1.id)
        c = (await record.record_of_transfer(s, t.id)).content
        assert {x["code"] for x in c["subjects"]} >= {"BIO", "DPR"}
        assert c["transfer"]["handover_note"] is None
    assert await _grants(sm, acct.user_id, "STU") == {a.model.scope_node_id}


async def test_http(client, sm, world, friday):  # noqa: F811
    a = await _secondary(sm, world)
    sec = a.sec.scope_node_id
    n = iter(range(100))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h, key=None):
        return h | {"Idempotency-Key": key or f"p{next(n)}"}

    reg = await login("registrar@secondary.example", sec)
    url = f"/v1/learners/{a.nneka.learner_id}/student-account"
    body = {"email": "nneka@example.org"}
    r = await client.post(url, json=body, headers=k(reg, "same"))
    assert r.status_code == 201 and r.json()["created"], r.text
    r = await client.post(url, json=body, headers=k(reg, "same"))
    assert r.status_code == 201  # the same request, replayed
    nneka = await login("nneka@example.org", sec)
    assert (await client.post(url, json=body, headers=k(nneka))).status_code == 403
    r = await client.get("/v1/me/learning", headers=nneka)
    assert r.status_code == 200 and r.json()["name"] == "Nneka Agu", r.text
    assert (await client.get("/v1/me/learning", headers=reg)).status_code == 404
    r = await client.get(f"/v1/learners/{a.nneka.learner_id}/lesson-notes", headers=nneka)
    assert r.status_code == 200 and r.json()["term"] == "First term"
    r = await client.get(f"/v1/learners/{a.obi.learner_id}/lesson-notes", headers=nneka)
    assert r.status_code == 404  # only her own
    r = await client.get(f"/v1/learners/{a.nneka.learner_id}", headers=reg)
    assert r.json()["student_login"] == "nneka@example.org"
    # The transfer, with a handover note; the record is seen by both schools and by Nneka.
    r = await client.post(
        f"/v1/enrolments/{a.nneka.id}/transfer",
        json={
            "to_institution_id": str(a.model.id),
            "reason": "Family moved to Umuahia",
            "handover_note": "Prefect material. Needs a laboratory place.",
        },
        headers=k(reg),
    )
    assert r.status_code == 201 and r.json()["handover_note"].startswith("Prefect"), r.text
    tid = r.json()["id"]
    assert (await client.get(f"/v1/transfers/{tid}/record", headers=reg)).status_code == 404
    model = await login("registrar@model.example", a.model.scope_node_id)
    r = await client.post(
        f"/v1/transfers/{tid}/decision",
        json={"accept": True, "session_id": str(a.s1.id)},
        headers=k(model),
    )
    assert r.status_code == 200, r.text
    for who in (model, reg):
        r = await client.get(f"/v1/transfers/{tid}/record", headers=who)
        assert r.status_code == 200 and r.json()["intact"], r.text
    head = await login("head@central.example", a.school)
    assert (await client.get(f"/v1/transfers/{tid}/record", headers=head)).status_code == 404
    r = await client.get(f"/v1/learners/{a.nneka.learner_id}/transfer-records", headers=head)
    assert r.status_code == 404  # another school's head
    nneka = await login("nneka@example.org", a.model.scope_node_id)
    r = await client.get(f"/v1/transfers/{tid}/record", headers=nneka)
    assert r.json()["content"]["transfer"]["handover_note"].startswith("Prefect")
    r = await client.get(f"/v1/learners/{a.nneka.learner_id}/transfer-records", headers=nneka)
    assert [x["transfer_id"] for x in r.json()["items"]] == [tid]
