"""Baseline security headers and the SQL-echo refusal (ADR-062)."""

import httpx
import pytest

from syntegra.platform.settings import Settings
from syntegra.web.app import create_app
from syntegra.web.headers import SecurityHeaders


async def test_api_answers_carry_the_baseline_headers(client):
    for r in (
        await client.get("/v1/me"),  # refused (no token): refusals carry them too
        await client.get("/healthz"),
    ):
        h = r.headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "no-referrer"
        assert h["x-frame-options"] == "DENY"
        assert h["cross-origin-opener-policy"] == "same-origin"
        assert h["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in h["content-security-policy"]


async def test_a_route_that_sets_its_own_header_keeps_it():
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-security-policy", b"default-src 'self'")],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = SecurityHeaders(app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=wrapped), base_url="http://t"
    ) as c:
        page = await c.get("/app/")
        api = await c.get("/v1/x")
    # The browser app keeps its own policy and its caching; API answers get no-store.
    assert page.headers["content-security-policy"] == "default-src 'self'"
    assert "cache-control" not in page.headers
    assert page.headers["x-frame-options"] == "DENY"
    assert api.headers["content-security-policy"] == "default-src 'self'"
    assert api.headers["cache-control"] == "no-store"


def test_production_refuses_sql_echo():
    with pytest.raises(RuntimeError, match="SQL echo"):
        create_app(Settings(env="prod", dev_auth=False, sql_echo=True))


async def test_non_http_traffic_passes_through_untouched():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    await SecurityHeaders(app)({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]
