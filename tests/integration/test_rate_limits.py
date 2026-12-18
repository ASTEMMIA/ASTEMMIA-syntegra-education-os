"""Per-client rate limits on sign-in, the authenticator check, parents' codes, the providers
portal's writes and the payment webhooks (ADR-054). The limits are lowered here so the test is
quick; each endpoint answers 429 once the caller has used up its minute."""

import uuid

import pytest

from syntegra.web.routers import auth, billing, payments, providers


@pytest.fixture
def low(monkeypatch):
    monkeypatch.setattr(auth, "SIGN_IN_PER_MINUTE", 2)
    monkeypatch.setattr(billing, "WEBHOOK_PER_MINUTE", 2)
    monkeypatch.setattr(payments, "WEBHOOK_PER_MINUTE", 2)
    monkeypatch.setattr(providers, "PER_MINUTE", 1)


async def _codes(client, url, n, **kw):
    return [(await client.post(url, **kw)).status_code for _ in range(n)]


async def test_sign_in_and_codes_are_limited(client, world, low):
    mfa = {"mfa_token": "x" * 40, "code": "123456"}
    for url, body in (
        ("/v1/auth/mfa/verify", mfa),
        ("/v1/auth/mfa/enrolment/confirm", mfa),
        ("/v1/auth/email-code", {"tenant_code": "NG-AB-MOE", "email": "nobody@example.org"}),
        (
            "/v1/auth/email-code/verify",
            {"tenant_code": "NG-AB-MOE", "email": "nobody@example.org", "code": "123456"},
        ),
        ("/v1/auth/sms-code", {"tenant_code": "NG-AB-MOE", "phone": "0803 123 4567"}),
        (
            "/v1/auth/sms-code/verify",
            {"tenant_code": "NG-AB-MOE", "phone": "0803 123 4567", "code": "123456"},
        ),
    ):
        codes = await _codes(client, url, 3, json=body)
        assert 429 not in codes[:2] and codes[2] == 429, (url, codes)


async def test_webhooks_are_limited_before_any_work(client, world, low):
    for url in ("/v1/payments/webhooks/paystack", "/v1/payments/webhooks/paystack/some-key"):
        codes = await _codes(
            client, url, 3, content=b"{}", headers={"x-paystack-signature": "forged"}
        )
        assert codes[:2] != [429, 429] and codes[2] == 429, (url, codes)


async def test_the_portals_writes_are_limited(client, sm, world, low):
    """Signed in: each write counts against the address, whatever it answers first."""
    from tests.integration.test_providers_portal import open_account, portal_headers
    from tests.integration.test_tertiary_register import _abia

    await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = "PSR-2026-999999"
    upload = {
        "data": {"kind": "other"},
        "files": {"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")},
    }
    for url, kw, allowed in (
        (f"/v1/provider/applications/{ref}/fee", {}, 1),
        (f"/v1/provider/schools/{uuid.uuid4()}/workspace", {}, 1),
        (f"/v1/provider/applications/{ref}/documents", upload, 2),  # twice the rate
    ):
        codes = [
            (
                await client.post(url, headers=h | {"Idempotency-Key": str(uuid.uuid4())}, **kw)
            ).status_code
            for _ in range(allowed + 1)
        ]
        assert 429 not in codes[:allowed] and codes[allowed] == 429, (url, codes)
