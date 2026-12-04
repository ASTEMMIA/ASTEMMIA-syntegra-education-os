"""Broadcasts (CEDA §26.1, ADR-034): the Ministry to its schools, a board to its heads, a school
to all its parents. One person writes it, another with ``message:broadcast`` approves it, and it
goes at once or at the time set. Sending opens a one-way announcement conversation holding the
text, so it stays on record, and notifies every recipient; an emergency goes by every channel,
SMS included, through quiet hours."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.institutions.models import Institution
from syntegra.messaging import api as msg
from syntegra.messaging.models import Broadcast
from syntegra.platform.crypto import FieldCipher
from syntegra.platform.session import PLATFORM_BYPASS

AUDIENCES = ("staff", "parents", "everyone")
MAX_AHEAD = timedelta(days=90)


def _seal(cipher: FieldCipher, b: Broadcast, text: str) -> bytes:
    return cipher.encrypt(
        text, tenant_id=b.tenant_id, table="broadcast", column="body", row_id=b.id
    )


def _open(cipher: FieldCipher, b: Broadcast) -> str:
    return cipher.decrypt(
        b.body_enc, tenant_id=b.tenant_id, table="broadcast", column="body", row_id=b.id
    )


@dataclass(frozen=True, slots=True)
class BroadcastView:
    id: uuid.UUID
    audience: str
    title: str
    text: str
    emergency: bool
    institution_id: uuid.UUID | None
    scheduled_at: datetime | None
    status: str
    created_by: str
    created_at: datetime
    decided_by: str | None
    decision_note: str | None
    sent_at: datetime | None
    recipients: int | None
    conversation_id: uuid.UUID | None
    mine: bool


async def _view(session: AsyncSession, keys: msg.Keys, b: Broadcast) -> BroadcastView:
    ctx = current_context()
    names = await msg._names(session, {u for u in (b.created_by, b.decided_by) if u})
    return BroadcastView(
        b.id, b.audience, b.title, _open(keys.institutional, b), b.emergency, b.institution_id,
        b.scheduled_at, b.status, names.get(b.created_by, "—"), b.created_at,
        names.get(b.decided_by) if b.decided_by else None, b.decision_note, b.sent_at,
        b.recipients, b.conversation_id, b.created_by == ctx.user_id,
    )  # fmt: skip


async def create(
    session: AsyncSession,
    keys: msg.Keys,
    *,
    audience: str,
    title: str,
    text: str,
    institution_id: uuid.UUID | None = None,
    scheduled_at: datetime | None = None,
    emergency: bool = False,
) -> BroadcastView:
    ctx = current_context()
    assert ctx.user_id is not None
    if audience not in AUDIENCES:
        raise ValidationFailed("the audience is staff, parents or everyone")
    name, body = " ".join(title.split()), text.strip()
    if not 2 <= len(name) <= 120:
        raise ValidationFailed("give the broadcast a title")
    if not body or len(body) > msg.MAX_TEXT:
        raise ValidationFailed(f"write the message (at most {msg.MAX_TEXT} characters)")
    now = utcnow()
    if scheduled_at is not None:
        if scheduled_at.tzinfo is None:
            raise ValidationFailed("give the time with its time zone")
        scheduled_at = scheduled_at.astimezone(UTC).replace(tzinfo=None)  # stored as UTC
        if scheduled_at <= now:
            scheduled_at = None  # in the past: send as soon as it is approved
        elif scheduled_at - now > MAX_AHEAD:
            raise ValidationFailed("schedule at most 90 days ahead")
    scope = ctx.scope_node_id
    if institution_id:
        inst = (
            await session.execute(select(Institution).where(Institution.id == institution_id))
        ).scalar_one_or_none()
        if inst is None:
            raise NotFound("institution not found")
        scope = inst.scope_node_id
    b = Broadcast(
        tenant_id=ctx.tenant_id, scope_node_id=scope, institution_id=institution_id,
        audience=audience, title=name, body_enc=b"", emergency=emergency,
        scheduled_at=scheduled_at, created_by=ctx.user_id, created_at=now,
    )  # fmt: skip
    session.add(b)
    await session.flush()
    b.body_enc = _seal(keys.institutional, b, body)
    await session.flush()
    return await _view(session, keys, b)


async def _get(session: AsyncSession, broadcast_id: uuid.UUID) -> Broadcast:
    """A broadcast at or beneath my active office."""
    ctx = current_context()
    b = (
        await session.execute(
            select(Broadcast).where(
                Broadcast.id == broadcast_id, Broadcast.tenant_id == ctx.tenant_id
            )
        )
    ).scalar_one_or_none()
    if b is None or not (
        b.scope_node_id == ctx.scope_node_id
        or await governance.is_within(session, ctx.scope_node_id, b.scope_node_id)
    ):
        raise NotFound("broadcast not found")
    return b


async def listing(session: AsyncSession, keys: msg.Keys) -> list[BroadcastView]:
    ctx = current_context()
    rows = (
        await session.execute(
            select(Broadcast)
            .where(Broadcast.tenant_id == ctx.tenant_id)
            .order_by(Broadcast.created_at.desc())
            .limit(200)
        )
    ).scalars()
    out = []
    for b in rows:
        if b.scope_node_id == ctx.scope_node_id or await governance.is_within(
            session, ctx.scope_node_id, b.scope_node_id
        ):
            out.append(await _view(session, keys, b))
    return out


async def decide(
    session: AsyncSession, keys: msg.Keys, broadcast_id: uuid.UUID, *, approve: bool, note: str
) -> BroadcastView:
    """Approve (it goes now, or at its time) or return it with a note. Never your own."""
    ctx = current_context()
    b = await _get(session, broadcast_id)
    if b.status != "submitted":
        raise Conflict(f"this broadcast is {b.status}")
    if b.created_by == ctx.user_id:
        raise Forbidden("someone else must approve a broadcast you wrote")
    note = note.strip()
    if not approve and not note:
        raise ValidationFailed("say why it is returned")
    b.status = "approved" if approve else "returned"
    b.decided_by, b.decided_at, b.decision_note = ctx.user_id, utcnow(), note or None
    await session.flush()
    if approve and (b.scheduled_at is None or b.scheduled_at <= utcnow()):
        await _send(session, keys, b)
    return await _view(session, keys, b)


async def cancel(session: AsyncSession, keys: msg.Keys, broadcast_id: uuid.UUID) -> BroadcastView:
    b = await _get(session, broadcast_id)
    if b.status not in ("submitted", "approved", "returned"):
        raise Conflict(f"this broadcast is {b.status}")
    b.status = "cancelled"
    await session.flush()
    return await _view(session, keys, b)


async def _send(session: AsyncSession, keys: msg.Keys, b: Broadcast) -> None:
    c = msg._new_conversation(
        "announcement", b.scope_node_id, title=b.title, posting="admins",
        institution_id=b.institution_id,
    )  # fmt: skip
    c.created_by = b.created_by
    session.add(c)
    await session.flush()
    msg._add_member(session, c, b.created_by, "owner", derived=False)
    people = await msg.audience_users(session, b.scope_node_id, b.audience) - {b.created_by}
    for uid in people:
        msg._add_member(session, c, uid, "read_only", derived=True)
    await session.flush()
    await msg._post(
        session, keys, c, sender=b.created_by, text=_open(keys.institutional, b), kind="text",
        files=[], reply_to=None, store=None,
    )  # fmt: skip
    await msg.notify_members(session, c, b.created_by, emergency=b.emergency)
    b.status, b.sent_at, b.conversation_id, b.recipients = "sent", utcnow(), c.id, len(people)
    await session.flush()


async def send_due(sessionmaker: async_sessionmaker[AsyncSession], keys: msg.Keys) -> int:
    """Send approved broadcasts whose time has come (the scheduler runs this every minute)."""
    async with sessionmaker() as session, session.begin():
        due = list(
            (
                await session.execute(
                    select(Broadcast)
                    .where(Broadcast.status == "approved", Broadcast.scheduled_at <= utcnow())
                    .order_by(Broadcast.scheduled_at)
                    .limit(20)
                    .execution_options(**{PLATFORM_BYPASS: True})
                )
            ).scalars()
        )
        for b in due:
            ctx = RequestContext(b.tenant_id, b.scope_node_id, b.created_by, system=True)
            with use_context(ctx):
                await _send(session, keys, b)
        return len(due)
