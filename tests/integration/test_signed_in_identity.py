"""The header shows whose account is signed in and where they are working (the school's name,
code and address), and the sign-in before this one, so a person notices if someone else has
used their account."""

from tests.integration.test_learners import _setup


async def _login(client, login, scope=None, ip="203.0.113.7"):
    r = await client.post(
        "/v1/auth/dev-login",
        json={"tenant_code": "NG-AB", "login": login},
        headers={"X-Forwarded-For": ip},
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})


async def test_the_header_names_the_account_the_school_and_the_last_sign_in(client, sm, world):
    a = await _setup(sm, world)
    first = await _login(client, "head@central.example", a.school)
    me = (await client.get("/v1/me", headers=first)).json()
    assert me["login"] == "head@central.example"
    assert me["place_name"] == a.aba.name and me["place_code"] == a.aba.government_code
    assert me["place_address"] == a.aba.full_address and "Abia" in me["place_address"]
    assert me["previous_sign_in_at"] is None  # the first sign-in
    second = await _login(client, "head@central.example", a.school)
    me = (await client.get("/v1/me", headers=second)).json()
    assert me["previous_sign_in_at"] and me["previous_sign_in_method"] == "dev"
    # The earlier session still sees its own predecessor, not the later sign-in.
    assert (await client.get("/v1/me", headers=first)).json()["previous_sign_in_at"] is None
    # A State officer works at an office, not a school: its name and no address.
    sta = await _login(client, "dps@abia.example", a.tenant.root_scope_node_id)
    me = (await client.get("/v1/me", headers=sta)).json()
    assert me["login"] == "dps@abia.example" and me["place_address"] is None
    assert me["place_name"] and me["place_code"] is None
