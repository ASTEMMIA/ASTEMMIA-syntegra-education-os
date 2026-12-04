"""Pure billing rules (ADR-033)."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import pytest

from syntegra.billing import domain as dom

P4 = dom.Facts("primary", "P4", "school", "public")
JSS1 = dom.Facts("jss", "JSS1", "school", "private")


def rule(rid, charge, amount, *, priority=100, depth=0, scope="state", **kw):
    for k in ("levels", "years", "institution_types"):
        if kw.get(k) is not None:
            kw[k] = frozenset(kw[k])
    return dom.Rule(rid, charge, amount, priority, depth, scope, **kw)


def test_conditions_and_conflicts():
    levy = rule("a", "DEVELOPMENT_LEVY", 500_000, levels={"primary"})
    assert levy.applies(P4) and not levy.applies(JSS1)
    assert rule("b", "PTA", 1, ownership="private").applies(JSS1)
    assert not rule("b", "PTA", 1, ownership="private").applies(P4)
    assert not rule("c", "PTA", 1, years={"P5"}).applies(P4)
    assert not rule("c", "PTA", 1, institution_types={"polytechnic"}).applies(P4)
    # Same charge, scope and priority, overlapping learners: a conflict.
    with pytest.raises(dom.RuleConflict, match="same priority \\(100\\)"):
        dom.check_publishable(rule("d", "DEVELOPMENT_LEVY", 400_000), [levy])
    # Different priority, disjoint levels or ownership, another scope: all fine.
    dom.check_publishable(rule("d", "DEVELOPMENT_LEVY", 1, priority=200), [levy])
    dom.check_publishable(rule("d", "DEVELOPMENT_LEVY", 1, levels={"jss"}), [levy])
    dom.check_publishable(rule("d", "DEVELOPMENT_LEVY", 1, scope="school"), [levy])
    dom.check_publishable(levy, [levy])  # itself
    pub = rule("e", "PTA", 1, ownership="public")
    dom.check_publishable(rule("f", "PTA", 1, ownership="private"), [pub])
    with pytest.raises(dom.RuleConflict):
        dom.check_publishable(rule("f", "PTA", 1), [pub])
    with pytest.raises(dom.RuleConflict, match="unknown charge"):
        dom.check_publishable(rule("g", "PARKING", 1), [])
    with pytest.raises(dom.RuleConflict, match="negative"):
        dom.check_publishable(rule("g", "PTA", -1), [])


def test_selection_priority_then_nearest_scope_and_session_charges():
    state = rule("s", "DEVELOPMENT_LEVY", 500_000, depth=1)
    school = rule("k", "DEVELOPMENT_LEVY", 450_000, depth=3)
    urgent = rule("u", "DEVELOPMENT_LEVY", 300_000, depth=1, priority=500)
    exam = rule("x", "EXAMINATION", 300_000, period="session")
    jss = rule("j", "TUITION", 9, levels={"jss"})
    chosen = dom.select_rules([state, school, exam, jss], P4, first_part=True)
    assert {c: r.id for c, r in chosen.items()} == {"DEVELOPMENT_LEVY": "k", "EXAMINATION": "x"}
    chosen = dom.select_rules([school, urgent, state, exam], P4, first_part=False)
    assert {c: r.id for c, r in chosen.items()} == {"DEVELOPMENT_LEVY": "u"}


def test_discounts_funding_and_liability():
    rules = {
        "TUITION": rule("t", "TUITION", 2_000_000),
        "SDAF": rule("a", "SDAF", 50_000),
        "PTA": rule("p", "PTA", 100_000),
    }
    sibling = dom.Discount("sib", "sibling", 1000)
    staff = dom.Discount("stf", "staff_child", 2500, frozenset({"TUITION"}))
    assert not sibling.covers("SDAF") and staff.covers("TUITION") and not staff.covers("PTA")
    best = dom.compute(rules, [sibling, staff], [])
    assert [(x.charge_code, x.discount) for x in best.lines] == [
        ("TUITION", 500_000), ("PTA", 10_000), ("SDAF", 0),
    ]  # fmt: skip
    added = dom.compute(rules, [sibling, staff], [], stacking="additive")
    assert added.lines[0].discount == 700_000
    full = dom.compute(rules, [staff, staff, staff, staff, staff], [], stacking="additive")
    assert full.lines[0].discount == 2_000_000 and full.lines[0].liability == 0
    with pytest.raises(ValueError, match="stacking"):
        dom.compute(rules, [], [], stacking="worst")
    # Government first, then scholarship; a fixed award runs down across charges.
    gov = dom.Award("g", "government", amount_minor=2_050_000)
    sch = dom.Award("s", "scholarship", percent_bp=5000, charges=frozenset({"PTA"}))
    assert gov.covers("SDAF") and not sch.covers("TUITION")
    bill = dom.compute(rules, [sibling], [sch, gov])
    t, p, a = bill.lines
    assert t.funding == (("government", "g", 1_800_000),) and t.liability == 0
    assert p.funding == (("government", "g", 90_000),) and p.liability == 0
    assert a.funding == (("government", "g", 50_000),) and a.funded == 50_000
    assert bill.gross == 2_150_000 and bill.discount == 210_000 and bill.funded == 1_940_000
    assert bill.liability == 0
    half = dom.compute({"PTA": rules["PTA"]}, [], [sch])
    assert half.liability == 50_000 and half.funded == 50_000


def test_money_helpers():
    assert dom.pct(1_000, 3333) == 333 and dom.pct(5, 5000) == 3  # half up
    assert dom.allocate(500, [("a", 300), ("b", 0), ("c", 400)]) == [("a", 300), ("c", 200)]
    assert dom.allocate(0, [("a", 300)]) == []
    assert dom.ledger_balanced([(100, 0), (0, 60), (0, 40)])
    assert not dom.ledger_balanced([])
    assert not dom.ledger_balanced([(100, 0), (0, 90)])
    assert not dom.ledger_balanced([(100, 100), (0, 0)])
    body = b'{"event":"charge.success"}'
    sig = hmac.new(b"sk", body, hashlib.sha512).hexdigest()
    assert dom.paystack_signature_ok("sk", body, sig.upper())
    assert not dom.paystack_signature_ok("sk", body, "0" * 128)
    assert not dom.paystack_signature_ok("sk", body, None)
    now = datetime(2026, 12, 4, 9, tzinfo=UTC)
    recent = [(now - timedelta(minutes=9), 5000, "ngozi eze")]
    assert dom.soft_duplicate(now, 5000, "ngozi eze", recent)
    assert not dom.soft_duplicate(
        now, 5000, "ngozi eze", [(now - timedelta(minutes=11), 5000, "ngozi eze")]
    )
    assert not dom.soft_duplicate(now, 5001, "ngozi eze", recent)
    assert not dom.soft_duplicate(now, 5000, None, recent)
