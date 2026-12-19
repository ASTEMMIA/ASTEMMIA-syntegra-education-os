"""The providers portal security pass (ADR-062): each test pins one fix."""

import re
import uuid

from tests.integration.test_providers_portal import (
    SCHOOL,
    SIGN_UP,
    _emails,
    open_account,
    portal_headers,
    regulator,
)
from tests.integration.test_tertiary_register import _abia

COLLEAGUE = "ngozi.admin@example.ng"
VERIFY = "/v1/public/NG-AB/providers/verify"


def _k() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def _join(client, sm, founder, email=COLLEAGUE) -> dict[str, str]:
    """Invite a colleague, who confirms and signs in."""
    from syntegra.institutions import providers as prov

    r = await client.post(
        "/v1/provider/administrators",
        json={"name": "Ngozi Admin", "email": email},
        headers=founder | _k(),
    )
    assert r.status_code == 201, r.text
    mail = await _emails(sm, email, prov.ADMIN_PURPOSE)
    code = re.search(r"code=([\w-]+)", mail[-1].body).group(1)
    assert (await client.post(VERIFY, json={"code": code})).status_code == 200
    return await portal_headers(client, sm, email)


async def _approved_school(client, sm, tenant, asubeb, h) -> str:
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _k())).json()[
        "reference"
    ]
    rh = await regulator(client, sm, tenant, asubeb)
    for step in ("under_review", "site_inspection", "approved"):
        r = await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
        assert r.status_code == 200, r.text
    return (await client.get("/v1/provider/schools", headers=h)).json()["items"][0][
        "institution_id"
    ]


async def test_a_removed_administrator_loses_the_school_workspace_at_once(client, sm, world):
    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    founder = await portal_headers(client, sm)
    colleague = await _join(client, sm, founder)
    sid = await _approved_school(client, sm, tenant, bodies["ASUBEB"], founder)
    # The colleague opens the school's workspace: a session of its own, in the school's tenant.
    w = await client.post(f"/v1/provider/schools/{sid}/workspace", headers=colleague | _k())
    assert w.status_code in (200, 201), w.text
    wh = {"Authorization": f"Bearer {w.json()['access_token']}"}
    assert (await client.get("/v1/me", headers=wh)).status_code == 200
    # The founder removes the colleague: the workspace ends with them, access and refresh alike.
    rows = (await client.get("/v1/provider/administrators", headers=founder)).json()["items"]
    aid = next(x["id"] for x in rows if x["email"] == COLLEAGUE)
    r = await client.post(
        f"/v1/provider/administrators/{aid}/remove",
        json={"reason": "Left the organisation"},
        headers=founder | _k(),
    )
    assert r.status_code == 200
    assert (await client.get("/v1/me", headers=wh)).status_code == 401
    refreshed = await client.post(
        "/v1/auth/refresh", json={"refresh_token": w.json()["refresh_token"]}
    )
    assert refreshed.status_code == 401
    # The founder's own workspace is unaffected.
    mine = await client.post(f"/v1/provider/schools/{sid}/workspace", headers=founder | _k())
    fh = {"Authorization": f"Bearer {mine.json()['access_token']}"}
    assert (await client.get("/v1/me", headers=fh)).status_code == 200
    # Signing out of the workspace ends the provider session it was opened from, too.
    assert (await client.post("/v1/auth/logout", headers=fh)).status_code == 204
    assert (await client.get("/v1/provider/me", headers=founder)).status_code == 401
    # And signing out of the provider portal ends any workspace opened from it.
    founder = await portal_headers(client, sm)
    again = await client.post(f"/v1/provider/schools/{sid}/workspace", headers=founder | _k())
    gh = {"Authorization": f"Bearer {again.json()['access_token']}"}
    assert (await client.get("/v1/me", headers=gh)).status_code == 200
    assert (await client.post("/v1/auth/logout", headers=founder)).status_code == 204
    assert (await client.get("/v1/me", headers=gh)).status_code == 401


async def test_invitations_never_say_whether_an_address_has_an_account(client, sm, world):
    from syntegra.institutions import providers as prov

    await _abia(sm, world)
    await open_account(client, sm)
    founder = await portal_headers(client, sm)
    teacher = "teacher@school.example"
    await open_account(client, sm, {**SIGN_UP, "email": teacher, "contact_name": "Ada Obi"})
    url = "/v1/provider/administrators"
    known = await client.post(
        url, json={"name": "Ada Obi", "email": teacher}, headers=founder | _k()
    )
    unknown = await client.post(
        url, json={"name": "Uche Eze", "email": "nobody@school.example"}, headers=founder | _k()
    )
    assert known.status_code == unknown.status_code == 201
    assert set(known.json()) == set(unknown.json())
    assert known.json()["status"] == unknown.json()["status"] == "invited"
    # Only the owner of the taken address hears, and no usable invitation is sent to it.
    assert await _emails(sm, teacher, prov.ADMIN_PURPOSE) == []
    notice = await _emails(sm, teacher, prov.ADMIN_NOTICE_PURPOSE)
    assert len(notice) == 1 and "cannot be used" in notice[0].body
    assert len(await _emails(sm, "nobody@school.example", prov.ADMIN_PURPOSE)) == 1


async def test_invitations_are_capped_per_day_even_when_withdrawn(client, sm, world, monkeypatch):
    from syntegra.institutions import providers as prov

    monkeypatch.setattr(prov, "INVITES_PER_DAY", 3)
    await _abia(sm, world)
    await open_account(client, sm)
    founder = await portal_headers(client, sm)
    url = "/v1/provider/administrators"
    for n in range(3):
        r = await client.post(
            url, json={"name": "Some Person", "email": f"p{n}@x.example"}, headers=founder | _k()
        )
        assert r.status_code == 201
        # Withdrawn at once, so the limit on live administrators never bites.
        gone = await client.post(
            f"{url}/{r.json()['id']}/remove", json={"reason": "Withdrawn"}, headers=founder | _k()
        )
        assert gone.status_code == 200
    r = await client.post(
        url, json={"name": "Some Person", "email": "p9@x.example"}, headers=founder | _k()
    )
    assert r.status_code == 409 and "a day" in r.json()["detail"]


async def test_sign_in_code_checks_lock_the_code_so_guesses_count_one_by_one(client, sm, world):
    from sqlalchemy import event

    from syntegra.iam.models import EmailSignInCode

    await _abia(sm, world)
    await open_account(client, sm)
    seen = []

    def watch(conn, cursor, statement, params, context, executemany):
        if "email_sign_in_code" in statement and statement.lstrip().upper().startswith("SELECT"):
            seen.append(context.compiled.statement._for_update_arg is not None)

    engine = sm.kw["bind"].sync_engine
    await client.post(
        "/v1/auth/provider/email-code", json={"tenant_code": "NG-AB", "email": SIGN_UP["email"]}
    )
    event.listen(engine, "before_cursor_execute", watch)  # the check only
    try:
        r = await client.post(
            "/v1/auth/provider/email-code/verify",
            json={"tenant_code": "NG-AB", "email": SIGN_UP["email"], "code": "000000"},
        )
        assert r.status_code in (401, 422)
    finally:
        event.remove(engine, "before_cursor_execute", watch)
    assert seen and all(seen), seen
    _ = EmailSignInCode
