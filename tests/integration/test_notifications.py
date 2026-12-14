"""Notifications, SMS, push, quiet hours, group conversations, broadcasts and attachment
scanning (CEDA §26.1, ADR-034)."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam.models import AppUser
from syntegra.messaging import api as msg
from syntegra.messaging import broadcasts as bc
from syntegra.messaging.models import Broadcast, MessageAttachment
from syntegra.notifications import api as ntf
from syntegra.notifications import worker
from syntegra.notifications.models import Notification, NotificationDelivery, PushSubscription
from syntegra.platform.models import OutboundEmail, OutboundSms
from syntegra.platform.push import DevPushSender, SubscriptionGone
from syntegra.platform.scanning import EICAR, DevScanner
from syntegra.platform.sms import DevSmsSender, dispatch_sms_once
from tests.integration.test_learners import _user
from tests.integration.test_messaging import KEYS, PDF, _people
from tests.integration.test_staff import as_

DAY = datetime(2026, 12, 4, 10)  # 11:00 in Lagos: outside quiet hours
NIGHT = datetime(2026, 12, 4, 22)  # 23:00 in Lagos
P256 = "B" + "A" * 86  # a well-formed (if fake) browser key
AUTH = "A" * 22


@pytest.fixture
def clock(monkeypatch):
    """Pin the notifications clock; tests move it with ``clock.at = ...``."""

    class Clock:
        at = DAY

        def __call__(self):
            return self.at

    c = Clock()
    for mod in ("syntegra.notifications.api", "syntegra.messaging.broadcasts"):
        monkeypatch.setattr(f"{mod}.utcnow", c)
    return c


async def _subscribe(sm, a, user, scope, endpoint="https://push.example/sub/1"):
    async with sm() as s, s.begin(), as_(a, user, scope):
        return await ntf.subscribe_push(s, endpoint=endpoint, p256dh=P256, auth=AUTH, label="Phone")


async def _deliveries(sm, user):
    async with sm() as s:
        rows = await s.execute(
            select(NotificationDelivery, Notification)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(Notification.user_id == user)
            .order_by(Notification.created_at, NotificationDelivery.channel)
        )
        return [(n.title, d.channel, d.status, d.detail) for d, n in rows.all()]


async def test_a_message_reaches_a_parent_by_app_push_and_folds(sm, world, clock):
    a = await _people(sm, world)
    push = DevPushSender()
    await _subscribe(sm, a, a.ngozi, a.school)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        c = await msg.open_direct(s, KEYS, a.ngozi)
        first = await msg.send(s, KEYS, a.store, c.id, text="Chidi did well today.")
        await msg.send(s, KEYS, a.store, c.id, text="And he helped a classmate.")
        await msg.send(s, KEYS, a.store, c.id, text="Well done to him.")
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        mine = await ntf.my_notifications(s)
        assert mine["unread"] == 1  # three messages, one notification
        n = mine["items"][0]
        assert n.title == "New message from ada@central.example"
        assert n.body == "3 new messages" and n.link == f"/app/messages/{c.id}"
    d = await ntf.dispatch_once(sm, push=push, sms_enabled=True, public_base_url="https://e.ng")
    assert (d.sent, d.skipped, d.failed) == (1, 0, 0)
    target, message = push.sent[0]
    assert target.endpoint == "https://push.example/sub/1" and not message.urgent
    assert message.title == "New message from ada@central.example"
    assert sorted(x[1:3] for x in await _deliveries(sm, a.ngozi)) == [
        ("in_app", "sent"),
        ("push", "sent"),
    ]
    # The sender sees who has read it and how each person was told.
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        [v] = await msg.deliveries(s, first.id)
        assert v.user_id == a.ngozi and not v.read
        assert v.channels == {"in_app": "sent", "push": "sent"}
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        with pytest.raises(Forbidden, match="only the sender"):
            await msg.deliveries(s, first.id)
        await msg.messages(s, KEYS, c.id)  # opening the conversation reads its notification
        assert (await ntf.my_notifications(s, unread_only=True))["items"] == []
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        [v] = await msg.deliveries(s, first.id)
        assert v.read
        await msg.send(s, KEYS, a.store, c.id, text="One more thing.")
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        assert (await ntf.my_notifications(s))["unread"] == 1  # a fresh one after reading
        await msg.mute(s, c.id, True)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await msg.send(s, KEYS, a.store, c.id, text="Muted, so no new notification.")
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        mine = await ntf.my_notifications(s)
        [fresh] = [x for x in mine["items"] if not x.read]  # the clock is pinned: no order
        assert mine["unread"] == 1 and fresh.body == ""
        assert await ntf.mark_read(s, None) == 1
        assert await ntf.mark_read(s, None) == 0


async def test_quiet_hours_digest_sms_and_reading_first(sm, world, clock):
    a = await _people(sm, world)
    sms = DevSmsSender()
    clock.at = NIGHT
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        prefs = await ntf.preferences(s)
        assert (prefs.quiet_start, prefs.quiet_end) == ("21:00", "07:00")
        assert prefs.reachable == ["in_app", "email", "sms"]  # no browser subscribed yet
        assert prefs.locked == ["emergency"]
        assert prefs.channels["attendance"] == ["in_app", "push", "sms"]
        with pytest.raises(ValidationFailed):
            await ntf.set_preferences(
                s, quiet_start="21:00", quiet_end=None, email_digest=False, channels={}
            )
        await ntf.set_preferences(
            s, quiet_start="22:00", quiet_end="06:30", email_digest=True,
            channels={"results": ["email"], "emergency": ["in_app"]},
        )  # fmt: skip
        prefs = await ntf.preferences(s)
        assert prefs.channels["results"] == ["email", "in_app"]  # in-app is always on
        assert prefs.channels["emergency"] == ["email", "in_app", "push", "sms"]  # locked
        assert prefs.email_digest
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(
            s, [a.ngozi], category="attendance", title="Chidi was absent this morning",
            body="Please tell the school why.", link="/app/attendance",
        )  # fmt: skip
        await ntf.notify(s, [a.ngozi], category="results", title="Results are out")
        await ntf.notify(s, [a.ngozi, a.tunde], category="system", title="System notice")
        assert await ntf.notify(s, [], category="system", title="nobody") == []
    # At night the text waits for the end of her quiet hours; the emails wait for the digest.
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="https://e.ng")
    assert (d.sent, d.skipped) == (1, 0)  # only Tunde's system email (no digest for him)
    clock.at = datetime(2026, 12, 5, 6)  # 07:00 in Lagos: quiet hours over
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="https://e.ng")
    assert (d.sent, d.skipped) == (1, 0)  # the text
    assert await dispatch_sms_once(sm, sms) == 1
    assert sms.sent[0].to == "+2348031234567" and sms.sent[0].purpose == "notify-attendance"
    assert sms.sent[0].text.startswith("Chidi was absent this morning: Please tell")
    clock.at = datetime(2026, 12, 5, 17)  # 18:00: the digest
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="https://e.ng")
    assert d.sent == 2  # her results and system emails, in one digest
    async with sm() as s:
        mails = (
            (
                await s.execute(
                    select(OutboundEmail)
                    .where(OutboundEmail.purpose.startswith("notify"))
                    .order_by(OutboundEmail.id)
                )
            )
            .scalars()
            .all()
        )
        sent = (await s.execute(select(OutboundSms))).scalars().one()
    assert [(m.purpose, m.to_address) for m in mails] == [
        ("notify-system", "tunde@example.com"),
        ("notify-digest", "ngozi.eze@example.com"),
    ]
    assert "Open Syntegra: https://e.ng/app/notifications" in mails[0].body
    assert mails[1].subject == "Your Syntegra digest: 2 new"
    assert "* Results are out\n* System notice" in mails[1].body
    assert sent.body == "[sent]"  # wiped once sent

    # Reading it in the app first drops what is still waiting.
    clock.at = NIGHT + timedelta(days=1)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        [n] = await ntf.notify(s, [a.ngozi], category="attendance", title="Absent again")
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        assert await ntf.mark_read(s, [n.id]) == 1
    clock.at += timedelta(hours=12)
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="https://e.ng")
    assert (d.sent, d.skipped) == (0, 1)
    assert ("Absent again", "sms", "skipped", "already read in the app") in await _deliveries(
        sm, a.ngozi
    )
    # SMS turned off, push turned off, no phone, no email, an inactive account.
    await _subscribe(sm, a, a.ngozi, a.school)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="attendance", title="Late", emergency=True)
        await ntf.notify(s, [a.head], category="emergency", title="Fire drill")
        await ntf.notify(s, [a.tunde], category="system", title="Bye")
        await s.execute(update(AppUser).where(AppUser.id == a.tunde).values(status="disabled"))
        assert await ntf.notify(s, [a.tunde], category="system", title="Gone") == []
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=False, public_base_url="https://e.ng")
    found = set(await _deliveries(sm, a.ngozi)) | set(await _deliveries(sm, a.head))
    assert ("Late", "sms", "skipped", "SMS is turned off") in found
    assert ("Late", "push", "skipped", "push is turned off") in found
    assert ("Late", "email", "sent") in {x[:3] for x in found}
    assert ("Bye", "email", "skipped", "the account is not active") in set(
        await _deliveries(sm, a.tunde)
    )
    head = {x[1]: x for x in await _deliveries(sm, a.head)}
    assert head["email"][2] == "sent"  # an emergency goes by every channel the head has
    assert set(head) == {"in_app", "email"}


async def test_push_subscriptions_and_failures(sm, world, clock):
    a = await _people(sm, world)
    with pytest.raises(ValidationFailed, match="https"):
        await _subscribe(sm, a, a.ngozi, a.school, endpoint="http://push.example/x")
    first = await _subscribe(sm, a, a.ngozi, a.school)
    # The same browser, signed in later as someone else, follows them.
    assert await _subscribe(sm, a, a.ada, a.school) == first
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        with pytest.raises(NotFound):
            await ntf.unsubscribe_push(s, "https://push.example/sub/1")
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        assert "push" in (await ntf.preferences(s)).reachable
        await ntf.unsubscribe_push(s, "https://push.example/sub/1")
        assert "push" not in (await ntf.preferences(s)).reachable
    await _subscribe(sm, a, a.ngozi, a.school, "https://push.example/gone")
    await _subscribe(sm, a, a.ngozi, a.school, "https://push.example/flaky")

    class Flaky:
        public_key = None
        calls = 0

        async def send(self, target, message):
            self.calls += 1
            if target.endpoint.endswith("gone"):
                raise SubscriptionGone()
            raise ConnectionError("network down")

    flaky = Flaky()
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="message", title="Hello")
    d = await ntf.dispatch_once(sm, push=flaky, sms_enabled=True, public_base_url="https://e.ng")
    assert (d.sent, d.failed) == (0, 0)  # it will try again
    async with sm() as s:
        gone = (
            await s.execute(
                select(PushSubscription).where(PushSubscription.endpoint.endswith("gone"))
            )
        ).scalar_one()
        assert gone.revoked_at is not None
        dl = (
            await s.execute(
                select(NotificationDelivery).where(NotificationDelivery.channel == "push")
            )
        ).scalar_one()
        assert dl.status == "pending" and dl.attempts == 1 and "network down" in dl.detail
    for _ in range(5):
        clock.at += timedelta(hours=1)
        await ntf.dispatch_once(sm, push=flaky, sms_enabled=True, public_base_url="https://e.ng")
    assert ("Hello", "push", "failed") in [x[:3] for x in await _deliveries(sm, a.ngozi)]

    class Refused:
        public_key = None

        async def send(self, target, message):
            from syntegra.platform.email import PermanentSendError

            raise PermanentSendError("push service 400")

    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="message", title="Again")
    clock.at += timedelta(minutes=1)
    await ntf.dispatch_once(sm, push=Refused(), sms_enabled=True, public_base_url="https://e.ng")
    assert ("Again", "push", "failed", "push service 400") in await _deliveries(sm, a.ngozi)
    # With no browser left, push is skipped.
    async with sm() as s, s.begin():
        await s.execute(update(PushSubscription).values(revoked_at=DAY))
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="emergency", title="Closed today")
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        await ntf.mark_read(s, None)  # read, but an emergency still goes out
    clock.at += timedelta(minutes=1)
    await ntf.dispatch_once(sm, push=DevPushSender(), sms_enabled=True, public_base_url="x")
    closed = {x[1]: x[2:] for x in await _deliveries(sm, a.ngozi) if x[0] == "Closed today"}
    assert closed["sms"] == ("sent", closed["sms"][1])
    assert closed["email"][0] == "sent"


async def test_year_group_and_department_conversations(sm, world, clock):
    a = await _people(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        offerings = await acad.class_offerings(s, a.p4a.id)
        mth = next(o for o in offerings if o.subject.code == "MTH")
        await acad.assign_teacher(s, mth.id, a.t1.id)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(NotFound, match="no P6 classes"):
            await msg.open_year_group(s, KEYS, a.aba.id, "p6")
        with pytest.raises(NotFound, match="institution not found"):
            await msg.open_year_group(s, KEYS, a.umu.id.__class__(int=1), "P4")
        y = await msg.open_year_group(s, KEYS, a.aba.id, "p4")
        assert y.kind == "year_group" and y.title.endswith("P4 parents")
        roles = {m.user_id: m.role for m in y.members}
        assert roles[a.ada] == "owner" and roles[a.ngozi] == "member"
        assert roles[a.head] == "admin" and a.tunde not in roles
        assert (await msg.open_year_group(s, KEYS, a.aba.id, "P4")).id == y.id
        await msg.send(s, KEYS, a.store, y.id, text="Sports day is on Friday.")
        with pytest.raises(NotFound, match="teaches a Arts subject"):
            await msg.open_department(s, KEYS, a.aba.id, "Arts")
        with pytest.raises(ValidationFailed, match="name the department"):
            await msg.open_department(s, KEYS, a.aba.id, " x ")
        with pytest.raises(NotFound, match="institution not found"):
            await msg.open_department(s, KEYS, a.umu.id.__class__(int=1), "Mathematics")
        dep = await msg.open_department(s, KEYS, a.aba.id, "Mathematics")
        assert dep.kind == "department" and dep.title == f"Mathematics department, {a.aba.name}"
        assert {m.user_id: m.role for m in dep.members} == {a.ada: "member", a.head: "admin"}
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        n = (await ntf.my_notifications(s))["items"][0]
        assert n.title == f"ada@central.example in {y.title}"
        with pytest.raises(Forbidden):
            await msg.open_year_group(s, KEYS, a.aba.id, "P4")


async def test_broadcasts_are_approved_by_someone_else(sm, world, clock):
    a = await _people(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.iadm = await _user(s, a, "admin@central.example", "IADM", a.school)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="staff, parents or everyone"):
            await bc.create(s, KEYS, audience="pupils", title="Hi", text="x")
        with pytest.raises(ValidationFailed, match="title"):
            await bc.create(s, KEYS, audience="parents", title=" ", text="x")
        with pytest.raises(ValidationFailed, match="write the message"):
            await bc.create(s, KEYS, audience="parents", title="Hello", text="  ")
        with pytest.raises(ValidationFailed, match="time zone"):
            await bc.create(s, KEYS, audience="parents", title="Hello", text="x", scheduled_at=DAY)
        with pytest.raises(ValidationFailed, match="90 days"):
            await bc.create(
                s, KEYS, audience="parents", title="Hello", text="x",
                scheduled_at=DAY.replace(tzinfo=UTC) + timedelta(days=91),
            )  # fmt: skip
        with pytest.raises(NotFound):
            await bc.create(
                s, KEYS, audience="parents", title="Hello", text="x",
                institution_id=a.umu.id.__class__(int=1),
            )  # fmt: skip
        now = await bc.create(
            s, KEYS, audience="parents", title="School closes early",
            text="School closes at noon on Friday.", institution_id=a.aba.id,
            scheduled_at=DAY.replace(tzinfo=UTC) - timedelta(hours=1),  # past: as soon as approved
        )  # fmt: skip
        later = await bc.create(
            s, KEYS, audience="everyone", title="Term dates",
            text="Next term starts on 5 January.",
            scheduled_at=DAY.replace(tzinfo=UTC) + timedelta(days=1),
        )  # fmt: skip
        bad = await bc.create(s, KEYS, audience="staff", title="Typo", text="Teh meeting")
        assert now.status == "submitted" and now.mine and now.scheduled_at is None
        with pytest.raises(Forbidden, match="someone else must approve"):
            await bc.decide(s, KEYS, now.id, approve=True, note="")
    async with sm() as s, s.begin(), as_(a, a.iadm, a.school):
        with pytest.raises(ValidationFailed, match="say why"):
            await bc.decide(s, KEYS, bad.id, approve=False, note=" ")
        returned = await bc.decide(s, KEYS, bad.id, approve=False, note="Spelling.")
        assert returned.status == "returned" and returned.decision_note == "Spelling."
        with pytest.raises(Conflict, match="returned"):
            await bc.decide(s, KEYS, bad.id, approve=True, note="")
        sent = await bc.decide(s, KEYS, now.id, approve=True, note="")
        assert sent.status == "sent" and sent.recipients == 1  # Ngozi, Central's only parent
        assert sent.decided_by == "admin@central.example"
        waiting = await bc.decide(s, KEYS, later.id, approve=True, note="")
        assert waiting.status == "approved"
        assert {b.title for b in await bc.listing(s, KEYS)} == {
            "Typo", "School closes early", "Term dates",
        }  # fmt: skip
        assert (await bc.cancel(s, KEYS, bad.id)).status == "cancelled"
        with pytest.raises(Conflict, match="sent"):
            await bc.cancel(s, KEYS, now.id)
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        c = next(c for c in await msg.my_conversations(s, KEYS) if c.kind == "announcement")
        assert c.title == "School closes early" and not c.can_post
        [n] = (await ntf.my_notifications(s))["items"]
        assert (n.category, n.title) == ("announcement", "School closes early")
    async with sm() as s, s.begin(), as_(a, a.emeka, a.umu.scope_node_id):
        with pytest.raises(NotFound):
            await bc.cancel(s, KEYS, now.id)  # another school's broadcast
        assert await bc.listing(s, KEYS) == []
    # The scheduler sends it when its time comes.
    assert await bc.send_due(sm, KEYS) == 0
    clock.at = DAY + timedelta(days=1, minutes=1)
    assert await bc.send_due(sm, KEYS) == 1
    async with sm() as s:
        b = await s.get(Broadcast, later.id)
        assert b.status == "sent" and b.recipients >= 3  # parents and staff of the state
    # An emergency goes by every channel, through quiet hours.
    clock.at = NIGHT
    async with sm() as s, s.begin(), as_(a, a.sta, a.tenant.root_scope_node_id):
        e = await bc.create(
            s, KEYS, audience="parents", title="Flooding: schools closed",
            text="All schools in Aba are closed tomorrow.", emergency=True,
        )  # fmt: skip
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(NotFound):
            await bc.decide(s, KEYS, e.id, approve=True, note="")  # the state's, not hers
    async with sm() as s, s.begin(), as_(a, a.iadm, a.tenant.root_scope_node_id):
        assert (await bc.decide(s, KEYS, e.id, approve=True, note="")).status == "sent"
    sms = DevSmsSender()
    await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="https://e.ng")
    assert await dispatch_sms_once(sm, sms) >= 2  # Ngozi and Tunde, at night
    assert {x.to for x in sms.sent} >= {"+2348031234567", "+2348035550000"}
    assert all(x.text.startswith("Flooding: schools closed") for x in sms.sent)


async def test_attachments_are_scanned_before_release(sm, world, clock):
    a = await _people(sm, world)
    scanner = DevScanner()
    async with sm() as s, s.begin(), as_(a, a.ngozi, a.school):
        c = await msg.open_direct(s, KEYS, a.ada)
        with pytest.raises(ValueError):
            await msg.send(
                s, KEYS, a.store, c.id, text=None,
                files=[msg.FileIn(PDF, "application/pdf", "note.pdf")],
            )  # fmt: skip
        with pytest.raises(ValidationFailed, match="contains malware"):
            await msg.send(
                s, KEYS, a.store, c.id, text=None,
                files=[msg.FileIn(PDF + EICAR, "application/pdf", "bad.pdf")], scanner=scanner,
            )  # fmt: skip
        scanner.down = True
        m = await msg.send(
            s, KEYS, a.store, c.id, text="The form.",
            files=[msg.FileIn(PDF, "application/pdf", "form.pdf")], scanner=scanner,
        )  # fmt: skip
        assert m.attachments[0].scan_status == "pending"
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Conflict, match="checked"):
            await msg.attachment(s, KEYS, a.store, m.attachments[0].id)
    assert await msg.scan_pending(sm, a.store, scanner) == 0  # still down: nothing changes
    scanner.down = False
    assert await msg.scan_pending(sm, a.store, scanner) == 1
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        assert (await msg.attachment(s, KEYS, a.store, m.attachments[0].id)).content == PDF
    # A file that later turns out infected stays closed.
    async with sm() as s, s.begin():
        await s.execute(update(MessageAttachment).values(scan_status="infected"))
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Conflict, match="malware"):
            await msg.attachment(s, KEYS, a.store, m.attachments[0].id)


async def test_the_worker_does_everything_once(sm, world, clock, monkeypatch):
    from syntegra.platform.settings import Settings

    a = await _people(sm, world)
    deps = worker.build(Settings(env="test"))
    assert isinstance(deps.push, DevPushSender) and isinstance(deps.sms, DevSmsSender)
    deps.store = a.store
    await _subscribe(sm, a, a.ngozi, a.school)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="attendance", title="Absent")
    out = await worker.run_once(sm, deps)
    assert out == {
        "broadcasts": 0, "sent": 2, "skipped": 0, "failed": 0, "sms": 1, "scanned": 0,
        "scanned_lms": 0, "scanned_registration": 0, "scanned_deposits": 0, "scanned_videos": 0,
        "reissued": 0, "reissue_expired": 0,
    }  # fmt: skip
    deps.sms = None
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="attendance", title="Absent again")
    out = await worker.run_once(sm, deps)
    assert (out["sent"], out["skipped"], out["sms"]) == (1, 1, 0)


async def test_notifications_over_http(client, sm, world, clock):
    a = await _people(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.iadm = await _user(s, a, "admin@central.example", "IADM", a.school)
    n = iter(range(100))

    async def login(name, scope=a.school):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"n{next(n)}"}

    head, iadm = await login("head@central.example"), await login("admin@central.example")
    ada = await login("ada@central.example")

    # Parents can sign in with a code sent by text.
    for phone in ("0803 123 4567", "08000000000", "not a phone"):
        r = await client.post("/v1/auth/sms-code", json={"tenant_code": "NG-AB", "phone": phone})
        assert r.status_code == 202, r.text
    async with sm() as s:
        texts = (
            (await s.execute(select(OutboundSms).where(OutboundSms.purpose == "sign-in-code")))
            .scalars()
            .all()
        )
    assert [t.to_number for t in texts] == ["+2348031234567"]
    code = re.search(r"\b(\d{6})\b", texts[0].body).group(1)
    body = {"tenant_code": "NG-AB", "phone": "+2348031234567"}
    r = await client.post("/v1/auth/sms-code/verify", json=body | {"code": "12345x"[:6]})
    assert r.status_code in (401, 422)
    r = await client.post("/v1/auth/sms-code/verify", json=body | {"code": code})
    assert r.status_code == 200, r.text
    parent = {
        "Authorization": f"Bearer {r.json()['access_token']}",
        "X-Scope-Node-Id": str(a.school),
    }
    r = await client.post("/v1/auth/sms-code/verify", json=body | {"code": code})
    assert r.status_code == 401  # once only

    # Push: the key (null while push is the dev stand-in), subscribe, unsubscribe.
    assert (await client.get("/v1/notifications/push/key", headers=parent)).json() == {
        "public_key": None
    }
    sub = {"endpoint": "https://push.example/p", "p256dh": P256, "auth": AUTH, "label": "Tab"}
    r = await client.post("/v1/notifications/push", json=sub, headers=parent)
    assert r.status_code == 201, r.text
    prefs = (await client.get("/v1/notifications/preferences", headers=parent)).json()
    assert prefs["reachable"] == ["in_app", "email", "sms", "push"]
    r = await client.put(
        "/v1/notifications/preferences",
        json={"quiet_start": None, "quiet_end": None, "email_digest": False,
              "channels": {"message": ["in_app"]}},
        headers=parent,
    )  # fmt: skip
    assert r.status_code == 200 and r.json()["channels"]["message"] == ["in_app"], r.text
    r = await client.put(
        "/v1/notifications/preferences", json={"quiet_start": "9pm"}, headers=parent
    )
    assert r.status_code == 422
    r = await client.post(
        "/v1/notifications/push/unsubscribe", json={"endpoint": sub["endpoint"]}, headers=parent
    )
    assert r.status_code == 204

    # A broadcast written by the head, approved by the administrator.
    r = await client.post(
        "/v1/messaging/broadcasts",
        json={"audience": "parents", "title": "Open day", "text": "Come on Saturday.",
              "institution_id": str(a.aba.id)},
        headers=k(head),
    )  # fmt: skip
    assert r.status_code == 201 and r.json()["status"] == "submitted", r.text
    bid = r.json()["id"]
    assert (await client.get("/v1/messaging/broadcasts", headers=ada)).status_code == 403
    r = await client.post(
        f"/v1/messaging/broadcasts/{bid}/decide", json={"approve": True}, headers=head
    )
    assert r.status_code == 403
    r = await client.post(
        f"/v1/messaging/broadcasts/{bid}/decide", json={"approve": True}, headers=iadm
    )
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    items = (await client.get("/v1/messaging/broadcasts", headers=iadm)).json()["items"]
    assert [i["title"] for i in items] == ["Open day"]
    r = await client.post(f"/v1/messaging/broadcasts/{bid}/cancel", headers=iadm)
    assert r.status_code == 409

    mine = (await client.get("/v1/notifications", headers=parent)).json()
    assert mine["unread"] == 1 and mine["items"][0]["title"] == "Open day"
    assert (await client.get("/v1/notifications?unread=true", headers=parent)).json()["unread"] == 1
    r = await client.post(
        "/v1/notifications/read", json={"ids": [mine["items"][0]["id"]]}, headers=parent
    )
    assert r.json() == {"marked": 1}
    assert (await client.post("/v1/notifications/read", json={}, headers=parent)).json() == {
        "marked": 0
    }

    # Year groups and departments; a sender's delivery view.
    r = await client.post(
        f"/v1/messaging/institutions/{a.aba.id}/year-groups",
        json={"year_code": "P4"},
        headers=k(ada),
    )
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    r = await client.post(
        f"/v1/messaging/institutions/{a.aba.id}/departments",
        json={"department": "Mathematics"},
        headers=k(ada),
    )
    assert r.status_code == 404  # nobody is assigned to teach mathematics yet
    r = await client.post(
        f"/v1/messaging/conversations/{cid}/messages", data={"text": "Hello P4"}, headers=k(ada)
    )
    assert r.status_code == 201, r.text
    r = await client.get(f"/v1/messaging/messages/{r.json()['id']}/deliveries", headers=ada)
    assert r.status_code == 200
    told = {i["user_id"]: i for i in r.json()["items"]}
    assert told[str(a.ngozi)]["channels"] == {"in_app": "sent"}  # she chose in-app

    # Documents in the records repository are scanned too.
    r = await client.post(
        f"/v1/messaging/conversations/{cid}/messages",
        data={"text": "x"},
        files=[("files", ("bad.pdf", PDF + EICAR, "application/pdf"))],
        headers=k(ada),
    )
    assert r.status_code == 422 and "malware" in r.text

    # With SMS turned off, the SMS sign-in is not offered.
    client._transport.app.state.settings.sms_provider = "none"  # type: ignore[attr-defined]
    try:
        r = await client.post(
            "/v1/auth/sms-code", json={"tenant_code": "NG-AB", "phone": "08031234567"}
        )
        assert r.status_code == 404
        r = await client.post("/v1/auth/sms-code/verify", json=body | {"code": "123456"})
        assert r.status_code == 404
    finally:
        client._transport.app.state.settings.sms_provider = "dev"  # type: ignore[attr-defined]


async def test_inactive_accounts_and_guardians(sm, world, clock):
    a = await _people(sm, world)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        fam = await ntf.guardian_users(s, {a.chidi})
        assert fam == {a.chidi: {a.ngozi}}
        assert await ntf.guardian_users(s, set()) == {}
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await ntf.notify(s, [a.ngozi], category="fees", title="Invoice")
        await s.execute(update(AppUser).where(AppUser.id == a.ngozi).values(status="disabled"))
    d = await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="x")
    assert d.skipped == 1
    assert await ntf.dispatch_once(sm, push=None, sms_enabled=True, public_base_url="x") == (
        ntf.Dispatched()
    )
