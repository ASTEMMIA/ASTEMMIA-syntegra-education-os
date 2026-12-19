"""More than one administrator per provider (ADR-054): invited by an administrator, joined by
confirming the invitation, signed in like the founding account, removed by another
administrator; every step audited."""

import re
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from syntegra.core.clock import utcnow
from syntegra.institutions import events
from syntegra.institutions import providers as prov
from syntegra.institutions.models import ProviderAdministrator
from syntegra.platform.models import AuditEvent, OutboxEvent
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_providers_portal import (
    SIGN_UP,
    _emails,
    open_account,
    portal_headers,
)
from tests.integration.test_tertiary_register import _abia

RAW = {PLATFORM_BYPASS: True}
COLLEAGUE = "ngozi.admin@example.ng"


def _k() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def _invitation(sm, to: str) -> str:
    mail = await _emails(sm, to, prov.ADMIN_PURPOSE)
    return re.search(r"code=([\w-]+)", mail[-1].body).group(1)


async def test_a_provider_has_several_administrators(client, sm, world):
    await _abia(sm, world)
    await open_account(client, sm)
    founder = await portal_headers(client, sm)
    url = "/v1/provider/administrators"
    r = await client.get(url, headers=founder)
    assert [(x["status"], x["is_you"]) for x in r.json()["items"]] == [("founding", True)]
    for body, status in (
        ({"name": "Me Again", "email": SIGN_UP["email"]}, 409),
        ({"name": "Ab", "email": COLLEAGUE}, 422),
        ({"name": "Ngozi Admin", "email": "not-an-email"}, 422),
    ):
        assert (await client.post(url, json=body, headers=founder | _k())).status_code == status
    body = {"name": "Ngozi Admin", "email": COLLEAGUE.upper()}
    h = founder | _k()
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 201, r.text
    invited = r.json()
    assert invited["status"] == "invited" and invited["email"] == COLLEAGUE
    assert (await client.post(url, json=body, headers=h)).json() == invited  # replayed
    again = await client.post(url, json=body, headers=founder | _k())
    assert again.status_code == 409  # already invited
    # A wrong code finds nothing; the right one opens the account, once.
    bad = await client.post("/v1/public/NG-AB/providers/verify", json={"code": "x" * 40})
    assert bad.status_code == 422
    code = await _invitation(sm, COLLEAGUE)
    ok = await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    assert ok.status_code == 200 and ok.json()["verified"] is True
    used = await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    assert used.status_code == 422
    # The colleague signs in like the founder (emailed code, then an authenticator app) and
    # sees the same provider.
    colleague = await portal_headers(client, sm, COLLEAGUE)
    me = await client.get("/v1/provider/me", headers=colleague)
    assert me.status_code == 200
    assert (
        me.json()["provider"]["reference"]
        == (await client.get("/v1/provider/me", headers=founder)).json()["provider"]["reference"]
    )
    rows = (await client.get(url, headers=colleague)).json()["items"]
    assert [(x["status"], x["is_you"]) for x in rows] == [("founding", False), ("active", True)]
    aid = rows[1]["id"]
    remove = f"{url}/{aid}/remove"
    r = await client.post(remove, json={"reason": "Leaving us"}, headers=colleague | _k())
    assert r.status_code == 403  # nobody removes themselves
    assert (
        await client.post(remove, json={"reason": "no"}, headers=founder | _k())
    ).status_code == 422
    nowhere = f"{url}/{uuid.uuid4()}/remove"
    assert (
        await client.post(nowhere, json={"reason": "Leaving us"}, headers=founder | _k())
    ).status_code == 404
    h = founder | _k()
    r = await client.post(remove, json={"reason": "Left the organisation"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "removed"
    assert (
        await client.post(remove, json={"reason": "Left the organisation"}, headers=h)
    ).json() == r.json()
    twice = await client.post(remove, json={"reason": "Again please"}, headers=founder | _k())
    assert twice.status_code == 409
    # Removed: the account stops at once.
    assert (await client.get("/v1/provider/me", headers=colleague)).status_code == 401
    async with sm() as s:
        audited = (
            (
                await s.execute(
                    select(AuditEvent.action).where(
                        AuditEvent.entity_type == "provider_administrator"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audited) >= 3  # invited, joined, removed
        kinds = set(
            (
                await s.execute(
                    select(OutboxEvent.event_type).where(
                        OutboxEvent.event_type.like("INS.PROVIDER_ADMIN_%")
                    )
                )
            ).scalars()
        )
        assert kinds == {
            events.PROVIDER_ADMIN_INVITED,
            events.PROVIDER_ADMIN_JOINED,
            events.PROVIDER_ADMIN_REMOVED,
        }


async def test_invitations_expire_and_the_number_is_limited(client, sm, world, monkeypatch):
    await _abia(sm, world)
    await open_account(client, sm)
    founder = await portal_headers(client, sm)
    url = "/v1/provider/administrators"
    r = await client.post(
        url, json={"name": "Late Comer", "email": "late@example.ng"}, headers=founder | _k()
    )
    code = await _invitation(sm, "late@example.ng")
    async with sm() as s, s.begin():
        await s.execute(
            update(ProviderAdministrator)
            .values(invite_expires_at=utcnow() - timedelta(minutes=1))
            .execution_options(**RAW)
        )
    late = await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    assert late.status_code == 422
    rows = (await client.get(url, headers=founder)).json()["items"]
    assert rows[1]["status"] == "expired"
    # An expired invitation does not count, and can be withdrawn.
    withdraw = await client.post(
        f"{url}/{r.json()['id']}/remove", json={"reason": "Never accepted"}, headers=founder | _k()
    )
    assert withdraw.json()["status"] == "removed"
    monkeypatch.setattr(prov, "MAX_ADMINS", 2)
    ok = await client.post(
        url, json={"name": "One More", "email": "one@example.ng"}, headers=founder | _k()
    )
    assert ok.status_code == 201
    full = await client.post(
        url, json={"name": "Too Many", "email": "two@example.ng"}, headers=founder | _k()
    )
    assert full.status_code == 409 and "at most 2" in full.json()["detail"]
    # An address that already has an account here cannot be invited.
    taken = await client.post(
        url, json={"name": "State Admin", "email": "admin@abia.example"}, headers=founder | _k()
    )
    assert taken.status_code in (409, 422)


async def test_the_rules_behind_the_screens(client, sm, world):
    """Checks the web form cannot reach: a name or address the register refuses, an address
    taken meanwhile, a provider no longer active, a removal without a reason."""
    import pytest

    from syntegra.core.context import RequestContext, use_context
    from syntegra.core.errors import ValidationFailed
    from syntegra.iam import api as iam
    from syntegra.institutions.models import PrivateProvider

    tenant, _bodies = await _abia(sm, world)
    await open_account(client, sm)
    ctx = RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)

    async def provider(s):
        return (await s.execute(select(PrivateProvider))).scalar_one()

    base = "https://apply.example"
    async with sm() as s, s.begin():
        with use_context(ctx):
            p = await provider(s)
            with pytest.raises(ValidationFailed, match="administrator"):
                await prov.invite_administrator(s, p, name="x", email="bad", public_base_url=base)
            u = await iam.create_user(
                s, tenant_id=tenant.id, login="taken@example.ng", display_name="T"
            )
            assert u.id
            # An address with an account answers like any other (ADR-062): only its owner
            # learns, by email, that it cannot be used; the invitation can never be accepted.
            taken = await prov.invite_administrator(
                s, p, name="Taken Person", email="taken@example.ng", public_base_url=base
            )
            assert taken.status == "invited" and taken.email == "taken@example.ng"
            await prov.remove_administrator(s, p, taken.id, "Wrong address")
            first = await prov.invite_administrator(
                s, p, name="First Person", email="first@example.ng", public_base_url=base
            )
            second = await prov.invite_administrator(
                s, p, name="Second Person", email="second@example.ng", public_base_url=base
            )
            with pytest.raises(ValidationFailed, match="say why"):
                await prov.remove_administrator(s, p, first.id, "no")
    one = await _invitation(sm, "first@example.ng")
    two = await _invitation(sm, "second@example.ng")
    async with sm() as s, s.begin():
        with use_context(ctx):
            # The first address is taken by another account before the invitation is accepted.
            await iam.create_user(
                s, tenant_id=tenant.id, login="first@example.ng", display_name="F"
            )
            assert await prov._accept_invitation(s, prov._hash(one)) is False
            # The provider is suspended before the second accepts.
            (await provider(s)).status = "suspended"
            assert await prov._accept_invitation(s, prov._hash(two)) is False
    assert second.status == "invited"
