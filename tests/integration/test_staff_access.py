"""Staff access and privileges (ADR-057)."""

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from syntegra.core.clock import today
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.hr import api as hr
from syntegra.iam import access
from syntegra.iam import api as iam
from syntegra.iam.models import AccessGrant, AccessRequest, AppUser
from syntegra.notifications.models import Notification
from syntegra.platform.models import OutboundEmail
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import as_

RAW = {PLATFORM_BYPASS: True}


async def _world(sm, world):
    a = await _setup(sm, world)  # head@central (HEAD at the central school), dps (STA), HR
    a.lgea = a.aba.parent_scope_id
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.head_umu = await _user(s, a, "head@township.example", "HEAD", a.umu.scope_node_id)
        a.teacher_user = await _user(s, a, "teacher@central.example", "TCH", a.school)
    return a


async def _roles(s, user_id):
    return sorted((code, g.scope_node_id) for g, code in await access._live_grants(s, user_id))


def test_catalogue():
    cards = {c.code: c for c in access.catalogue()}
    assert cards["NTS"].group == "non_teaching" and cards["NTS"].name == "Non-teaching staff"
    assert cards["EDA"].group == "administration" and cards["EDA"].approval
    assert cards["TCH"].group == "teaching" and not cards["TCH"].approval
    assert {p for p, _label, _cell in cards["NTS"].permissions} == {
        "daybook:use",
        "safeguarding_concern:record",
    }
    assert {"PAR", "STU", "PADM", "PPA"}.isdisjoint(cards)
    assert set(cards) == access.STAFF_ROLES


async def test_accounts_roles_and_approval(sm, world):
    a = await _world(sm, world)
    head, school = a.head, a.school
    async with sm() as s, s.begin(), as_(a, head, school):
        mine = await access.authority(s, school)
        assert mine == set(access.SCHOOL_ROLES) | {"IADM"}
        assert await access.authority(s, a.umu.scope_node_id) == set()  # not their school
        # A teacher's account, with their first role, at once.
        uid, first = await access.create_account(
            s, a.t1.id, " Ada.Okeke@Central.example ", sign_in_url="https://x/app/", role="TCH"
        )
        assert first.grant_id and first.request_id is None
        assert await _roles(s, uid) == [("TCH", school)]
        u = await s.get(AppUser, uid)
        assert u.login == "ada.okeke@central.example" and u.person_id == a.t1.person_id
        assert u.mfa_required
        # The cook: non-teaching staff.
        cook, _ = await access.create_account(
            s, a.cook.id, "cook@central.example", sign_in_url="https://x/app/", role="NTS"
        )
        with pytest.raises(Conflict, match="already has an account"):
            await access.create_account(s, a.t1.id, "other@central.example", sign_in_url="x")
        with pytest.raises(Conflict, match="belongs to another account"):
            await access.create_account(s, a.t2.id, "ada.okeke@central.example", sign_in_url="x")
        with pytest.raises(ValidationFailed, match="not valid"):
            await access.create_account(s, a.t2.id, "not-an-email", sign_in_url="x")
        # Another school's teacher is not theirs to see.
        with pytest.raises(NotFound):
            await access.create_account(s, a.t_umu.id, "e@township.example", sign_in_url="x")
        # Roles beyond their reach.
        for role in ("HEAD", "STA", "EDA", "WRK"):
            with pytest.raises(Forbidden, match="cannot grant"):
                await access.assign(s, uid, role, school, reason="Needed for the work")
        with pytest.raises(ValidationFailed, match="not a staff role"):
            await access.assign(s, uid, "PAR", school, reason="Needed for the work")
        with pytest.raises(Forbidden, match="cannot grant"):
            await access.assign(s, uid, "PAST", a.umu.scope_node_id, reason="Needed there")
        with pytest.raises(NotFound, match="place"):
            await access.assign(s, uid, "PAST", uuid.uuid4(), reason="Needed there")
        with pytest.raises(Conflict, match="already hold"):
            await access.assign(s, uid, "TCH", school, reason="Needed for the work")
        with pytest.raises(ValidationFailed, match="reason"):
            await access.assign(s, uid, "PAST", school, reason="x")
        with pytest.raises(ValidationFailed, match="end date"):
            await access.assign(
                s, uid, "PAST", school, valid_to=today() - timedelta(days=1), reason="Pastoral"
            )
        with pytest.raises(ValidationFailed, match="end date"):
            await access.assign(
                s, uid, "PAST", school, valid_to=today() + timedelta(days=6 * 366), reason="Long"
            )
        done = await access.assign(
            s, uid, "PAST", school, valid_to=today() + timedelta(days=90), reason="Year 4 pastoral"
        )
        assert done.grant_id
        # Nobody changes their own access.
        with pytest.raises(Forbidden, match="your own access"):
            await access.assign(s, head, "TCH", school, reason="Teaching a class")
        own = (await iam.grants_for(s, head))[0].grant_id
        with pytest.raises(Forbidden, match="your own access"):
            await access.revoke(s, own, "Not needed any more")
        with pytest.raises(Forbidden, match="your own access"):
            await access.set_status(s, head, active=False, reason="On leave")
        # An administrator role waits for a second administrator.
        req = await access.assign(s, uid, "IADM", school, reason="Runs the school office")
        assert req.grant_id is None and req.request_id
        with pytest.raises(Conflict, match="already waiting"):
            await access.assign(s, uid, "IADM", school, reason="Runs the school office")
        with pytest.raises(Forbidden, match="second administrator"):
            await access.decide(s, req.request_id, approve=True, note=None)
        [waiting] = await access.requests(s)
        assert waiting.mine and waiting.role == "IADM" and waiting.person == "Ada Okeke"
        listing = {x.name: x for x in await access.staff_access(s)}
        ada = listing["Ada Okeke"]
        assert ada.account_status == "active" and [g.role for g in ada.grants] == ["PAST", "TCH"]
        assert [p.role for p in ada.pending] == ["IADM"] and ada.place == a.aba.name
        assert listing["Uche Nwosu"].user_id is None
        assert [x.name for x in await access.staff_access(s, category="non_teaching")] == [
            "Bola Ade"
        ]
    # The person it is for cannot approve it either; another head cannot see it.
    async with sm() as s, s.begin(), as_(a, a.head_umu, a.umu.scope_node_id):
        assert await access.requests(s) == []
        with pytest.raises(Forbidden, match="cannot grant"):
            await access.decide(s, req.request_id, approve=True, note=None)
        with pytest.raises(Forbidden):
            await access.cancel(s, req.request_id)
    # The State officer (a second administrator) approves it.
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.sta, root):
        [waiting] = await access.requests(s)
        assert not waiting.mine
        with pytest.raises(ValidationFailed, match="why the request is refused"):
            await access.decide(s, req.request_id, approve=False, note=None)
        row = await access.decide(s, req.request_id, approve=True, note="Agreed")
        assert row.status == "approved" and row.decided_by
        assert ("IADM", school) in await _roles(s, uid)
        with pytest.raises(Conflict, match="already approved"):
            await access.decide(s, req.request_id, approve=True, note=None)
        with pytest.raises(NotFound):
            await access.decide(s, uuid.uuid4(), approve=True, note=None)
    async with sm() as s:
        told = (
            await s.execute(
                select(Notification.user_id, Notification.title).execution_options(**RAW)
            )
        ).all()
        mail = (
            (
                await s.execute(
                    select(OutboundEmail.to_address).where(OutboundEmail.purpose == "staff-account")
                )
            )
            .scalars()
            .all()
        )
    assert (a.sta, "Approve access: Institution administrator for Ada Okeke") in told
    assert (uid, "You now have the Institution administrator role") in told
    assert sorted(mail) == ["ada.okeke@central.example", "cook@central.example"]

    # Refused, withdrawn and cancelled requests.
    async with sm() as s, s.begin(), as_(a, head, school):
        r2 = await access.assign(s, cook, "FINO", school, reason="Collects the fees")
        r3 = await access.assign(s, cook, "IADM", school, reason="Covers the office")
        await access.cancel(s, r3.request_id)
        with pytest.raises(Conflict, match="cancelled"):
            await access.cancel(s, r3.request_id)
    async with sm() as s, s.begin(), as_(a, a.sta, root):
        refused = await access.decide(s, r2.request_id, approve=False, note="Use the bursar")
        assert refused.status == "refused"

    # Withdrawing a role and suspending an account.
    async with sm() as s, s.begin(), as_(a, a.head_umu, a.umu.scope_node_id):
        past = next(g for g, c in await access._live_grants(s, uid) if c == "PAST")
        with pytest.raises(Forbidden, match="cannot grant"):
            await access.revoke(s, past.id, "Not their school")
        with pytest.raises(NotFound):
            await access.user_access(s, uid)
        with pytest.raises(Forbidden, match="cannot manage"):
            await access.set_status(s, uid, active=False, reason="Not their school")
    async with sm() as s, s.begin(), as_(a, head, school):
        assert {g.role for g in await access.user_access(s, uid)} == {"TCH", "PAST", "IADM"}
        await access.revoke(s, past.id, "Pastoral year ended")
        with pytest.raises(NotFound):
            await access.revoke(s, past.id, "Again")
        with pytest.raises(ValidationFailed, match="reason"):
            await access.set_status(s, uid, active=False, reason="x")
        assert await access.set_status(s, uid, active=False, reason="Under investigation") == (
            "suspended"
        )
        with pytest.raises(Conflict, match="suspended"):
            await access.assign(s, uid, "PAST", school, reason="Back on pastoral")
        assert await access.set_status(s, uid, active=True, reason="Cleared") == "active"


async def test_who_may_hold_staff_roles(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        parent = await iam.create_user(
            s, tenant_id=a.tenant.id, login="p@x.example", display_name="P"
        )
        await iam.grant_role(s, user_id=parent.id, role_code="PAR", scope_node_id=a.school)
        stranger = await iam.create_user(
            s, tenant_id=a.tenant.id, login="s@x.example", display_name="S"
        )
        other = await iam.create_user(
            s, tenant_id=a.tenant.id, login="o@x.example", display_name="O"
        )
        (await s.get(AppUser, parent.id)).person_id = a.t2.person_id
        other_tenant = await iam.create_user(
            s, tenant_id=world.ng_tenant, login="z@x.example", display_name="Z"
        )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Conflict, match="parent or student"):
            await access.assign(s, parent.id, "TCH", a.school, reason="Teaching a class")
        with pytest.raises(Forbidden, match="parent and student"):
            await access.set_status(s, parent.id, active=False, reason="Not staff")
        with pytest.raises(Conflict, match="serving staff"):
            await access.assign(s, stranger.id, "TCH", a.school, reason="Teaching a class")
        with pytest.raises(NotFound):
            await access.set_status(s, other.id, active=False, reason="Not theirs")
        with pytest.raises(NotFound):
            await access.user_access(s, other.id)
        with pytest.raises(NotFound, match="account"):
            await access.assign(s, other_tenant.id, "TCH", a.school, reason="Teaching a class")
        # A member of staff who has left gets no account.
        await hr.end_employment(s, a.t2.id, exit_date=today(), reason="resignation")
        with pytest.raises(Conflict, match="serving member"):
            await access.create_account(s, a.t2.id, "uche@central.example", sign_in_url="x")


async def test_end_of_employment_withdraws_access(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        uid, _ = await access.create_account(
            s, a.cook.id, "cook@central.example", sign_in_url="x", role="NTS"
        )
        req = await access.assign(s, uid, "FINO", a.school, reason="Collects the fees")
    async with sm() as s, s.begin(), as_(a, a.hro, a.asubeb):
        await hr.end_employment(s, a.cook.id, exit_date=today(), reason="retirement")
    async with sm() as s:
        u = await s.get(AppUser, uid)
        assert u.status == "suspended"
        live = (
            await s.execute(
                select(AccessGrant).where(
                    AccessGrant.user_id == uid, AccessGrant.revoked_at.is_(None)
                )
            )
        ).all()
        assert live == []
        r = await s.get(AccessRequest, req.request_id)
        assert r.status == "cancelled" and "employment ended" in r.decision_note
    # Someone with no account leaves: nothing to close.
    async with sm() as s, s.begin(), as_(a, a.hro, a.asubeb):
        assert await iam.close_access(s, a.tenant.id, uuid.uuid4(), "gone") == 0


async def test_education_administrator(sm, world):
    """An education administrator over an LGEA manages its schools' staff roles, not a head's
    (above their clearance), and not the next LGEA's schools."""
    a = await _world(sm, world)
    root = a.tenant.root_scope_node_id
    # The State gives an education administrator their role, with a second officer.
    async with sm() as s, s.begin(), as_(a, scope=root):
        second = await _user(s, a, "dps2@abia.example", "STA", root)
    async with sm() as s, s.begin(), as_(a, a.sta, root):
        eda_user, req = await access.create_account(
            s, a.t2.id, "uche@asubeb.example", sign_in_url="x", role="EDA", scope_id=a.lgea,
            reason="Education Secretary, Aba North",
        )  # fmt: skip
        assert req.request_id
    async with sm() as s, s.begin(), as_(a, second, root):
        await access.decide(s, req.request_id, approve=True, note=None)
    async with sm() as s, s.begin(), as_(a, eda_user, a.lgea):
        here = await access.authority(s, a.school)
        assert {"TCH", "NTS", "WRK", "EDA"} <= here and not {"HEAD", "IADM", "STA"} & here
        if a.umu.parent_scope_id != a.lgea:
            assert await access.authority(s, a.umu.scope_node_id) == set()
        with pytest.raises(Forbidden, match="cannot grant"):
            await access.assign(s, a.teacher_user, "HEAD", a.school, reason="Acting head")


async def test_http(client, sm, world):
    a = await _world(sm, world)
    n = iter(range(100))
    root = a.tenant.root_scope_node_id

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        assert r.status_code == 200, (name, r.text)
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"a{next(n)}"}

    head = await login("head@central.example", a.school)
    teacher = await login("teacher@central.example", a.school)
    state = await login("dps@abia.example", root)
    assert (await client.get("/v1/access/staff", headers=teacher)).status_code == 403
    assert (await client.get("/v1/access/roles", headers=teacher)).status_code == 403
    r = await client.get("/v1/access/roles", headers=head)
    assert {c["code"] for c in r.json()["items"]} == set(access.STAFF_ROLES)
    r = await client.get(f"/v1/access/grantable?scope_id={a.school}", headers=head)
    assert "TCH" in r.json()["items"] and "HEAD" not in r.json()["items"]
    r = await client.get("/v1/access/staff?category=teaching", headers=head)
    ada = next(x for x in r.json()["items"] if x["name"] == "Ada Okeke")
    assert ada["user_id"] is None
    body = {"email": "ada@central.example", "role": "TCH", "reason": "Class teacher"}
    h = k(head)
    r = await client.post(f"/v1/access/staff/{a.t1.id}/account", json=body, headers=h)
    assert r.status_code == 201, r.text
    uid = r.json()["user_id"]
    assert r.json()["assigned"]["grant_id"]
    again = await client.post(f"/v1/access/staff/{a.t1.id}/account", json=body, headers=h)
    assert again.json()["user_id"] == uid  # a retry, not a second account
    r = await client.post(f"/v1/access/staff/{a.t1.id}/account", json=body, headers=k(teacher))
    assert r.status_code == 403
    # Ada signs in and works.
    ada_h = await login("ada@central.example", a.school)
    assert (await client.get("/v1/me", headers=ada_h)).status_code == 200
    r = await client.post(
        f"/v1/access/users/{uid}/roles",
        json={"role": "PAST", "scope_id": str(a.school), "reason": "Pastoral lead"},
        headers=k(head),
    )
    assert r.status_code == 201 and r.json()["grant_id"]
    r = await client.post(
        f"/v1/access/users/{uid}/roles",
        json={"role": "IADM", "scope_id": str(a.school), "reason": "Runs the office"},
        headers=k(head),
    )
    assert r.status_code == 202 and r.json()["request_id"]
    rid = r.json()["request_id"]
    r = await client.get("/v1/access/requests", headers=head)
    assert [x["mine"] for x in r.json()["items"]] == [True]
    r = await client.post(f"/v1/access/requests/{rid}/decide", json={"approve": True},
                          headers=k(head))  # fmt: skip
    assert r.status_code == 403
    r = await client.post(f"/v1/access/requests/{rid}/decide",
                          json={"approve": True, "note": "Agreed"}, headers=k(state))  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "approved"
    r = await client.get(f"/v1/access/users/{uid}", headers=head)
    roles = {g["role"]: g["id"] for g in r.json()["items"]}
    assert set(roles) == {"TCH", "PAST", "IADM"}
    r = await client.post(f"/v1/access/grants/{roles['PAST']}/revoke",
                          json={"reason": "Pastoral year over"}, headers=k(head))  # fmt: skip
    assert r.status_code == 200
    # Another request, withdrawn by the person who asked.
    r = await client.post(
        f"/v1/access/users/{uid}/roles",
        json={"role": "FINO", "scope_id": str(a.school), "reason": "Fees desk"},
        headers=k(head),
    )
    r = await client.post(f"/v1/access/requests/{r.json()['request_id']}/cancel", headers=k(head))
    assert r.status_code == 200
    # Suspended: Ada's session stops on the next request; restored, she signs in again.
    r = await client.post(f"/v1/access/users/{uid}/suspend",
                          json={"reason": "Under investigation"}, headers=k(head))  # fmt: skip
    assert r.json() == {"status": "suspended"}
    assert (await client.get("/v1/me", headers=ada_h)).status_code == 401
    ada_login = {"tenant_code": "NG-AB", "login": "ada@central.example"}
    r = await client.post("/v1/auth/dev-login", json=ada_login)
    assert r.status_code == 401
    r = await client.post(f"/v1/access/users/{uid}/reactivate",
                          json={"reason": "Cleared"}, headers=k(head))  # fmt: skip
    assert r.json() == {"status": "active"}
    await login("ada@central.example", a.school)


async def test_edges(sm, world):
    from sqlalchemy import update

    from syntegra.core.context import RequestContext, use_context
    from syntegra.hr.models import StaffPost

    a = await _world(sm, world)
    async with sm() as s, s.begin():
        with use_context(RequestContext(a.tenant.id, a.school, None, system=True)):
            assert await access.authority(s, a.school) == set()  # a system job grants nothing
    async with sm() as s, s.begin(), as_(a, a.hro, a.asubeb):
        # HR sees the staff but does not administer access.
        with pytest.raises(Forbidden, match="cannot give accounts"):
            await access.create_account(s, a.t1.id, "ada@central.example", sign_in_url="x")
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        # An account with no role yet.
        uid, first = await access.create_account(s, a.t1.id, "ada@central.example", sign_in_url="x")
        assert first is None and await _roles(s, uid) == []
        assert await access.user_access(s, uid) == []
        # A parent's role is not withdrawn here; a reason is needed.
        parent = await iam.create_user(
            s, tenant_id=a.tenant.id, login="p@x.example", display_name="P"
        )
        pg = await iam.grant_role(s, user_id=parent.id, role_code="PAR", scope_node_id=a.school)
        with pytest.raises(Forbidden, match="not managed here"):
            await access.revoke(s, pg, "Not a parent")
        tg = (await access.assign(s, uid, "TCH", a.school, reason="Class teacher")).grant_id
        with pytest.raises(ValidationFailed, match="reason"):
            await access.revoke(s, tg, "x")
    # Someone with no current post must be given a place.
    async with sm() as s, s.begin():
        await s.execute(
            update(StaffPost)
            .where(StaffPost.staff_id == a.t2.id)
            .values(start_date=date(2000, 1, 1), end_date=date(2001, 1, 1))
            .execution_options(**RAW)
        )
    async with sm() as s, s.begin(), as_(a, a.sta, a.tenant.root_scope_node_id):
        with pytest.raises(ValidationFailed, match="no current post"):
            await access.create_account(s, a.t2.id, "uche@central.example", sign_in_url="x")
