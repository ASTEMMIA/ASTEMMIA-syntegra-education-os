"""Certificate reissue for past students (ADR-058)."""

import hashlib
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.certificates import api as cert
from syntegra.certificates import reissue
from syntegra.certificates.models import Certificate, ReissueApplication
from syntegra.core.clock import utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, TooManyRequests, ValidationFailed
from syntegra.governance import api as governance
from syntegra.learners import api as lrn
from syntegra.mdm import api as mdm
from syntegra.mdm.domain import IdentifierScheme
from syntegra.mdm.models import Person
from syntegra.notifications.models import Notification
from syntegra.platform.identity import DevIdentity, IdentityRecord, names_match
from syntegra.platform.models import OutboundEmail
from syntegra.platform.scanning import EICAR, DevScanner
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_certificates import _lists, _world
from tests.integration.test_staff import CRYPTO, as_

RAW = {PLATFORM_BYPASS: True}
PDF = b"%PDF-1.7 affidavit"
PNG = b"\x89PNG\r\n\x1a\n police"
ADA_NIN, BAYO_NIN, BAYO_BVN = "12345678901", "22233344455", "22299988877"


class Store:
    """An in-memory document store."""

    def __init__(self):
        self.files = {}

    async def put(self, key, data, *, content_type, sha256):
        assert hashlib.sha256(data).hexdigest() == sha256
        self.files[key] = data

    async def get(self, key):
        return self.files[key]


def docs(affidavit=PDF, police=PNG):
    return [
        reissue.Document("affidavit", "affidavit.pdf", affidavit),
        reissue.Document("police_report", "police.png", police),
    ]


def form(**kw):
    base = dict(
        authority="NG-AB",
        full_name="Ada Okafor",
        date_of_birth=date(2015, 1, 1),
        nin=ADA_NIN,
        bvn=None,
        email="ada.okafor@example.com",
        phone="08031112222",
        reason="lost",
        circumstances="Lost when our house flooded in August; reported to the police.",
        certificate_no=None,
        declaration=True,
    )
    base.update(kw)
    return reissue.ApplyIn(**base)


async def _issued(sm, world):
    """Ada and Bayo hold Primary School Leaving Certificates; the State charges ₦5,000 and
    lists two statutory bodies; Ada's NIN is on her record."""
    a = await _lists(sm, await _world(sm, world))
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await cert.decide(s, a.round.id, a.p6["Bayo"], "award", "Hospital letter seen and kept.")
        await cert.submit(s, a.round.id)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        v = await cert.approve(s, a.round.id)
        a.numbers = {c.name.split()[0]: c.certificate_no for c in v.candidates if c.certificate_no}
        await governance.set_config(
            s, scope_node_id=root, key=reissue.FEE_SETTING, value={"amount_minor": 500000}
        )
        await governance.set_config(
            s,
            scope_node_id=root,
            key=reissue.NOTICE_SETTING,
            value={"emails": ["exams@ministry.example", "registry@subeb.example", "nonsense"]},
        )
    async with sm() as s, s.begin(), as_(a, scope=root):
        for name, nin in (("Ada", ADA_NIN),):
            learner = await lrn.get_learner(s, a.p6[name])
            await mdm.add_identifier(
                s, CRYPTO, learner.person_id, mdm.IdentifierIn(IdentifierScheme.NIN, nin)
            )
        await s.flush()
    a.identity = DevIdentity(live=True)
    a.identity.nins[ADA_NIN] = IdentityRecord("Ada", "Okafor", None, date(2015, 1, 1))
    a.store, a.scanner = Store(), DevScanner()
    return a


async def _apply(sm, a, data=None, documents=None, client="10.0.0.1"):
    async with sm() as s, s.begin():
        return await reissue.apply(
            s, CRYPTO, a.store, a.scanner, data or form(), documents or docs(),
            client_address=client,
        )  # fmt: skip


async def _code(sm, reference):
    async with sm() as s:
        body = (
            (
                await s.execute(
                    select(OutboundEmail.body)
                    .where(OutboundEmail.ref == reference, OutboundEmail.purpose == "reissue-code")
                    .order_by(OutboundEmail.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
    return body.split("code is ")[1][:6]


async def _confirm(sm, a, started, code=None, authority="NG-AB"):
    async with sm() as s, s.begin():
        return await reissue.confirm(
            s, CRYPTO, a.identity, authority=authority, reference=started.reference,
            token=started.token, code=code or await _code(sm, started.reference),
        )  # fmt: skip


async def _row(sm, reference):
    async with sm() as s:
        return (
            await s.execute(
                select(ReissueApplication)
                .where(ReissueApplication.reference == reference)
                .execution_options(**RAW)
            )
        ).scalar_one()


def _number(like: str, seq: int) -> str:
    """A well-formed certificate number in the same series."""
    code, year, _ = like.rsplit("-", 2)
    return f"{code}-{year}-{seq:05d}{cert.check_digit(f'{year}{seq:05d}')}"


async def test_identity_port():
    from types import SimpleNamespace

    from syntegra.platform.identity import IdentityUnavailable, NotConfigured, build_identity

    assert isinstance(build_identity(SimpleNamespace(env="prod")), NotConfigured)
    assert isinstance(build_identity(SimpleNamespace(env="test")), DevIdentity)
    for call in (NotConfigured().nin, NotConfigured().bvn, DevIdentity(down=True).bvn):
        with pytest.raises(IdentityUnavailable):
            await call("12345678901")


def test_names():
    assert names_match("Ada Okafor", "Ada", "Okafor")
    assert names_match("ADA  NGOZI okafor", "Ada", "Okafor", "Ngozi")
    assert names_match("Adaeze O'Neil", "Adaeze", "ONeil")
    assert not names_match("Ada Okafor Smith", "Ada", "Okafor")  # adds a name
    assert not names_match("Ada", "Ada", "Okafor")  # leaves the family name out
    assert not names_match("", "", "")


async def test_automatic_reissue(sm, world, app):
    """All checks pass: pay, and the worker issues, emails the PDF and tells the authorities."""
    a = await _issued(sm, world)
    async with sm() as s:
        [offer] = await reissue.authorities(s)
        assert (offer.code, offer.fee_minor) == ("NG-AB", 500000)
    started = await _apply(sm, a)
    assert started.reference.startswith("RI-") and len(started.token) > 20
    row = await _row(sm, started.reference)
    assert (
        row.status == "unconfirmed"
        and row.nin_suffix == "8901"
        and ADA_NIN.encode() not in (row.nin_enc)
    )
    # A wrong code is counted; five wrong and the application is locked.
    async with sm() as s, s.begin():
        assert await reissue.confirm(
            s, CRYPTO, a.identity, authority="NG-AB", reference=started.reference,
            token=started.token, code="000000",
        ) is None  # fmt: skip
    assert (await _row(sm, started.reference)).code_attempts == 1
    with pytest.raises(NotFound):
        async with sm() as s, s.begin():
            await reissue.confirm(
                s, CRYPTO, a.identity, authority="NG-AB", reference=started.reference,
                token="wrong-token-wrong-token", code="000000",
            )  # fmt: skip
    view = await _confirm(sm, a, started)
    assert view.status == "payment" and view.fee_minor == 500000
    row = await _row(sm, started.reference)
    assert {c["code"]: c["outcome"] for c in row.checks} == {
        "email": "pass", "nin_nimc": "pass", "record": "pass", "certificate": "pass",
        "velocity": "pass", "recent": "pass", "documents": "pass",
    }  # fmt: skip
    with pytest.raises(Conflict, match="already confirmed"):
        await _confirm(sm, a, started, code="123456")
    # Paying: a pending payment into the authority's account, confirmed by the gateway.
    async with sm() as s, s.begin():
        _appl, t, ref = await reissue.start_payment(
            s, authority="NG-AB", reference=started.reference, token=started.token
        )
    from syntegra.billing import api as bil
    from syntegra.core.context import RequestContext, use_context

    async with sm() as s:
        assert (await reissue.process(sm, "https://x"))["issued"] == 0  # not paid yet
    async with sm() as s, s.begin():
        with use_context(RequestContext(t.id, t.root_scope_node_id, None, system=True)):
            await bil.gateway_result(s, "paystack", ref, 500000, "NGN", True)
    async with sm() as s, s.begin():
        with pytest.raises(Conflict, match=r"not waiting for payment|already paid"):
            await reissue.start_payment(
                s, authority="NG-AB", reference=started.reference, token=started.token
            )
    assert (await reissue.process(sm, "https://x"))["issued"] == 1
    row = await _row(sm, started.reference)
    assert row.status == "issued" and row.new_certificate_id and row.paid_at
    async with sm() as s:
        old = (
            await s.execute(
                select(Certificate)
                .where(Certificate.certificate_no == a.numbers["Ada"])
                .execution_options(**RAW)
            )
        ).scalar_one()
        new = await s.get(Certificate, row.new_certificate_id, execution_options=RAW)
        assert old.status == "superseded" and old.superseded_by == new.id
        assert new.supersedes_id == old.id and new.status == "valid"
        mails = {
            m.purpose: m
            for m in (
                await s.execute(select(OutboundEmail).where(OutboundEmail.ref == row.reference))
            ).scalars()
        }
        sent = mails["reissue-certificate"]
        assert sent.to_address == "ada.okafor@example.com"
        assert sent.attachment_name == f"{new.certificate_no}.pdf"
        assert sent.attachment.startswith(b"%PDF-1.7") and new.certificate_no in sent.body
        notices = sorted(
            m.to_address
            for m in (
                await s.execute(
                    select(OutboundEmail).where(OutboundEmail.purpose == "reissue-notice")
                )
            ).scalars()
        )
        assert notices == ["exams@ministry.example", "registry@subeb.example"]
        notice = mails["reissue-notice"].body
        assert "receipt RCT-" in notice and "gateway reference SYN-" in notice
        assert "₦5,000.00 NGN" in notice and a.numbers["Ada"] in notice
        told = set(
            (
                await s.execute(
                    select(Notification.user_id)
                    .where(Notification.title == f"Certificate reissued: {new.certificate_no}")
                    .execution_options(**RAW)
                )
            ).scalars()
        )
        assert {a.cert1, a.cert2, a.reg} <= told
    async with sm() as s:
        v = await reissue.status(
            s, authority="NG-AB", reference=started.reference, token=started.token
        )
        assert v.status == "issued" and v.new_certificate_no == new.certificate_no
    # Sending the email clears the attachment from the database.
    from syntegra.platform.email import DevEmailSender, dispatch_once

    sender = DevEmailSender()
    await dispatch_once(sm, sender, from_address="no-reply@x")
    [m] = [m for m in sender.sent if m.purpose == "reissue-certificate"]
    assert m.attachment.filename.endswith(".pdf")
    async with sm() as s:
        cleared = (
            await s.execute(
                select(OutboundEmail.attachment).where(
                    OutboundEmail.purpose == "reissue-certificate"
                )
            )
        ).scalar_one()
        assert cleared is None


async def test_refusals(sm, world):
    a = await _issued(sm, world)
    # The form.
    for bad, why in (
        (form(authority="NOPE"), "organisation"),
        (form(full_name="Ada"), "full name"),
        (form(date_of_birth=date(2030, 1, 1)), "not possible"),
        (form(nin="123"), "NIN is 11 digits"),
        (form(date_of_birth=date(2000, 1, 1)), "BVN is needed"),
        (form(bvn="12"), "BVN is 11 digits"),
        (form(email="not-an-email"), "email address"),
        (form(reason="stolen"), "lost or misplaced"),
        (form(circumstances="short"), "how and when"),
        (form(certificate_no="BAD-1"), "right form"),
        (form(declaration=False), "declare"),
    ):
        with pytest.raises((ValidationFailed, NotFound), match=why):
            await _apply(sm, a, bad)
    with pytest.raises(ValidationFailed, match="affidavit of loss and the police report"):
        await _apply(sm, a, documents=docs()[:1])
    with pytest.raises(ValidationFailed, match="PDF, JPEG or PNG"):
        await _apply(sm, a, documents=docs(affidavit=b"MZ executable"))
    with pytest.raises(ValidationFailed, match="at most 5 MB"):
        await _apply(sm, a, documents=docs(affidavit=b""))
    with pytest.raises(ValidationFailed, match="malware"):
        await _apply(sm, a, documents=docs(police=PNG + EICAR))
    # An organisation whose authority has set no fee does not offer it.
    async with sm() as s:
        national = (await governance.get_tenant(s, world.ng_tenant)).code
    with pytest.raises(Conflict, match="does not offer"):
        await _apply(sm, a, form(authority=national))


async def test_checks_reject_without_saying_why(sm, world):
    a = await _issued(sm, world)
    # NIMC knows the NIN under another name.
    a.identity.nins["99999999999"] = IdentityRecord("Ngozi", "Obi", None, date(2015, 1, 1))
    s1 = await _apply(sm, a, form(nin="99999999999"))
    v = await _confirm(sm, a, s1)
    assert v.status == "rejected" and reissue.NOT_MATCHED in v.message
    outcomes = {c["code"]: c["outcome"] for c in (await _row(sm, s1.reference)).checks}
    # One failure rejects, even though the name and date of birth alone match Ada's record.
    assert outcomes["nin_nimc"] == "fail" and outcomes["record"] == "review"
    # NIMC does not know the NIN at all.
    s2 = await _apply(sm, a, form(nin="88888888888", email="b@example.com"))
    assert (await _confirm(sm, a, s2)).status == "rejected"
    # A certificate number that is not the person's.
    s3 = await _apply(sm, a, form(certificate_no=a.numbers["Bayo"], email="c@example.com"))
    assert (await _confirm(sm, a, s3)).status == "rejected"
    # Too many applications for one NIN in 30 days.
    for n in range(2):
        await _apply(sm, a, form(email=f"x{n}@example.com"), client=f"10.0.1.{n}")
    with pytest.raises(TooManyRequests, match="NIN"):
        await _apply(sm, a, form(email="d@example.com"), client="10.0.1.9")
    # Too many from one connection in a day.
    for n in range(reissue.PER_CLIENT_DAY):
        data = form(nin=f"6666666666{n}", email=f"f{n}@example.com")
        await _apply(sm, a, data, client="8.8.8.8")
    with pytest.raises(TooManyRequests, match="connection"):
        await _apply(sm, a, form(nin="66666666669", email="g@example.com"), client="8.8.8.8")


async def _adult_bayo(sm, a):
    """Bayo is 21 on his record; NIMC and NIBSS know him."""
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        person_id = (await lrn.get_learner(s, a.p6["Bayo"])).person_id
        await s.execute(
            update(Person).where(Person.id == person_id).values(date_of_birth=date(2005, 1, 2))
        )
    bayo = IdentityRecord("Bayo", "Okafor", None, date(2005, 1, 2))
    a.identity.nins[BAYO_NIN] = bayo
    a.identity.bvns[BAYO_BVN] = bayo
    return person_id


def adult(**kw):
    base = dict(
        full_name="Bayo Okafor",
        date_of_birth=date(2005, 1, 2),
        nin=BAYO_NIN,
        bvn=BAYO_BVN,
        email="bayo@example.com",
    )
    return form(**(base | kw))


async def test_review_by_the_authority(sm, world):
    """Bayo's NIN is not on his record: the record matches by name and date of birth only, and
    his documents are still being scanned, so the authority reviews before payment."""
    a = await _issued(sm, world)
    root = a.tenant.root_scope_node_id
    await _adult_bayo(sm, a)
    a.scanner.down = True
    started = await _apply(sm, a, adult())
    a.scanner.down = False
    v = await _confirm(sm, a, started)
    assert v.status == "review"
    row = await _row(sm, started.reference)
    outcomes = {c["code"]: c["outcome"] for c in row.checks}
    assert outcomes["bvn_nibss"] == "pass" and outcomes["bvn_nin"] == "pass"
    assert outcomes["record"] == "review" and outcomes["documents"] == "review"
    async with sm() as s:
        told = (
            (
                await s.execute(
                    select(Notification.user_id)
                    .where(Notification.title == f"Certificate reissue to review: {row.reference}")
                    .execution_options(**RAW)
                )
            )
            .scalars()
            .all()
        )
        assert set(told) == {a.cert1, a.cert2}
    async with sm() as s, s.begin():
        with pytest.raises(Conflict, match="not waiting for payment"):
            await reissue.start_payment(
                s, authority="NG-AB", reference=started.reference, token=started.token
            )
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Forbidden):
            await reissue.applications(s)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        [listed] = await reissue.applications(s)
        assert listed.nin == "•••••••4455" and listed.bvn == "•••••••"
        assert listed.certificate_no == a.numbers["Bayo"] and listed.school
        assert {d["kind"] for d in listed.documents} == {"affidavit", "police_report"}
        assert all("blob_key" not in d for d in listed.documents)
        with pytest.raises(Conflict, match="malware check"):
            await reissue.document(s, a.store, row.id, "affidavit")
        with pytest.raises(NotFound):
            await reissue.document(s, a.store, row.id, "passport")
        with pytest.raises(ValidationFailed, match="reason"):
            await reissue.decide(s, row.id, approve=True, note="ok")
        view = await reissue.decide(s, row.id, approve=True, note="Called the school; it is him.")
        assert view.status == "payment" and view.decided_by
        with pytest.raises(Conflict, match="payment"):
            await reissue.decide(s, row.id, approve=False, note="Changed my mind")
        assert (await reissue.application(s, row.id)).reference == row.reference
        with pytest.raises(NotFound):
            await reissue.application(s, uuid.uuid4())
    async with sm() as s:
        [subject] = (
            (
                await s.execute(
                    select(OutboundEmail.subject).where(OutboundEmail.purpose == "reissue-decision")
                )
            )
            .scalars()
            .all()
        )
        assert "pay the fee" in subject


async def _twin(sm, a, seq, session_name="2025/2026"):
    """A second certificate for Ada, in the same series."""
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        first = (
            await s.execute(
                select(Certificate)
                .where(Certificate.certificate_no == a.numbers["Ada"])
                .execution_options(**RAW)
            )
        ).scalar_one()
        twin = Certificate(
            certificate_no=_number(a.numbers["Ada"], seq),
            learner_id=first.learner_id,
            qualification_id=first.qualification_id,
            round_id=first.round_id,
            institution_id=first.institution_id,
            issued_on=first.issued_on,
            content={**first.content, "session": session_name},
            content_hash=first.content_hash,
            vc_json=first.vc_json,
            signature=first.signature,
            code_hash=bytes([seq % 256]) * 32,
            scope_node_id=first.scope_node_id,
        )
        s.add(twin)
        await s.flush()
        return first, twin


async def test_refused_after_review_and_choices(sm, world):
    a = await _issued(sm, world)
    root = a.tenant.root_scope_node_id
    first, twin = await _twin(sm, a, 99999)
    started = await _apply(sm, a)
    v = await _confirm(sm, a, started)
    assert v.status == "choose" and {c.certificate_id for c in v.choices} == {first.id, twin.id}
    key = dict(authority="NG-AB", reference=started.reference, token=started.token)
    async with sm() as s, s.begin():
        with pytest.raises(NotFound):
            await reissue.choose(s, **key, certificate_id=uuid.uuid4())
        v = await reissue.choose(s, **key, certificate_id=twin.id)
        assert v.status == "payment" and v.choices == []
        with pytest.raises(Conflict, match="nothing to choose"):
            await reissue.choose(s, **key, certificate_id=twin.id)
    # Another application for the certificate already in hand: rejected (one at a time).
    again = form(email="again@example.com", certificate_no=twin.certificate_no)
    s2 = await _apply(sm, a, again, client="10.0.0.2")
    assert (await _confirm(sm, a, s2)).status == "rejected"
    outcomes = {c["code"]: c["outcome"] for c in (await _row(sm, s2.reference)).checks}
    assert outcomes["velocity"] == "fail"
    # NIMC is down: the other certificate goes to review, and the authority refuses it.
    a.identity.down = True
    other = form(email="third@example.com", certificate_no=first.certificate_no)
    s3 = await _apply(sm, a, other, client="10.0.0.3")
    v3 = await _confirm(sm, a, s3)
    a.identity.down = False
    assert v3.status == "review"
    row = await _row(sm, s3.reference)
    assert {c["code"]: c["outcome"] for c in row.checks}["nin_nimc"] == "review"
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        out = await reissue.decide(s, row.id, approve=False, note="Applied twice; see the other")
        assert out.status == "refused"
    async with sm() as s:
        v = await reissue.status(s, authority="NG-AB", reference=s3.reference, token=s3.token)
        assert v.status == "refused" and v.fee_minor is None


async def test_choose_rejects_a_second_application(sm, world, client):
    a = await _issued(sm, world)
    first, _twin_cert = await _twin(sm, a, 99998)
    held = await _apply(sm, a, form(certificate_no=a.numbers["Ada"]), client="10.0.3.1")
    assert (await _confirm(sm, a, held)).status == "payment"
    second = await _apply(sm, a, form(email="dup@example.com"), client="10.0.3.2")
    assert (await _confirm(sm, a, second)).status == "choose"
    key = {"authority": "NG-AB", "reference": second.reference, "token": second.token}
    r = await client.post(
        "/v1/public/certificate-reissue/choose", json=key | {"certificate_id": str(first.id)}
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"


async def test_codes_and_expiry(sm, world):
    a = await _issued(sm, world)
    started = await _apply(sm, a)
    key = dict(authority="NG-AB", reference=started.reference, token=started.token)
    async with sm() as s, s.begin():
        with pytest.raises(TooManyRequests, match="wait a minute"):
            await reissue.new_code(s, **key)
        await s.execute(
            update(ReissueApplication)
            .values(code_expires_at=utcnow() + timedelta(minutes=2))
            .execution_options(**RAW)
        )
    async with sm() as s, s.begin():
        await reissue.new_code(s, **key)
    async with sm() as s, s.begin():
        await s.execute(
            update(ReissueApplication)
            .values(code_attempts=reissue.CODE_TRIES)
            .execution_options(**RAW)
        )
    with pytest.raises(Conflict, match="too many wrong codes"):
        await _confirm(sm, a, started)
    async with sm() as s, s.begin():
        await s.execute(
            update(ReissueApplication)
            .values(code_attempts=0, code_expires_at=utcnow() - timedelta(minutes=1))
            .execution_options(**RAW)
        )
    with pytest.raises(Conflict, match="expired"):
        await _confirm(sm, a, started)
    out = await reissue.process(sm, "https://x", now=utcnow() + timedelta(hours=25))
    assert out["expired"] == 1
    async with sm() as s:
        assert (await reissue.status(s, **key)).status == "expired"
    async with sm() as s, s.begin():
        with pytest.raises(Conflict, match="already confirmed"):
            await reissue.new_code(s, **key)


async def _paid(sm, a, data=None, client="10.0.9.1"):
    from syntegra.billing import api as bil
    from syntegra.core.context import RequestContext, use_context

    started = await _apply(sm, a, data, client=client)
    await _confirm(sm, a, started)
    async with sm() as s, s.begin():
        _x, t, ref = await reissue.start_payment(
            s, authority="NG-AB", reference=started.reference, token=started.token
        )
        with use_context(RequestContext(t.id, t.root_scope_node_id, None, system=True)):
            await bil.gateway_result(s, "paystack", ref, 500000, "NGN", True)
    return started


async def test_edges(sm, world, app, client, monkeypatch):
    a = await _issued(sm, world)
    root = a.tenant.root_scope_node_id
    # Development answers are never proof: the authority reviews.
    a.identity.live = False
    s1 = await _apply(sm, a, client="10.0.2.1")
    assert (await _confirm(sm, a, s1)).status == "review"
    a.identity.live = True
    # An adult whose BVN NIBSS does not know: rejected.
    bayo = await _adult_bayo(sm, a)
    s2 = await _apply(sm, a, adult(bvn="12121212121"), client="10.0.2.2")
    assert (await _confirm(sm, a, s2)).status == "rejected"
    # NIBSS in development: never proof either.
    a.identity.live = False
    s2b = await _apply(sm, a, adult(email="bayo.dev@example.com"), client="10.0.2.8")
    assert (await _confirm(sm, a, s2b)).status == "review"
    a.identity.live = True
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        await reissue.decide(s, (await _row(sm, s2b.reference)).id, approve=False,
                             note="Development answer only")  # fmt: skip
    # A name and date of birth that match no certificate holder, and a NIN not on record.
    a.identity.nins["31313131313"] = IdentityRecord("Zainab", "Bello", None, date(2012, 5, 5))
    zainab = form(full_name="Zainab Bello", date_of_birth=date(2012, 5, 5), nin="31313131313",
                  email="z@example.com")  # fmt: skip
    s3 = await _apply(sm, a, zainab, client="10.0.2.3")
    assert (await _confirm(sm, a, s3)).status == "rejected"
    # Ada's certificate is reissued; an application quoting the old number finds the new one,
    # reissued in the last year: review.
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        row = await _row(sm, s1.reference)
        await reissue.decide(s, row.id, approve=False, note="Development answer only")
    await _paid(sm, a, client="10.0.2.4")
    assert (await reissue.process(sm, "http://t"))["issued"] == 1
    quoting_old = form(certificate_no=a.numbers["Ada"], email="ada2@example.com")
    s5 = await _apply(sm, a, quoting_old, client="10.0.2.5")
    assert (await _confirm(sm, a, s5)).status == "review"
    outcomes = {c["code"]: c["outcome"] for c in (await _row(sm, s5.reference)).checks}
    assert outcomes["recent"] == "review" and outcomes["certificate"] == "pass"
    # Approving needs a matched certificate.
    async with sm() as s, s.begin():
        await s.execute(
            update(ReissueApplication)
            .where(ReissueApplication.reference == s5.reference)
            .values(certificate_id=None)
            .execution_options(**RAW)
        )
    row5 = await _row(sm, s5.reference)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        with pytest.raises(Conflict, match="no certificate"):
            await reissue.decide(s, row5.id, approve=True, note="Looks right to me")
    # Revoked between payment and issue: back to the authority.
    async with sm() as s, s.begin(), as_(a, scope=root):
        await mdm.add_identifier(s, CRYPTO, bayo, mdm.IdentifierIn(IdentifierScheme.NIN, BAYO_NIN))
        await s.flush()
    s6 = await _paid(sm, a, adult(email="bayo2@example.com"), "10.0.2.6")
    for status in ("revoked", None):
        async with sm() as s, s.begin():
            await s.execute(
                update(Certificate)
                .where(Certificate.certificate_no == a.numbers["Bayo"])
                .values(status=status or "valid")
                .execution_options(**RAW)
            )
        if status:
            assert (await reissue.process(sm, "http://t"))["issued"] == 0
            assert (await _row(sm, s6.reference)).status == "review"
    # Through the API: the authority approves the reviewed one.
    r = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": "cert2@state.example"}
    )
    auth = {
        "Authorization": f"Bearer {r.json()['access_token']}",
        "X-Scope-Node-Id": str(root),
        "Idempotency-Key": "k1",
    }
    row6 = await _row(sm, s6.reference)
    r = await client.post(
        f"/v1/certificate-reissues/{row6.id}/decide",
        json={"approve": True, "note": "Checked with the school"},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["status"] == "payment"
    async with sm() as s:
        subjects = (
            (
                await s.execute(
                    select(OutboundEmail.subject).where(OutboundEmail.ref == s6.reference)
                )
            )
            .scalars()
            .all()
        )
        assert f"Certificate reissue {s6.reference}: approved" in subjects  # not asked to pay again
    assert (await reissue.process(sm, "http://t"))["issued"] == 1
    # A new code once a minute has passed.
    s7 = await _apply(sm, a, form(nin="41414141414", email="n@example.com"), client="10.0.2.7")
    async with sm() as s, s.begin():
        await s.execute(
            update(ReissueApplication)
            .where(ReissueApplication.reference == s7.reference)
            .values(code_expires_at=utcnow() + timedelta(minutes=5))
            .execution_options(**RAW)
        )
    key7 = {"authority": "NG-AB", "reference": s7.reference, "token": s7.token}
    assert (await client.post("/v1/public/certificate-reissue/code", json=key7)).status_code == 202
    # The live gateway: the authority's own account, or a clear refusal.
    async with sm() as s, s.begin():
        await s.execute(
            update(ReissueApplication)
            .where(ReissueApplication.reference == s7.reference)
            .values(status="payment")
            .execution_options(**RAW)
        )
    key6 = key7
    monkeypatch.setattr(app.state.settings, "payment_gateway", "paystack")
    r = await client.post("/v1/public/certificate-reissue/pay", json=key6)
    assert r.status_code == 409 and "payment account" in r.text, r.text
    from syntegra.billing import channels as ch
    from syntegra.platform.payments import Checkout, PaystackGateway

    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        await ch.set_account(s, CRYPTO.cipher, root, ch.AccountIn(["card"], "sk_test_" + "c" * 40))

    async def fake_checkout(self, **kw):
        return Checkout(f"https://checkout.paystack.com/{kw['reference']}", kw["reference"])

    monkeypatch.setattr(PaystackGateway, "checkout", fake_checkout)
    r = await client.post("/v1/public/certificate-reissue/pay", json=key6)
    assert r.status_code == 201 and r.json()["authorization_url"].startswith("https://checkout")


async def test_http(client, app, sm, world):
    """The public pages and the authority's, through the API; paid on the dev gateway."""
    a = await _issued(sm, world)
    app.state.identity = a.identity
    app.state.document_store = a.store
    r = await client.get("/v1/public/certificate-reissue/authorities")
    assert r.json()["items"] == [{"code": "NG-AB", "name": a.tenant.name, "fee_minor": 500000}]
    fields = {
        "authority": "NG-AB",
        "full_name": "Ada Okafor",
        "date_of_birth": "2015-01-01",
        "nin": ADA_NIN,
        "email": "ada.okafor@example.com",
        "phone": "08031112222",
        "reason": "lost",
        "circumstances": "Lost when our house flooded in August; reported to the police.",
        "declaration": "true",
        "captcha_token": "dev-ok",
    }
    files = {
        "affidavit": ("affidavit.pdf", PDF, "application/pdf"),
        "police_report": ("police.png", PNG, "image/png"),
    }
    url = "/v1/public/certificate-reissue"
    r = await client.post(url, data=fields | {"captcha_token": "x"}, files=files)
    assert r.status_code == 422 and "CAPTCHA" in r.text
    r = await client.post(url, data=fields, files=files)
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    key = {"authority": "NG-AB", "reference": r.json()["reference"], "token": r.json()["token"]}
    r = await client.post(f"{url}/confirm", json=key | {"code": "000000"})
    assert r.status_code == 422 and "five tries" in r.text
    assert (await _row(sm, key["reference"])).code_attempts == 1  # kept, not rolled back
    assert (await client.post(f"{url}/code", json=key)).status_code == 429  # within the minute
    code = await _code(sm, key["reference"])
    r = await client.post(f"{url}/confirm", json=key | {"code": code})
    assert r.status_code == 200 and r.json()["status"] == "payment", r.text
    r = await client.post(f"{url}/status", json=key)
    assert r.json()["status"] == "payment" and r.json()["fee_minor"] == 500000
    r = await client.post(f"{url}/status", json=key | {"token": "x" * 20})
    assert r.status_code == 404
    r = await client.post(f"{url}/pay", json=key)
    assert r.status_code == 201 and r.json()["authorization_url"].startswith("/app/pay/dev/")
    ref = r.json()["payment_reference"]
    assert (await client.post(f"/v1/payments/dev/{ref}/complete")).status_code == 200
    assert (await reissue.process(sm, "http://t"))["issued"] == 1
    r = await client.post(f"{url}/status", json=key)
    assert r.json()["status"] == "issued" and r.json()["new_certificate_no"]
    r = await client.post(f"{url}/choose", json=key | {"certificate_id": str(uuid.uuid4())})
    assert r.status_code == 409

    # The certificate authority's pages.
    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    authority = await login("cert1@state.example", a.tenant.root_scope_node_id)
    registrar = await login("registrar@central.example", a.school)
    assert (await client.get("/v1/certificate-reissues", headers=registrar)).status_code == 403
    r = await client.get("/v1/certificate-reissues?status=issued", headers=authority)
    [row] = r.json()["items"]
    assert row["status"] == "issued" and row["new_certificate_no"]
    r = await client.get(f"/v1/certificate-reissues/{row['id']}", headers=authority)
    assert r.json()["reference"] == key["reference"]
    doc = f"/v1/certificate-reissues/{row['id']}/documents"
    r = await client.get(f"{doc}/affidavit", headers=authority)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-disposition"].startswith("attachment")
    r = await client.post(
        f"/v1/certificate-reissues/{row['id']}/decide",
        json={"approve": True, "note": "Too late to decide"},
        headers=authority | {"Idempotency-Key": "d1"},
    )
    assert r.status_code == 409
    # A tampered document is refused.
    stored = (await _row(sm, key["reference"])).documents
    a.store.files[next(d["blob_key"] for d in stored if d["kind"] == "police_report")] = b"x"
    r = await client.get(f"{doc}/police_report", headers=authority)
    assert r.status_code == 409 and "fingerprint" in r.text


async def test_secure_qr_code(sm, world, client):
    """The reissued certificate's QR code carries the authority's signature over its number,
    fingerprint, date and the number it replaces; verification checks it."""
    a = await _issued(sm, world)
    started = await _paid(sm, a)
    assert (await reissue.process(sm, "http://t"))["issued"] == 1
    row = await _row(sm, started.reference)
    async with sm() as s:
        new = await s.get(Certificate, row.new_certificate_id, execution_options=RAW)
        old = await s.get(Certificate, new.supersedes_id, execution_options=RAW)
    assert new.content["replaces"] == old.certificate_no
    data = cert.qr_data(new)
    assert "&c=" in data and "&s=" in data
    sig = data.rsplit("&s=", 1)[1]
    assert cert.qr_signature_ok(new, sig)
    assert not cert.qr_signature_ok(old, sig)  # another certificate's signature
    assert not cert.qr_signature_ok(new, sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB"))
    assert not cert.qr_signature_ok(new, "not base64 !")
    _name, pdf_bytes = cert.render_pdf(new)
    assert (
        b"Reissued: replaces certificate" in pdf_bytes and b"signed by the authority" in pdf_bytes
    )
    code = data.split("&c=")[1].split("&")[0]
    url = "/v1/verify"
    r = await client.post(url, json={"number": new.certificate_no, "code": code, "signature": sig})
    body = r.json()
    assert body["outcome"] == "valid" and body["qr_signed"] is True
    assert body["replaces"] == old.certificate_no
    r = await client.post(url, json={"number": new.certificate_no, "code": code,
                                     "signature": "A" * 86})  # fmt: skip
    assert r.json()["outcome"] == "invalid" and r.json()["replaces"] is None
    r = await client.post(url, json={"number": new.certificate_no, "code": code})
    assert r.json()["outcome"] == "valid" and r.json()["qr_signed"] is None
    # The lost certificate: superseded, whatever its QR code says.
    old_code = cert._code(old.id)
    r = await client.post(url, json={"number": old.certificate_no, "code": old_code})
    assert r.json()["outcome"] == "superseded"


async def test_settings_command(sm, world, engine, monkeypatch, capsys):
    from types import SimpleNamespace

    from syntegra import cli

    a = await _issued(sm, world)
    monkeypatch.setattr(cli, "make_engine", lambda url: engine)
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="x"))
    # The same values again change nothing (safe on every update).
    listed = ["exams@ministry.example", "registry@subeb.example", "nonsense"]
    assert await cli.reissue_settings("NG-AB", 5000, listed) == 0
    assert "₦5,000; 3 statutory" in capsys.readouterr().out
    assert await cli.reissue_settings("NG-AB", 5000, []) == 0
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        notices = await governance.resolve_config(
            s, a.tenant.root_scope_node_id, reissue.NOTICE_SETTING
        )
        assert notices == {"emails": listed}
    with pytest.raises(SystemExit, match="NOPE not found"):
        await cli.reissue_settings("NOPE", 1, [])


async def test_only_states_and_the_army_reissue(sm, world, monkeypatch):
    """A private school's own tenant sits under the State and inherits its settings: it is not
    a certificate authority and never offers reissue."""
    import dataclasses

    a = await _issued(sm, world)
    async with sm() as s:
        state = await governance.get_tenant(s, a.tenant.id)
    school = dataclasses.replace(state, code="INS-NG-000101", kind="institutional")

    async def tenants(_s):
        return [state, school]

    async def by_code(_s, code):
        return school if code == school.code else state

    monkeypatch.setattr(governance, "active_tenants", tenants)
    async with sm() as s:
        assert [x.code for x in await reissue.authorities(s)] == ["NG-AB"]
    monkeypatch.setattr(governance, "tenant_by_code", by_code)
    with pytest.raises(Conflict, match="does not offer"):
        await _apply(sm, a, form(authority=school.code))
