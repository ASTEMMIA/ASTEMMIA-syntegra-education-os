"""Payment channels, school payment accounts and authorised deposits (ADR-055), and a private
school's use of the whole platform, billing included."""

import hashlib
import hmac
import re
from datetime import date, timedelta

import orjson
import pytest
from sqlalchemy import select, update

from syntegra.billing import channels as ch
from syntegra.billing.models import (
    DepositClaim,
    Invoice,
    Payment,
    PaymentAccount,
    PaymentAccountChange,
)
from syntegra.core.clock import today
from syntegra.core.context import RequestContext, use_context
from syntegra.governance import api as governance
from syntegra.platform.models import AuditEvent
from syntegra.platform.scanning import EICAR
from syntegra.platform.session import PLATFORM_BYPASS
from tests.integration.test_billing import _price, _school
from tests.integration.test_learners import _user
from tests.integration.test_providers_portal import (
    PNG,
    SCHOOL,
    _key,
    open_account,
    portal_headers,
    raw,
    regulator,
)
from tests.integration.test_staff import as_

SECRET_A = "sk_test_" + "a" * 40
SECRET_B = "sk_test_" + "b" * 40
BANK = {
    "bank_name": "First Bank",
    "account_name": "Central School Aba",
    "account_number": "0123456789",
}


async def paid(s, invoice_id):
    return (
        await s.execute(raw(select(Invoice.paid_minor).where(Invoice.id == invoice_id)))
    ).scalar_one()


def signed(secret: str, event: dict) -> tuple[bytes, dict[str, str]]:
    body = orjson.dumps(event)
    sig = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return body, {"x-paystack-signature": sig, "content-type": "application/json"}


async def set_account(client, json, who, approver):
    """Propose the account; a change that moves money is approved by a second officer
    (ADR-062). Returns the account as it now stands."""
    r = await client.put("/v1/payment-account", json=json, headers=who)
    assert r.status_code in (200, 202), r.text
    if r.status_code == 202:
        cid = r.json()["change"]["id"]
        d = await client.post(
            f"/v1/payment-account/changes/{cid}/decide",
            json={"approve": True},
            headers=approver | _key(),
        )
        assert d.status_code == 200, d.text
    return (await client.get("/v1/payment-account", headers=who)).json()["account"]


async def _billed(client, sm, world):
    """Central School Aba, priced and billed for the first term, with a second bursar and a
    mother with a parent account. Township School is another school in the same State."""
    a = await _school(sm, world)
    await _price(sm, a)
    from syntegra.learners import api as lrn

    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.fino2 = await _user(s, a, "bursar2@central.example", "FINO", a.school)
        a.fino_umu = await _user(s, a, "bursar@township.example", "FINO", a.umu.scope_node_id)
        a.head_umu = await _user(s, a, "head@township.example", "HEAD", a.umu.scope_node_id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        mother = (await lrn.get_learner(s, a.kids[0])).guardians[0].person_id
        await lrn.give_guardian_account(s, a.kids[0], mother, "ngozi@example.com", sign_in_url="x")

    async def login(name, scope=a.school):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    a.h = {
        "fino": await login("bursar@central.example"),
        "fino2": await login("bursar2@central.example"),
        "head": await login("head@central.example"),
        "mum": await login("ngozi@example.com"),
        "umu": await login("bursar@township.example", a.umu.scope_node_id),
        "head_umu": await login("head@township.example", a.umu.scope_node_id),
    }
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/billing-runs",
        json={"period_id": str(a.term1.id), "due_on": "2026-10-01"},
        headers=a.h["fino"] | _key(),
    )
    run = r.json()["id"]
    await client.post(f"/v1/billing-runs/{run}/approve", headers=a.h["head"] | _key())
    await client.post(f"/v1/billing-runs/{run}/issue", headers=a.h["fino"] | _key())
    async with sm() as s:
        a.invoices = {
            i.learner_id: i
            for i in (
                await s.execute(raw(select(Invoice).where(Invoice.institution_id == a.aba.id)))
            ).scalars()
        }
    return a


async def test_a_school_takes_money_into_its_own_account_by_every_channel(client, sm, world, app):
    a = await _billed(client, sm, world)
    inv = a.invoices[a.kids[0]]
    # Nothing configured: a government school still has the State's card gateway (ADR-033).
    opts = (await client.get(f"/v1/invoices/{inv.id}/payment-options", headers=a.h["mum"])).json()
    assert [o["channel"] for o in opts["items"]] == ["card"]
    assert (await client.get("/v1/payment-account", headers=a.h["fino"])).json()["account"] is None
    # The bursar sets the school's own account: channels, bank details and the gateway secret.
    bad = await client.put(
        "/v1/payment-account",
        json={"channels": ["card"], "secret_key": "not-a-key"},
        headers=a.h["fino"],
    )
    assert bad.status_code == 422
    no_secret = await client.put(
        "/v1/payment-account", json={"channels": ["card"]}, headers=a.h["fino"]
    )
    assert no_secret.status_code == 422 and "secret key" in no_secret.json()["detail"]
    no_bank = await client.put(
        "/v1/payment-account", json={"channels": ["bank_transfer"]}, headers=a.h["fino"]
    )
    assert no_bank.status_code == 422
    r = await client.put(
        "/v1/payment-account",
        json={
            "channels": ["card", "bank_transfer", "cash_deposit"],
            "secret_key": SECRET_A,
            "instructions": "Bursary opens 8am-2pm.",
            **BANK,
        },
        headers=a.h["fino"],
    )
    # Where the money goes is a two-person change (ADR-062): it waits for the head.
    assert r.status_code == 202 and r.headers["cache-control"] == "no-store"
    change = r.json()["change"]
    assert SECRET_A not in r.text and change["new_secret_hint"] == SECRET_A[-4:]
    assert change["status"] == "pending" and change["first_set_up"] is True
    assert (await client.get("/v1/payment-account", headers=a.h["fino"])).json()["account"] is None
    busy = await client.put(
        "/v1/payment-account", json={"channels": ["card"], "secret_key": SECRET_B},
        headers=a.h["fino"],
    )  # fmt: skip
    assert busy.status_code == 409  # one change waits at a time
    listed = await client.get("/v1/payment-account/changes", headers=a.h["head"])
    assert [c["id"] for c in listed.json()["items"]] == [change["id"]]
    decide = f"/v1/payment-account/changes/{change['id']}/decide"
    own = await client.post(decide, json={"approve": True}, headers=a.h["fino"] | _key())
    assert own.status_code == 403  # the bursar cannot approve it
    vague = await client.post(decide, json={"approve": False}, headers=a.h["head"] | _key())
    assert vague.status_code == 422  # a rejection says why
    once = a.h["head"] | _key()
    ok = await client.post(decide, json={"approve": True}, headers=once)
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert (await client.post(decide, json={"approve": True}, headers=once)).json() == ok.json()
    assert SECRET_A not in ok.text
    again_decided = await client.post(decide, json={"approve": True}, headers=a.h["head"] | _key())
    assert again_decided.status_code == 409
    account = (await client.get("/v1/payment-account", headers=a.h["fino"])).json()["account"]
    assert account["secret_hint"] == SECRET_A[-4:]
    assert account["has_secret"] is True and account["webhook_path"].startswith("/v1/payments/")
    hook_before = account["webhook_path"]
    again = await client.put(
        "/v1/payment-account",
        json={"channels": ["card", "bank_transfer", "cash_deposit"], **BANK},  # keeps the secret
        headers=a.h["fino"],
    )
    assert again.status_code == 200  # channels only, same bank: no approval needed
    assert again.json()["account"]["has_secret"] is True
    assert again.json()["account"]["webhook_path"] == hook_before
    assert SECRET_A not in (await client.get("/v1/payment-account", headers=a.h["fino"])).text
    async with sm() as s:
        row = (await s.execute(raw(select(PaymentAccount)))).scalar_one()
        assert SECRET_A.encode() not in row.secret_enc  # encrypted at rest
        fields = [
            f
            for e in (
                await s.execute(
                    select(AuditEvent).where(AuditEvent.entity_type == "payment_account")
                )
            ).scalars()
            for f in (e.changed_fields or [])
        ]
        assert fields and "secret_enc" not in fields  # the secret is never part of the audit chain
    # Parents and other schools' bursars cannot read or change it.
    assert (await client.get("/v1/payment-account", headers=a.h["mum"])).status_code == 403
    other = await client.get("/v1/payment-account", headers=a.h["umu"])
    assert other.json()["account"] is None  # Township's own (none), never Central's

    opts = (await client.get(f"/v1/invoices/{inv.id}/payment-options", headers=a.h["mum"])).json()
    assert [o["channel"] for o in opts["items"]] == ["card", "bank_transfer", "cash_deposit"]
    assert all(o["reference"] == inv.number for o in opts["items"])
    assert "0123456789" in opts["items"][1]["instructions"]

    # Card: through the school's own account; its own webhook confirms it.
    pay = await client.post(f"/v1/invoices/{inv.id}/pay", json={}, headers=a.h["mum"] | _key())
    ref = pay.json()["payment"]["gateway_ref"]
    amount = pay.json()["payment"]["amount_minor"]
    hook = account["webhook_path"]
    event = {
        "event": "charge.success",
        "data": {"reference": ref, "amount": amount, "currency": "NGN"},
    }
    body, headers = signed(SECRET_A, event)
    # The State's own webhook may not confirm a payment of a school with its own account.
    from syntegra.platform.payments import DevGateway

    pbody, pheaders = signed(DevGateway.SECRET, event)
    assert (
        await client.post("/v1/payments/webhooks/paystack", content=pbody, headers=pheaders)
    ).json() == {"status": "unknown reference"}
    forged = await client.post(
        hook, content=body, headers=headers | {"x-paystack-signature": "0" * 128}
    )
    assert forged.status_code == 403
    assert (
        await client.post("/v1/payments/webhooks/paystack/nope", content=body, headers=headers)
    ).status_code == 404
    ok = await client.post(hook, content=body, headers=headers)
    assert ok.json() == {"status": "confirmed"}
    replayed = await client.post(hook, content=body, headers=headers)
    assert replayed.json() == {"status": "confirmed"}  # the same notice again: credited once
    async with sm() as s:
        confirmed = (
            (await s.execute(raw(select(Payment).where(Payment.gateway_ref == ref))))
            .scalars()
            .all()
        )
        assert len(confirmed) == 1 and confirmed[0].receipt_number
    ignored = await client.post(
        hook,
        content=signed(SECRET_A, {"event": "transfer.success", "data": {}})[0],
        headers=signed(SECRET_A, {"event": "transfer.success", "data": {}})[1],
    )
    assert ignored.json() == {"status": "ignored"}
    malformed = {"event": "charge.success", "data": {"reference": ref, "amount": "lots"}}
    odd = await client.post(
        hook, content=signed(SECRET_A, malformed)[0], headers=signed(SECRET_A, malformed)[1]
    )
    assert odd.status_code == 200 and odd.json() == {"status": "ignored"}  # not a 500

    # Bank transfer, matched automatically: a verified transfer into the virtual account.
    inv2 = a.invoices[a.kids[1]]
    nuban = {
        "event": "charge.success",
        "data": {
            "reference": "T-0001-NUBAN",
            "amount": 10_000,
            "currency": "NGN",
            "channel": "dedicated_nuban",
            "metadata": {"invoice_number": inv2.number},
            "customer": {"email": "ngozi@example.com"},
        },
    }
    body, headers = signed(SECRET_A, nuban)
    assert (await client.post(hook, content=body, headers=headers)).json() == {
        "status": "confirmed"
    }
    assert (await client.post(hook, content=body, headers=headers)).json() == {
        "status": "confirmed"
    }
    wrong_currency = {**nuban, "data": {**nuban["data"], "reference": "T-0002", "currency": "USD"}}
    body2, headers2 = signed(SECRET_A, wrong_currency)
    assert (await client.post(hook, content=body2, headers=headers2)).json() == {
        "status": "refused"
    }
    unknown = {
        **nuban,
        "data": {
            **nuban["data"],
            "reference": "T-0003",
            "metadata": {"invoice_number": "INV-1999-000001"},
        },
    }
    body3, headers3 = signed(SECRET_A, unknown)
    assert (await client.post(hook, content=body3, headers=headers3)).json() == {
        "status": "unknown reference"
    }
    async with sm() as s:
        p = (
            (await s.execute(raw(select(Payment).where(Payment.gateway_ref == "T-0001-NUBAN"))))
            .scalars()
            .all()
        )
        assert len(p) == 1 and p[0].status == "confirmed" and p[0].channel == "bank_transfer"
        assert await paid(s, inv2.id) == 10_000  # a partial payment, allocated
    # An overpayment is kept as unallocated money, explicitly.
    inv3 = a.invoices[a.kids[2]]
    over = {
        **nuban,
        "data": {
            **nuban["data"],
            "reference": "T-0004",
            "amount": inv3.liability_minor + 5_000,
            "metadata": {"invoice_number": inv3.number},
        },
    }
    body4, headers4 = signed(SECRET_A, over)
    await client.post(hook, content=body4, headers=headers4)
    async with sm() as s:
        p = (
            await s.execute(raw(select(Payment).where(Payment.gateway_ref == "T-0004")))
        ).scalar_one()
        assert p.unallocated_minor == 5_000

    # Teller deposit, recorded by the mother with a proof: pending, never paid, until a second
    # finance officer authorises it.
    before = (await client.get(f"/v1/invoices/{inv.id}", headers=a.h["fino"])).json()
    new_inv = a.invoices[a.kids[1]]
    claim = await client.post(
        f"/v1/invoices/{new_inv.id}/deposits",
        data={
            "channel": "cash_deposit",
            "amount_minor": "20000",
            "reference": "TLR-778899",
            "paid_on": today().isoformat(),
            "payer_name": "Ngozi Eze",
        },
        files={"proof": ("teller.png", PNG, "image/png")},
        headers=a.h["mum"] | _key(),
    )
    assert claim.status_code == 201, claim.text
    c = claim.json()
    assert c["status"] == "pending" and c["has_proof"] and c["proof_scan"] == "clean"
    async with sm() as s:
        assert await paid(s, new_inv.id) == 10_000  # unchanged: not paid yet
    dup = await client.post(
        f"/v1/invoices/{new_inv.id}/deposits",
        data={
            "channel": "bank_transfer",
            "amount_minor": "100",
            "reference": "tlr-778899",
            "paid_on": today().isoformat(),
        },
        headers=a.h["mum"] | _key(),
    )
    assert dup.status_code == 409
    for bad in (
        {
            "channel": "bank_transfer",
            "amount_minor": "100",
            "reference": "X1",
            "paid_on": today().isoformat(),
        },
        {
            "channel": "bank_transfer",
            "amount_minor": "100",
            "reference": "FUTURE-1",
            "paid_on": (today() + timedelta(days=2)).isoformat(),
        },
    ):
        r = await client.post(
            f"/v1/invoices/{new_inv.id}/deposits", data=bad, headers=a.h["mum"] | _key()
        )
        assert r.status_code == 422
    virus = await client.post(
        f"/v1/invoices/{new_inv.id}/deposits",
        data={
            "channel": "bank_transfer",
            "amount_minor": "100",
            "reference": "VIRUS-01",
            "paid_on": today().isoformat(),
        },
        files={"proof": ("p.pdf", b"%PDF-1.4 " + EICAR, "application/pdf")},
        headers=a.h["mum"] | _key(),
    )
    assert virus.status_code == 422 and "malware" in virus.json()["detail"]
    queue = (await client.get(f"/v1/institutions/{a.aba.id}/deposits", headers=a.h["fino"])).json()[
        "items"
    ]
    assert [q["reference"] for q in queue] == ["TLR-778899"]
    assert (await client.get(f"/v1/deposits/{c['id']}/proof", headers=a.h["fino"])).content == PNG
    assert (
        await client.get(f"/v1/deposits/{c['id']}/proof", headers=a.h["mum"])
    ).status_code == 403
    # Another school's bursar sees and decides nothing of Central's.
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/deposits", headers=a.h["umu"])
    ).status_code == 404
    assert (
        await client.post(
            f"/v1/deposits/{c['id']}/decide", json={"approve": True}, headers=a.h["umu"] | _key()
        )
    ).status_code == 404
    no_reason = await client.post(
        f"/v1/deposits/{c['id']}/decide", json={"approve": False}, headers=a.h["fino"] | _key()
    )
    assert no_reason.status_code == 422
    ok = await client.post(
        f"/v1/deposits/{c['id']}/decide", json={"approve": True}, headers=a.h["fino"] | _key()
    )
    assert (
        ok.status_code == 200
        and ok.json()["status"] == "authorised"
        and ok.json()["receipt_number"]
    )
    twice = await client.post(
        f"/v1/deposits/{c['id']}/decide", json={"approve": True}, headers=a.h["fino2"] | _key()
    )
    assert twice.status_code == 409
    async with sm() as s:
        assert await paid(s, new_inv.id) == 30_000

    # The bursar records one and cannot authorise it: someone else must.
    mine = await client.post(
        f"/v1/invoices/{inv3.id}/deposits",
        data={
            "channel": "bank_transfer",
            "amount_minor": "5000",
            "reference": "TRF-0042",
            "paid_on": today().isoformat(),
        },
        headers=a.h["fino"] | _key(),
    )
    assert mine.status_code == 409  # Tobe's invoice is already paid
    mine = await client.post(
        f"/v1/invoices/{inv2.id}/deposits",
        data={
            "channel": "bank_transfer",
            "amount_minor": "5000",
            "reference": "TRF-0042",
            "paid_on": today().isoformat(),
        },
        headers=a.h["fino"] | _key(),
    )
    m = mine.json()
    selfie = await client.post(
        f"/v1/deposits/{m['id']}/decide", json={"approve": True}, headers=a.h["fino"] | _key()
    )
    assert selfie.status_code == 403 and "someone else" in selfie.json()["detail"]
    rejected = await client.post(
        f"/v1/deposits/{m['id']}/decide",
        json={"approve": False, "reason": "Not on the statement"},
        headers=a.h["fino2"] | _key(),
    )
    assert rejected.json()["status"] == "rejected"
    mine_opts = (
        await client.get(f"/v1/invoices/{inv2.id}/payment-options", headers=a.h["mum"])
    ).json()
    assert {d["status"] for d in mine_opts["deposits"]} >= {"authorised", "rejected"}

    # Every authorisation and rejection is in the audit chain, with an event.
    from syntegra.platform.models import OutboxEvent

    async with sm() as s:
        audited = (
            (await s.execute(select(AuditEvent).where(AuditEvent.entity_type == "deposit_claim")))
            .scalars()
            .all()
        )
        assert len(audited) >= 4  # recorded and decided, twice
        sent = {e.event_type for e in (await s.execute(select(OutboxEvent))).scalars()}
        assert {"PMT.DEPOSIT_RECORDED", "PMT.DEPOSIT_AUTHORISED", "PMT.DEPOSIT_REJECTED"} <= sent

    # The day's reconciliation, by channel, with what is pending or unmatched.
    rec = (
        await client.get(f"/v1/institutions/{a.aba.id}/reconciliation", headers=a.h["fino"])
    ).json()
    lines = {line["channel"]: line for line in rec["by_channel"]}
    assert lines["paystack"]["confirmed"] == 1 and lines["bank_transfer"]["confirmed"] >= 2
    assert rec["unallocated"] == 1 and any("not matched" in f for f in rec["flags"])
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/reconciliation", headers=a.h["mum"])
    ).status_code == 403
    _ = before


async def test_one_accounts_webhook_never_credits_another(client, sm, world):
    a = await _billed(client, sm, world)
    # Township sets its own account with its own secret; Central has a pending card payment.
    await set_account(
        client, {"channels": ["card"], "secret_key": SECRET_B}, a.h["umu"], a.h["head_umu"]
    )
    await set_account(
        client, {"channels": ["card"], "secret_key": SECRET_A}, a.h["fino"], a.h["head"]
    )
    inv = a.invoices[a.kids[0]]
    pay = await client.post(f"/v1/invoices/{inv.id}/pay", json={}, headers=a.h["mum"] | _key())
    ref, amount = pay.json()["payment"]["gateway_ref"], pay.json()["payment"]["amount_minor"]
    township = (await client.get("/v1/payment-account", headers=a.h["umu"])).json()["account"]
    event = {
        "event": "charge.success",
        "data": {"reference": ref, "amount": amount, "currency": "NGN"},
    }
    body, headers = signed(SECRET_B, event)  # genuinely signed, but by Township's account
    r = await client.post(township["webhook_path"], content=body, headers=headers)
    assert r.json() == {"status": "unknown reference"}
    # Township's invoices by number through Township's virtual account: not Central's.
    nuban = {
        "event": "charge.success",
        "data": {
            "reference": "TX-9",
            "amount": 100,
            "currency": "NGN",
            "channel": "dedicated_nuban",
            "metadata": {"invoice_number": inv.number},
        },
    }
    body, headers = signed(SECRET_B, nuban)
    assert (await client.post(township["webhook_path"], content=body, headers=headers)).json() == {
        "status": "unknown reference"
    }
    async with sm() as s:
        p = (await s.execute(raw(select(Payment).where(Payment.gateway_ref == ref)))).scalar_one()
        assert p.status == "pending"
    # A wrong amount on the right account is refused and stays pending.
    central = (await client.get("/v1/payment-account", headers=a.h["fino"])).json()["account"]
    body, headers = signed(SECRET_A, {**event, "data": {**event["data"], "amount": amount - 1}})
    assert (await client.post(central["webhook_path"], content=body, headers=headers)).json() == {
        "status": "refused"
    }
    failed = {
        "event": "charge.failed",
        "data": {"reference": ref, "amount": amount, "currency": "NGN"},
    }
    body, headers = signed(SECRET_A, failed)
    assert (await client.post(central["webhook_path"], content=body, headers=headers)).json() == {
        "status": "failed"
    }


async def test_a_private_school_uses_the_whole_platform_billing_included(client, sm, world, app):
    """A newly approved private school: every module's main screen opens for its administrator;
    its payment account lives in its own tenant, out of the State's reach; a card payment without
    its own account is refused rather than paid to a platform account; the provider sees fees
    across its schools; the regulator's fee, when set, is paid before approval."""
    tenant, bodies = await _billed_state(sm, world)
    asubeb = bodies["ASUBEB"]
    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, asubeb, None, system=True)):
            await governance.set_config(
                s,
                scope_node_id=asubeb,
                key="private.registration_fee",
                value={"amount_minor": 2_500_000},
            )
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    mine = (await client.get(f"/v1/provider/applications/{ref}", headers=h)).json()
    assert mine["fee"] == {"amount_minor": 2_500_000, "paid": False}
    rh = await regulator(client, sm, tenant, asubeb)
    for step in ("under_review", "site_inspection"):
        await client.post(
            f"/v1/private-school-applications/{ref}/transition", json={"to": step}, headers=rh
        )
    early = await client.post(
        f"/v1/private-school-applications/{ref}/transition", json={"to": "approved"}, headers=rh
    )
    assert early.status_code == 422 and "fee" in early.json()["detail"]
    fee = await client.post(f"/v1/provider/applications/{ref}/fee", headers=h | _key())
    assert fee.status_code == 201 and fee.json()["authorization_url"].startswith("/app/pay/dev/")
    done = await client.post(f"/v1/payments/dev/{fee.json()['payment_reference']}/complete")
    assert done.json()["status"] == "confirmed"
    async with sm() as s:
        p = (await s.execute(raw(select(Payment).where(Payment.reference == ref)))).scalar_one()
        assert p.tenant_id == tenant.id and p.scope_node_id == asubeb  # the regulator's account
    again = await client.post(f"/v1/provider/applications/{ref}/fee", headers=h | _key())
    assert again.status_code == 409
    assert (await client.get(f"/v1/provider/applications/{ref}", headers=h)).json()["fee"][
        "paid"
    ] is True
    ok = await client.post(
        f"/v1/private-school-applications/{ref}/transition", json={"to": "approved"}, headers=rh
    )
    assert ok.status_code == 200, ok.text

    school = (await client.get("/v1/provider/schools", headers=h)).json()["items"][0]
    w = (
        await client.post(f"/v1/provider/schools/{school['institution_id']}/workspace", headers=h)
    ).json()
    wh = {"Authorization": f"Bearer {w['access_token']}"}
    me = (await client.get("/v1/me", headers=wh)).json()
    inst = (await client.get("/v1/institutions", headers=wh)).json()["items"][0]
    iid = inst["id"]
    for path in (
        "/v1/institutions",
        "/v1/sessions",
        "/v1/curricula",
        "/v1/staff",
        "/v1/lms/courses",
        "/v1/messaging/conversations",
        "/v1/notifications",
        "/v1/daybook",
        "/v1/infrastructure/sites",
        "/v1/inspections",
        "/v1/entrance/exams",
        "/v1/fees/rules",
        f"/v1/institutions/{iid}/invoices",
        f"/v1/institutions/{iid}/billing-summary",
        f"/v1/institutions/{iid}/file-plan",
        "/v1/payment-account",
        f"/v1/institutions/{iid}/reconciliation",
    ):
        r = await client.get(path, headers=wh)
        assert r.status_code == 200, (path, r.status_code, r.text[:200])
    # Its payment account, in its own tenant.
    r = await client.put(
        "/v1/payment-account", json={"channels": ["card"], "secret_key": SECRET_A}, headers=wh
    )
    assert r.status_code == 202, r.text
    # The proprietor is the school's only approver: they confirm it themselves, but only once
    # a day has passed since they proposed it (ADR-062).
    decide = f"/v1/payment-account/changes/{r.json()['change']['id']}/decide"
    early = await client.post(decide, json={"approve": True}, headers=wh | _key())
    assert early.status_code == 403 and "24 hours" in early.json()["next_action"]
    async with sm() as s, s.begin():
        pending = (await s.execute(raw(select(PaymentAccountChange)))).scalar_one()
        await s.execute(
            raw(
                update(PaymentAccountChange)
                .where(PaymentAccountChange.id == pending.id)
                .values(requested_at=pending.requested_at - timedelta(hours=25))
            )
        )
    later = await client.post(decide, json={"approve": True}, headers=wh | _key())
    assert later.status_code == 200, later.text
    officer = await client.get(
        "/v1/payment-account", headers=rh | {"X-Scope-Node-Id": me["active_scope_id"]}
    )
    # The school's root sits under its LGEA (the regulatory link), but its account lives in the
    # school's own tenant: the State's officer finds nothing there.
    assert officer.status_code == 200 and officer.json()["account"] is None
    meddle = await client.put(
        "/v1/payment-account",
        json={"channels": ["card"], "secret_key": SECRET_B},
        headers=rh | {"X-Scope-Node-Id": me["active_scope_id"]},
    )
    assert meddle.status_code == 403  # nor set where the school's money goes
    async with sm() as s:
        acct = (await s.execute(raw(select(PaymentAccount)))).scalars().all()
        assert [x.tenant_id for x in acct] == [inst_tenant(me)]
    # The provider's billing view across its schools (no invoices yet: zeros, not errors).
    b = (await client.get("/v1/provider/billing", headers=h)).json()
    assert b["items"][0]["name"] == SCHOOL["name"] and b["total"]["invoiced_minor"] == 0


def inst_tenant(me):
    import uuid

    return uuid.UUID(me["tenant_id"])


async def _billed_state(sm, world):
    from tests.integration.test_tertiary_register import _abia

    return await _abia(sm, world)


async def test_private_school_card_payments_go_only_to_its_own_account(client, sm, world):
    a = await _billed(client, sm, world)
    from syntegra.institutions.models import Institution

    async with sm() as s, s.begin():
        inst = (
            await s.execute(raw(select(Institution).where(Institution.id == a.aba.id)))
        ).scalar_one()
        with use_context(RequestContext(inst.tenant_id, inst.scope_node_id, None, system=True)):
            inst.ownership = "private"
            await s.flush()
    inv = a.invoices[a.kids[0]]
    opts = (await client.get(f"/v1/invoices/{inv.id}/payment-options", headers=a.h["mum"])).json()
    assert opts["items"] == []  # no platform gateway for a private school
    r = await client.post(f"/v1/invoices/{inv.id}/pay", json={}, headers=a.h["mum"] | _key())
    assert r.status_code == 409 and "own account" in r.json()["detail"]
    nothing = await client.post(
        f"/v1/invoices/{inv.id}/deposits",
        data={
            "channel": "bank_transfer",
            "amount_minor": "100",
            "reference": "TRF-1",
            "paid_on": today().isoformat(),
        },
        headers=a.h["mum"] | _key(),
    )
    assert nothing.status_code == 422


async def test_totals_and_domain_edges(sm, world, app):
    a = await _school(sm, world)
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.school, None, system=True)):
            assert await ch.totals(s, []) == {}
            with pytest.raises(Exception, match="card, bank transfer"):
                await ch.set_account(
                    s, app.state.field_crypto.cipher, a.school, ch.AccountIn(["cheque"])
                )
            with pytest.raises(Exception, match="10-digit"):
                await ch.set_account(
                    s,
                    app.state.field_crypto.cipher,
                    a.school,
                    ch.AccountIn(
                        ["bank_transfer"], bank_name="B", account_name="N", account_number="12"
                    ),
                )
    assert ch.sniff(PNG) == "image/png" and ch.sniff(b"MZ") is None
    assert re.match(ch.REFERENCE, "TLR-1234") and not re.match(ch.REFERENCE, "a b")
    _ = (DepositClaim, PLATFORM_BYPASS, date)


async def test_channel_edges(client, sm, world, app, monkeypatch):
    from syntegra.core.errors import ValidationFailed
    from syntegra.platform.payments import Checkout, PaystackGateway

    a = await _billed(client, sm, world)
    await set_account(
        client,
        {"channels": ["card", "bank_transfer", "cash_deposit"], "secret_key": SECRET_A, **BANK},
        a.h["fino"],
        a.h["head"],
    )
    inv = a.invoices[a.kids[0]]
    # Proofs: empty, the wrong type, and held while the scanner is down.
    for proof, why in ((b"", "PDF, JPEG or PNG"), (b"MZ...", "PDF, JPEG or PNG")):
        r = await client.post(
            f"/v1/invoices/{inv.id}/deposits",
            data={
                "channel": "bank_transfer",
                "amount_minor": "100",
                "reference": f"P-{len(proof)}-X",
                "paid_on": today().isoformat(),
            },
            files={"proof": ("p.png", proof, "image/png")},
            headers=a.h["mum"] | _key(),
        )
        assert r.status_code == 422 and why in r.json()["detail"]
    app.state.scanner.down = True
    key = _key()
    form = {
        "channel": "bank_transfer",
        "amount_minor": "100",
        "reference": "HELD-0001",
        "paid_on": today().isoformat(),
    }
    held = await client.post(
        f"/v1/invoices/{inv.id}/deposits",
        data=form,
        files={"proof": ("p.png", PNG, "image/png")},
        headers=a.h["mum"] | key,
    )
    assert held.json()["proof_scan"] == "pending"
    again = await client.post(
        f"/v1/invoices/{inv.id}/deposits",
        data=form,
        files={"proof": ("p.png", PNG, "image/png")},
        headers=a.h["mum"] | key,
    )
    assert again.headers["idempotent-replayed"] == "true"
    claim = held.json()["id"]
    assert (await client.get(f"/v1/deposits/{claim}/proof", headers=a.h["fino"])).status_code == 409
    async with sm() as s, s.begin():
        assert await ch.scan_pending_proofs(s, app.state.document_store, app.state.scanner) == 0
    app.state.scanner.down = False
    async with sm() as s, s.begin():
        assert await ch.scan_pending_proofs(s, app.state.document_store, app.state.scanner) == 1
    assert (await client.get(f"/v1/deposits/{claim}/proof", headers=a.h["fino"])).status_code == 200
    bare = await client.post(
        f"/v1/invoices/{inv.id}/deposits",
        data=form | {"reference": "BARE-0001"},
        headers=a.h["mum"] | _key(),
    )
    assert (
        await client.get(f"/v1/deposits/{bare.json()['id']}/proof", headers=a.h["fino"])
    ).status_code == 404
    # A proof found infected by a later scan is dropped, never opened.
    app.state.scanner.down = True
    bad = await client.post(
        f"/v1/invoices/{inv.id}/deposits",
        data=form | {"reference": "LATE-0001"},
        files={"proof": ("p.pdf", b"%PDF-1.4 " + EICAR, "application/pdf")},
        headers=a.h["mum"] | _key(),
    )
    app.state.scanner.down = False
    async with sm() as s, s.begin():
        assert await ch.scan_pending_proofs(s, app.state.document_store, app.state.scanner) == 1
    assert (
        await client.get(f"/v1/deposits/{bad.json()['id']}/proof", headers=a.h["fino"])
    ).status_code == 404
    key = _key()
    one = await client.post(
        f"/v1/deposits/{claim}/decide", json={"approve": True}, headers=a.h["fino"] | key
    )
    two = await client.post(
        f"/v1/deposits/{claim}/decide", json={"approve": True}, headers=a.h["fino"] | key
    )
    assert one.status_code == 200 and two.headers["idempotent-replayed"] == "true"
    # The domain's own checks, whatever the web layer let through.
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        for data, why in (
            (ch.ClaimIn("bank_transfer", 0, "REF-0009", today()), "more than zero"),
            (ch.ClaimIn("bank_transfer", 10, "a b", today()), "reference"),
        ):
            with pytest.raises(ValidationFailed, match=why):
                await ch.record_claim(
                    s, app.state.document_store, app.state.scanner, inv.id, data, None
                )
        row = (await s.execute(select(PaymentAccount))).scalar_one()
        # An account and an invoice number the account does not hold: nothing credited. A transfer
        # notified twice is credited once.
        assert (
            await ch.automatic_transfer(s, row, "R-1", "INV-1999-000009", 100, "NGN", None) is None
        )
        first = await ch.automatic_transfer(s, row, "R-2", inv.number, 100, "NGN", None)
        second = await ch.automatic_transfer(s, row, "R-2", inv.number, 100, "NGN", None)
        assert first.id == second.id
        row.secret_enc = None
        assert ch.gateway_secret(app.state.field_crypto.cipher, row) is None
        await s.rollback()

    # Reconciliation flags; fee totals with real invoices.
    pay = await client.post(
        f"/v1/invoices/{a.invoices[a.kids[2]].id}/pay", json={}, headers=a.h["fino"] | _key()
    )
    assert pay.status_code == 201
    rec = (
        await client.get(f"/v1/institutions/{a.aba.id}/reconciliation", headers=a.h["fino"])
    ).json()
    assert any("wait for authorisation" in f for f in rec["flags"])
    assert any("not confirmed" in f for f in rec["flags"])
    async with sm() as s:
        with use_context(RequestContext(a.tenant.id, a.school, None, system=True)):
            t = (await ch.totals(s, [a.aba.id]))[a.aba.id]
    assert t.invoices == 3 and t.invoiced_minor > t.collected_minor > 0 and t.outstanding_minor > 0

    # Notices for an unknown reference are answered and ignored.
    hook = (await client.get("/v1/payment-account", headers=a.h["fino"])).json()["account"][
        "webhook_path"
    ]
    body, headers = signed(
        SECRET_A, {"event": "charge.success", "data": {"reference": "NOPE-1", "amount": 1}}
    )
    assert (await client.post(hook, content=body, headers=headers)).json() == {
        "status": "unknown reference"
    }

    # In production, a card payment goes through the school's own Paystack account (no network
    # here: the gateway's checkout is replaced).
    seen = {}

    async def checkout(self, **kw):
        seen["secret"] = self._secret
        return Checkout("https://checkout.paystack.com/x", kw["reference"])

    monkeypatch.setattr(PaystackGateway, "checkout", checkout)
    monkeypatch.setattr(app.state.settings, "payment_gateway", "paystack")
    r = await client.post(
        f"/v1/invoices/{a.invoices[a.kids[1]].id}/pay", json={}, headers=a.h["mum"] | _key()
    )
    assert r.status_code == 201 and seen["secret"] == SECRET_A
    assert r.json()["authorization_url"].startswith("https://checkout.paystack.com/")


async def test_registration_fee_edges(client, sm, world, app, monkeypatch):
    tenant, bodies = await _billed_state(sm, world)
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    none = await client.post(f"/v1/provider/applications/{ref}/fee", headers=h | _key())
    assert none.status_code == 409 and "no registration fee" in none.json()["detail"]
    asubeb = bodies["ASUBEB"]
    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, asubeb, None, system=True)):
            await governance.set_config(
                s,
                scope_node_id=asubeb,
                key="private.registration_fee",
                value={"amount_minor": 100_000},
            )
    ref2 = (
        await client.post(
            "/v1/provider/applications",
            json=SCHOOL | {"name": "TEST Fee School"},
            headers=h | _key(),
        )
    ).json()["reference"]
    monkeypatch.setattr(app.state.settings, "payment_gateway", "paystack")
    r = await client.post(f"/v1/provider/applications/{ref2}/fee", headers=h | _key())
    assert r.status_code == 409 and "payment account" in r.json()["detail"]


async def test_registration_fee_goes_to_the_regulators_own_account(
    client, sm, world, app, monkeypatch
):
    from syntegra.platform.payments import Checkout, PaystackGateway

    tenant, bodies = await _billed_state(sm, world)
    asubeb = bodies["ASUBEB"]
    async with sm() as s, s.begin():
        with use_context(RequestContext(tenant.id, asubeb, None, system=True)):
            await governance.set_config(
                s,
                scope_node_id=asubeb,
                key="private.registration_fee",
                value={"amount_minor": 100_000},
            )
    rh = await regulator(client, sm, tenant, asubeb)
    rh2 = await regulator(client, sm, tenant, asubeb, login="officer2@abia.example")
    acct = await set_account(client, {"channels": ["card"], "secret_key": SECRET_B}, rh, rh2)
    assert acct["has_secret"] is True
    await open_account(client, sm)
    h = await portal_headers(client, sm)
    ref = (await client.post("/v1/provider/applications", json=SCHOOL, headers=h | _key())).json()[
        "reference"
    ]
    seen = {}

    async def checkout(self, **kw):
        seen["secret"] = self._secret
        return Checkout("https://checkout.paystack.com/fee", kw["reference"])

    monkeypatch.setattr(PaystackGateway, "checkout", checkout)
    monkeypatch.setattr(app.state.settings, "payment_gateway", "paystack")
    fee = await client.post(f"/v1/provider/applications/{ref}/fee", headers=h | _key())
    assert fee.status_code == 201 and seen["secret"] == SECRET_B
