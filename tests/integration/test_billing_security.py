"""The billing security pass (ADR-062): each test pins one fix."""

import hashlib
import hmac
import uuid
from datetime import date, timedelta

import orjson
import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import event, select

from syntegra.billing import api as bil
from syntegra.billing.models import Refund
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.platform.payments import DevGateway
from tests.integration.test_billing import _price, _school
from tests.integration.test_learners import _user
from tests.integration.test_staff import as_


async def _issued(sm, world):
    """Central School Aba's first-term invoices, issued (bursar prepares, head approves)."""
    a = await _school(sm, world)
    await _price(sm, a)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        run = await bil.prepare_run(s, a.aba.id, a.term1.id, date(2026, 10, 1))
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await bil.approve_run(s, run.id)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        await bil.issue_run(s, run.id)
        a.invs = {
            i.learner_name.split()[0]: i for i in await bil.invoices(s, institution_id=a.aba.id)
        }
    return a


async def test_a_payment_at_one_school_never_settles_another_schools_invoice(sm, world):
    a = await _issued(sm, world)
    chidi = a.invs["Chidi"]
    root = a.tenant.root_scope_node_id
    umu = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        fino_umu = await _user(s, a, "bursar@township.example", "FINO", umu)
        fino_state = await _user(s, a, "bursar@moe.example", "FINO", root)
    async with sm() as s, s.begin(), as_(a, fino_umu, umu):
        # Quoting Aba's invoice number, or naming Aba's pupil, at Township School.
        by_number = await bil.record_payment(
            s, a.umu.id, bil.PaymentIn("cash", 1_000_000, reference=chidi.number)
        )
        assert by_number.allocations == [] and by_number.unallocated_minor == 1_000_000
        with pytest.raises(NotFound, match="learner"):  # Aba's pupil is not Township's
            await bil.record_payment(
                s, a.umu.id, bil.PaymentIn("cash", 500_000, learner_id=a.kids[0])
            )
    async with sm() as s, s.begin(), as_(a, fino_state, root):
        # Someone above both schools cannot cross them by naming the invoice either.
        with pytest.raises(Conflict, match="another school"):
            await bil.record_payment(s, a.umu.id, bil.PaymentIn("cash", 1_000, invoice_id=chidi.id))
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        assert (await bil.get_invoice(s, chidi.id)).balance_minor == 2_800_000  # untouched


async def test_refund_approval_locks_the_refund_so_it_pays_out_once(sm, world):
    a = await _issued(sm, world)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        over = await bil.record_payment(
            s, a.aba.id, bil.PaymentIn("pos", 3_000_000, "POS-9", learner_id=a.kids[1])
        )
        ref = await bil.request_refund(s, over.id, 400_000, "Overpaid at the POS")
    seen = []

    def watch(state):
        if state.is_select and Refund in [d["entity"] for d in state.statement.column_descriptions]:
            seen.append(state.statement._for_update_arg is not None)

    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        event.listen(s.sync_session, "do_orm_execute", watch)
        assert (await bil.decide_refund(s, ref.id, True)).status == "approved"
        with pytest.raises(Conflict, match="already decided"):  # the second approval
            await bil.decide_refund(s, ref.id, True)
    assert seen and all(seen)  # every read of the refund took the row lock


async def test_a_card_success_after_a_failed_attempt_is_receipted(sm, world):
    a = await _issued(sm, world)
    tobe = a.invs["Tobe"]
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        _pending, gref = await bil.start_online_payment(s, tobe.id, "paystack")
        failed = await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", False)
        assert failed.status == "failed"
        # A repeat of the failure changes nothing; the payer's retry that succeeds is applied.
        assert (await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", False)) == failed
        ok = await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", True)
        assert ok.status == "confirmed" and ok.receipt_number
        assert (await bil.get_invoice(s, tobe.id)).balance_minor == 0
        # And once confirmed, a late failure notice cannot undo it.
        assert (await bil.gateway_result(s, "paystack", gref, 1_700_000, "NGN", False)) == ok


def test_every_amount_has_a_ceiling():
    from syntegra.web.routers import army, billing, finance
    from syntegra.web.schemas import MAX_MINOR

    for model, extra in (
        (billing.PaymentBody, {"channel": "cash"}),
        (finance.ExpenseBody, {}),
    ):
        fields = model.model_fields
        assert fields["amount_minor"].metadata, model  # bounded
        with pytest.raises(ValidationError, match="less than or equal"):
            model.model_validate(extra | {"amount_minor": MAX_MINOR + 1})
    with pytest.raises(ValidationError):
        finance.ReconcileBody.model_validate(
            {"month": "2026-10-01", "statement_minor": -MAX_MINOR - 1}
        )
    # And nowhere in the money routers is an amount left without one.
    for mod in (army, billing, finance):
        for name in dir(mod):
            m = getattr(mod, name)
            if isinstance(m, type) and issubclass(m, BaseModel) and m.__module__ == mod.__name__:
                for fname, f in m.model_fields.items():
                    if fname.endswith("_minor") and f.annotation in (int, int | None):
                        assert any(getattr(c, "le", None) == MAX_MINOR for c in f.metadata), (
                            f"{m.__name__}.{fname}"
                        )


async def test_a_signed_webhook_with_a_malformed_amount_is_ignored(client):
    body = orjson.dumps(
        {"event": "charge.success", "data": {"reference": "SYN-X", "amount": "lots"}}
    )
    mac = hmac.new(DevGateway.SECRET.encode(), body, hashlib.sha512).hexdigest()
    r = await client.post(
        "/v1/payments/webhooks/paystack", content=body, headers={"x-paystack-signature": mac}
    )
    assert r.status_code == 200 and r.json() == {"status": "ignored"}


async def test_nothing_is_dated_into_a_reconciled_month(sm, world):
    from syntegra.billing import expenses as exp
    from syntegra.core.clock import today

    a = await _issued(sm, world)
    last_month_end = today().replace(day=1) - timedelta(days=1)
    in_last_month = last_month_end.replace(day=10)
    month = f"{last_month_end.year:04d}-{last_month_end.month:02d}"
    spend = exp.ExpenseIn(
        in_last_month, "stationery", "EXAMPLE Supplies", "Chalk and markers", 50_000, "cash"
    )
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        waiting = await exp.record_expense(s, a.aba.id, spend)  # before the month is closed
        await exp.reconcile(
            s, a.aba.id, month=month, statement_minor=0, note="Opening month: no statement yet"
        )
        for when in (in_last_month, in_last_month.replace(day=1) - timedelta(days=3)):
            with pytest.raises(Conflict, match="reconciled up to"):
                await bil.record_payment(
                    s,
                    a.aba.id,
                    bil.PaymentIn("cash", 1_000, learner_id=a.kids[0], received_on=when),
                )
            with pytest.raises(Conflict, match="reconciled up to"):
                await exp.record_expense(
                    s,
                    a.aba.id,
                    exp.ExpenseIn(
                        when, spend.category, spend.payee, spend.description, 1, spend.method
                    ),
                )
        with pytest.raises(ValidationFailed, match="future"):
            await bil.record_payment(
                s, a.aba.id, bil.PaymentIn("cash", 1, received_on=today() + timedelta(days=1))
            )
        with pytest.raises(ValidationFailed, match="auditor"):
            await bil.record_payment(
                s, a.aba.id, bil.PaymentIn("cash", 1, received_on=today() - timedelta(days=400))
            )
        # Today is still open.
        ok = await bil.record_payment(
            s, a.aba.id, bil.PaymentIn("cash", 1_000, learner_id=a.kids[0])
        )
        assert ok.receipt_number
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        # Spending that waited while its month was closed cannot be approved into it.
        with pytest.raises(Conflict, match="reconciled up to"):
            await exp.decide_expense(s, waiting.id, approve=True)
        rejected = await exp.decide_expense(
            s, waiting.id, approve=False, note="Re-record it in this month"
        )
        assert rejected.status == "rejected"


async def test_write_off_rules(sm, world):
    a = await _issued(sm, world)
    chidi = a.invs["Chidi"]
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        ask = await bil.request_credit_note(s, chidi.id, 300_000, "Sibling discount missed")
        big = await bil.request_credit_note(s, chidi.id, 2_000_000, "Hardship, pending proof")
        # The bursar who asked cannot approve, and the head is there to do it.
        with pytest.raises(Forbidden, match="other than the officer"):
            await bil.decide_credit_note(s, ask.id, True)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(NotFound):
            await bil.decide_credit_note(s, uuid.uuid4(), True)
        with pytest.raises(ValidationFailed, match="say why"):
            await bil.decide_credit_note(s, ask.id, False, "no")
        no = await bil.decide_credit_note(s, ask.id, False, "Discount already applied")
        assert no.status == "rejected" and no.credit_note_id is None
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        # The balance falls (a payment) while the big write-off waits.
        await bil.record_payment(s, a.aba.id, bil.PaymentIn("cash", 1_500_000, invoice_id=chidi.id))
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="up to the balance"):
            await bil.decide_credit_note(s, big.id, True)


async def test_payment_account_change_rules(sm, world, app):
    from syntegra.billing import channels as ch
    from syntegra.billing.models import PaymentAccount

    a = await _school(sm, world)
    cipher = app.state.field_crypto.cipher
    key_a, key_b = "sk_test_" + "a" * 40, "sk_test_" + "b" * 40
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        with pytest.raises(ValidationFailed, match="card, bank transfer"):
            await ch.propose_account(s, cipher, a.school, ch.AccountIn(["cheque"]))
        with pytest.raises(ValidationFailed, match="sk_live"):
            await ch.propose_account(s, cipher, a.school, ch.AccountIn(["card"], "nope"))
        with pytest.raises(ValidationFailed, match="10-digit"):
            await ch.propose_account(
                s, cipher, a.school, ch.AccountIn(["bank_transfer"], None, "B", "N", "12")
            )
        with pytest.raises(ValidationFailed, match="secret key"):
            await ch.propose_account(s, cipher, a.school, ch.AccountIn(["card"]))
        with pytest.raises(ValidationFailed, match="bank, account name"):
            await ch.propose_account(s, cipher, a.school, ch.AccountIn(["bank_transfer"]))
        first = await ch.propose_account(s, cipher, a.school, ch.AccountIn(["card"], key_a))
        assert isinstance(first, ch.ChangeView) and first.first_set_up
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(NotFound):
            await ch.decide_account_change(s, cipher, uuid.uuid4(), True)
        await ch.decide_account_change(s, cipher, first.id, True)
        hook = (await ch.account(s, a.school)).webhook_path
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        # Withdrawing one's own change is always allowed (with a reason).
        mine = await ch.propose_account(s, cipher, a.school, ch.AccountIn(["card"], key_b))
        gone = await ch.decide_account_change(s, cipher, mine.id, False, "Wrong key pasted")
        assert gone.status == "rejected"
        again = await ch.propose_account(s, cipher, a.school, ch.AccountIn(["card"], key_b))
        assert [c.id for c in await ch.account_changes(s, a.school)] == [again.id]
        assert len(await ch.account_changes(s, a.school, waiting_only=False)) == 3
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        done = await ch.decide_account_change(s, cipher, again.id, True, "Checked with bursar")
        assert done.status == "approved" and not done.first_set_up
        row = (await s.execute(select(PaymentAccount))).scalar_one()
        assert ch.gateway_secret(cipher, row) == key_b
        # A new secret means a new webhook address: the old one stops working.
        assert (await ch.account(s, a.school)).webhook_path != hook
