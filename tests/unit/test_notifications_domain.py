"""Notification rules, Web Push encryption and VAPID, SMS and malware-scanner adapters (ADR-034)."""

import asyncio
import json
import struct
from datetime import UTC, datetime

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from syntegra.notifications import domain as dom
from syntegra.platform import push, scanning, sms
from syntegra.platform.email import PermanentSendError, ThrottledError
from syntegra.platform.settings import Settings


def at(h, m=0):  # an instant given in WAT (UTC+1)
    return datetime(2026, 12, 4, (h - 1) % 24, m, tzinfo=UTC)


def test_channels_quiet_hours_and_digest():
    p = dom.Preferences()
    assert dom.channels_for("message", p, emergency=False, reachable={"push"}) == {
        "in_app", "push",
    }  # fmt: skip
    assert dom.channels_for("fees", p, emergency=False, reachable=set()) == {"in_app"}
    chosen = dom.Preferences(channels={"message": frozenset({"email"}), "emergency": frozenset()})
    assert dom.channels_for("message", chosen, emergency=False, reachable={"email", "push"}) == {
        "in_app", "email",
    }  # fmt: skip
    every = {"in_app", "email", "sms", "push"}
    assert dom.channels_for("emergency", chosen, emergency=False, reachable=every) == every
    assert dom.channels_for("fees", chosen, emergency=True, reachable=every) == every
    with pytest.raises(ValueError, match="unknown category"):
        dom.channels_for("gossip", p, emergency=False, reachable=set())

    # 21:00 to 07:00 by default; push and SMS wait, email and in-app never do.
    assert dom.in_quiet_hours(at(22), p) and dom.in_quiet_hours(at(6, 59), p)
    assert not dom.in_quiet_hours(at(7), p) and not dom.in_quiet_hours(at(20, 59), p)
    assert dom.release_at(at(23), "push", p, emergency=False) == datetime(
        2026, 12, 5, 6, tzinfo=UTC
    )  # 07:00 WAT the next morning
    assert dom.release_at(at(5), "sms", p, emergency=False) == at(7)  # this morning
    assert dom.release_at(at(23), "push", p, emergency=True) == at(23)
    assert dom.release_at(at(23), "email", p, emergency=False) == at(23)
    assert dom.release_at(at(12), "push", p, emergency=False) == at(12)
    day = dom.Preferences(quiet_start=13 * 60, quiet_end=14 * 60)  # a nap, not wrapping midnight
    assert dom.in_quiet_hours(at(13, 30), day) and not dom.in_quiet_hours(at(14), day)
    off = dom.Preferences(quiet_start=None, quiet_end=None)
    assert not dom.in_quiet_hours(at(23), off)
    assert dom.next_digest(at(9)) == at(18) and dom.next_digest(at(18)) == datetime(
        2026, 12, 5, 17, tzinfo=UTC
    )
    naive = datetime(2026, 12, 4, 22)  # stored form: naive UTC, 23:00 WAT
    assert dom.in_quiet_hours(naive, p)
    assert dom.release_at(naive, "push", p, emergency=False) == datetime(2026, 12, 5, 6)
    assert dom.next_digest(naive) == datetime(2026, 12, 5, 17)


def test_preference_checks_and_text():
    dom.Preferences().check()
    for bad, why in [
        (dom.Preferences(quiet_start=60, quiet_end=None), "both ends"),
        (dom.Preferences(quiet_start=60, quiet_end=60), "different times"),
        (dom.Preferences(quiet_start=60, quiet_end=24 * 60), "times of day"),
        (dom.Preferences(channels={"gossip": frozenset()}), "unknown category"),
        (dom.Preferences(channels={"fees": frozenset({"fax"})}), "unknown channel fax"),
    ]:
        with pytest.raises(dom.PreferenceError, match=why):
            bad.check()
    assert dom.minutes("21:30") == 1290 and dom.minutes(None) is None and dom.minutes("") is None
    assert dom.hhmm(1290) == "21:30" and dom.hhmm(None) is None
    for bad_time in ("9pm", "24:00", "12:60"):
        with pytest.raises(dom.PreferenceError, match="HH:MM"):
            dom.minutes(bad_time)
    assert dom.sms_text("Absent", "Chidi  was\nabsent") == "Absent: Chidi was absent"
    assert dom.sms_text("Title", "") == "Title"
    long = dom.sms_text("T", "x" * 400)
    assert len(long) == dom.SMS_MAX and long.endswith("…")


def _browser():
    """A browser's push keys, as a subscription carries them."""
    key = ec.generate_private_key(ec.SECP256R1())
    auth = b"0123456789abcdef"
    target = push.PushTarget(
        "https://fcm.googleapis.com/fcm/send/abc",
        push.b64u(push._raw(key.public_key())),
        push.b64u(auth),
    )
    return key, auth, target


VAPID = push.b64u((12345678901234567890).to_bytes(32, "big"))


async def test_web_push_encrypts_for_the_browser_and_signs_with_vapid():
    key, auth, target = _browser()
    body = push.encrypt(target, b'{"title":"Hi"}')
    rs, idlen = struct.unpack("!IB", body[16:21])
    assert rs == 4096 and idlen == 65 and len(body) == 21 + 65 + 14 + 1 + 16
    assert push.decrypt(body, key, auth) == b'{"title":"Hi"}'  # only the browser can read it
    with pytest.raises(ValueError, match="too large"):
        push.encrypt(target, b"x" * 4096)

    seen: list[httpx.Request] = []
    status = {"code": 201}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status["code"])

    sender = push.WebPushSender(
        VAPID, "mailto:ops@example.org", transport=httpx.MockTransport(handler)
    )
    msg = push.PushMessage("Emergency", "School closed", "/app/messages/x", urgent=True)
    await sender.send(target, msg)
    r = seen[0]
    assert r.headers["Content-Encoding"] == "aes128gcm" and r.headers["Urgency"] == "high"
    assert r.headers["TTL"] == "86400"
    token = r.headers["Authorization"].split("t=")[1].split(",")[0]
    k = r.headers["Authorization"].split("k=")[1]
    assert k == sender.public_key
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64u(k))
    claims = jwt.decode(token, public, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == "mailto:ops@example.org"
    assert json.loads(push.decrypt(r.content, key, auth)) == {
        "title": "Emergency", "body": "School closed", "link": "/app/messages/x", "urgent": True,
    }  # fmt: skip
    for code, error in [(410, push.SubscriptionGone), (404, push.SubscriptionGone),
                        (429, ThrottledError), (400, PermanentSendError),
                        (502, httpx.HTTPStatusError)]:  # fmt: skip
        status["code"] = code
        with pytest.raises(error):
            await sender.send(target, push.PushMessage("t", "b"))
    dev = push.DevPushSender()
    await dev.send(target, msg)
    assert dev.sent == [(target, msg)] and dev.public_key is None


async def test_termii_sender_and_sms_helpers():
    seen: list[dict] = []
    reply = {"status": 200, "json": {"message_id": "T-1", "message": "Successfully Sent"}}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(reply["status"], json=reply["json"])

    s = sms.TermiiSmsSender("key", "SYNTEGRA", transport=httpx.MockTransport(handler))
    assert await s.send(sms.Sms("+2348031234567", "Hello")) == "T-1"
    assert seen[0] == {
        "to": "2348031234567", "from": "SYNTEGRA", "sms": "Hello", "type": "plain",
        "channel": "dnd", "api_key": "key",
    }  # fmt: skip
    reply["json"] = {}
    assert await s.send(sms.Sms("+2348031234567", "Hello")) is None
    for code, error in [(429, ThrottledError), (401, ThrottledError), (400, PermanentSendError),
                        (500, httpx.HTTPStatusError)]:  # fmt: skip
        reply["status"] = code
        with pytest.raises(error):
            await s.send(sms.Sms("+2348031234567", "x"))
    assert sms.normalise_phone("0803 123 4567") == "+2348031234567"
    assert sms.normalise_phone("+44 20 7946 0958") == "+442079460958"
    assert sms.normalise_phone("12") is None and sms.normalise_phone("not a phone") is None
    dev = sms.DevSmsSender()
    assert await dev.send(sms.Sms("+2348031234567", "x", "test")) == "dev-1"


def test_builders_refuse_stand_ins_outside_dev():
    dev, prod = Settings(env="test"), Settings(env="prod")
    assert isinstance(sms.build_sms_sender(dev), sms.DevSmsSender)
    assert isinstance(push.build_push_sender(dev), push.DevPushSender)
    assert isinstance(scanning.build_scanner(dev), scanning.DevScanner)
    for build, match in [
        (sms.build_sms_sender, "real SMS provider"),
        (push.build_push_sender, "real push sender"),
        (scanning.build_scanner, "malware scanner"),
    ]:
        with pytest.raises(RuntimeError, match=match):
            build(prod)
    assert sms.build_sms_sender(Settings(env="prod", sms_provider="none")) is None
    assert push.build_push_sender(Settings(env="prod", push_provider="none")) is None
    with pytest.raises(RuntimeError, match="TERMII_API_KEY"):
        sms.build_sms_sender(Settings(env="prod", sms_provider="termii"))
    t = sms.build_sms_sender(
        Settings(sms_provider="termii", termii_api_key="k", sms_sender_id="SYNTEGRA")
    )
    assert isinstance(t, sms.TermiiSmsSender)
    with pytest.raises(RuntimeError, match="VAPID_PRIVATE_KEY"):
        push.build_push_sender(Settings(env="prod", push_provider="webpush"))
    w = push.build_push_sender(
        Settings(push_provider="webpush", vapid_private_key=VAPID, vapid_subject="mailto:x@y.z")
    )
    assert isinstance(w, push.WebPushSender) and w.public_key
    with pytest.raises(RuntimeError, match="CLAMD_HOST"):
        scanning.build_scanner(Settings(env="prod", malware_scanner="clamd"))
    c = scanning.build_scanner(Settings(malware_scanner="clamd", clamd_host="clamav"))
    assert isinstance(c, scanning.ClamdScanner) and c.port == 3310


async def test_scanners():
    dev = scanning.DevScanner()
    assert await dev.scan(b"%PDF-1.7 hello") == scanning.ScanResult(True)
    assert (await dev.scan(b"x" + scanning.EICAR)).signature == "Eicar-Test-Signature"
    dev.down = True
    with pytest.raises(scanning.ScannerUnavailable):
        await dev.scan(b"x")
    assert scanning.parse_reply("stream: OK") == scanning.ScanResult(True)
    assert scanning.parse_reply("stream: Win.Test.EICAR_HDB-1 FOUND") == scanning.ScanResult(
        False, "Win.Test.EICAR_HDB-1"
    )
    with pytest.raises(scanning.ScannerUnavailable, match="size limit"):
        scanning.parse_reply("INSTREAM size limit exceeded. ERROR")

    # A stand-in clamd speaking INSTREAM: length-prefixed chunks, then a zero-length chunk.
    received: list[bytes] = []

    async def clamd(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        assert await reader.readexactly(10) == b"zINSTREAM\0"
        data = b""
        while True:
            (n,) = struct.unpack("!I", await reader.readexactly(4))
            if n == 0:
                break
            data += await reader.readexactly(n)
        received.append(data)
        found = scanning.EICAR in data
        writer.write(b"stream: Eicar-Signature FOUND\0" if found else b"stream: OK\0")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(clamd, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        scanner = scanning.ClamdScanner("127.0.0.1", port)
        big = b"a" * (scanning.CHUNK * 2 + 5)
        assert await scanner.scan(big) == scanning.ScanResult(True)
        assert received[-1] == big
        bad = await scanner.scan(scanning.EICAR)
        assert not bad.clean and bad.signature == "Eicar-Signature"
    with pytest.raises(scanning.ScannerUnavailable):
        await scanning.ClamdScanner("127.0.0.1", port, timeout=2).scan(b"x")  # nobody listens
