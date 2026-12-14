"""SMTP email for a test server (e.g. a Gmail account with an app password)."""

import smtplib
from typing import ClassVar

import pytest

from syntegra.platform import email as mail
from syntegra.platform.settings import Settings


class FakeSmtp:
    calls: ClassVar[list] = []
    refuse = False

    def __init__(self, host, port, timeout=None, context=None):
        FakeSmtp.calls.append(("connect", host, port, context is not None))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        FakeSmtp.calls.append(("quit",))

    def starttls(self, context=None):
        FakeSmtp.calls.append(("starttls",))

    def login(self, user, password):
        FakeSmtp.calls.append(("login", user, password))

    def send_message(self, msg):
        if FakeSmtp.refuse:
            raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no such user")})
        FakeSmtp.calls.append(("send", msg["From"], msg["To"], msg["Subject"], msg.get_content()))


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeSmtp.calls, FakeSmtp.refuse = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtp)


def settings(**kw):
    return Settings(env="staging", email_sender="smtp", **kw)


async def test_gmail_style_starttls_login_and_send():
    s = settings(
        smtp_host="smtp.gmail.com",
        smtp_username="school.test@gmail.com",
        smtp_password="abcd efgh ijkl mnop",
    )
    sender = mail.build_sender(s)
    assert isinstance(sender, mail.SmtpEmailSender)
    m = mail.Message("parent@example.com", "Your code", "Code 123456", "school.test@gmail.com")
    assert await sender.send(m) is None
    assert FakeSmtp.calls == [
        ("connect", "smtp.gmail.com", 587, False),
        ("starttls",),
        ("login", "school.test@gmail.com", "abcd efgh ijkl mnop"),
        ("send", "school.test@gmail.com", "parent@example.com", "Your code", "Code 123456\n"),
        ("quit",),
    ]


async def test_tls_from_the_start_on_465_and_no_login_without_a_user():
    sender = mail.build_sender(settings(smtp_host="mail.example.org", smtp_port=465))
    await sender.send(mail.Message("a@example.com", "s", "b", "n@example.org"))
    assert FakeSmtp.calls[0] == ("connect", "mail.example.org", 465, True)
    assert not any(c[0] in ("starttls", "login") for c in FakeSmtp.calls)


async def test_a_refused_recipient_is_permanent():
    FakeSmtp.refuse = True
    sender = mail.build_sender(settings(smtp_host="smtp.gmail.com"))
    with pytest.raises(mail.PermanentSendError):
        await sender.send(mail.Message("x@example.com", "s", "b", "n@example.org"))


def test_settings_are_checked_and_the_password_never_shown():
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        mail.build_sender(settings())
    with pytest.raises(RuntimeError, match="SMTP_PASSWORD"):
        mail.build_sender(settings(smtp_host="smtp.gmail.com", smtp_username="u@gmail.com"))
    s = settings(smtp_host="h", smtp_username="u", smtp_password="secret-pw")
    assert "secret-pw" not in repr(s)
