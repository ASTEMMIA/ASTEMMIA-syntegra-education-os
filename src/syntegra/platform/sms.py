"""Text messages (ADR-034): queue in the caller's transaction, deliver afterwards.

* ``TermiiSmsSender`` sends through Termii's SMS API from a sender ID registered with the NCC. The
  key comes from Secrets Manager.
* ``DevSmsSender`` keeps messages in memory (dev/test). Staging and production refuse to start
  with it; ``none`` turns SMS off, and in-app, push and email carry on (CEDA §15.3).

Failures are handled as for email (ADR-017): a permanent failure is not retried, pacing stops the
batch, anything else is retried with backoff.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx
import phonenumbers
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.platform.email import MAX_ATTEMPTS, PermanentSendError, ThrottledError, backoff
from syntegra.platform.models import OutboundSms
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.platform.settings import Settings

log = logging.getLogger(__name__)
SENT_BODY = "[sent]"
GAVE_UP = "[not sent]"


@dataclass(frozen=True, slots=True)
class Sms:
    to: str  # E.164
    text: str
    purpose: str = ""


class SmsSender(Protocol):
    async def send(self, sms: Sms) -> str | None:
        """Deliver one text; return the provider's message id, if it has one."""
        ...


class DevSmsSender:
    def __init__(self) -> None:
        self.sent: list[Sms] = []

    async def send(self, sms: Sms) -> str | None:
        self.sent.append(sms)
        log.info("dev sms to %s (%s)", sms.to[:-4] + "****", sms.purpose)
        return f"dev-{len(self.sent)}"


class TermiiSmsSender:
    def __init__(
        self,
        api_key: str,
        sender_id: str,
        base_url: str = "https://api.ng.termii.com",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._key, self._from, self._base = api_key, sender_id, base_url.rstrip("/")
        self._transport = transport

    async def send(self, sms: Sms) -> str | None:
        body = {
            "to": sms.to.lstrip("+"),
            "from": self._from,
            "sms": sms.text,
            "type": "plain",
            "channel": "dnd",  # transactional route: reaches numbers on the DND register
            "api_key": self._key,
        }
        async with httpx.AsyncClient(timeout=15, transport=self._transport) as client:
            r = await client.post(f"{self._base}/api/sms/send", json=body)
        if r.status_code == 429 or r.status_code in (401, 403):
            raise ThrottledError(f"Termii {r.status_code}")
        if 400 <= r.status_code < 500:
            raise PermanentSendError(f"Termii {r.status_code}: {r.text[:200]}")
        r.raise_for_status()
        mid = r.json().get("message_id")
        return str(mid) if mid else None


def build_sms_sender(settings: Settings) -> SmsSender | None:
    """The configured sender, or None when SMS is turned off."""
    if settings.sms_provider == "none":
        return None
    if settings.sms_provider == "termii":
        if settings.termii_api_key is None or not settings.sms_sender_id:
            raise RuntimeError("SYNTEGRA_TERMII_API_KEY and SYNTEGRA_SMS_SENDER_ID are required")
        return TermiiSmsSender(
            settings.termii_api_key.get_secret_value(),
            settings.sms_sender_id,
            settings.termii_base_url,
        )
    if settings.env not in ("dev", "test"):
        raise RuntimeError("a real SMS provider (or none) is required outside dev/test")
    return DevSmsSender()


def normalise_phone(value: str, region: str = "NG") -> str | None:
    """E.164 for a valid number ("0803 123 4567" → "+2348031234567"), else None."""
    try:
        n = phonenumbers.parse(value, region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(n):
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)


def queue_sms(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    purpose: str,
    to: str,
    text: str,
    ref: str | None = None,
) -> OutboundSms:
    row = OutboundSms(tenant_id=tenant_id, purpose=purpose, to_number=to, body=text[:320], ref=ref)
    session.add(row)
    return row


async def dispatch_sms_once(
    sessionmaker: async_sessionmaker[AsyncSession], sender: SmsSender, *, batch: int = 50
) -> int:
    """Send one batch of due texts; returns how many were sent."""
    now = utcnow()
    async with sessionmaker() as session, session.begin():
        stmt = (
            select(OutboundSms)
            .where(
                OutboundSms.sent_at.is_(None),
                OutboundSms.attempts < MAX_ATTEMPTS,
                OutboundSms.status == "queued",
                or_(OutboundSms.next_attempt_at.is_(None), OutboundSms.next_attempt_at <= now),
            )
            .order_by(OutboundSms.id)
            .limit(batch)
            .execution_options(**{PLATFORM_BYPASS: True})
        )
        if session.get_bind().dialect.name == "mysql":
            stmt = stmt.with_for_update(skip_locked=True)
        rows: Sequence[OutboundSms] = (await session.execute(stmt)).scalars().all()
        sent = 0
        for row in rows:
            try:
                mid = await sender.send(Sms(row.to_number, row.body, row.purpose))
            except ThrottledError as exc:
                row.last_error = str(exc)[:500]
                log.warning("sms sending paused: %s", exc)
                break
            except PermanentSendError as exc:
                row.attempts, row.status, row.body = MAX_ATTEMPTS, "failed", GAVE_UP
                row.last_error = str(exc)[:500]
                continue
            except Exception as exc:
                row.attempts += 1
                row.last_error = repr(exc)[:500]
                if row.attempts >= MAX_ATTEMPTS:
                    row.status, row.body = "failed", GAVE_UP
                else:
                    row.next_attempt_at = utcnow() + backoff(row.attempts)
                continue
            row.attempts += 1
            row.sent_at, row.body, row.status = utcnow(), SENT_BODY, "sent"
            row.provider_message_id, row.last_error = mid, None
            sent += 1
        return sent
