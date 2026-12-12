"""Copies that leave the repository (ADR-027 §3; ADR-053).

* **Downloads and prints** are logged (``document_access``). A download or print of a
  Confidential, Restricted or Special record is watermarked across every page with the record's
  number, who took it and when (and the purpose, where one was stated). A print is always a PDF
  and carries a QR code with the record's address in the app, which opens it only for those
  permitted to.
* **Share links** let one outside party (an examination body, a court) open one document until
  an expiry date (at most 30 days), for a stated reason. Only the hash of the link's token is
  kept. Creating, opening and revoking a link are written to the disclosure log (CEDA §8.4).
  What the recipient gets is watermarked with who it was shared with and until when. Special
  (safeguarding) records are never shared by link: the DSL discloses them (ADR-041).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam import api as iam
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records import api, events, pages, sheets
from syntegra.records.domain import (
    MAX_SHARE_DAYS,
    WATERMARKED,
    Classification,
    can_share,
    watermark_text,
)
from syntegra.records.models import (
    Disclosure,
    Document,
    DocumentAccess,
    DocumentVersion,
    ShareLink,
)

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}


def record_link(base_url: str, document_id: uuid.UUID) -> str:
    return f"{base_url.rstrip('/')}/app/documents/{document_id}"


async def _who(session: AsyncSession) -> str:
    ctx = current_context()
    names = await iam.user_names(session, ctx.tenant_id, [ctx.user_id] if ctx.user_id else [])
    return names.get(ctx.user_id) or str(ctx.user_id or "system") if ctx.user_id else "system"


def _stamped(data: bytes, mime: str, lines: list[str]) -> bytes:
    if mime == "application/pdf":
        return pages.stamp_pdf(data, lambda size: sheets.overlay(size, lines, None))
    return pages.stamp_image(data, mime, lines)


async def rendition(
    session: AsyncSession,
    store: BlobStore,
    document_id: uuid.UUID,
    *,
    base_url: str,
    version: int | None = None,
    purpose: str | None = None,
    printing: bool = False,
) -> tuple[api.Download, bool]:
    """The copy a person downloads or prints, and whether it was watermarked."""
    got = await api.download(session, store, document_id, version=version, purpose=purpose)
    d = await api._document(session, document_id)
    level = Classification(d.classification)
    lines = (
        watermark_text(await _who(session), utcnow(), d.document_number, purpose)
        if level in WATERMARKED
        else []
    )
    if printing:
        # A print is logged as such (the download above logged the file leaving the store).
        session.add(
            DocumentAccess(
                tenant_id=d.tenant_id,
                scope_node_id=d.scope_node_id,
                document_id=d.id,
                user_id=api._actor(),
                action="print",
                version=version or d.current_version,
                purpose=api._clean(purpose, 255, "the purpose"),
                at=utcnow(),
            )
        )
        await session.flush()
        pdf = pages.stamp_pdf(
            pages.to_pdf(got.content, got.mime),
            lambda size: sheets.overlay(size, lines, record_link(base_url, d.id)),
        )
        name = got.filename.rsplit(".", 1)[0] + "-print.pdf"
        return api.Download(pdf, "application/pdf", name, got.sha256), bool(lines)
    if not lines:
        return got, False
    return (
        api.Download(_stamped(got.content, got.mime, lines), got.mime, got.filename, got.sha256),
        True,
    )


# --------------------------------------------------------------------------- share links


@dataclass(frozen=True, slots=True)
class ShareView:
    id: uuid.UUID
    document_id: uuid.UUID
    version: int
    recipient: str
    reason: str
    expires_at: datetime
    revoked_at: datetime | None
    opened: int
    status: str  # active | expired | revoked
    created_by: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NewShare:
    share: ShareView
    url: str  # shown once: only its hash is kept


@dataclass(frozen=True, slots=True)
class DisclosureView:
    action: str
    recipient: str
    user_id: uuid.UUID | None
    at: datetime


def _status(s: ShareLink, now: datetime) -> str:
    if s.revoked_at:
        return "revoked"
    return "expired" if s.expires_at <= now else "active"


def _share_view(s: ShareLink) -> ShareView:
    return ShareView(
        s.id,
        s.document_id,
        s.version,
        s.recipient,
        s.reason,
        s.expires_at,
        s.revoked_at,
        s.opened,
        _status(s, utcnow()),
        s.created_by,
        s.created_at,
    )


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _log(session: AsyncSession, s: ShareLink, action: str, user: uuid.UUID | None) -> None:
    session.add(
        Disclosure(
            tenant_id=s.tenant_id,
            scope_node_id=s.scope_node_id,
            share_link_id=s.id,
            document_id=s.document_id,
            action=action,
            recipient=s.recipient,
            user_id=user,
            at=utcnow(),
        )
    )


async def _readable_doc(session: AsyncSession, document_id: uuid.UUID) -> Document:
    d = await api._document(session, document_id)
    if Classification(d.classification) not in await api.readable(session):
        raise NotFound("document not found")
    return d


async def create_share(
    session: AsyncSession,
    document_id: uuid.UUID,
    *,
    recipient: str,
    reason: str,
    days: int,
    base_url: str,
    max_days: int = MAX_SHARE_DAYS,
) -> NewShare:
    await api._require(session, "document:share")
    d = await _readable_doc(session, document_id)
    level = Classification(d.classification)
    if not can_share(level):
        raise Forbidden(
            "safeguarding records are not shared by link",
            next_action="Ask the designated safeguarding lead to make the disclosure.",
        )
    who = api._clean(recipient, 200, "the recipient")
    why = api._clean(reason, 255, "the reason")
    if not who or not why:
        raise ValidationFailed("say who the link is for and why it is shared")
    if not 1 <= days <= min(max_days, MAX_SHARE_DAYS):
        raise ValidationFailed(f"a share link lasts 1-{min(max_days, MAX_SHARE_DAYS)} days")
    token = secrets.token_urlsafe(32)
    s = ShareLink(
        tenant_id=d.tenant_id,
        scope_node_id=d.scope_node_id,
        document_id=d.id,
        version=d.current_version,
        token_hash=_hash(token),
        recipient=who,
        reason=why,
        expires_at=utcnow() + timedelta(days=days),
        opened=0,
    )
    session.add(s)
    await session.flush()
    _log(session, s, "created", api._actor())
    session.add(
        DocumentAccess(
            tenant_id=d.tenant_id,
            scope_node_id=d.scope_node_id,
            document_id=d.id,
            user_id=api._actor(),
            action="share",
            version=d.current_version,
            purpose=f"{who}: {why}"[:255],
            at=utcnow(),
        )
    )
    await session.flush()
    api._emit(session, d, "document", events.DOCUMENT_SHARED, document_number=d.document_number)
    return NewShare(_share_view(s), f"{base_url.rstrip('/')}/v1/shared/{token}")


async def shares(
    session: AsyncSession, document_id: uuid.UUID
) -> tuple[list[ShareView], list[DisclosureView]]:
    """A document's share links and its disclosure log."""
    d = await _readable_doc(session, document_id)
    links = (
        await session.execute(
            select(ShareLink).where(ShareLink.document_id == d.id).order_by(ShareLink.created_at)
        )
    ).scalars()
    log = (
        await session.execute(
            select(Disclosure)
            .where(Disclosure.document_id == d.id)
            .order_by(Disclosure.at, Disclosure.id)
        )
    ).scalars()
    return (
        [_share_view(s) for s in links],
        [DisclosureView(x.action, x.recipient, x.user_id, x.at) for x in log],
    )


async def revoke_share(session: AsyncSession, share_id: uuid.UUID) -> ShareView:
    await api._require(session, "document:share")
    s = (
        await session.execute(select(ShareLink).where(ShareLink.id == share_id))
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("share link not found")
    await _readable_doc(session, s.document_id)
    if s.revoked_at:
        raise Conflict("the link is already revoked")
    s.revoked_at, s.revoked_by = utcnow(), api._actor()
    await session.flush()
    _log(session, s, "revoked", api._actor())
    await session.flush()
    return _share_view(s)


async def shared_context(session: AsyncSession, token: str) -> RequestContext:
    """The context an outside party's link is opened in: its tenant and document's scope."""
    s = (
        await session.execute(
            select(ShareLink)
            .where(ShareLink.token_hash == _hash(token))
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("this link is not valid")
    return RequestContext(s.tenant_id, s.scope_node_id, None, system=True)


async def open_shared(session: AsyncSession, store: BlobStore, token: str) -> api.Download:
    """What the recipient of a link receives: the shared version, watermarked for them."""
    s = (
        await session.execute(select(ShareLink).where(ShareLink.token_hash == _hash(token)))
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("this link is not valid")
    status = _status(s, utcnow())
    if status != "active":
        raise NotFound(f"this link has {'been revoked' if status == 'revoked' else 'expired'}")
    d = await api._document(session, s.document_id)
    v = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == d.id, DocumentVersion.version == s.version
            )
        )
    ).scalar_one()
    data = await store.get(v.blob_key)
    if hashlib.sha256(data).hexdigest() != v.sha256:
        raise Conflict("the stored file does not match its checksum; the sender has been told")
    s.opened += 1
    _log(session, s, "opened", None)
    await session.flush()
    lines = [
        f"{d.document_number} - shared with {s.recipient}",
        f"Until {s.expires_at:%Y-%m-%d %H:%M} UTC - {s.reason}"[:110],
    ]
    ext = v.mime.split("/")[1].replace("jpeg", "jpg").replace("tiff", "tif")
    return api.Download(
        _stamped(data, v.mime, lines), v.mime, f"{d.document_number}.{ext}", v.sha256
    )
