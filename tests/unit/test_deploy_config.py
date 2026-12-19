"""The test server's settings that guard the rate limits (ADR-054): the API believes
X-Forwarded-For only from containers on the server, never from anyone."""

from pathlib import Path

COMPOSE = Path(__file__).parents[2] / "deploy" / "aws-free-tier" / "server" / "compose.yml"


def test_forwarded_addresses_are_trusted_only_from_the_server():
    text = COMPOSE.read_text()
    assert "forwarded-allow-ips '*'" not in text and 'forwarded-allow-ips "*"' not in text
    assert "FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS:-172.16.0.0/12}" in text
