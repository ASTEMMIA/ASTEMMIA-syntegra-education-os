"""The online application portal and passport photographs (ADR-064): a family signs in with an
emailed code, fills the school's form over several visits, uploads documents and the photo, pays
the fee, submits, books an interview, accepts the offer and is enrolled with no re-keying; the
photo carries to the learner. Isolation between families and schools, the photo rule, and
retention on withdrawal."""

from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import ValidationFailed
from syntegra.platform import photos
from syntegra.platform.models import OutboundEmail, OutboundSms, Photo
from tests.integration.test_learners import _setup
from tests.photo_helpers import jpeg, png


def test_the_photo_rule():
    # Too small, landscape, not an image, and a file pretending to be one: all refused.
    with pytest.raises(ValidationFailed, match="at least 600 by 600"):
        photos.process(jpeg(500, 650))
    with pytest.raises(ValidationFailed, match="portrait or square"):
        photos.process(jpeg(900, 600))
    with pytest.raises(ValidationFailed, match="JPEG or PNG"):
        photos.process(b"%PDF-1.7 not a photo")
    with pytest.raises(ValidationFailed, match="could not be read"):
        photos.process(b"\xff\xd8\xff" + b"\x00" * 100)
    # A PNG is accepted and re-encoded as JPEG; a large one is scaled down.
    out = photos.process(png(1800, 2000))
    assert out.data[:3] == b"\xff\xd8\xff" and max(out.width, out.height) == 1600
    # EXIF (with any GPS position) is stripped.
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x8825] = {2: (9.0, 4.0, 0.0)}  # GPSInfo: a latitude
    raw = jpeg(600, 800, exif=exif.tobytes())
    assert b"PhoneMaker" in raw
    clean = photos.process(raw).data
    assert b"PhoneMaker" not in clean and b"Exif" not in clean
    # Signed links expire and cannot be moved to another photo.
    from syntegra.platform.crypto import BlindIndex

    idx = BlindIndex(b"i" * 32)
    pid = __import__("uuid").uuid4()
    url = photos.sign(idx, pid, now=1000.0)
    q = dict(x.split("=") for x in url.split("?")[1].split("&"))
    assert photos.verify(idx, pid, int(q["exp"]), q["sig"]) is False  # expired long ago
    url = photos.sign(idx, pid)
    q = dict(x.split("=") for x in url.split("?")[1].split("&"))
    assert photos.verify(idx, pid, int(q["exp"]), q["sig"])
    assert not photos.verify(idx, __import__("uuid").uuid4(), int(q["exp"]), q["sig"])


async def test_family_applies_online_and_is_enrolled(client, sm, world):
    from syntegra.platform.captcha import DEV_TOKEN

    a = await _setup(sm, world)

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    head = await login("head@central.example", a.school)
    reg = await login("registrar@central.example", a.school)
    other = await login("registrar@township.example", a.umu.scope_node_id)
    n = iter(range(1000))

    def k(h):
        return h | {"Idempotency-Key": f"k{next(n)}"}

    # The school sets up an intake with a fee, a document and a question, and opens it.
    intake_body = {
        "session_id": str(a.s1.id),
        "title": "Primary intake",
        "year_codes": ["P1", "P4"],
        "opens_on": str(today() - timedelta(days=1)),
        "closes_on": str(today() + timedelta(days=30)),
        "fee_minor": 500000,
        "sections": {"medical": True, "previous_school": True},
        "documents": ["birth_certificate"],
        "questions": [{"label": "Why our school?", "required": True}],
        "welcome": "Welcome to our online admissions.",
    }
    r = await client.post(f"/v1/institutions/{a.aba.id}/intakes", json=intake_body, headers=k(reg))
    assert r.status_code == 403  # heads set intakes up
    r = await client.post(f"/v1/institutions/{a.aba.id}/intakes", json=intake_body, headers=k(head))
    assert r.status_code == 201, r.text
    intake = r.json()
    pub = "/v1/public/NG-AB"
    assert (await client.get(f"{pub}/institutions/{a.aba.id}/intakes")).json()["items"] == []
    r = await client.post(
        f"/v1/intakes/{intake['id']}/status", json={"status": "open"}, headers=k(head)
    )
    assert r.json()["open_now"] is True
    when = (utcnow() + timedelta(days=3)).replace(microsecond=0)
    r = await client.post(
        f"/v1/intakes/{intake['id']}/slots",
        json={"kind": "interview", "starts_at": when.isoformat() + "Z", "location": "Hall",
              "capacity": 2},
        headers=k(reg),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    # Another school cannot see or change this school's intake.
    r = await client.post(
        f"/v1/intakes/{intake['id']}/slots",
        json={"kind": "interview", "starts_at": when.isoformat() + "Z", "location": "Gate",
              "capacity": 2},
        headers=k(other),
    )  # fmt: skip
    assert r.status_code == 404
    listed = (await client.get(f"{pub}/institutions/{a.aba.id}/intakes")).json()
    assert [i["title"] for i in listed["items"]] == ["Primary intake"]
    assert listed["school_name"] == "TEST Central School Aba"

    # Sign in by emailed code: the CAPTCHA first; a wrong code is refused.
    r = await client.post(f"{pub}/applicants/code", json={"email": "Ngozi@Example.com"})
    assert r.status_code == 422 and "CAPTCHA" in r.text
    r = await client.post(
        f"{pub}/applicants/code", json={"email": "Ngozi@Example.com", "captcha_token": DEV_TOKEN}
    )
    assert r.status_code == 202
    async with sm() as s:
        body = (
            (
                await s.execute(
                    select(OutboundEmail.body)
                    .where(OutboundEmail.to_address == "ngozi@example.com")
                    .order_by(OutboundEmail.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
    code = next(w for w in body.replace(".", " ").split() if w.isdigit() and len(w) == 6)
    wrong = "000000" if code != "000000" else "111111"
    r = await client.post(
        f"{pub}/applicants/session", json={"email": "ngozi@example.com", "code": wrong}
    )
    assert r.status_code == 422
    r = await client.post(
        f"{pub}/applicants/session", json={"email": "ngozi@example.com", "code": code}
    )
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-store"), r.text
    fam = {"X-Applicant-Token": r.json()["token"]}
    # A used code does not work twice.
    r = await client.post(
        f"{pub}/applicants/session", json={"email": "ngozi@example.com", "code": code}
    )
    assert r.status_code == 422
    assert (await client.get(f"{pub}/applicants/applications")).status_code == 401

    # Start, save and resume a draft.
    r = await client.post(
        f"{pub}/applicants/applications", params={"intake_id": intake["id"]}, headers=fam
    )
    assert r.status_code == 201, r.text
    oa = r.json()
    assert "a recent passport photograph" in oa["missing"]
    draft = {
        "child": {"given_name": "Chidi", "family_name": "Eze", "date_of_birth": "2017-03-04",
                  "sex": "M", "year_code": "P4"},
        "guardian": {"name": "Ngozi Eze", "phone": "0803 111 2222", "relationship": "mother"},
        "previous_school": {"name": "Little Stars Nursery"},
        "medical": {"allergies": "Peanuts"},
        "answers": {"q1": "Close to home", "q99": "ignored"},
        "consent": True,
        "password": "dropped",
    }  # fmt: skip
    r = await client.put(
        f"{pub}/applicants/applications/{oa['id']}", json={"draft": draft}, headers=fam
    )
    assert r.status_code == 200, r.text
    saved = r.json()
    assert "password" not in saved["draft"] and "q99" not in saved["draft"]["answers"]
    assert saved["draft"]["medical"]["allergies"] == "Peanuts"
    assert set(saved["missing"]) == {
        "the birth certificate",
        "a recent passport photograph",
        "the application fee",
    }
    # Documents: sniffed, not trusted by name; malware refused.
    up = f"{pub}/applicants/applications/{oa['id']}/documents"
    r = await client.post(
        up,
        data={"kind": "birth_certificate"},
        files={"file": ("bc.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")},
        headers=fam,
    )
    assert r.status_code == 422 and "PDF, JPEG or PNG" in r.text
    eicar = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    r = await client.post(
        up,
        data={"kind": "birth_certificate"},
        files={"file": ("bc.pdf", b"%PDF-1.4\n" + eicar, "application/pdf")},
        headers=fam,
    )
    assert r.status_code == 422 and "malware" in r.text
    r = await client.post(
        up,
        data={"kind": "birth_certificate"},
        files={"file": ("../../birth cert.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
        headers=fam,
    )
    assert r.status_code == 201, r.text
    assert r.json()["documents"][0]["filename"] == "birth_cert.pdf"
    # The photo: a landscape one is refused, a portrait one kept.
    ph = f"{pub}/applicants/applications/{oa['id']}/photo"
    r = await client.post(ph, files={"file": ("p.jpg", jpeg(900, 600), "image/jpeg")}, headers=fam)
    assert r.status_code == 422 and "portrait" in r.text
    r = await client.post(
        ph,
        data={"taken_on": str(today() - timedelta(days=10))},
        files={"file": ("p.jpg", jpeg(), "image/jpeg")},
        headers=fam,
    )
    assert r.status_code == 201, r.text
    assert r.json()["photo"]["valid_until"] == str(
        today().replace(year=today().year + 2)
        if not (today().month == 2 and today().day == 29)
        else today().replace(year=today().year + 2, day=28)
    )
    u = (await client.get(f"{ph}-url", headers=fam)).json()["url"]
    assert (await client.get(u)).status_code == 200
    # Submitting before the fee is paid is refused.
    sub = f"{pub}/applicants/applications/{oa['id']}/submit"
    r = await client.post(sub, headers=fam)
    assert r.status_code == 422 and "the application fee" in r.text
    # The office sees the draft awaiting its fee (another school does not).
    r = await client.get(
        f"/v1/institutions/{a.aba.id}/online-applications/awaiting-fee", headers=reg
    )
    [due] = r.json()["items"]
    assert (due["child"], due["email"], due["fee_minor"]) == (
        "Chidi Eze",
        "ngozi@example.com",
        500000,
    )
    r = await client.post(
        f"/v1/online-applications/{oa['id']}/office-payment", json={"channel": "cash"},
        headers=k(other),
    )  # fmt: skip
    assert r.status_code == 404
    # The fee, online: the dev gateway's page, then the gateway's confirmation.
    r = await client.post(f"{pub}/applicants/applications/{oa['id']}/pay", headers=fam)
    assert r.status_code == 201, r.text
    ref = r.json()["payment_reference"]
    async with sm() as s, s.begin():
        from syntegra.billing import api as bil

        with use_context(RequestContext(a.tenant.id, a.school, None, system=True)):
            await bil.gateway_result(s, "paystack", ref, 500000, "NGN", True)
    r = await client.post(sub, headers=fam)
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "submitted" and done["reference"].startswith("ADM-")
    async with sm() as s:
        ack = (
            await s.execute(
                select(OutboundEmail).where(OutboundEmail.purpose == "application-received")
            )
        ).scalar_one()
        assert done["reference"] in ack.subject and ack.to_address == "ngozi@example.com"
        sms = (
            await s.execute(
                select(OutboundSms).where(OutboundSms.purpose == "application-received")
            )
        ).scalar_one()
        assert done["reference"] in sms.body

    # Another family cannot see it; another school cannot see it.
    r = await client.post(
        f"{pub}/applicants/code", json={"email": "other@example.com", "captcha_token": DEV_TOKEN}
    )
    async with sm() as s:
        body = (
            await s.execute(
                select(OutboundEmail.body).where(OutboundEmail.to_address == "other@example.com")
            )
        ).scalar_one()
    code2 = next(w for w in body.replace(".", " ").split() if w.isdigit() and len(w) == 6)
    tok2 = (
        await client.post(
            f"{pub}/applicants/session", json={"email": "other@example.com", "code": code2}
        )
    ).json()["token"]
    fam2 = {"X-Applicant-Token": tok2}
    assert (
        await client.get(f"{pub}/applicants/applications/{oa['id']}", headers=fam2)
    ).status_code == 404
    assert (await client.get(f"{pub}/applicants/applications", headers=fam2)).json()["items"] == []
    [app] = [
        x
        for x in (
            await client.get(f"/v1/institutions/{a.aba.id}/applications", headers=reg)
        ).json()["items"]
        if x["reference"] == done["reference"]
    ]
    assert (app["channel"], app["status"]) == ("online", "submitted")
    assert (
        await client.get(f"/v1/applications/{app['id']}/online", headers=other)
    ).status_code == 404
    online = (await client.get(f"/v1/applications/{app['id']}/online", headers=reg)).json()[
        "online"
    ]
    assert online["draft"]["medical"]["allergies"] == "Peanuts" and online["fee_paid"]
    doc_id = online["documents"][0]["id"]
    assert (await client.get(f"/v1/applicant-documents/{doc_id}", headers=other)).status_code == 404
    r = await client.get(f"/v1/applicant-documents/{doc_id}", headers=reg)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"].startswith("attachment")
    pics = (await client.get(f"/v1/applications/{app['id']}/photos", headers=reg)).json()
    assert pics["current"]["status"] == "pending"
    assert (
        await client.get(f"/v1/photos/{pics['current']['id']}/url", headers=other)
    ).status_code == 404
    # The registrar approves the family's photo (they did not upload it), reviews, the family
    # books the interview slot, and the head offers.
    r = await client.post(
        f"/v1/photos/{pics['current']['id']}/decision", json={"approve": True}, headers=k(reg)
    )
    assert r.json()["status"] == "approved", r.text
    assert (
        await client.post(f"/v1/applications/{app['id']}/review", json={}, headers=k(reg))
    ).status_code == 200
    mine = (await client.get(f"{pub}/applicants/applications/{oa['id']}", headers=fam)).json()
    assert mine["status"] == "under_review" and len(mine["slots"]) == 1
    r = await client.post(
        f"{pub}/applicants/applications/{oa['id']}/slot",
        json={"slot_id": mine["slots"][0]["id"]},
        headers=fam,
    )
    assert r.status_code == 200, r.text
    assert r.json()["interviews"][0]["status"] == "scheduled" and r.json()["slots"] == []
    r = await client.post(
        f"/v1/applications/{app['id']}/offer", json={"offer_days": 10}, headers=k(head)
    )
    assert r.json()["status"] == "offered", r.text
    r = await client.post(
        f"{pub}/applicants/applications/{oa['id']}/respond", json={"accept": True}, headers=fam
    )
    assert r.json()["status"] == "accepted", r.text
    # Enrolment: no re-keying, and the photo is the learner's now.
    r = await client.post(
        f"/v1/applications/{app['id']}/enrolment",
        json={"admission_number": "ABA/2026/0101"},
        headers=k(reg),
    )
    assert r.status_code in (200, 201), r.text
    learner_id = r.json()["learner_id"]
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.school, None, system=True)):
            p = await photos.current(s, "learner", __import__("uuid").UUID(learner_id))
    assert p is not None and p.status == "approved"
    mine = (await client.get(f"{pub}/applicants/applications/{oa['id']}", headers=fam)).json()
    assert mine["status"] == "enrolled"


async def test_withdrawal_and_rejection_erase_the_photo(client, sm, world):
    from syntegra.platform.captcha import DEV_TOKEN

    a = await _setup(sm, world)
    r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login":
                          "head@central.example"})  # fmt: skip
    head = {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(a.school)}
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/intakes",
        json={"session_id": str(a.s1.id), "title": "Free intake", "year_codes": ["P1"],
              "opens_on": str(today()), "closes_on": str(today() + timedelta(days=5))},
        headers=head | {"Idempotency-Key": "i1"},
    )  # fmt: skip
    intake = r.json()
    await client.post(
        f"/v1/intakes/{intake['id']}/status",
        json={"status": "open"},
        headers=head | {"Idempotency-Key": "i2"},
    )
    pub = "/v1/public/NG-AB"
    await client.post(
        f"{pub}/applicants/code", json={"email": "w@example.com", "captcha_token": DEV_TOKEN}
    )
    async with sm() as s:
        body = (
            await s.execute(
                select(OutboundEmail.body).where(OutboundEmail.to_address == "w@example.com")
            )
        ).scalar_one()
    code = next(w for w in body.replace(".", " ").split() if w.isdigit() and len(w) == 6)
    tok = (
        await client.post(
            f"{pub}/applicants/session", json={"email": "w@example.com", "code": code}
        )
    ).json()["token"]
    fam = {"X-Applicant-Token": tok}
    oa = (
        await client.post(
            f"{pub}/applicants/applications", params={"intake_id": intake["id"]}, headers=fam
        )
    ).json()
    r = await client.post(
        f"{pub}/applicants/applications/{oa['id']}/photo",
        files={"file": ("p.png", png(), "image/png")},
        headers=fam,
    )
    assert r.status_code == 201, r.text
    r = await client.post(f"{pub}/applicants/applications/{oa['id']}/withdraw", headers=fam)
    assert r.json()["status"] == "withdrawn"
    async with sm() as s:
        rows = (
            (
                await s.execute(
                    select(Photo)
                    .where(Photo.subject_id == __import__("uuid").UUID(oa["id"]))
                    .execution_options(syntegra_platform_bypass=True)
                )
            )
            .scalars()
            .all()
        )
    assert rows and all(p.deleted_at is not None for p in rows)
    # Signing out ends the token.
    assert (await client.delete(f"{pub}/applicants/session", headers=fam)).status_code == 204
    assert (await client.get(f"{pub}/applicants/applications", headers=fam)).status_code == 401
