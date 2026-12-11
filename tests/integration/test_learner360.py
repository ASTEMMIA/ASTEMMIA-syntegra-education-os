"""Learner 360: how the portal finds a student's own record, and the integrated record (ADR-046)."""

from datetime import date

import pytest
from sqlalchemy import update

from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.learners import api as lrn
from syntegra.portal import learner360 as l360
from tests.integration.test_learners import _user
from tests.integration.test_portal import _secondary
from tests.integration.test_staff import as_

FRI = date(2026, 11, 20)


async def _world(sm, world):
    """Nneka (SSS 1 Science) with her own account and her mother's; Obi (JSS 1, no class yet)
    with his own account; a bursar and a teacher at the secondary school."""
    a = await _secondary(sm, world)
    a.sec_scope = a.sec.scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.bursar = await _user(s, a, "bursar@secondary.example", "FINO", a.sec_scope)
        a.head_sec = await _user(s, a, "head@secondary.example", "HEAD", a.sec_scope)
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        a.nneka_acct = await lrn.give_student_account(
            s, a.nneka.learner_id, "nneka@example.org", sign_in_url="x"
        )
        a.obi_acct = await lrn.give_student_account(
            s, a.obi.learner_id, "obi@example.org", sign_in_url="x"
        )
        v = await lrn.get_learner(s, a.nneka.learner_id)
        a.mum_person = v.guardians[0].person_id
        a.mum = await lrn.give_guardian_account(
            s, a.nneka.learner_id, a.mum_person, "nneka.mum@example.org", sign_in_url="x"
        )
    return a


async def test_how_the_portal_finds_a_students_record(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, a.nneka_acct.user_id, a.sec_scope):
        link = await l360.find_my_record(s, a.nneka_acct.user_id)
        assert link.learner_id == a.nneka.learner_id and link.reason is None
        assert [st.label for st in link.steps] == [
            "Signed-in account",
            "Role",
            "The person the account belongs to",
            "The learner record of that person",
            "Enrolled now at",
        ]
        assert link.steps[1].found == "Student"
        assert link.steps[2].found.startswith("linked (person record ending ")
        assert link.steps[3].found.startswith("Nneka Agu, ")
        assert link.steps[4].found.endswith("SSS 1 Science")
    async with sm() as s, s.begin(), as_(a, a.obi_acct.user_id, a.sec_scope):
        link = await l360.find_my_record(s, a.obi_acct.user_id)
        assert link.steps[-1].found.endswith(", JSS 1")  # admitted, not yet in a class
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        link = await l360.find_my_record(s, a.reg_sec)
        assert link.learner_id is None and "only a student account" in link.reason
        assert link.steps[1].found == "REG"
        nobody = await l360.find_my_record(s, None)
        assert nobody.reason == "nobody is signed in"
        # A student account with no person, and one whose person is not a learner.
        lost = await iam.create_user(
            s, tenant_id=a.tenant.id, login="lost@example.org", display_name="Lost"
        )
        await iam.grant_role(s, user_id=lost.id, role_code="STU", scope_node_id=a.sec_scope)
        link = await l360.find_my_record(s, lost.id)
        assert "not linked to a person" in link.reason
        assert link.steps[-1].found is None
        await s.execute(update(AppUser).where(AppUser.id == lost.id).values(person_id=a.mum_person))
        link = await l360.find_my_record(s, lost.id)
        assert "no learner record belongs to that person" in link.reason
        none_role = await iam.create_user(
            s, tenant_id=a.tenant.id, login="none@example.org", display_name="None"
        )
        link = await l360.find_my_record(s, none_role.id)
        assert link.steps[1].found is None and link.learner_id is None


async def test_the_integrated_record(sm, world):
    a = await _world(sm, world)
    nneka = a.nneka.learner_id
    async with sm() as s, s.begin(), as_(a, a.nneka_acct.user_id, a.sec_scope):
        mine = await l360.learner_record(s, nneka, "learner", FRI)
        keys = {x.key: x for x in mine.sections}
        assert set(keys) == {
            "enrolments", "learning", "transcripts", "certificates", "coursework",
            "learning_profile", "entrance", "transfers", "lessons", "behaviour", "send", "fees",
            "safeguarding",
        }  # fmt: skip
        assert keys["fees"].status == "restricted" and "family" in keys["fees"].note
        assert keys["learning"].status == "shown" and keys["transcripts"].status == "empty"
        assert keys["coursework"].status == "empty"
        assert keys["safeguarding"].status == "restricted"
        assert mine.completeness == [] and mine.profile.student_login is None
        assert all(g.phone is None for g in mine.profile.guardians)
        with pytest.raises(ValueError):
            await l360.learner_record(s, nneka, "visitor", FRI)
    async with sm() as s, s.begin(), as_(a, a.mum.user_id, a.sec_scope):
        theirs = await l360.learner_record(s, nneka, "parent", FRI)
        keys = {x.key: x for x in theirs.sections}
        assert keys["fees"].status in ("shown", "empty")
        assert theirs.profile.guardians[0].phone
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        staff = await l360.learner_record(s, nneka, "staff", FRI)
        keys = {x.key: x for x in staff.sections}
        assert keys["send"].status == "restricted" and "reason" in keys["send"].note
        assert keys["fees"].status == "restricted" and "bursary" in keys["fees"].note
        assert staff.profile.student_login == "nneka@example.org"
        assert all(c.ok for c in staff.completeness), staff.completeness
        obi = await l360.learner_record(s, a.obi.learner_id, "staff", FRI)
        missing = [c.label for c in obi.completeness if not c.ok]
        assert missing == [
            "A parent account, so the family sees this record",
            "Enrolled and placed in a class",
        ]
        assert all(c.action for c in obi.completeness if not c.ok)
    async with sm() as s, s.begin(), as_(a, a.bursar, a.sec_scope):
        fees = {x.key: x for x in (await l360.learner_record(s, nneka, "staff", FRI)).sections}
        assert fees["fees"].status in ("shown", "empty")
        assert fees["behaviour"].status == "restricted"  # bursars do not record behaviour
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        head = {x.key: x for x in (await l360.learner_record(s, nneka, "staff", FRI)).sections}
        assert head["behaviour"].status == "shown"
        assert head["activity"].status in ("shown", "empty")
    # A learner who has left: no school, so nothing held at a school is opened.
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        await lrn.end_enrolment(s, a.obi.id, status="withdrawn", reason="Left the state")
        gone = await l360.learner_record(s, a.obi.learner_id, "staff", FRI)
        assert gone.profile.school is None
        assert {x.key: x.status for x in gone.sections}["activity"] == "restricted"
    async with sm() as s, s.begin(), as_(a, a.obi_acct.user_id, a.sec_scope):
        link = await l360.find_my_record(s, a.obi_acct.user_id)
        assert link.learner_id == a.obi.learner_id and link.steps[-1].found is None


async def test_http(client, sm, world):
    a = await _world(sm, world)

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.sec_scope),
        }

    nneka = await login("nneka@example.org")
    r = await client.get("/v1/me/record", headers=nneka)
    body = r.json()
    assert r.status_code == 200 and body["link"]["learner_id"] == str(a.nneka.learner_id), r.text
    assert body["record"]["viewer"] == "learner"
    reg = await login("registrar@secondary.example")
    r = await client.get("/v1/me/record", headers=reg)
    assert r.json()["record"] is None and r.json()["link"]["reason"]
    url = f"/v1/learners/{a.nneka.learner_id}/record"
    assert (await client.get(url, headers=reg)).json()["viewer"] == "staff"
    assert (await client.get(url, headers=nneka)).json()["viewer"] == "learner"
    mum = await login("nneka.mum@example.org")
    assert (await client.get(url, headers=mum)).json()["viewer"] == "parent"
    other = f"/v1/learners/{a.obi.learner_id}/record"
    assert (await client.get(other, headers=nneka)).status_code == 404
    assert (await client.get(other, headers=mum)).status_code == 404
    # The learning profile (ADR-052) follows the same rule.
    profile = f"/v1/learners/{a.nneka.learner_id}/learning-profile"
    r = await client.get(profile, headers=nneka)
    assert r.status_code == 200 and r.json()["viewer"] == "learner"
    assert (await client.get(f"{other[:-7]}/learning-profile", headers=nneka)).status_code == 404
