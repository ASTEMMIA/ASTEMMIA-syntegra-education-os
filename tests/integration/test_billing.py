"""Fees, billing and payments (ADR-033)."""

import hashlib
import hmac
from datetime import date

import httpx
import orjson
import pytest
from sqlalchemy import func, select

from syntegra.academic import api as acad
from syntegra.billing import api as bil
from syntegra.billing.models import LedgerEntry
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.platform.payments import Checkout, DevGateway, PaystackGateway, build_gateway
from syntegra.platform.settings import Settings
from tests.integration.test_learners import _setup, _user, pupil
from tests.integration.test_staff import CRYPTO, as_

TERM_START = date(2026, 9, 14)
FAMILIES = (
    ("Chidi", "Eze", date(2017, 3, 1), "Ngozi Eze", "08031110001"),
    ("Ada", "Eze", date(2017, 11, 2), "Ngozi Eze", "08031110001"),  # Chidi's sister
    ("Tobe", "Nwosu", date(2017, 6, 9), "Ifeoma Nwosu", "08031110003"),
)


async def _school(sm, world):
    """Central School Aba with three pupils in Primary 4A (two of them sisters and brothers),
    a bursar, the head, and the State's fee rules."""
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.fino = await _user(s, a, "bursar@central.example", "FINO", a.school)
    a.kids = []
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        for given, family, born, guardian, phone in FAMILIES:
            e = await lrn.register_direct(
                s,
                CRYPTO,
                a.aba.id,
                pupil(given, family, born=born, guardian_name=guardian, guardian_phone=phone),
                lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id, starts_on=TERM_START),
            )
            a.kids.append(e.learner_id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        a.term1, a.term2 = (await acad.get_session(s, a.s1.id)).parts[:2]
    return a


async def _price(sm, a):
    """The State sets a development levy for primary schools and the access fee; the school sets
    tuition, its own (lower) levy, a once-a-session exam fee and a sibling discount."""
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.sta, root):
        levy = await bil.create_rule(
            s,
            bil.RuleIn(
                "DEVELOPMENT_LEVY", "State development levy", 500_000, date(2026, 9, 1),
                levels=["Primary", " "],
            ),
        )  # fmt: skip
        assert levy.levels == ["primary"] and levy.status == "draft" and levy.set_here
        await bil.publish_rule(s, levy.id)
        clash = await bil.create_rule(
            s, bil.RuleIn("DEVELOPMENT_LEVY", "Levy again", 1, date(2026, 9, 1))
        )
        with pytest.raises(Conflict, match="same priority"):
            await bil.publish_rule(s, clash.id)
        await bil.retire_rule(s, clash.id, date(2026, 9, 1))  # a draft is discarded
        with pytest.raises(NotFound):
            await bil.publish_rule(s, clash.id)
        sdaf = await bil.set_access_fee(
            s, a.aba.institution_type, a.aba.ownership, 50_000, 2000, date(2026, 9, 1)
        )
        assert sdaf.institution_type == "school"  # the code, from the label
        with pytest.raises(ValidationFailed, match="unknown institution type"):
            await bil.set_access_fee(s, "Spaceport", "public", 1, 0, date(2026, 9, 1))
        with pytest.raises(Conflict, match="newer access fee"):
            await bil.set_access_fee(
                s, a.aba.institution_type, a.aba.ownership, 60_000, 2000, date(2026, 8, 1)
            )
        assert [f.amount_minor for f in await bil.access_fees(s)] == [50_000]
        a.sdaf_rule = sdaf.fee_rule_id
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(NotFound, match="at your level"):  # the State's rule is not his
            await bil.publish_rule(s, levy.id)
        with pytest.raises(ValidationFailed):
            await bil.create_rule(s, bil.RuleIn("PARKING", "Parking", 1, date(2026, 9, 1)))
        for data in (
            bil.RuleIn("TUITION", "Tuition", 2_000_000, date(2026, 9, 1)),
            bil.RuleIn("DEVELOPMENT_LEVY", "School levy", 450_000, date(2026, 9, 1)),
            bil.RuleIn("EXAMINATION", "Exam fee", 300_000, date(2026, 9, 1), period="session"),
        ):
            await bil.publish_rule(s, (await bil.create_rule(s, data)).id)
        seen = await bil.rules(s)
        assert {(r.charge_code, r.amount_minor, r.set_here) for r in seen} >= {
            ("DEVELOPMENT_LEVY", 500_000, False), ("DEVELOPMENT_LEVY", 450_000, True),
            ("SDAF", 50_000, False),
        }  # fmt: skip
        sib = await bil.add_discount(s, "sibling", "Second child", 1000, None, 2)
        assert [d.id for d in await bil.discounts(s)] == [sib.id]
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        a.award = await bil.add_award(
            s,
            bil.AwardIn(a.kids[2], "scholarship", "Abia Scholarship Board", date(2026, 9, 1),
                        percent_bp=5000, charges=["TUITION"]),
        )  # fmt: skip
        await bil.add_award(
            s, bil.AwardIn(a.kids[2], "government", "LGA bursary", date(2026, 9, 1),
                           amount_minor=100_000),
        )  # fmt: skip
        with pytest.raises(ValidationFailed):
            await bil.add_award(
                s, bil.AwardIn(a.kids[2], "sponsor", "Both", date(2026, 9, 1), 10, 10)
            )
        assert len(await bil.awards(s, a.kids[2])) == 2


async def test_term_billing_end_to_end(sm, world):
    a = await _school(sm, world)
    await _price(sm, a)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        run = await bil.prepare_run(s, a.aba.id, a.term1.id, date(2026, 10, 1))
        with pytest.raises(Conflict, match="already waiting"):
            await bil.prepare_run(s, a.aba.id, a.term1.id, date(2026, 10, 1))
        with pytest.raises(ValidationFailed, match="due date"):
            await bil.prepare_run(s, a.aba.id, a.term2.id, date(2026, 1, 1))
        with pytest.raises(Forbidden, match="other than the preparer"):
            await bil.approve_run(s, run.id)
        with pytest.raises(Conflict, match="approved before"):
            await bil.issue_run(s, run.id)
    by = {p["name"].split()[0]: p for p in run.preview}
    # Chidi: tuition 20,000 + the school's levy 4,500 + exam 3,000 + access fee 500 (naira).
    assert by["Chidi"]["liability"] == 2_800_000 and by["Chidi"]["discount"] == 0
    # Ada is the second child: 10% off everything but the access fee.
    assert by["Ada"]["discount"] == 275_000 and by["Ada"]["liability"] == 2_525_000
    # Tobe: the LGA's bursary first, then half his tuition from the scholarship.
    assert by["Tobe"]["funded"] == 1_100_000 and by["Tobe"]["liability"] == 1_700_000
    assert run.totals["liability"] == 7_025_000 and run.totals["stacking"] == "best"
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await bil.approve_run(s, run.id)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        issued = await bil.issue_run(s, run.id)
        assert issued.status == "issued" and issued.totals["issued"] == 3
        invs = {
            i.learner_name.split()[0]: i for i in await bil.invoices(s, institution_id=a.aba.id)
        }
        chidi, ada, tobe = invs["Chidi"], invs["Ada"], invs["Tobe"]
        assert chidi.number.startswith("INV-") and chidi.balance_minor == 2_800_000
        detail = await bil.get_invoice(s, chidi.id)
        assert [x.charge_code for x in detail.lines] == [
            "TUITION", "DEVELOPMENT_LEVY", "EXAMINATION", "SDAF",
        ]  # fmt: skip
        # Nobody is billed twice for the term.
        again = await bil.prepare_run(s, a.aba.id, a.term1.id, date(2026, 10, 1))
        assert again.preview == [] and {e["why"] for e in again.exceptions} == {"already invoiced"}
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="nothing to bill"):
            await bil.approve_run(s, again.id)
        assert (await bil.cancel_run(s, again.id)).status == "cancelled"
        with pytest.raises(Conflict, match="credit notes"):
            await bil.cancel_run(s, run.id)
        assert [r.status for r in await bil.runs(s, a.aba.id)] == ["cancelled", "issued"]

    # ---- payments at the bank: allocated, receipted, duplicates caught
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        p1 = await bil.record_payment(
            s, a.aba.id,
            bil.PaymentIn("bank_transfer", 1_000_000, "TRF-0001", chidi.number.lower(),
                          payer_name="Ngozi Eze"),
        )  # fmt: skip
        assert p1.receipt_number.startswith("RCT-") and p1.unallocated_minor == 0
        assert p1.allocations[0]["invoice_id"] == str(chidi.id)
        with pytest.raises(Conflict, match="already recorded"):
            await bil.record_payment(s, a.aba.id, bil.PaymentIn("bank_transfer", 5, "TRF-0001"))
        with pytest.raises(ValidationFailed, match="reference"):
            await bil.record_payment(s, a.aba.id, bil.PaymentIn("cheque", 5))
        with pytest.raises(ValidationFailed, match="gateway"):
            await bil.record_payment(s, a.aba.id, bil.PaymentIn("paystack", 5, "X"))
        p2 = await bil.record_payment(
            s, a.aba.id,
            bil.PaymentIn("cash", 1_000_000, learner_id=a.kids[0], payer_name="NGOZI EZE "),
        )  # fmt: skip
        assert (
            p2.possible_duplicate and not p1.possible_duplicate
        )  # same payer and amount within 10 minutes
        # Ada's mother overpays; the rest waits, unallocated, for a refund.
        p3 = await bil.record_payment(
            s, a.aba.id, bil.PaymentIn("pos", 3_000_000, "POS-77", learner_id=a.kids[1])
        )
        assert p3.unallocated_minor == 475_000
        with pytest.raises(ValidationFailed, match="only unallocated"):
            await bil.request_refund(s, p3.id, 500_000, "Overpaid at the POS")
        ref = await bil.request_refund(s, p3.id, 400_000, "Overpaid at the POS")
        with pytest.raises(Forbidden, match="other than the requester"):
            await bil.decide_refund(s, ref.id, True)
        assert [r.id for r in await bil.refunds(s)] == [ref.id]
        chidi_now = await bil.get_invoice(s, chidi.id)
        assert chidi_now.balance_minor == 800_000 and len(chidi_now.payments) == 2
        # A write-off waits for a second officer (ADR-062); what waits counts against the balance.
        ask = await bil.request_credit_note(s, chidi.id, 100_000, "Uniform returned unused")
        assert ask.status == "pending" and ask.invoice_number == chidi.number
        waiting = await bil.get_invoice(s, chidi.id)
        assert waiting.balance_minor == 800_000 and waiting.credit_requests[0]["id"] == str(ask.id)
        with pytest.raises(ValidationFailed, match="up to the balance"):
            await bil.request_credit_note(s, chidi.id, 700_001, "Too much credit")
        with pytest.raises(ValidationFailed, match="say why"):
            await bil.request_credit_note(s, chidi.id, 1, "no")
        assert [r.id for r in await bil.credit_requests(s, a.aba.id)] == [ask.id]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        cn = await bil.decide_credit_note(s, ask.id, True)
        assert cn.status == "approved" and cn.credit_note_id
        with pytest.raises(Conflict, match="already decided"):
            await bil.decide_credit_note(s, ask.id, True)
        with pytest.raises(NotFound):
            await bil.decide_credit_note(s, ref.id, True)  # not a write-off
        after = await bil.get_invoice(s, chidi.id)
        assert after.balance_minor == 700_000 and after.credit_notes[0]["number"].startswith("CRN-")
        assert after.credit_requests == [] and await bil.credit_requests(s, a.aba.id) == []
        assert len(await bil.credit_requests(s, a.aba.id, waiting_only=False)) == 1
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        planned = await bil.set_instalments(
            s, chidi.id, [(date(2026, 10, 15), 400_000), (date(2026, 11, 15), 300_000)]
        )
        assert [x["amount_minor"] for x in planned.instalments] == [400_000, 300_000]
        with pytest.raises(ValidationFailed, match="add up"):
            await bil.set_instalments(
                s, chidi.id, [(date(2026, 10, 15), 1), (date(2026, 11, 15), 1)]
            )
        with pytest.raises(Conflict, match="only an open"):
            await bil.set_instalments(s, ada.id, [(date(2026, 10, 15), 1), (date(2026, 11, 1), 1)])
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        done = await bil.decide_refund(s, ref.id, True)
        assert done.status == "approved"
        with pytest.raises(Conflict, match="already decided"):
            await bil.decide_refund(s, ref.id, False)

    # ---- online: the gateway's signed result is the only confirmation
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        pending, gref = await bil.start_online_payment(s, tobe.id, "paystack")
        assert pending.status == "pending" and pending.amount_minor == 1_700_000
        with pytest.raises(ValidationFailed, match="pay up to"):
            await bil.start_online_payment(s, tobe.id, "paystack", 9_999_999)
        assert await bil.gateway_payment_scope(s, gref) == (a.tenant.id, a.school)
        assert await bil.gateway_payment_scope(s, "nope") is None
        assert await bil.pending_amount(s, gref) == (1_700_000, "NGN")
        with pytest.raises(ValidationFailed, match="different amount"):
            await bil.gateway_result(s, "paystack", gref, 1, "NGN", True)
        ok = await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", True)
        assert ok.status == "confirmed" and ok.receipt_number
        assert (await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", True)) == ok
        assert await bil.gateway_result(s, "paystack", "SYN-UNKNOWN", 1, "NGN", True) is None
        with pytest.raises(Conflict, match="nothing to pay"):
            await bil.start_online_payment(s, tobe.id, "paystack")
        # Overdue reminders, once each; nothing is ever withheld from the child.
        assert await bil.flag_overdue(s, date(2026, 10, 20)) == 1  # Chidi's
        assert await bil.flag_overdue(s, date(2026, 10, 21)) == 0
        summ = await bil.summary(s, a.aba.id, a.term1.id)
        assert (summ.invoices, summ.billed_minor, summ.funded_minor) == (3, 7_025_000, 1_100_000)
        assert summ.outstanding_minor == 700_000 and summ.unallocated_minor == 75_000
        st = await bil.statement(s, a.kids[0])
        assert st.balance_minor == 700_000 and len(st.payments) == 2
        # The ledger balances, account by account.
        tb = await bil.trial_balance(s, a.aba.id)
        assert sum(r.debit_minor for r in tb) == sum(r.credit_minor for r in tb) > 0
        rec = next(r for r in tb if r.account == bil.A_RECEIVABLE)
        assert rec.debit_minor - rec.credit_minor == 700_000
    async with sm() as s:
        n = (await s.execute(select(func.count()).select_from(LedgerEntry))).scalar_one()
        assert n > 20

    # ---- the State reconciles the access fee across its schools
    async with sm() as s, s.begin(), as_(a, a.sta, a.tenant.root_scope_node_id):
        rem = await bil.reconcile_access_fee(s, "2026/2027", a.term1.name)
        [row] = [x for x in rem.snapshot if x["institution_id"] == str(a.aba.id)]
        assert (row["enrolled"], row["charged_minor"], row["not_charged"]) == (3, 150_000, 0)
        assert rem.collected_minor == row["collected_minor"] and rem.due_minor > 0
        with pytest.raises(ValidationFailed, match="reconciled amount"):
            await bil.record_remittance(s, rem.id, 1, "NIP-123456")
        done = await bil.record_remittance(s, rem.id, rem.due_minor, "NIP-123456")
        assert done.status == "remitted" and await bil.remittances(s) == [done]
        with pytest.raises(Conflict, match="already remitted"):
            await bil.reconcile_access_fee(s, "2026/2027", a.term1.name)
        with pytest.raises(NotFound):
            await bil.reconcile_access_fee(s, "2030/2031", a.term1.name)


def test_gateways():
    dev = build_gateway(Settings(env="test"))
    assert isinstance(dev, DevGateway)
    body = orjson.dumps({"event": "charge.success"})
    sig = hmac.new(DevGateway.SECRET.encode(), body, hashlib.sha512).hexdigest()
    assert dev.signature_ok(body, sig) and not dev.signature_ok(body, "x")
    with pytest.raises(RuntimeError, match="real payment gateway"):
        build_gateway(Settings(env="prod"))
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        build_gateway(Settings(payment_gateway="paystack"))
    live = build_gateway(Settings(env="prod", payment_gateway="paystack", paystack_secret_key="sk"))
    assert isinstance(live, PaystackGateway)
    assert live.signature_ok(body, hmac.new(b"sk", body, hashlib.sha512).hexdigest())


async def test_paystack_checkout(monkeypatch):
    """Paystack is asked for a hosted page; card details never reach Syntegra."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = orjson.loads(request.content)
        if seen["body"]["reference"] == "SYN-NO":
            return httpx.Response(200, json={"status": False, "message": "Invalid key"})
        data = {"authorization_url": "https://checkout.paystack.com/abc", "reference": "SYN-1"}
        return httpx.Response(200, json={"status": True, "data": data})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    gw = PaystackGateway("sk_test", "https://api.paystack.test/")
    args = {"amount_minor": 500, "currency": "NGN", "email": "p@example.com", "callback_url": "x"}
    c = await gw.checkout(reference="SYN-1", **args)
    assert c == Checkout("https://checkout.paystack.com/abc", "SYN-1")
    assert seen["auth"] == "Bearer sk_test" and seen["body"]["amount"] == 500
    with pytest.raises(RuntimeError, match="Invalid key"):
        await gw.checkout(reference="SYN-NO", **args)


async def test_http(client, sm, world, app):
    a = await _school(sm, world)
    await _price(sm, a)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        mother = (await lrn.get_learner(s, a.kids[0])).guardians[0].person_id
        await lrn.give_guardian_account(s, a.kids[0], mother, "ngozi@example.com", sign_in_url="x")
        other = (await lrn.get_learner(s, a.kids[2])).guardians[0].person_id
        await lrn.give_guardian_account(s, a.kids[2], other, "ifeoma@example.com", sign_in_url="x")

    async def login(name, scope=a.school):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    fino, head, mum, ifeoma = (
        await login("bursar@central.example"),
        await login("head@central.example"),
        await login("ngozi@example.com"),
        await login("ifeoma@example.com"),
    )
    sta = await login("dps@abia.example", a.tenant.root_scope_node_id)
    n = iter(range(1000))

    def k(h):
        return h | {"Idempotency-Key": f"bil{next(n)}"}

    assert len((await client.get("/v1/fees/charges")).json()["items"]) == 12
    r = await client.get("/v1/fees/rules?include_retired=true", headers=head)
    assert r.status_code == 200 and len(r.json()["items"]) >= 4
    assert (await client.get("/v1/fees/rules", headers=mum)).status_code == 403
    body = {"charge_code": "PTA", "name": "PTA levy", "amount_minor": 100_000,
            "effective_from": "2026-09-01", "levels": ["primary"]}  # fmt: skip
    r = await client.post("/v1/fees/rules", json=body, headers=k(head))
    assert r.status_code == 201, r.text
    pta = r.json()["id"]
    r = await client.post(f"/v1/fees/rules/{pta}/publish", headers=k(head))
    assert r.json()["status"] == "published"
    r = await client.post(
        f"/v1/fees/rules/{pta}/revise", json=body | {"amount_minor": 120_000,
                                                     "effective_from": "2027-01-01"},
        headers=k(head),
    )  # fmt: skip
    assert r.status_code == 201 and r.json()["version"] == 2, r.text
    r = await client.post(
        f"/v1/fees/rules/{r.json()['id']}/retire", json={"from_date": "2027-01-01"}, headers=k(head)
    )
    assert r.status_code == 200
    r = await client.post(
        "/v1/fees/discounts",
        json={"kind": "staff_child", "name": "Staff children", "percent_bp": 2500},
        headers=k(head),
    )
    staff_disc = r.json()["id"]
    assert len((await client.get("/v1/fees/discounts", headers=fino)).json()["items"]) == 2
    r = await client.post(f"/v1/fees/discounts/{staff_disc}/end", headers=k(head))
    assert r.json() == {"ended": True}
    r = await client.post(
        f"/v1/learners/{a.kids[0]}/funding",
        json={"source": "sponsor", "funder": "Aba Rotary Club", "starts_on": "2027-01-01",
              "amount_minor": 50_000},
        headers=k(fino),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/v1/funding/{r.json()['id']}/end", json={"on": "2027-02-01"}, headers=k(fino)
    )
    assert r.json()["ends_on"] == "2027-02-01"
    assert (
        len((await client.get(f"/v1/learners/{a.kids[0]}/funding", headers=fino)).json()["items"])
        == 1
    )

    # Bursar prepares, head approves, bursar issues.
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/billing-runs",
        json={"period_id": str(a.term1.id), "due_on": "2026-10-01"},
        headers=k(fino),
    )
    assert r.status_code == 201, r.text
    run = r.json()["id"]
    assert (await client.get(f"/v1/billing-runs/{run}", headers=head)).json()["status"] == "preview"
    assert (
        await client.post(f"/v1/billing-runs/{run}/approve", headers=k(fino))
    ).status_code == 403
    assert (
        await client.post(f"/v1/billing-runs/{run}/approve", headers=k(head))
    ).status_code == 200
    r = await client.post(f"/v1/billing-runs/{run}/issue", headers=k(fino))
    assert r.json()["status"] == "issued", r.text
    assert (
        len(
            (await client.get(f"/v1/institutions/{a.aba.id}/billing-runs", headers=fino)).json()[
                "items"
            ]
        )
        == 1
    )
    invs = (
        await client.get(
            f"/v1/institutions/{a.aba.id}/invoices",
            params={"period_id": str(a.term1.id), "outstanding": "true"},
            headers=fino,
        )
    ).json()["items"]
    by = {i["learner_id"]: i for i in invs}
    chidi, tobe = by[str(a.kids[0])], by[str(a.kids[2])]
    assert chidi["liability_minor"] == 2_900_000  # with the new PTA levy

    # The mother sees her own child's invoice and statement; not another family's.
    r = await client.get(f"/v1/invoices/{chidi['id']}", headers=mum)
    assert r.status_code == 200 and len(r.json()["lines"]) == 5
    assert (await client.get(f"/v1/invoices/{tobe['id']}", headers=mum)).status_code == 404
    assert (await client.get(f"/v1/learners/{a.kids[2]}/statement", headers=mum)).status_code == 404
    st = (await client.get(f"/v1/learners/{a.kids[0]}/statement", headers=mum)).json()
    assert st["balance_minor"] == 2_900_000
    mine = (await client.get("/v1/me/fees", headers=mum)).json()["items"]
    assert {x["learner_id"] for x in mine} == {str(a.kids[0]), str(a.kids[1])}  # both of hers
    staff_view = (await client.get(f"/v1/learners/{a.kids[0]}/statement", headers=fino)).json()
    assert staff_view == st

    # She pays online: the dev gateway's page, then its signed result.
    r = await client.post(
        f"/v1/invoices/{chidi['id']}/pay", json={"amount_minor": 900_000}, headers=k(mum)
    )
    assert r.status_code == 201, r.text
    url = r.json()["authorization_url"]
    ref = url.rsplit("/", 1)[1]
    assert url.endswith(f"/pay/dev/{ref}") and r.json()["payment"]["status"] == "pending"
    r = await client.post(f"/v1/payments/dev/{ref}/complete")
    assert r.status_code == 200 and r.json()["status"] == "confirmed", r.text
    assert (await client.post("/v1/payments/dev/SYN-NONE/complete")).status_code == 404
    # A Paystack webhook: only a correctly signed one counts; a repeat changes nothing.
    r = await client.post(
        f"/v1/invoices/{tobe['id']}/pay", json={"email": "ifeoma@example.com"}, headers=k(ifeoma)
    )
    tref = r.json()["authorization_url"].rsplit("/", 1)[1]
    due = r.json()["payment"]["amount_minor"]
    assert due == 1_800_000  # his share, with the PTA levy

    def signed(payload):
        body = orjson.dumps(payload)
        mac = hmac.new(DevGateway.SECRET.encode(), body, hashlib.sha512).hexdigest()
        return {"content": body, "headers": {"x-paystack-signature": mac}}

    hook = "/v1/payments/webhooks/paystack"
    short = {"event": "charge.success", "data": {"reference": tref, "amount": 1, "currency": "NGN"}}
    assert (await client.post(hook, **signed(short))).json() == {"status": "refused"}
    paid = {
        "event": "charge.success",
        "data": {"reference": tref, "amount": due, "currency": "NGN"},
    }
    bad = signed(paid) | {"headers": {"x-paystack-signature": "bad"}}
    assert (await client.post(hook, **bad)).status_code == 403
    for _ in range(2):
        r = await client.post(hook, **signed(paid))
        assert r.json() == {"status": "confirmed"}, r.text
    r = await client.post(hook, **signed({"event": "transfer.success", "data": {}}))
    assert r.json() == {"status": "ignored"}
    lost = {"event": "charge.failed", "data": {"reference": "SYN-LOST"}}
    r = await client.post(hook, **signed(lost))
    assert r.json() == {"status": "unknown reference"}

    # At the bursary: a bank payment, a credit note, a plan, an overpayment and its refund.
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/payments",
        json={"channel": "bank_transfer", "amount_minor": 3_000_000, "gateway_ref": "TRF-9",
              "learner_id": str(a.kids[1])},
        headers=k(fino),
    )  # fmt: skip
    assert r.status_code == 201 and r.json()["unallocated_minor"] == 385_000, r.text
    pay = r.json()["id"]
    assert (await client.get(f"/v1/payments/{pay}", headers=fino)).json()["receipt_number"]
    r = await client.get(
        f"/v1/institutions/{a.aba.id}/payments", params={"unallocated": "true"}, headers=fino
    )
    assert [p["id"] for p in r.json()["items"]] == [pay]
    r = await client.post(
        f"/v1/invoices/{chidi['id']}/credit-notes",
        json={"amount_minor": 100_000, "reason": "Books returned"},
        headers=k(fino),
    )
    assert r.status_code == 202 and r.json()["status"] == "pending", r.text
    ask = r.json()["id"]
    waiting = await client.get(f"/v1/institutions/{a.aba.id}/credit-requests", headers=fino)
    assert [x["id"] for x in waiting.json()["items"]] == [ask]
    mine = await client.post(
        f"/v1/credit-requests/{ask}/decide", json={"approve": True}, headers=k(fino)
    )
    assert mine.status_code == 403  # the bursar holds no approval
    once = k(head)
    r = await client.post(f"/v1/credit-requests/{ask}/decide", json={"approve": True}, headers=once)
    assert r.json()["status"] == "approved", r.text
    twice = await client.post(
        f"/v1/credit-requests/{ask}/decide", json={"approve": True}, headers=once
    )
    assert twice.json() == r.json()  # replayed, not decided twice
    assert (await client.get(f"/v1/invoices/{chidi['id']}", headers=fino)).json()[
        "balance_minor"
    ] == 1_900_000
    r = await client.put(
        f"/v1/invoices/{chidi['id']}/instalments",
        json={"instalments": [{"due_on": "2026-10-15", "amount_minor": 1_000_000},
                              {"due_on": "2026-11-15", "amount_minor": 900_000}]},
        headers=fino,
    )  # fmt: skip
    assert len(r.json()["instalments"]) == 2, r.text
    r = await client.post(
        f"/v1/payments/{pay}/allocate", json={"invoice_id": chidi["id"]}, headers=k(fino)
    )
    assert r.json()["unallocated_minor"] == 0, r.text
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/payments",
        json={"channel": "cash", "amount_minor": 5_000_000, "learner_id": str(a.kids[2])},
        headers=k(fino),
    )
    cash = r.json()["id"]
    r = await client.post(
        f"/v1/payments/{cash}/refunds",
        json={"amount_minor": 5_000_000, "reason": "Paid for the wrong child"},
        headers=k(fino),
    )
    assert r.status_code == 201, r.text
    refund = r.json()["id"]
    assert [x["id"] for x in (await client.get("/v1/refunds", headers=fino)).json()["items"]] == [
        refund
    ]
    r = await client.post(f"/v1/refunds/{refund}/decide", json={"approve": True}, headers=k(head))
    assert r.json()["status"] == "approved", r.text
    assert (await client.get(f"/v1/payments/{cash}", headers=fino)).json()["status"] == "refunded"
    s = (await client.get(f"/v1/institutions/{a.aba.id}/billing-summary", headers=head)).json()
    assert s["invoices"] == 3 and s["unallocated_minor"] == 0
    tb = (await client.get(f"/v1/institutions/{a.aba.id}/ledger", headers=fino)).json()["items"]
    assert sum(x["debit_minor"] for x in tb) == sum(x["credit_minor"] for x in tb)
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/ledger", headers=head)
    ).status_code == 403

    # The State: the access fee, reconciliation and remittance.
    r = await client.post(
        "/v1/fees/access-fee",
        json={"institution_type": "polytechnic", "ownership": "public", "amount_minor": 100_000,
              "operator_share_bp": 2000, "valid_from": "2026-09-01"},
        headers=k(sta),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert len((await client.get("/v1/fees/access-fee", headers=sta)).json()["items"]) == 2
    r = await client.post(
        "/v1/fees/access-fee/reconcile",
        json={"session_name": "2026/2027", "part": a.term1.name},
        headers=k(sta),
    )
    rem = r.json()
    assert rem["charged_minor"] == 150_000, r.text
    r = await client.post(
        f"/v1/fees/remittances/{rem['id']}/remit",
        json={"amount_minor": rem["due_minor"], "reference": "NIP-555"},
        headers=k(sta),
    )
    assert r.json()["status"] == "remitted", r.text
    assert len((await client.get("/v1/fees/remittances", headers=sta)).json()["items"]) == 1
    # Cancelling a run over HTTP; a replayed request returns the first answer.
    h = k(fino)
    body = {"period_id": str(a.term2.id), "due_on": "2027-01-20"}
    r1 = await client.post(f"/v1/institutions/{a.aba.id}/billing-runs", json=body, headers=h)
    r2 = await client.post(f"/v1/institutions/{a.aba.id}/billing-runs", json=body, headers=h)
    assert r1.status_code == 201 and r1.json() == r2.json()
    r = await client.post(f"/v1/billing-runs/{r1.json()['id']}/cancel", headers=k(fino))
    assert r.json()["status"] == "cancelled"
