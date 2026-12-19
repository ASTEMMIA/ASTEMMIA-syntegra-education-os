"""The private education providers portal (ADR-054): accounts, sign-in with a second factor,
several schools per provider, documents, the regulator's requests, workspaces, and the security
properties each of those must keep."""

import re
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.iam import api as iam
from syntegra.iam import mfa
from syntegra.iam.tokens import issue_access_token
from syntegra.institutions import providers
from syntegra.institutions.models import (
    ApplicationDocument,
    Institution,
    PrivateProvider,
    RegistrationApplication,
)
from syntegra.platform.models import AuditEvent, OutboundEmail, OutboxEvent
from syntegra.platform.scanning import EICAR
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_private_registration import FORM, emailed_code
from tests.integration.test_tertiary_register import _abia


def raw(stmt):
    """Tests read rows directly, across tenants."""
    return stmt.execution_options(**{PLATFORM_BYPASS: True})


PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SCHOOL = {
    "name": "TEST Hilltop Academy",
    "lga": "Aba North",
    "levels": "Nursery; Primary",
    "address_line1": "2 School Lane",
    "town": "Aba",
    "postcode": "450001",
}
SIGN_UP = {
    "kind": "organisation",
    "name": "TEST Bright Future Schools Ltd",
    "cac_number": "RC 1234567",
    "contact_name": "Mrs Ada Okeke",
    "email": "Ada.Okeke@example.ng",
    "phone": "0803 555 0101",
    "captcha_token": "dev-ok",
}


async def _emails(sm, to: str, purpose: str | None = None) -> list[OutboundEmail]:
    async with sm() as s:
        stmt = (
            select(OutboundEmail).where(OutboundEmail.to_address == to).order_by(OutboundEmail.id)
        )
        if purpose:
            stmt = stmt.where(OutboundEmail.purpose == purpose)
        return list((await s.execute(raw(stmt))).scalars())


async def sign_up(client, sm, data=SIGN_UP) -> str:
    r = await client.post("/v1/public/NG-AB/providers", json=data)
    assert r.status_code == 202, r.text
    mail = await _emails(sm, data["email"].lower(), providers.PURPOSE)
    return re.search(r"code=([\w-]+)", mail[-1].body).group(1)


async def open_account(client, sm, data=SIGN_UP) -> None:
    code = await sign_up(client, sm, data)
    v = await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    assert v.status_code == 200 and v.json()["verified"] is True, v.text


async def _sign_in_code(client, sm, email: str) -> str:
    r = await client.post(
        "/v1/auth/provider/email-code", json={"tenant_code": "NG-AB", "email": email}
    )
    assert r.status_code == 202
    mail = await _emails(sm, email.lower(), "sign-in-code")
    return re.search(r"is (\d{6})\.", mail[-1].body).group(1)


SECRETS: dict[str, str] = {}


async def portal_headers(client, sm, email: str = SIGN_UP["email"]) -> dict[str, str]:
    """Signs in: the emailed code, then the authenticator app (set up at the first sign-in)."""
    code = await _sign_in_code(client, sm, email)
    c = await client.post(
        "/v1/auth/provider/email-code/verify",
        json={"tenant_code": "NG-AB", "email": email, "code": code},
    )
    assert c.status_code == 200, c.text
    challenge = c.json()
    if challenge["enrolment_required"]:
        e = await client.post("/v1/auth/mfa/enrolment", json={"mfa_token": challenge["mfa_token"]})
        SECRETS[email.lower()] = e.json()["secret"]
        t = await client.post(
            "/v1/auth/mfa/enrolment/confirm",
            json={
                "mfa_token": challenge["mfa_token"],
                "code": mfa.totp(SECRETS[email.lower()], mfa.step()),
            },
        )
    else:
        t = await client.post(
            "/v1/auth/mfa/verify",
            json={
                "mfa_token": challenge["mfa_token"],
                "code": mfa.totp(SECRETS[email.lower()], mfa.step() + 1),
            },
        )
    assert t.status_code == 200, t.text
    return {"Authorization": f"Bearer {t.json()['access_token']}"}


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def regulator(client, sm, tenant, scope, login="officer@abia.example") -> dict[str, str]:
    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            if await iam.user_by_login(s, tenant.id, login) is None:
                u = await iam.create_user(s, tenant_id=tenant.id, login=login, display_name="Off")
                await iam.grant_role(s, user_id=u.id, role_code="STA", scope_node_id=scope)
    r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": login})
    return {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(scope)}


async def test_a_provider_registers_several_schools_and_opens_their_workspaces(client, sm, world):
    tenant, bodies = await _abia(sm, world)
    asubeb = bodies["ASUBEB"]
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    me = (await client.get("/v1/provider/me", headers=h)).json()
    assert me["provider"]["kind"] == "organisation" and me["provider"]["reference"].startswith(
        "PPR-"
    )
    assert me["counts"] == {"applications": 0, "open": 0, "information_requested": 0, "schools": 0}

    refs = []
    for name in ("TEST Hilltop Academy", "TEST Riverside Academy"):
        r = await client.post(
            "/v1/provider/applications", json=SCHOOL | {"name": name}, headers=h | _key()
        )
        assert r.status_code == 201, r.text
        refs.append(r.json()["reference"])
    ref = refs[0]
    # A replay with the same key answers the same, and creates nothing more.
    key = _key()
    first = await client.post(
        "/v1/provider/applications", json=SCHOOL | {"name": "TEST Third"}, headers=h | key
    )
    again = await client.post(
        "/v1/provider/applications", json=SCHOOL | {"name": "TEST Third"}, headers=h | key
    )
    assert again.json() == first.json() and again.headers["idempotent-replayed"] == "true"

    # Documents: type by first bytes, size cap, malware refused and recorded.
    up = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "cac_certificate"},
        files={"file": ("../../etc/passwd.pdf", PDF, "application/pdf")},
        headers=h | _key(),
    )
    assert up.status_code == 201 and up.json()["scan_status"] == "clean", up.text
    bad = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "premises"},
        files={"file": ("photo.png", b"MZ\x90\x00 not an image", "image/png")},
        headers=h | _key(),
    )
    assert bad.status_code == 422 and "PDF, JPEG or PNG" in bad.json()["detail"]
    big = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "premises"},
        files={"file": ("big.pdf", PDF + b"0" * providers.MAX_DOC_BYTES, "application/pdf")},
        headers=h | _key(),
    )
    assert big.status_code == 422 and "10 MB" in big.json()["detail"]
    virus = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "safety"},
        files={"file": ("safety.pdf", PDF + EICAR, "application/pdf")},
        headers=h | _key(),
    )
    assert virus.status_code == 422 and "malware" in virus.json()["detail"]
    wrong_kind = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "selfie"},
        files={"file": ("a.png", PNG, "image/png")},
        headers=h | _key(),
    )
    assert wrong_kind.status_code == 422
    async with sm() as s:
        docs = list((await s.execute(raw(select(ApplicationDocument)))).scalars())
        assert [(d.filename, d.mime, d.scan_status) for d in docs] == [
            ("passwd.pdf", "application/pdf", "clean")
        ]
        assert ".." not in docs[0].blob_key and docs[0].blob_key.startswith(str(tenant.id))
        refused = (
            (
                await s.execute(
                    raw(
                        select(OutboxEvent).where(
                            OutboxEvent.event_type == "INS.APPLICATION_DOCUMENT_REFUSED"
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(refused) == 1
    doc_id = up.json()["document_id"]
    got = await client.get(f"/v1/provider/applications/{ref}/documents/{doc_id}", headers=h)
    assert got.status_code == 200 and got.content == PDF
    assert got.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in got.headers["content-disposition"]

    # The regulator reviews, asks for more information, and the clock stops.
    rh = await regulator(client, sm, tenant, asubeb)
    q = (await client.get("/v1/private-school-applications?status=submitted", headers=rh)).json()
    assert {a["reference"] for a in q["items"]} >= set(refs)
    detail = (await client.get(f"/v1/private-school-applications/{ref}", headers=rh)).json()
    assert detail["documents"][0]["kind"] == "cac_certificate" and detail["provider_id"]
    rdoc = await client.get(f"/v1/private-school-applications/{ref}/documents/{doc_id}", headers=rh)
    assert rdoc.status_code == 200 and rdoc.content == PDF
    early = await client.post(
        f"/v1/private-school-applications/{ref}/information-request",
        json={"message": "Send the fire safety certificate please"},
        headers=rh,
    )
    assert early.status_code == 422  # only while under review or awaiting inspection
    t = await client.post(
        f"/v1/private-school-applications/{ref}/transition", json={"to": "under_review"}, headers=rh
    )
    due = t.json()["stage_due_at"]
    assert due
    ask = await client.post(
        f"/v1/private-school-applications/{ref}/information-request",
        json={"message": "Send the fire safety certificate please"},
        headers=rh,
    )
    assert ask.status_code == 200 and ask.json()["information_request"]["message"]
    twice = await client.post(
        f"/v1/private-school-applications/{ref}/information-request",
        json={"message": "Another thing we need from you"},
        headers=rh,
    )
    assert twice.status_code == 409
    paused = await client.post(
        f"/v1/private-school-applications/{ref}/transition",
        json={"to": "site_inspection"},
        headers=rh,
    )
    assert paused.status_code == 422 and "waiting for information" in paused.json()["detail"]
    assert [m.subject for m in await _emails(sm, "ada.okeke@example.ng", registration_info())]

    mine = (await client.get(f"/v1/provider/applications/{ref}", headers=h)).json()
    assert mine["information_request"]["message"] == "Send the fire safety certificate please"
    assert all("by" not in e for e in mine["history"])  # the provider does not see who acted
    # The request was open for a day: the deadline moves back by a day.
    async with sm() as s, s.begin():
        app = (
            await s.execute(
                raw(select(RegistrationApplication).where(RegistrationApplication.reference == ref))
            )
        ).scalar_one()
        with use_context(RequestContext(app.tenant_id, app.scope_node_id, None, system=True)):
            app.info_requested_at = utcnow() - timedelta(days=1)
            before = app.stage_due_at
            await s.flush()
    a = await client.post(
        f"/v1/provider/applications/{ref}/answer",
        json={"answer": "Uploaded the certificate as a safety document."},
        headers=h | _key(),
    )
    assert a.status_code == 200 and a.json()["information_request"] is None
    async with sm() as s:
        app = (
            await s.execute(
                raw(select(RegistrationApplication).where(RegistrationApplication.reference == ref))
            )
        ).scalar_one()
        moved = app.stage_due_at - before
        assert timedelta(hours=23) < moved < timedelta(hours=25)
    nothing = await client.post(
        f"/v1/provider/applications/{ref}/answer", json={"answer": "again"}, headers=h | _key()
    )
    assert nothing.status_code == 409

    for step in ("site_inspection", "approved"):
        t = await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
        assert t.status_code == 200, t.text
    closed = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("late.png", PNG, "image/png")},
        headers=h | _key(),
    )
    assert closed.status_code == 409

    schools = (await client.get("/v1/provider/schools", headers=h)).json()["items"]
    assert [s["name"] for s in schools] == ["TEST Hilltop Academy"]
    me = (await client.get("/v1/provider/me", headers=h)).json()
    assert me["counts"]["schools"] == 1 and me["counts"]["applications"] == 3

    # The workspace: a session in the school's own tenant, as its administrator.
    w = await client.post(
        f"/v1/provider/schools/{schools[0]['institution_id']}/workspace", headers=h
    )
    assert w.status_code == 200, w.text
    wh = {"Authorization": f"Bearer {w.json()['access_token']}"}
    me_there = (await client.get("/v1/me", headers=wh)).json()
    assert [g["role"] for g in me_there["grants"]] == ["IADM"]
    listed = (await client.get("/v1/institutions", headers=wh)).json()["items"]
    assert [i["name"] for i in listed] == ["TEST Hilltop Academy"]  # its own working record
    async with sm() as s:
        reg_row = (
            await s.execute(
                raw(
                    select(Institution).where(
                        Institution.id == uuid.UUID(schools[0]["institution_id"])
                    )
                )
            )
        ).scalar_one()
        assert reg_row.operational_institution_id == uuid.UUID(listed[0]["id"])
        assert reg_row.tenant_id == tenant.id and reg_row.ownership == "private"

    # Every step is in the audit chain.
    async with sm() as s:
        entities = {e for (e,) in (await s.execute(raw(select(AuditEvent.entity_type)))).all()}
        assert {"private_provider", "registration_application", "application_document"} <= entities

    # The regulator's register lists the provider with its schools and applications.
    reg = (await client.get("/v1/private-providers", headers=rh)).json()["items"]
    assert [p["name"] for p in reg] == ["TEST Bright Future Schools Ltd"] and reg[0]["schools"] == 1
    one = await client.get(f"/v1/private-providers/{reg[0]['id']}", headers=rh)
    assert one.status_code == 200 and len(one.json()["applications"]) == 3
    assert (
        await client.get(f"/v1/private-providers/{uuid.uuid4()}", headers=rh)
    ).status_code == 404


def registration_info() -> str:
    from syntegra.institutions.registration import INFO_PURPOSE

    return INFO_PURPOSE


async def test_one_provider_never_reaches_another_providers_applications(client, sm, world):
    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    other = SIGN_UP | {
        "email": "b.owner@example.ng",
        "name": "TEST Other Schools",
        "kind": "individual",
        "cac_number": None,
    }
    await open_account(client, sm, other)
    ha = await portal_headers(client, sm)
    hb = await portal_headers(client, sm, other["email"])
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=ha | _key())).json()[
        "reference"
    ]
    up = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "premises"},
        files={"file": ("p.png", PNG, "image/png")},
        headers=ha | _key(),
    )
    doc = up.json()["document_id"]
    for method, path, kw in [
        ("get", f"/v1/provider/applications/{ref}", {}),
        ("get", f"/v1/provider/applications/{ref}/documents/{doc}", {}),
        ("post", f"/v1/provider/applications/{ref}/answer", {"json": {"answer": "hello"}}),
        (
            "post",
            f"/v1/provider/applications/{ref}/documents",
            {"data": {"kind": "other"}, "files": {"file": ("x.png", PNG, "image/png")}},
        ),
    ]:
        r = await getattr(client, method)(path, headers=hb | _key(), **kw)
        assert r.status_code == 404, (path, r.status_code)  # not "forbidden": nothing confirmed
    assert (await client.get("/v1/provider/applications", headers=hb)).json()["items"] == []
    unknown = await client.get("/v1/provider/applications/PSR-2026-999999", headers=hb)
    assert unknown.status_code == 404
    malformed = await client.get("/v1/provider/applications/..%2F..%2Fetc", headers=hb)
    assert malformed.status_code in (404, 422)
    # Another provider's school workspace, even once approved.
    rh = await regulator(client, sm, tenant, bodies["ASUBEB"])
    for step in ("under_review", "site_inspection", "approved"):
        await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
    school = (await client.get("/v1/provider/schools", headers=ha)).json()["items"][0]
    w = await client.post(f"/v1/provider/schools/{school['institution_id']}/workspace", headers=hb)
    assert w.status_code == 404
    other_doc = await client.get(
        f"/v1/provider/applications/{ref}/documents/{uuid.uuid4()}", headers=ha
    )
    assert other_doc.status_code == 404


async def test_the_portal_is_all_a_provider_account_can_reach(client, sm, world, app):
    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    for path in (
        "/v1/me",
        "/v1/institutions",
        "/v1/private-school-applications",
        "/v1/monitoring/overview",
        "/v1/private-providers",
    ):
        r = await client.get(path, headers=h)
        assert r.status_code == 403, (path, r.status_code)
        assert "providers portal" in r.json()["detail"]
    # Staff cannot use the portal, and a session without the second factor is refused.
    rh = await regulator(client, sm, tenant, bodies["ASUBEB"])
    assert (await client.get("/v1/provider/me", headers=rh)).status_code == 403
    async with sm() as s:
        p = (await s.execute(raw(select(PrivateProvider)))).scalar_one()
    from syntegra.iam.auth import _open_session

    policy = app.state.token_policy
    async with sm() as s, s.begin():
        from syntegra.iam.models import AppUser

        user = await s.get(AppUser, p.user_id)
        pair = await _open_session(
            s, policy, user, method="email_code", amr=["email"], ip=None, user_agent=None
        )
    one_factor = {"Authorization": f"Bearer {pair.access_token}"}
    r = await client.get("/v1/provider/me", headers=one_factor)
    assert r.status_code == 401 and "authenticator" in r.json()["detail"]
    # Nor can it open a workspace through the linked-session service.
    from syntegra.core.errors import Unauthenticated
    from syntegra.iam.auth import open_linked_session

    async with sm() as s, s.begin():
        with pytest.raises(Unauthenticated):
            await open_linked_session(s, policy, user_id=p.user_id, amr=["email"])
        with pytest.raises(Unauthenticated):
            await open_linked_session(s, policy, user_id=uuid.uuid4(), amr=["email", "otp", "mfa"])
    # A suspended provider is refused even with a good session.
    h2 = await portal_headers(client, sm)
    async with sm() as s, s.begin():
        row = (await s.execute(raw(select(PrivateProvider)))).scalar_one()
        with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
            row.status = "suspended"
            await s.flush()
    r = await client.get("/v1/provider/me", headers=h2)
    assert r.status_code == 403
    _ = issue_access_token  # imported for readers: tokens are only ever issued by the server


async def test_public_answers_never_say_whether_an_address_is_known(client, sm, world):
    tenant, _ = await _abia(sm, world)
    new = await client.post(
        "/v1/public/NG-AB/providers", json=SIGN_UP | {"email": "new@example.ng"}
    )
    await open_account(client, sm)
    async with sm() as s, s.begin():
        row = (
            await s.execute(raw(select(PrivateProvider).where(PrivateProvider.status == "active")))
        ).scalar_one()
        with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
            row.last_verification_sent_at = utcnow() - timedelta(minutes=5)
            await s.flush()
    known = await client.post("/v1/public/NG-AB/providers", json=SIGN_UP)
    staff = await client.post(
        "/v1/public/NG-AB/providers", json=SIGN_UP | {"email": "officer@abia.example"}
    )
    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            u = await iam.create_user(
                s, tenant_id=tenant.id, login="staff@abia.example", display_name="S"
            )
            await iam.grant_role(
                s, user_id=u.id, role_code="STA", scope_node_id=tenant.root_scope_node_id
            )
    staff = await client.post(
        "/v1/public/NG-AB/providers", json=SIGN_UP | {"email": "staff@abia.example"}
    )
    assert new.status_code == known.status_code == staff.status_code == 202
    assert new.json() == known.json() == staff.json()
    # Only the mailbox learns the difference.
    assert (
        "already have" in (await _emails(sm, "ada.okeke@example.ng", providers.NOTICE))[-1].subject
    )
    assert (
        "cannot be used" in (await _emails(sm, "staff@abia.example", providers.NOTICE))[-1].subject
    )
    # A second try straight away sends nothing more (no mail bombing through the form).
    await client.post("/v1/public/NG-AB/providers", json=SIGN_UP)
    assert len(await _emails(sm, "ada.okeke@example.ng", providers.NOTICE)) == 1

    # Sign-in codes: the same answer for an unknown address, a staff address and a provider.
    answers = [
        await client.post("/v1/auth/provider/email-code", json={"tenant_code": "NG-AB", "email": e})
        for e in ("nobody@example.ng", "staff@abia.example", "ada.okeke@example.ng")
    ]
    assert {r.status_code for r in answers} == {202} and len({r.text for r in answers}) == 1
    assert not await _emails(sm, "staff@abia.example", "sign-in-code")
    bad = await client.post(
        "/v1/auth/provider/email-code/verify",
        json={"tenant_code": "NG-AB", "email": "nobody@example.ng", "code": "123456"},
    )
    wrong = await client.post(
        "/v1/auth/provider/email-code/verify",
        json={"tenant_code": "NG-AB", "email": "ada.okeke@example.ng", "code": "000000"},
    )
    assert bad.status_code == wrong.status_code == 401
    assert bad.json()["detail"] == wrong.json()["detail"]
    # A staff member cannot use the provider sign-in, nor a provider the parents' one.
    parent = await client.post(
        "/v1/auth/email-code", json={"tenant_code": "NG-AB", "email": "ada.okeke@example.ng"}
    )
    assert parent.status_code == 202
    assert len(await _emails(sm, "ada.okeke@example.ng", "sign-in-code")) == 1  # only ours

    # Verification codes: unknown and wrong look the same; an expired one fails.
    v = await client.post("/v1/public/NG-AB/providers/verify", json={"code": "x" * 32})
    assert v.status_code == 422 and "not valid" in v.json()["detail"]
    pending = await sign_up(client, sm, SIGN_UP | {"email": "late@example.ng"})
    async with sm() as s, s.begin():
        row = (
            await s.execute(
                raw(select(PrivateProvider).where(PrivateProvider.email == "late@example.ng"))
            )
        ).scalar_one()
        with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
            row.email_token_expires_at = utcnow() - timedelta(minutes=1)
            await s.flush()
    expired = await client.post("/v1/public/NG-AB/providers/verify", json={"code": pending})
    assert expired.status_code == 422
    # The application form's verify step: an unknown reference and a wrong code alike.
    a = await client.post(
        "/v1/public/NG-AB/private-school-applications/PSR-2026-999999/verify-email",
        json={"code": "x" * 32},
    )
    assert a.status_code == 422 and "not valid" in a.json()["detail"]


async def test_sign_up_is_checked_and_rate_limited(client, sm, world):
    await _abia(sm, world)
    no_captcha = await client.post(
        "/v1/public/NG-AB/providers", json=SIGN_UP | {"captcha_token": None}
    )
    assert no_captcha.status_code == 422 and "CAPTCHA" in no_captcha.json()["detail"]
    bad = await client.post(
        "/v1/public/NG-AB/providers",
        json=SIGN_UP | {"cac_number": "nope", "phone": "12", "name": "  x "},
    )
    assert bad.status_code == 422
    org_without_cac = await client.post(
        "/v1/public/NG-AB/providers", json=SIGN_UP | {"cac_number": None}
    )
    assert org_without_cac.status_code == 422 and "CAC" in org_without_cac.json()["detail"]
    extra = await client.post("/v1/public/NG-AB/providers", json=SIGN_UP | {"role": "PADM"})
    assert extra.status_code == 422  # unknown fields are refused, not ignored
    nowhere = await client.post("/v1/public/XX-NOPE/providers", json=SIGN_UP)
    assert nowhere.status_code == 404
    codes = [
        (
            await client.post(
                "/v1/auth/provider/email-code",
                json={"tenant_code": "NG-AB", "email": f"guess{i}@example.ng"},
            )
        ).status_code
        for i in range(12)
    ]
    assert codes[:10] == [202] * 10 and codes[-1] == 429


async def test_resending_and_details_before_confirmation(client, sm, world):
    await _abia(sm, world)
    first = await sign_up(client, sm)
    # Within the minute nothing more is sent; later, a new code replaces the old one.
    await client.post("/v1/public/NG-AB/providers", json=SIGN_UP | {"name": "TEST Renamed Ltd"})
    assert len(await _emails(sm, "ada.okeke@example.ng", providers.PURPOSE)) == 1
    async with sm() as s, s.begin():
        row = (await s.execute(raw(select(PrivateProvider)))).scalar_one()
        with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
            row.last_verification_sent_at = utcnow() - timedelta(minutes=5)
            await s.flush()
    second = await sign_up(client, sm, SIGN_UP | {"name": "TEST Renamed Ltd"})
    assert second != first
    old = await client.post("/v1/public/NG-AB/providers/verify", json={"code": first})
    assert old.status_code == 422
    ok = await client.post("/v1/public/NG-AB/providers/verify", json={"code": second})
    assert ok.status_code == 200
    again = await client.post("/v1/public/NG-AB/providers/verify", json={"code": second})
    assert again.status_code == 200  # a repeat click, by the holder of the code
    async with sm() as s:
        row = (await s.execute(raw(select(PrivateProvider)))).scalar_one()
        # The first details stand while their code is live: a later form cannot rewrite them.
        assert row.name == "TEST Bright Future Schools Ltd" and row.status == "active"
        row_sends = row.verification_sends
    assert row_sends == 2
    # At most five emails for a pending sign-up.
    for i in range(6):
        email = "cap@example.ng"
        await client.post("/v1/public/NG-AB/providers", json=SIGN_UP | {"email": email})
        async with sm() as s, s.begin():
            row = (
                await s.execute(raw(select(PrivateProvider).where(PrivateProvider.email == email)))
            ).scalar_one()
            with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
                row.last_verification_sent_at = utcnow() - timedelta(minutes=5)
                await s.flush()
    assert len(await _emails(sm, "cap@example.ng", providers.PURPOSE)) == providers.MAX_SENDS


async def test_earlier_applications_join_the_account_and_unreachable_addresses(client, sm, world):
    tenant, _ = await _abia(sm, world)
    body = dict(FORM) | {"captcha_token": "dev-ok"}
    ref = (await client.post("/v1/public/ng-ab/private-school-applications", json=body)).json()[
        "reference"
    ]
    await client.post(
        f"/v1/public/NG-AB/private-school-applications/{ref}/verify-email",
        json={"code": await emailed_code(sm, ref)},
    )
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    mine = (await client.get("/v1/provider/applications", headers=h)).json()["items"]
    assert [a["reference"] for a in mine] == [ref]
    # A suppressed address gets no sign-up email, and the caller cannot tell.
    from syntegra.platform.email_feedback import _suppress as suppress

    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            await suppress(s, "gone@example.ng", "bounce")
    r = await client.post("/v1/public/NG-AB/providers", json=SIGN_UP | {"email": "gone@example.ng"})
    assert r.status_code == 202 and not await _emails(sm, "gone@example.ng")


async def test_a_held_document_opens_only_after_a_clean_scan(client, sm, world, app):
    await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    app.state.scanner.down = True
    up = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "premises"},
        files={"file": ("p.png", PNG, "image/png")},
        headers=h | _key(),
    )
    assert up.json()["scan_status"] == "pending"
    doc = up.json()["document_id"]
    held = await client.get(f"/v1/provider/applications/{ref}/documents/{doc}", headers=h)
    assert held.status_code == 409 and "being checked" in held.json()["detail"]
    store, scanner = app.state.document_store, app.state.scanner
    assert await providers.scan_pending_documents(sm, store, scanner) == 0  # still down
    scanner.down = False
    assert await providers.scan_pending_documents(sm, store, scanner) == 1
    assert (
        await client.get(f"/v1/provider/applications/{ref}/documents/{doc}", headers=h)
    ).status_code == 200
    # A later scan that finds malware keeps the file closed for good.
    async with sm() as s, s.begin():
        d = (await s.execute(raw(select(ApplicationDocument)))).scalar_one()
        with use_context(RequestContext(d.tenant_id, d.scope_node_id, None, system=True)):
            d.scan_status = "infected"
            await s.flush()
    shut = await client.get(f"/v1/provider/applications/{ref}/documents/{doc}", headers=h)
    assert shut.status_code == 409 and "malware" in shut.json()["detail"]


async def test_regulators_see_only_applications_in_their_own_scope(client, sm, world):
    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    doc = (
        await client.post(
            f"/v1/provider/applications/{ref}/documents",
            data={"kind": "premises"},
            files={"file": ("p.png", PNG, "image/png")},
            headers=h | _key(),
        )
    ).json()["document_id"]
    # An officer of another body (the Ministry of Tertiary Education) sees nothing of it.
    other = await regulator(
        client, sm, tenant, bodies["MIN-TERTIARY-EDUCATION"], login="tertiary@abia.example"
    )
    for path in (
        f"/v1/private-school-applications/{ref}",
        f"/v1/private-school-applications/{ref}/documents/{doc}",
    ):
        assert (await client.get(path, headers=other)).status_code == 404
    assert (await client.get("/v1/private-school-applications", headers=other)).json()[
        "items"
    ] == []
    assert (await client.get("/v1/private-providers", headers=other)).json()["items"] == []
    t = await client.post(
        f"/v1/private-school-applications/{ref}/transition",
        json={"to": "rejected", "note": "no"},
        headers=other,
    )
    assert t.status_code in (403, 404)
    # A school head elsewhere (a partial institution:edit at their own school) sees nothing.
    login = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": "INS-NG-000101", "login": "head@gcu.test"}
    )
    hh = {"Authorization": f"Bearer {login.json()['access_token']}"}
    r = await client.get(f"/v1/private-school-applications/{ref}", headers=hh)
    assert r.status_code == 404
    assert (await client.get("/v1/private-providers", headers=hh)).json()["items"] == []
    # A teacher, without the permission at all, is refused outright.
    login = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": "INS-NG-000101", "login": "teacher@gcu.test"}
    )
    th = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get("/v1/private-school-applications", headers=th)).status_code == 403
    assert (await client.get("/v1/private-providers", headers=th)).status_code == 403


def test_filenames_and_types():
    assert providers.safe_filename("../../etc/passwd") == "passwd"
    assert providers.safe_filename("C:\\Users\\x\\cert.pdf") == "cert.pdf"
    assert providers.safe_filename("a\x00b<script>.pdf") == "ab_script_.pdf"
    assert providers.safe_filename("...") == "document"
    assert len(providers.safe_filename("x" * 500 + ".pdf")) == 120
    assert providers.sniff(PDF) == "application/pdf"
    assert providers.sniff(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert providers.sniff(b"<svg/>") is None


async def test_edges_of_every_rule(client, sm, world, app, monkeypatch):
    from syntegra.core.errors import Conflict, Forbidden, ValidationFailed
    from syntegra.institutions import registration as reg

    tenant, bodies = await _abia(sm, world)
    sys_ctx = RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)
    # The domain checks every field itself, whatever the web layer let through.
    with pytest.raises(ValidationFailed) as e:
        providers._clean({"kind": "club", "name": "x", "email": "bad", "phone": "1"})
    assert "proprietor, an organisation" in e.value.detail and "provider's name" in e.value.detail
    # An address taken by another account between sign-up and confirmation.
    code = await sign_up(client, sm, SIGN_UP | {"email": "race@example.ng"})
    async with sm() as s, s.begin():
        with use_context(sys_ctx):
            await iam.create_user(s, tenant_id=tenant.id, login="race@example.ng", display_name="R")
    r = await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    assert r.status_code == 422

    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    empty = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("e.pdf", b"", "application/pdf")},
        headers=h | _key(),
    )
    assert empty.status_code == 422 and "empty" in empty.json()["detail"]
    key = _key()
    first = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("a.png", PNG, "image/png")},
        headers=h | key,
    )
    again = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("a.png", PNG, "image/png")},
        headers=h | key,
    )
    assert again.json() == first.json() and again.headers["idempotent-replayed"] == "true"
    monkeypatch.setattr(providers, "MAX_DOCS", 1)
    full = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("b.png", PNG, "image/png")},
        headers=h | _key(),
    )
    assert full.status_code == 409 and "at most 1" in full.json()["detail"]
    async with sm() as s, s.begin():
        a = (
            await s.execute(
                raw(select(RegistrationApplication).where(RegistrationApplication.reference == ref))
            )
        ).scalar_one()
        with use_context(sys_ctx):
            with pytest.raises(ValidationFailed, match="what the document is"):
                await providers.add_document(
                    s,
                    app.state.document_store,
                    app.state.scanner,
                    a,
                    kind="selfie",
                    filename="x.png",
                    data=PNG,
                )
            with pytest.raises(ValidationFailed, match="2 to 2,000"):
                await reg.provide_information(s, a, " ")

    # The regulator's request: its length, and replaying the provider's answer.
    rh = await regulator(client, sm, tenant, bodies["ASUBEB"])
    await client.post(
        f"/v1/private-school-applications/{ref}/transition", json={"to": "under_review"}, headers=rh
    )
    async with sm() as s, s.begin():
        with (
            use_context(RequestContext(tenant.id, bodies["ASUBEB"], None, system=True)),
            pytest.raises(ValidationFailed, match="10 to 1,000"),
        ):
            await reg.request_information(s, ref, "short", public_base_url="https://x")
    await client.post(
        f"/v1/private-school-applications/{ref}/information-request",
        json={"message": "Please send the safety certificate."},
        headers=rh,
    )
    key = _key()
    one = await client.post(
        f"/v1/provider/applications/{ref}/answer", json={"answer": "Sent."}, headers=h | key
    )
    two = await client.post(
        f"/v1/provider/applications/{ref}/answer", json={"answer": "Sent."}, headers=h | key
    )
    assert one.status_code == 200 and two.headers["idempotent-replayed"] == "true"

    # Workspaces: a closed school, and an account the school switched off.
    for step in ("site_inspection", "approved"):
        await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
    school = (await client.get("/v1/provider/schools", headers=h)).json()["items"][0]
    sid = uuid.UUID(school["institution_id"])
    async with sm() as s, s.begin():
        inst = (await s.execute(raw(select(Institution).where(Institution.id == sid)))).scalar_one()
        with use_context(RequestContext(inst.tenant_id, inst.scope_node_id, None, system=True)):
            inst.status = "closed"
            await s.flush()
    closed = await client.post(f"/v1/provider/schools/{sid}/workspace", headers=h)
    assert closed.status_code == 403 and "closed" in closed.json()["detail"]
    async with sm() as s, s.begin():
        inst = (await s.execute(raw(select(Institution).where(Institution.id == sid)))).scalar_one()
        with use_context(RequestContext(inst.tenant_id, inst.scope_node_id, None, system=True)):
            inst.status = "active"
            await s.flush()
        from syntegra.iam.models import AppUser

        user = (
            await s.execute(
                select(AppUser).where(
                    AppUser.tenant_id == inst.own_tenant_id,
                    AppUser.login == "ada.okeke@example.ng",
                )
            )
        ).scalar_one()
        root = (await s.execute(raw(select(Institution).where(Institution.id == sid)))).scalar_one()
        with use_context(RequestContext(user.tenant_id, root.scope_node_id, None, system=True)):
            user.status = "inactive"
            await s.flush()
    off = await client.post(f"/v1/provider/schools/{sid}/workspace", headers=h)
    assert off.status_code == 403 and "no active account" in off.json()["detail"]
    with pytest.raises(Forbidden):
        async with sm() as s:
            with use_context(sys_ctx):
                await providers.of_user(s, uuid.uuid4())
    # The account-less application's resend, for a reference that does not exist.
    r = await client.post(
        "/v1/public/NG-AB/private-school-applications/PSR-2026-999999/resend-verification",
        json={"email": "a@b.ng", "captcha_token": "dev-ok"},
    )
    assert r.status_code == 404
    _ = Conflict


async def test_provider_sign_in_codes_have_limits(client, sm, world, app):
    await _abia(sm, world)
    await open_account(client, sm)
    nowhere = await client.post(
        "/v1/auth/provider/email-code", json={"tenant_code": "XX-NO", "email": "a@example.ng"}
    )
    assert nowhere.status_code == 202
    never = await client.post(
        "/v1/auth/provider/email-code/verify",
        json={"tenant_code": "NG-AB", "email": SIGN_UP["email"], "code": "123456"},
    )
    assert never.status_code == 401  # no code was asked for
    good = await _sign_in_code(client, sm, SIGN_UP["email"])
    fresh = type(app.state.rate_limiter)
    app.state.rate_limiter = fresh()  # a fresh minute
    replies = [
        (
            await client.post(
                "/v1/auth/provider/email-code/verify",
                json={"tenant_code": "NG-AB", "email": SIGN_UP["email"], "code": "000000"},
            )
        ).json()["detail"]
        for _ in range(5)
    ]
    app.state.rate_limiter = fresh()
    late = await client.post(
        "/v1/auth/provider/email-code/verify",
        json={"tenant_code": "NG-AB", "email": SIGN_UP["email"], "code": good},
    )
    # After five wrong tries even the right code is refused, with the same words as any other
    # refusal, so the answers never tell an existing account from a missing one.
    assert late.status_code == 401 and set(replies) == {late.json()["detail"]}
    for _ in range(6):  # at most five codes an hour reach the mailbox
        app.state.rate_limiter = fresh()
        await client.post(
            "/v1/auth/provider/email-code",
            json={"tenant_code": "NG-AB", "email": SIGN_UP["email"]},
        )
    assert len(await _emails(sm, SIGN_UP["email"].lower(), "sign-in-code")) == 5


def test_rate_limiter_window_and_memory_bound(monkeypatch):
    from syntegra.core.errors import TooManyRequests
    from syntegra.web import ratelimit

    now = [0.0]
    limiter = ratelimit.RateLimiter(clock=lambda: now[0])
    for _ in range(3):
        limiter.hit("b", "ip", limit=3, window=60)
    with pytest.raises(TooManyRequests):
        limiter.hit("b", "ip", limit=3, window=60)
    now[0] = 61
    limiter.hit("b", "ip", limit=3, window=60)  # the window moved on
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 2)
    limiter.hit("b", "other", limit=3, window=60)
    limiter.hit("b", "third", limit=3, window=60)  # the oldest key is forgotten
    assert ("b", "ip") not in limiter._hits and len(limiter._hits) == 2


def test_the_captcha_origin_is_the_only_addition_to_the_csp():
    from syntegra.web.routers import spa

    assert spa.csp_for(None) == spa.CSP
    csp = spa.csp_for("https://challenges.cloudflare.com/turnstile/v0/api.js")
    assert "script-src 'self' https://challenges.cloudflare.com;" in csp
    assert "frame-src blob: https://challenges.cloudflare.com;" in csp
    assert csp.count("challenges.cloudflare.com") == 3 and "'unsafe-inline'" not in csp


def test_folding_a_private_schools_figures_into_its_register_entry():
    from syntegra.monitoring.api import _fold

    reg_id, op_id, gov = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    out = _fold({op_id: (3, 2), reg_id: (1, 1), gov: (5, 5)}, lambda i: reg_id if i == op_id else i)
    assert out == {reg_id: (4, 3), gov: (5, 5)}


async def test_review_fixes_hold(client, sm, world, app):
    """Found in the security review: a pending sign-up could be locked for good by five
    sign-ups from someone else; notices could flood a mailbox; uploads were parsed whatever size."""
    tenant, _ = await _abia(sm, world)

    async def age(email):
        async with sm() as s, s.begin():
            row = (
                await s.execute(raw(select(PrivateProvider).where(PrivateProvider.email == email)))
            ).scalar_one()
            with use_context(RequestContext(row.tenant_id, row.scope_node_id, None, system=True)):
                row.last_verification_sent_at = utcnow() - timedelta(minutes=5)
                row.email_token_expires_at = (
                    utcnow() - timedelta(minutes=1)
                    if row.verification_sends >= providers.MAX_SENDS
                    else row.email_token_expires_at
                )
                await s.flush()

    email = "locked@example.ng"
    fresh = type(app.state.rate_limiter)
    for _ in range(providers.MAX_SENDS):
        app.state.rate_limiter = fresh()  # the database limits, not the per-minute one
        await client.post("/v1/public/NG-AB/providers", json=SIGN_UP | {"email": email})
        await age(email)
    app.state.rate_limiter = fresh()
    # Five used up and the last code has lapsed: the owner can still get a new one.
    code = await sign_up(client, sm, SIGN_UP | {"email": email})
    assert len(await _emails(sm, email, providers.PURPOSE)) == providers.MAX_SENDS + 1
    assert (
        await client.post("/v1/public/NG-AB/providers/verify", json={"code": code})
    ).status_code == 200

    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            u = await iam.create_user(
                s, tenant_id=tenant.id, login="busy@abia.example", display_name="B"
            )
            await iam.grant_role(
                s, user_id=u.id, role_code="STA", scope_node_id=tenant.root_scope_node_id
            )
    for _ in range(6):
        app.state.rate_limiter = fresh()
        await client.post(
            "/v1/public/NG-AB/providers", json=SIGN_UP | {"email": "busy@abia.example"}
        )
    assert (
        len(await _emails(sm, "busy@abia.example", providers.NOTICE)) == providers.NOTICES_PER_HOUR
    )

    h = await portal_headers(client, sm, email)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    big = await client.post(
        f"/v1/provider/applications/{ref}/documents",
        data={"kind": "other"},
        files={"file": ("big.pdf", PDF + b"0" * (11 * 1024 * 1024), "application/pdf")},
        headers=h | _key(),
    )
    assert big.status_code == 413
    # Without a declared length (chunked), the upload is refused before it is read.
    from syntegra.web.ratelimit import UploadSizeLimit

    sent = []

    async def inner(scope, receive, send):  # never reached
        raise AssertionError("the body was passed on")

    async def send(message):
        sent.append(message)

    guard = UploadSizeLimit(inner)
    await guard(
        {
            "type": "http",
            "method": "POST",
            "path": f"/v1/provider/applications/{ref}/documents",
            "headers": [(b"transfer-encoding", b"chunked")],
        },
        None,
        send,
    )
    assert sent[0]["status"] == 413
    passed = []

    async def ok(scope, receive, send):
        passed.append(scope["path"])

    await UploadSizeLimit(ok)(
        {"type": "http", "method": "GET", "path": "/healthz", "headers": []}, None, send
    )
    assert passed == ["/healthz"]


async def test_second_review_fixes_hold(client, sm, world, app, monkeypatch):
    """Found by the independent review: open applications are capped; a workspace session never
    outlives the portal session; a file found infected later is recorded; idempotent answers
    are never cached."""
    from syntegra.iam.models import AuthSession
    from syntegra.platform.models import OutboxEvent

    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    monkeypatch.setattr(providers, "MAX_OPEN", 1)
    first = await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())
    assert first.headers["cache-control"] == "no-store"
    ref = first.json()["reference"]
    capped = await client.post(
        "/v1/provider/applications", json=SCHOOL | {"name": "TEST Second"}, headers=h | _key()
    )
    assert capped.status_code == 409 and "applications open" in capped.json()["detail"]

    app.state.scanner.down = True
    doc = (
        await client.post(
            f"/v1/provider/applications/{ref}/documents",
            data={"kind": "safety"},
            files={"file": ("s.pdf", PDF + EICAR, "application/pdf")},
            headers=h | _key(),
        )
    ).json()["document_id"]
    app.state.scanner.down = False
    assert (
        await providers.scan_pending_documents(sm, app.state.document_store, app.state.scanner) == 1
    )
    async with sm() as s:
        refused = (
            (
                await s.execute(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "INS.APPLICATION_DOCUMENT_REFUSED"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(refused) == 1 and doc in str(refused[0].payload)

    rh = await regulator(client, sm, tenant, bodies["ASUBEB"])
    for step in ("under_review", "site_inspection", "approved"):
        await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
    school = (await client.get("/v1/provider/schools", headers=h)).json()["items"][0]
    w = (
        await client.post(f"/v1/provider/schools/{school['institution_id']}/workspace", headers=h)
    ).json()
    async with sm() as s:
        linked = await s.get(AuthSession, uuid.UUID(w["session_id"]))
        portal_sessions = (
            (await s.execute(select(AuthSession).where(AuthSession.method == "email_code_mfa")))
            .scalars()
            .all()
        )
        assert linked.method == "linked"
        assert linked.absolute_expires_at <= max(p.absolute_expires_at for p in portal_sessions)


async def test_the_public_status_page_says_when_information_is_requested(client, sm, world):
    tenant, bodies = await _abia(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    rh = await regulator(client, sm, tenant, bodies["ASUBEB"])
    await client.post(
        f"/v1/private-school-applications/{ref}/transition", json={"to": "under_review"}, headers=rh
    )
    await client.post(
        f"/v1/private-school-applications/{ref}/information-request",
        json={"message": "Please send the safety certificate."},
        headers=rh,
    )
    st = await client.post(
        f"/v1/public/NG-AB/private-school-applications/{ref}/status",
        json={"email": SIGN_UP["email"].lower()},
    )
    assert st.json()["information_requested"] is True
    assert "providers portal" in st.json()["next_action"]
