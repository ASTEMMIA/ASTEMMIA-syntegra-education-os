"""Payment gateways (CEDA §25.4, ADR-033).

No card data ever touches Syntegra: the payer is sent to the gateway's hosted page (PCI DSS
SAQ-A) and the gateway reports the result in a signed webhook, which is the only thing that
confirms a payment. Paystack is built; Remita and Flutterwave plug in behind the same port.
The dev gateway (dev/test only) completes payments from a local page.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from syntegra.platform.settings import Settings


@dataclass(frozen=True, slots=True)
class Checkout:
    authorization_url: str
    gateway_ref: str


class PaymentGateway(Protocol):
    channel: str

    async def checkout(
        self, *, reference: str, amount_minor: int, currency: str, email: str, callback_url: str
    ) -> Checkout: ...

    def signature_ok(self, body: bytes, signature: str | None) -> bool: ...


class PaystackGateway:
    """Paystack: initialise a transaction, send the payer to its hosted page; webhooks are
    signed with HMAC-SHA512 of the secret key (header ``x-paystack-signature``)."""

    channel = "paystack"

    def __init__(self, secret_key: str, base_url: str = "https://api.paystack.co") -> None:
        self._secret = secret_key
        self._base = base_url.rstrip("/")

    async def checkout(
        self, *, reference: str, amount_minor: int, currency: str, email: str, callback_url: str
    ) -> Checkout:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                f"{self._base}/transaction/initialize",
                headers={"Authorization": f"Bearer {self._secret}"},
                json={
                    "reference": reference,
                    "amount": amount_minor,  # kobo
                    "currency": currency,
                    "email": email,
                    "callback_url": callback_url,
                },
            )
        r.raise_for_status()
        data = r.json()
        if not data.get("status"):
            raise RuntimeError(f"Paystack refused the transaction: {data.get('message')}")
        return Checkout(data["data"]["authorization_url"], data["data"]["reference"])

    def signature_ok(self, body: bytes, signature: str | None) -> bool:
        from syntegra.billing.domain import paystack_signature_ok

        return paystack_signature_ok(self._secret, body, signature)


class DevGateway:
    """Dev/test only: the 'hosted page' is a page of the app itself (same origin) that completes
    the payment."""

    channel = "paystack"
    SECRET = "dev-paystack-secret"  # noqa: S105 - dev stand-in, refused outside dev/test

    async def checkout(
        self, *, reference: str, amount_minor: int, currency: str, email: str, callback_url: str
    ) -> Checkout:
        return Checkout(f"/app/pay/dev/{reference}", reference)

    def signature_ok(self, body: bytes, signature: str | None) -> bool:
        from syntegra.billing.domain import paystack_signature_ok

        return paystack_signature_ok(self.SECRET, body, signature)


def build_gateway(settings: Settings) -> PaymentGateway:
    if settings.payment_gateway == "paystack":
        if settings.paystack_secret_key is None:
            raise RuntimeError("SYNTEGRA_PAYSTACK_SECRET_KEY is required for Paystack")
        return PaystackGateway(
            settings.paystack_secret_key.get_secret_value(), settings.paystack_base_url
        )
    if settings.env not in ("dev", "test"):
        raise RuntimeError("a real payment gateway is required outside dev/test")
    return DevGateway()
