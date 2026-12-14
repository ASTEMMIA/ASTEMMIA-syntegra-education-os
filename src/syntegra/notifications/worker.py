"""The notifications worker (ADR-034), run as ``syntegra notify``: sends broadcasts that are due,
dispatches due notifications (push now; email and SMS into their queues), sends queued texts, and
scans documents (messages and the LMS) held while the malware scanner was down."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.lms import api as lms
from syntegra.messaging import api as msg
from syntegra.messaging import broadcasts
from syntegra.notifications import api as ntf
from syntegra.platform.blobstore import BlobStore, build_blob_store
from syntegra.platform.crypto import build_field_crypto, build_protected_cipher
from syntegra.platform.push import PushSender, build_push_sender
from syntegra.platform.scanning import Scanner, build_scanner
from syntegra.platform.settings import Settings
from syntegra.platform.sms import SmsSender, build_sms_sender, dispatch_sms_once


@dataclass
class Deps:
    keys: msg.Keys
    push: PushSender | None
    sms: SmsSender | None
    scanner: Scanner
    store: BlobStore
    public_base_url: str


def build(settings: Settings) -> Deps:
    crypto = build_field_crypto(
        env=settings.env,
        kek_b64=settings.field_kek_b64.get_secret_value() if settings.field_kek_b64 else None,
        previous_keks_b64=settings.field_previous_keks_b64,
        blind_index_key_b64=(
            settings.blind_index_key_b64.get_secret_value()
            if settings.blind_index_key_b64
            else None
        ),
    )
    protected = build_protected_cipher(
        env=settings.env,
        kek_b64=(
            settings.message_protected_kek_b64.get_secret_value()
            if settings.message_protected_kek_b64
            else None
        ),
    )
    return Deps(
        msg.Keys(institutional=crypto.cipher, protected=protected),
        build_push_sender(settings),
        build_sms_sender(settings),
        build_scanner(settings),
        build_blob_store(settings),
        settings.public_base_url,
    )


async def run_once(sessionmaker: async_sessionmaker[AsyncSession], deps: Deps) -> dict[str, int]:
    out = {"broadcasts": await broadcasts.send_due(sessionmaker, deps.keys)}
    d = await ntf.dispatch_once(
        sessionmaker,
        push=deps.push,
        sms_enabled=deps.sms is not None,
        public_base_url=deps.public_base_url,
    )
    out |= {"sent": d.sent, "skipped": d.skipped, "failed": d.failed}
    out["sms"] = await dispatch_sms_once(sessionmaker, deps.sms) if deps.sms else 0
    out["scanned"] = await msg.scan_pending(sessionmaker, deps.store, deps.scanner)
    out["scanned_lms"] = await lms.scan_pending(sessionmaker, deps.store, deps.scanner)
    # Registration documents held while the scanner was down (ADR-054).
    from syntegra.institutions import providers

    out["scanned_registration"] = await providers.scan_pending_documents(
        sessionmaker, deps.store, deps.scanner
    )
    # Proofs of deposits held while the scanner was down (ADR-055).
    from syntegra.billing import channels

    async with sessionmaker() as session, session.begin():
        out["scanned_deposits"] = await channels.scan_pending_proofs(
            session, deps.store, deps.scanner
        )
    # Videos held while the scanner was down (ADR-056).
    from syntegra.platform import media

    out["scanned_videos"] = await media.scan_pending(sessionmaker, deps.store, deps.scanner)
    # Reissued certificates paid for, issued and sent; stale applications expired (ADR-058).
    from syntegra.certificates import reissue

    done = await reissue.process(sessionmaker, deps.public_base_url)
    out["reissued"], out["reissue_expired"] = done["issued"], done["expired"]
    return out
