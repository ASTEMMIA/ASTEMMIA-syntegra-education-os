"""Push notifications to browsers and installed web apps (ADR-034): the Web Push protocol with
message encryption (RFC 8291, aes128gcm) and VAPID (RFC 8292). The browser's push service only
ever sees ciphertext.

* ``WebPushSender`` signs each request with the VAPID key from Secrets Manager.
* ``DevPushSender`` keeps what would have been sent (dev/test).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import time
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from syntegra.platform.email import PermanentSendError, ThrottledError
from syntegra.platform.settings import Settings

RECORD_SIZE = 4096
TTL_SECONDS = 24 * 3600


class SubscriptionGone(Exception):
    """The push service no longer knows this subscription (404/410): forget it."""


@dataclass(frozen=True, slots=True)
class PushTarget:
    endpoint: str
    p256dh: str  # base64url, the browser's P-256 public key
    auth: str  # base64url, 16-byte secret


@dataclass(frozen=True, slots=True)
class PushMessage:
    title: str
    body: str
    link: str | None = None
    urgent: bool = False

    def payload(self) -> bytes:
        return json.dumps(
            {"title": self.title, "body": self.body, "link": self.link, "urgent": self.urgent},
            ensure_ascii=False,
        ).encode()


class PushSender(Protocol):
    public_key: str | None  # the VAPID key browsers subscribe with

    async def send(self, target: PushTarget, message: PushMessage) -> None: ...


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def _raw(public: ec.EllipticCurvePublicKey) -> bytes:
    return public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def encrypt(target: PushTarget, plaintext: bytes, *, salt: bytes | None = None) -> bytes:
    """RFC 8291 §3: one aes128gcm record, keyed by ECDH with the browser's key and its secret."""
    ua_raw = unb64u(target.p256dh)
    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_raw)
    auth = unb64u(target.auth)
    as_private = ec.generate_private_key(ec.SECP256R1())
    as_raw = _raw(as_private.public_key())
    shared = as_private.exchange(ec.ECDH(), ua_public)
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_raw + as_raw, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(plaintext) + 17 + 16 > RECORD_SIZE:
        raise ValueError("push payload too large")
    sealed = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack("!IB", RECORD_SIZE, len(as_raw)) + as_raw
    return header + sealed


def decrypt(body: bytes, ua_private: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """The browser's side of RFC 8291 (used to prove :func:`encrypt` in tests and diagnostics)."""
    salt, (_, idlen) = body[:16], struct.unpack("!IB", body[16:21])
    as_raw = body[21 : 21 + idlen]
    as_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_raw)
    shared = ua_private.exchange(ec.ECDH(), as_public)
    ua_raw = _raw(ua_private.public_key())
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_raw + as_raw, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen :], None)
    return plain.rstrip(b"\x00")[:-1]  # drop padding and the \x02 delimiter


class WebPushSender:
    def __init__(
        self,
        private_key_b64u: str,
        subject: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        value = int.from_bytes(unb64u(private_key_b64u), "big")
        self._key = ec.derive_private_key(value, ec.SECP256R1())
        self.public_key: str | None = b64u(_raw(self._key.public_key()))
        self._subject = subject
        self._transport = transport

    def vapid(self, endpoint: str, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int((now or time.time()) + 12 * 3600),
            "sub": self._subject,
        }
        token = jwt.encode(claims, self._key, algorithm="ES256")
        return f"vapid t={token}, k={self.public_key}"

    async def send(self, target: PushTarget, message: PushMessage) -> None:
        headers = {
            "Authorization": self.vapid(target.endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL_SECONDS),
            "Urgency": "high" if message.urgent else "normal",
        }
        body = encrypt(target, message.payload())
        async with httpx.AsyncClient(timeout=15, transport=self._transport) as client:
            r = await client.post(target.endpoint, content=body, headers=headers)
        if r.status_code in (404, 410):
            raise SubscriptionGone(str(r.status_code))
        if r.status_code == 429:
            raise ThrottledError("push service 429")
        if 400 <= r.status_code < 500:
            raise PermanentSendError(f"push service {r.status_code}")
        r.raise_for_status()


@dataclass
class DevPushSender:
    public_key: str | None = None
    sent: list[tuple[PushTarget, PushMessage]] = field(default_factory=list)

    async def send(self, target: PushTarget, message: PushMessage) -> None:
        self.sent.append((target, message))


def build_push_sender(settings: Settings) -> PushSender | None:
    """The configured sender, or None when push is turned off."""
    if settings.push_provider == "none":
        return None
    if settings.push_provider == "webpush":
        if settings.vapid_private_key is None or not settings.vapid_subject:
            raise RuntimeError("SYNTEGRA_VAPID_PRIVATE_KEY and SYNTEGRA_VAPID_SUBJECT are required")
        return WebPushSender(settings.vapid_private_key.get_secret_value(), settings.vapid_subject)
    if settings.env not in ("dev", "test"):
        raise RuntimeError("a real push sender (or none) is required outside dev/test")
    return DevPushSender()
