"""School expenses, the monthly bank reconciliation and the finance summary (ADR-061)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from syntegra.billing import api as bil
from syntegra.billing import demo
from syntegra.billing import expenses as exp
from syntegra.billing.models import Expense, LedgerEntry
from syntegra.core.clock import today
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from tests.integration.test_billing import _school
from tests.integration.test_learners import _user
from tests.integration.test_staff import as_


def _spend(**kw):
    base = {
        "spent_on": today() - timedelta(days=2),
        "category": "stationery",
        "payee": "EXAMPLE Print Shop",
        "description": "Printing of report forms",
        "amount_minor": 25_000_00,
        "method": "cash",
    }
    return exp.ExpenseIn(**(base | kw))


def _month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


async def test_spending_needs_a_second_officer_and_reaches_the_books(sm, world):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        for kw, match in (
            ({"category": "parties"}, "categories"),
            ({"method": "crypto"}, "bank transfer, cash"),
            ({"amount_minor": 0}, "more than"),
            ({"amount_minor": exp.MAX_EXPENSE + 1}, "more than"),
            ({"spent_on": today() + timedelta(days=1)}, "future"),
            ({"spent_on": today() - timedelta(days=400)}, "auditor"),
            ({"method": "cheque"}, "reference"),
            ({"payee": " x "}, "payee"),
            ({"description": "pens"}, "description"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await exp.record_expense(s, a.aba.id, _spend(**kw))
        cash = await exp.record_expense(s, a.aba.id, _spend())
        cheque = await exp.record_expense(
            s, a.aba.id, _spend(method="cheque", reference="  CHQ  000123 ", category="maintenance")
        )
        assert cash.status == "pending" and cash.number.startswith("EXP-")
        assert (
            cash.recorded_by_name == "bursar@central.example" and cheque.reference == "CHQ 000123"
        )
        with pytest.raises(Forbidden, match="another officer"):  # never one's own spending
            await exp.decide_expense(s, cash.id, approve=True)
        assert [e.id for e in await exp.expenses(s, a.aba.id, status="pending")] == [
            cheque.id,
            cash.id,
        ]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="say why"):
            await exp.decide_expense(s, cheque.id, approve=False, note="no")
        ok = await exp.decide_expense(s, cash.id, approve=True)
        no = await exp.decide_expense(s, cheque.id, approve=False, note="  No invoice   attached ")
        assert ok.status == "approved" and ok.decided_by_name == "head@central.example"
        assert no.status == "rejected" and no.decision_note == "No invoice attached"
        with pytest.raises(Conflict, match="already approved"):
            await exp.decide_expense(s, cash.id, approve=False, note="changed my mind")
        with pytest.raises(NotFound):
            await exp.decide_expense(s, a.aba.id, approve=True)
        rows = (
            (await s.execute(select(LedgerEntry).where(LedgerEntry.memo.contains(cash.number))))
            .scalars()
            .all()
        )
        # Posted on the day the money was spent, expense against bank and cash.
        assert {(r.account, r.debit_minor, r.credit_minor, r.at.date()) for r in rows} == {
            (f"{exp.A_EXPENSE}:stationery", 25_000_00, 0, cash.spent_on),
            (bil.A_BANK, 0, 25_000_00, cash.spent_on),
        }
        assert (await exp.expense_scope(s, cash.id)) == a.school
        assert len(await exp.expenses(s, a.aba.id)) == 2


async def test_reconciling_a_month_with_the_bank(sm, world):
    a = await _school(sm, world)
    last = today().replace(day=1) - timedelta(days=1)
    month = _month(last)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        p = await bil.record_payment(
            s, a.aba.id, bil.PaymentIn("cash", 100_000_00, received_on=last.replace(day=5))
        )
        late = await bil.record_payment(  # received last month, recorded today: last month's
            s, a.aba.id, bil.PaymentIn("cash", 7_000_00, received_on=last)
        )
        assert p.receipt_number and late.receipt_number
        e = await exp.record_expense(s, a.aba.id, _spend(spent_on=last.replace(day=10)))
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await exp.decide_expense(s, e.id, approve=True)
    async with sm() as s, s.begin(), as_(a, a.fino, a.school):
        book = await exp.book_month(s, a.aba.id, month)
        assert book == {
            "income_minor": 107_000_00,
            "spent_minor": 25_000_00,
            "book_minor": 82_000_00,
        }
        for kw, match in (
            ({"month": "2026-13"}, "written 2026-11"),
            ({"month": "nonsense"}, "written 2026-11"),
            ({"month": _month(today())}, "once it has ended"),
            ({"month": month, "statement_minor": exp.MAX_EXPENSE * 11}, "statement balance"),
            ({"month": month, "statement_minor": 80_000_00}, r"differs from the books by ₦2,000"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await exp.reconcile(s, a.aba.id, **({"statement_minor": 82_000_00} | kw))
        diff = await exp.reconcile(
            s, a.aba.id, month=month, statement_minor=80_000_00,
            note="Bank charges of ₦2,000 not yet in the books",
        )  # fmt: skip
        assert diff.status == "difference" and diff.difference_minor == -2_000_00
        assert (await exp.summary(s, a.aba.id)).unreconciled_months == [month]
        agreed = await exp.reconcile(s, a.aba.id, month=month, statement_minor=82_000_00)
        assert agreed.status == "reconciled" and agreed.income_minor == 107_000_00
        assert agreed.reconciled_by_name == "bursar@central.example"
        assert [r.status for r in await exp.reconciliations(s, a.aba.id)] == [
            "reconciled",
            "difference",
        ]  # the later one stands; both are kept
        out = await exp.summary(s, a.aba.id)
        assert out.unreconciled_months == [] and out.last_reconciled == month
        assert out.last_status == "reconciled" and out.spent_year_minor in (0, 25_000_00)
        assert exp.month_bounds("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))


async def test_demonstration_finances_and_the_summary(sm, world):
    a = await _school(sm, world)
    kw = {
        "tenant_id": a.tenant.id,
        "institution_id": a.aba.id,
        "institution_scope": a.school,
        "bursar": a.fino,
        "head": a.head,
        "government_levies": True,
    }
    async with sm() as s, s.begin():
        out = await demo.load_school_finance(s, **kw)
    assert out.rules == 3 and out.invoices == 3 and out.expenses >= 3
    assert out.approved == out.expenses - demo.LEFT_PENDING
    async with sm() as s, s.begin():
        again = await demo.load_school_finance(s, **kw)  # nothing twice
    assert (again.rules, again.invoices, again.expenses, again.reconciled_months) == (0, 0, 0, 0)
    async with sm() as s, as_(a, a.head, a.school):
        sm_ = await exp.summary(s, a.aba.id)
        assert sm_.billed_minor == 3 * 6_500_00 and sm_.collected_minor == out.collected_minor
        assert sm_.outstanding_minor == sm_.billed_minor - sm_.collected_minor
        assert sm_.pending_expenses == demo.LEFT_PENDING and sm_.pending_minor > 0
        assert sum(sm_.spent_by_category.values()) == sm_.spent_year_minor > 0
        assert len(sm_.unreconciled_months) <= 1  # only the latest finished month, if any
        spent = (await s.execute(select(Expense))).scalars().all()
        assert {e.payee.split()[0] for e in spent} == {"EXAMPLE"}


async def test_a_school_without_classes_gets_no_demonstration_finances(sm, world):
    a = await _school(sm, world)
    async with sm() as s, s.begin():
        out = await demo.load_school_finance(
            s, tenant_id=a.tenant.id, institution_id=a.sec.id,
            institution_scope=a.sec.scope_node_id, bursar=a.fino, head=a.head,
        )  # fmt: skip
    assert out == demo.DemoFinance()


async def test_http(client, sm, world):
    a = await _school(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        await _user(s, a, "teacher.only@central.example", "TCH", a.school)

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.school),
        }

    n = iter(range(100))

    def k(h):
        return h | {"Idempotency-Key": f"f{next(n)}"}

    bursar = await login("bursar@central.example")
    head = await login("head@central.example")
    teacher = await login("teacher.only@central.example")
    sta = await login("dps@abia.example")
    r = await client.get("/v1/finance/categories")
    assert any(c["code"] == "utilities" for c in r.json()["items"])
    body = {
        "spent_on": str(today() - timedelta(days=1)),
        "category": "utilities",
        "payee": "EXAMPLE Fuel Station",
        "description": "Diesel for the generator",
        "amount_minor": 50_000_00,
        "method": "pos",
        "reference": "POS-778",
    }
    url = f"/v1/institutions/{a.aba.id}/expenses"
    assert (await client.post(url, json=body, headers=k(teacher))).status_code == 403
    h = k(bursar)
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 201, r.text
    again = await client.post(url, json=body, headers=h)
    assert again.json()["id"] == r.json()["id"]  # replayed, not recorded twice
    eid = r.json()["id"]
    r = await client.post(f"/v1/expenses/{eid}/decision", json={"approve": True}, headers=k(bursar))
    assert r.status_code == 403  # the bursar may not approve
    h = k(head)
    r = await client.post(f"/v1/expenses/{eid}/decision", json={"approve": True}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    again = await client.post(f"/v1/expenses/{eid}/decision", json={"approve": True}, headers=h)
    assert again.json() == r.json()
    assert (await client.get(url, headers=teacher)).status_code == 403
    r = await client.get(url, params={"status": "approved"}, headers=head)
    assert [x["id"] for x in r.json()["items"]] == [eid]
    month = _month(today().replace(day=1) - timedelta(days=1))
    base = f"/v1/institutions/{a.aba.id}"
    r = await client.get(f"{base}/books", params={"month": month}, headers=bursar)
    assert r.status_code == 200
    rec = {"month": month, "statement_minor": r.json()["book_minor"]}
    assert (
        await client.post(f"{base}/reconciliations", json=rec, headers=k(head))
    ).status_code == 403
    h = k(bursar)
    r = await client.post(f"{base}/reconciliations", json=rec, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "reconciled"
    assert (await client.post(f"{base}/reconciliations", json=rec, headers=h)).json() == r.json()
    r = await client.get(f"{base}/reconciliations", headers=head)
    assert [x["month"] for x in r.json()["items"]] == [month]
    r = await client.get(f"{base}/finance-summary", headers=sta)  # the State oversees
    assert r.status_code == 200 and r.json()["spent_year_minor"] >= 0
    assert (await client.get(f"{base}/finance-summary", headers=teacher)).status_code == 403
