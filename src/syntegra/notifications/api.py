"""Notifications (CEDA §26.1, ADR-034).

Other packages call :func:`notify` in their own transaction. Each person gets one in-app
notification (the record), plus a delivery per channel they can be reached on and have chosen:
push to their browsers, email, and SMS to their primary phone. :func:`dispatch_once` then sends
what is due: push and SMS wait for the end of quiet hours unless it is an emergency, and email
waits for the 18:00 digest for people who chose one. Email and SMS go through their outbound
queues (ADR-017 and :mod:`syntegra.platform.sms`); addresses are looked up when sending, never
stored with the notification.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.iam.models import AppUser
from syntegra.mdm.models import PersonContact
from syntegra.notifications import domain as dom
from syntegra.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
    PushSubscription,
)
from syntegra.platform.email import PermanentSendError, queue_email
from syntegra.platform.push import PushMessage, PushSender, PushTarget, SubscriptionGone
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.platform.sms import queue_sms

log = logging.getLogger(__name__)
BYPASS = {PLATFORM_BYPASS: True}
MAX_PUSH_ATTEMPTS = 5

__all__ = [
    "Delivered",
    "NotificationView",
    "Prefs",
    "deliveries_for",
    "dispatch_once",
    "guardian_users",
    "mark_read",
    "my_notifications",
    "notify",
    "preferences",
    "set_preferences",
    "subscribe_push",
    "unsubscribe_push",
]


# --------------------------------------------------------------------------- reachability


async def _emails(
    session: AsyncSession, tenant_id: uuid.UUID, users: Iterable[AppUser]
) -> dict[uuid.UUID, str]:
    """Each user's email: the login when it is one, else the person's primary email."""
    out: dict[uuid.UUID, str] = {}
    need: dict[uuid.UUID, uuid.UUID] = {}
    for u in users:
        if "@" in u.login:
            out[u.id] = u.login
        elif u.person_id:
            need[u.person_id] = u.id
    if need:
        for person, value in await _contacts(session, tenant_id, set(need), "email"):
            out.setdefault(need[person], value)
    return out


async def _contacts(
    session: AsyncSession, tenant_id: uuid.UUID, persons: set[uuid.UUID], kind: str
) -> list[tuple[uuid.UUID, str]]:
    rows = await session.execute(
        select(PersonContact.person_id, PersonContact.value)
        .where(
            PersonContact.tenant_id == tenant_id,
            PersonContact.person_id.in_(persons),
            PersonContact.kind == kind,
            PersonContact.valid_to.is_(None),
        )
        .order_by(PersonContact.is_primary.desc(), PersonContact.created_at)
        .execution_options(**BYPASS)
    )
    return [(p, v) for p, v in rows.all()]


async def _phones(
    session: AsyncSession, tenant_id: uuid.UUID, users: Iterable[AppUser]
) -> dict[uuid.UUID, str]:
    by_person = {u.person_id: u.id for u in users if u.person_id}
    out: dict[uuid.UUID, str] = {}
    if by_person:
        for person, value in await _contacts(session, tenant_id, set(by_person), "phone"):
            out.setdefault(by_person[person], value)
    return out


async def _push_targets(
    session: AsyncSession, tenant_id: uuid.UUID, user_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[PushSubscription]]:
    out: dict[uuid.UUID, list[PushSubscription]] = defaultdict(list)
    if user_ids:
        rows = await session.execute(
            select(PushSubscription).where(
                PushSubscription.tenant_id == tenant_id,
                PushSubscription.user_id.in_(user_ids),
                PushSubscription.revoked_at.is_(None),
            )
        )
        for s in rows.scalars():
            out[s.user_id].append(s)
    return out


def _prefs(row: NotificationPreference | None) -> dom.Preferences:
    if row is None:
        return dom.Preferences()
    return dom.Preferences(
        quiet_start=row.quiet_start,
        quiet_end=row.quiet_end,
        email_digest=row.email_digest,
        channels={k: frozenset(v) for k, v in (row.channels or {}).items()},
    )


async def _pref_rows(
    session: AsyncSession, tenant_id: uuid.UUID, user_ids: set[uuid.UUID]
) -> dict[uuid.UUID, NotificationPreference]:
    if not user_ids:
        return {}
    rows = await session.execute(
        select(NotificationPreference).where(
            NotificationPreference.tenant_id == tenant_id,
            NotificationPreference.user_id.in_(user_ids),
        )
    )
    return {r.user_id: r for r in rows.scalars()}


# --------------------------------------------------------------------------- notify


async def notify(
    session: AsyncSession,
    user_ids: Iterable[uuid.UUID],
    *,
    category: str,
    title: str,
    body: str = "",
    link: str | None = None,
    emergency: bool = False,
    source: tuple[str, uuid.UUID] | None = None,
    sms_enabled: bool = True,
) -> list[Notification]:
    """Tell these people. In the caller's transaction; nothing leaves until :func:`dispatch_once`.
    Inactive accounts are skipped."""
    ctx = current_context()
    emergency = emergency or category == "emergency"
    wanted = set(user_ids)
    if not wanted:
        return []
    users = list(
        (
            await session.execute(
                select(AppUser).where(
                    AppUser.tenant_id == ctx.tenant_id,
                    AppUser.id.in_(wanted),
                    AppUser.status == "active",
                )
            )
        ).scalars()
    )
    ids = {u.id for u in users}
    prefs = await _pref_rows(session, ctx.tenant_id, ids)
    emails = await _emails(session, ctx.tenant_id, users)
    phones = await _phones(session, ctx.tenant_id, users) if sms_enabled else {}
    pushes = await _push_targets(session, ctx.tenant_id, ids)
    now = utcnow()
    made: list[Notification] = []
    for u in users:
        p = _prefs(prefs.get(u.id))
        reachable = {
            c
            for c, ok in (
                (dom.EMAIL, u.id in emails),
                (dom.SMS, u.id in phones),
                (dom.PUSH, bool(pushes.get(u.id))),
            )
            if ok
        }
        channels = dom.channels_for(category, p, emergency=emergency, reachable=reachable)
        n = Notification(
            tenant_id=ctx.tenant_id,
            user_id=u.id,
            category=category,
            emergency=emergency,
            title=title[:140],
            body=body[:500],
            link=link,
            source_type=source[0] if source else None,
            source_id=source[1] if source else None,
            created_at=now,
        )
        session.add(n)
        await session.flush()
        for ch in sorted(channels):
            d = NotificationDelivery(tenant_id=ctx.tenant_id, notification_id=n.id, channel=ch)
            if ch == dom.IN_APP:
                d.status, d.sent_at, d.due_at, d.attempts = "sent", now, now, 1
            elif ch == dom.EMAIL and p.email_digest and not emergency:
                d.due_at, d.digest = dom.next_digest(now), True
            else:
                d.due_at = dom.release_at(now, ch, p, emergency=emergency)
            session.add(d)
        made.append(n)
    await session.flush()
    return made


async def guardian_users(
    session: AsyncSession, learner_ids: set[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Each learner's guardians with parental responsibility (no court order), as accounts."""
    from syntegra.learners.models import LearnerGuardian

    ctx = current_context()
    out: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if not learner_ids:
        return out
    rows = await session.execute(
        select(LearnerGuardian.learner_id, AppUser.id)
        .join(AppUser, AppUser.person_id == LearnerGuardian.guardian_person_id)
        .where(
            AppUser.tenant_id == ctx.tenant_id,
            AppUser.status == "active",
            LearnerGuardian.learner_id.in_(learner_ids),
            LearnerGuardian.parental_responsibility.is_(True),
            LearnerGuardian.court_order_flag.is_(False),
            LearnerGuardian.valid_to.is_(None),
        )
        .execution_options(**BYPASS)
    )
    for learner, user in rows.all():
        out[learner].add(user)
    return out


# --------------------------------------------------------------------------- dispatch


@dataclass
class Dispatched:
    sent: int = 0
    skipped: int = 0
    failed: int = 0


async def dispatch_once(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    push: PushSender | None,
    sms_enabled: bool,
    public_base_url: str,
    batch: int = 200,
) -> Dispatched:
    """Send one batch of due deliveries."""
    out = Dispatched()
    now = utcnow()
    async with sessionmaker() as session, session.begin():
        stmt = (
            select(NotificationDelivery, Notification)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(NotificationDelivery.status == "pending", NotificationDelivery.due_at <= now)
            .order_by(NotificationDelivery.due_at, NotificationDelivery.id)
            .limit(batch)
            .execution_options(**BYPASS)
        )
        if session.get_bind().dialect.name == "mysql":
            stmt = stmt.with_for_update(skip_locked=True, of=NotificationDelivery)
        rows = (await session.execute(stmt)).all()
        if not rows:
            return out
        users = {
            u.id: u
            for u in (
                await session.execute(
                    select(AppUser)
                    .where(AppUser.id.in_({n.user_id for _, n in rows}))
                    .execution_options(**BYPASS)
                )
            ).scalars()
        }
        digests: dict[uuid.UUID, list[tuple[NotificationDelivery, Notification]]] = defaultdict(
            list
        )
        for d, n in rows:
            user = users.get(n.user_id)
            if user is None or user.status != "active":
                _finish(d, "skipped", "the account is not active", out)
                continue
            if n.read_at is not None and not n.emergency:
                _finish(d, "skipped", "already read in the app", out)
                continue
            if d.channel == dom.EMAIL and d.digest:
                digests[n.user_id].append((d, n))
                continue
            if d.channel == dom.EMAIL:
                await _email(session, d, n, user, public_base_url, out)
            elif d.channel == dom.SMS:
                await _sms(session, d, n, user, sms_enabled, out)
            else:
                await _push(session, d, n, push, out)
        for uid, items in digests.items():
            await _digest(session, items, users[uid], public_base_url, out)
    return out


def _finish(d: NotificationDelivery, status: str, detail: str | None, out: Dispatched) -> None:
    d.status, d.detail = status, (detail or None) and detail[:200]
    d.attempts += 1
    if status == "sent":
        d.sent_at = utcnow()
        out.sent += 1
    elif status == "skipped":
        out.skipped += 1
    else:
        out.failed += 1


def _url(base: str, link: str | None) -> str:
    return base.rstrip("/") + (link or "/app/notifications")


async def _email(
    session: AsyncSession,
    d: NotificationDelivery,
    n: Notification,
    user: AppUser,
    base: str,
    out: Dispatched,
) -> None:
    to = (await _emails(session, n.tenant_id, [user])).get(user.id)
    if to is None:
        _finish(d, "skipped", "no email address", out)
        return
    text = f"Dear {user.display_name},\n\n{n.title}\n"
    if n.body:
        text += f"\n{n.body}\n"
    text += f"\nOpen Syntegra: {_url(base, n.link)}\n"
    row = queue_email(
        session,
        tenant_id=n.tenant_id,
        purpose=f"notify-{n.category}",
        to=to,
        subject=n.title,
        body=text,
        ref=str(n.id),
    )
    await session.flush()
    _finish(d, "sent", f"email {row.id}", out)


async def _digest(
    session: AsyncSession,
    items: list[tuple[NotificationDelivery, Notification]],
    user: AppUser,
    base: str,
    out: Dispatched,
) -> None:
    to = (await _emails(session, user.tenant_id, [user])).get(user.id)
    if to is None:
        for d, _ in items:
            _finish(d, "skipped", "no email address", out)
        return
    lines = [f"Dear {user.display_name},", "", "Today on Syntegra:", ""]
    for _, n in sorted(items, key=lambda x: x[1].created_at):
        lines.append(f"* {n.title}" + (f": {n.body}" if n.body else ""))
    lines += ["", f"Open Syntegra: {_url(base, None)}"]
    row = queue_email(
        session,
        tenant_id=user.tenant_id,
        purpose="notify-digest",
        to=to,
        subject=f"Your Syntegra digest: {len(items)} new",
        body="\n".join(lines),
    )
    await session.flush()
    for d, _ in items:
        _finish(d, "sent", f"digest {row.id}", out)


async def _sms(
    session: AsyncSession,
    d: NotificationDelivery,
    n: Notification,
    user: AppUser,
    enabled: bool,
    out: Dispatched,
) -> None:
    if not enabled:
        _finish(d, "skipped", "SMS is turned off", out)
        return
    to = (await _phones(session, n.tenant_id, [user])).get(user.id)
    if to is None:
        _finish(d, "skipped", "no phone number", out)
        return
    row = queue_sms(
        session,
        tenant_id=n.tenant_id,
        purpose=f"notify-{n.category}",
        to=to,
        text=dom.sms_text(n.title, n.body),
        ref=str(d.id),
    )
    await session.flush()
    _finish(d, "sent", f"sms {row.id}", out)


async def _push(
    session: AsyncSession,
    d: NotificationDelivery,
    n: Notification,
    sender: PushSender | None,
    out: Dispatched,
) -> None:
    if sender is None:
        _finish(d, "skipped", "push is turned off", out)
        return
    subs = (await _push_targets(session, n.tenant_id, {n.user_id})).get(n.user_id, [])
    if not subs:
        _finish(d, "skipped", "no browser accepts push", out)
        return
    message = PushMessage(n.title, n.body, n.link, urgent=n.emergency)
    ok, retry, last = 0, False, ""
    for s in subs:
        try:
            await sender.send(PushTarget(s.endpoint, s.p256dh, s.auth), message)
        except SubscriptionGone:
            s.revoked_at = utcnow()  # the browser unsubscribed or the push service forgot it
            last = "subscription gone"
            continue
        except PermanentSendError as exc:
            last = str(exc)
            continue
        except Exception as exc:  # temporary (throttled, network): try again shortly
            retry, last = True, repr(exc)
            continue
        s.last_used_at = utcnow()
        ok += 1
    if ok:
        _finish(d, "sent", f"{ok} device(s)", out)
    elif retry and d.attempts + 1 < MAX_PUSH_ATTEMPTS:
        d.attempts += 1
        d.detail, d.due_at = last[:200], utcnow() + timedelta(minutes=2**d.attempts)
    else:
        _finish(d, "failed", last or "no device accepted it", out)


# --------------------------------------------------------------------------- my notifications


@dataclass(frozen=True, slots=True)
class NotificationView:
    id: uuid.UUID
    category: str
    emergency: bool
    title: str
    body: str
    link: str | None
    created_at: datetime
    read: bool


async def my_notifications(
    session: AsyncSession, *, unread_only: bool = False, limit: int = 50
) -> dict[str, Any]:
    ctx = current_context()
    q = select(Notification).where(
        Notification.tenant_id == ctx.tenant_id, Notification.user_id == ctx.user_id
    )
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    rows = (
        await session.execute(q.order_by(Notification.created_at.desc()).limit(min(limit, 200)))
    ).scalars()
    unread = (
        await session.execute(
            select(func.count()).where(
                Notification.tenant_id == ctx.tenant_id,
                Notification.user_id == ctx.user_id,
                Notification.read_at.is_(None),
            )
        )
    ).scalar_one()
    items = [
        NotificationView(
            n.id, n.category, n.emergency, n.title, n.body, n.link, n.created_at,
            n.read_at is not None,
        )
        for n in rows
    ]  # fmt: skip
    return {"items": items, "unread": unread}


async def mark_read(session: AsyncSession, ids: list[uuid.UUID] | None) -> int:
    """Mark these (or, with None, all) of my notifications read; pending push, SMS and email
    for them are then skipped."""
    ctx = current_context()
    stmt = (
        update(Notification)
        .where(
            Notification.tenant_id == ctx.tenant_id,
            Notification.user_id == ctx.user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=utcnow())
    )
    if ids is not None:
        stmt = stmt.where(Notification.id.in_(ids))
    result = await session.execute(stmt.execution_options(synchronize_session=False))
    return int(getattr(result, "rowcount", 0) or 0)


async def mark_source_read(
    session: AsyncSession, user_id: uuid.UUID, source: tuple[str, uuid.UUID]
) -> None:
    """Reading the thing itself (a conversation) reads its notifications."""
    ctx = current_context()
    await session.execute(
        update(Notification)
        .where(
            Notification.tenant_id == ctx.tenant_id,
            Notification.user_id == user_id,
            Notification.source_type == source[0],
            Notification.source_id == source[1],
            Notification.read_at.is_(None),
        )
        .values(read_at=utcnow())
        .execution_options(synchronize_session=False)
    )


async def unread_for_source(
    session: AsyncSession, user_ids: set[uuid.UUID], source: tuple[str, uuid.UUID]
) -> dict[uuid.UUID, Notification]:
    """Each person's unread notification about this thing, if any (to fold new events in)."""
    ctx = current_context()
    if not user_ids:
        return {}
    rows = await session.execute(
        select(Notification).where(
            Notification.tenant_id == ctx.tenant_id,
            Notification.user_id.in_(user_ids),
            Notification.source_type == source[0],
            Notification.source_id == source[1],
            Notification.read_at.is_(None),
        )
    )
    return {n.user_id: n for n in rows.scalars()}


# --------------------------------------------------------------------------- deliveries


@dataclass(frozen=True, slots=True)
class Delivered:
    user_id: uuid.UUID
    notified_at: datetime
    read: bool
    channels: dict[str, str]  # channel → pending | sent | failed | skipped


async def deliveries_for(
    session: AsyncSession, source: tuple[str, uuid.UUID], *, since: datetime | None = None
) -> dict[uuid.UUID, Delivered]:
    """Per person, the latest notification about this thing and how each channel went."""
    ctx = current_context()
    q = select(Notification).where(
        Notification.tenant_id == ctx.tenant_id,
        Notification.source_type == source[0],
        Notification.source_id == source[1],
    )
    latest: dict[uuid.UUID, Notification] = {}
    for n in (await session.execute(q.order_by(Notification.created_at))).scalars():
        latest[n.user_id] = n
    if not latest:
        return {}
    chans: dict[uuid.UUID, dict[str, str]] = defaultdict(dict)
    for d in (
        await session.execute(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id.in_({n.id for n in latest.values()})
            )
        )
    ).scalars():
        chans[d.notification_id][d.channel] = d.status
    return {
        uid: Delivered(uid, n.created_at, n.read_at is not None, chans[n.id])
        for uid, n in latest.items()
    }


# --------------------------------------------------------------------------- preferences


@dataclass(frozen=True, slots=True)
class Prefs:
    quiet_start: str | None
    quiet_end: str | None
    email_digest: bool
    channels: dict[str, list[str]]  # every category, with the channels in effect
    locked: list[str]
    reachable: list[str]


async def preferences(session: AsyncSession) -> Prefs:
    ctx = current_context()
    assert ctx.user_id is not None
    row = (await _pref_rows(session, ctx.tenant_id, {ctx.user_id})).get(ctx.user_id)
    p = _prefs(row)
    user = (await session.execute(select(AppUser).where(AppUser.id == ctx.user_id))).scalar_one()
    reach = [dom.IN_APP]
    if await _emails(session, ctx.tenant_id, [user]):
        reach.append(dom.EMAIL)
    if await _phones(session, ctx.tenant_id, [user]):
        reach.append(dom.SMS)
    if (await _push_targets(session, ctx.tenant_id, {user.id})).get(user.id):
        reach.append(dom.PUSH)
    return Prefs(
        dom.hhmm(p.quiet_start),
        dom.hhmm(p.quiet_end),
        p.email_digest,
        {
            c: sorted(dom.LOCKED.get(c) or p.channels.get(c, dom.CATEGORIES[c]))
            for c in dom.CATEGORIES
        },
        sorted(dom.LOCKED),
        reach,
    )


async def set_preferences(
    session: AsyncSession,
    *,
    quiet_start: str | None,
    quiet_end: str | None,
    email_digest: bool,
    channels: dict[str, list[str]],
) -> Prefs:
    ctx = current_context()
    assert ctx.user_id is not None
    chosen = {c: frozenset(v) | {dom.IN_APP} for c, v in channels.items() if c not in dom.LOCKED}
    p = dom.Preferences(dom.minutes(quiet_start), dom.minutes(quiet_end), email_digest, chosen)
    try:
        p.check()
    except dom.PreferenceError as exc:
        raise ValidationFailed(str(exc)) from exc
    row = (await _pref_rows(session, ctx.tenant_id, {ctx.user_id})).get(ctx.user_id)
    if row is None:
        row = NotificationPreference(tenant_id=ctx.tenant_id, user_id=ctx.user_id)
        session.add(row)
    row.quiet_start, row.quiet_end, row.email_digest = p.quiet_start, p.quiet_end, email_digest
    row.channels = {c: sorted(v) for c, v in chosen.items()}
    row.updated_at = utcnow()
    await session.flush()
    return await preferences(session)


# --------------------------------------------------------------------------- push subscriptions


def _hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


async def subscribe_push(
    session: AsyncSession, *, endpoint: str, p256dh: str, auth: str, label: str | None
) -> uuid.UUID:
    ctx = current_context()
    assert ctx.user_id is not None
    if not endpoint.startswith("https://"):
        raise ValidationFailed("a push endpoint is an https address")
    h = _hash(endpoint)
    row = (
        await session.execute(
            select(PushSubscription).where(
                PushSubscription.tenant_id == ctx.tenant_id, PushSubscription.endpoint_hash == h
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = PushSubscription(tenant_id=ctx.tenant_id, endpoint=endpoint, endpoint_hash=h)
        session.add(row)
    # A browser shared between accounts follows whoever subscribed it last.
    row.user_id, row.p256dh, row.auth, row.label = ctx.user_id, p256dh, auth, label
    row.revoked_at = None
    await session.flush()
    return row.id


async def unsubscribe_push(session: AsyncSession, endpoint: str) -> None:
    ctx = current_context()
    row = (
        await session.execute(
            select(PushSubscription).where(
                PushSubscription.tenant_id == ctx.tenant_id,
                PushSubscription.endpoint_hash == _hash(endpoint),
                PushSubscription.user_id == ctx.user_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("this browser is not subscribed")
    row.revoked_at = utcnow()
