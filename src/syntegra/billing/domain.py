"""Pure billing rules (CEDA §25, ADR-033). No framework, no database.

* **Charges** come from versioned fee rules, never from code. For each learner and charge, the
  applicable rule with the highest priority wins; at equal priority the rule set nearer the
  school wins (a school's own rule over the State's). Two published rules for the same charge at
  the same scope and priority whose conditions overlap are a conflict and cannot be published.
* **Discounts** (a sibling discount, a staff child's discount) stack by the configured policy:
  ``best`` takes the largest, ``additive`` adds them up to 100%.
* **Funding** is applied after discounts, in the order government, scholarship, sponsor,
  employer, each capped at what is still owed. The remainder is the family's liability.
* **Core education is never blocked by arrears.** Nothing here (or anywhere) withholds
  registers, results or report cards for unpaid fees; that cannot be configured.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

BP = 10_000  # basis points in 100%

# The charge catalogue. ``SDAF`` is the Student Digital Access Fee (§28 pillar 04).
CHARGES: dict[str, str] = {
    "TUITION": "Tuition",
    "DEVELOPMENT_LEVY": "Development levy",
    "EXAMINATION": "Examination fee",
    "PTA": "Parent-Teacher Association levy",
    "BOOKS": "Books and materials",
    "UNIFORM": "Uniform",
    "BOARDING": "Boarding",
    "TRANSPORT": "Transport",
    "ICT": "ICT and computer studies",
    "SPORTS": "Sports",
    "ACCEPTANCE": "Acceptance fee",
    "SDAF": "Student Digital Access Fee",
}
PERIODS = ("term", "session")  # term: every term or semester; session: once, in its first part
FUNDING_ORDER = ("government", "scholarship", "sponsor", "employer")
DISCOUNT_KINDS = ("sibling", "staff_child")
STACKING = ("best", "additive")
CHANNELS = ("paystack", "remita", "flutterwave", "bank_transfer", "cash", "cheque", "pos")
SOFT_DUPLICATE_WINDOW = timedelta(minutes=10)


class RuleConflict(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Facts:
    """What a rule's conditions are tested against, for one learner in one period."""

    level: str  # primary, jss, nd …
    year_code: str  # P4, JSS1, ND1
    institution_type: str  # school, polytechnic …
    ownership: str  # public, private


@dataclass(frozen=True, slots=True)
class Rule:
    id: object
    charge_code: str
    amount_minor: int
    priority: int
    scope_depth: int  # deeper is nearer the school
    scope_id: object = None
    levels: frozenset[str] | None = None  # None: every level
    years: frozenset[str] | None = None
    institution_types: frozenset[str] | None = None
    ownership: str | None = None  # None: public and private
    period: str = "term"

    def applies(self, f: Facts) -> bool:
        return (
            (self.levels is None or f.level in self.levels)
            and (self.years is None or f.year_code in self.years)
            and (self.institution_types is None or f.institution_type in self.institution_types)
            and (self.ownership is None or f.ownership == self.ownership)
        )

    def overlaps(self, other: Rule) -> bool:
        def meet(a: frozenset[str] | None, b: frozenset[str] | None) -> bool:
            return a is None or b is None or bool(a & b)

        return (
            self.charge_code == other.charge_code
            and meet(self.levels, other.levels)
            and meet(self.years, other.years)
            and meet(self.institution_types, other.institution_types)
            and (
                self.ownership is None
                or other.ownership is None
                or self.ownership == other.ownership
            )
        )


def check_publishable(rule: Rule, published: Iterable[Rule]) -> None:
    """Reject a rule that conflicts with one already published at the same scope and priority."""
    if rule.charge_code not in CHARGES:
        raise RuleConflict(f"unknown charge {rule.charge_code}")
    if rule.amount_minor < 0:
        raise RuleConflict("an amount cannot be negative")
    for p in published:
        if (
            p.id != rule.id
            and p.scope_id == rule.scope_id
            and p.priority == rule.priority
            and rule.overlaps(p)
        ):
            raise RuleConflict(
                f"another published {CHARGES[rule.charge_code].lower()} rule at this level has "
                f"the same priority ({rule.priority}) and covers the same learners: give one a "
                "different priority or narrow its conditions"
            )


def select_rules(rules: Iterable[Rule], f: Facts, *, first_part: bool) -> dict[str, Rule]:
    """The winning rule for each charge: highest priority, then nearest scope."""
    best: dict[str, Rule] = {}
    for r in rules:
        if not r.applies(f) or (r.period == "session" and not first_part):
            continue
        cur = best.get(r.charge_code)
        if cur is None or (r.priority, r.scope_depth) > (cur.priority, cur.scope_depth):
            best[r.charge_code] = r
    return best


@dataclass(frozen=True, slots=True)
class Discount:
    id: object
    kind: str
    percent_bp: int
    charges: frozenset[str] | None = None  # None: every charge except SDAF
    min_child: int = 2  # sibling: from the nth child at the institution

    def covers(self, charge: str) -> bool:
        return charge in self.charges if self.charges is not None else charge != "SDAF"


@dataclass(frozen=True, slots=True)
class Award:
    id: object
    source: str  # government, scholarship, sponsor, employer
    percent_bp: int | None = None
    amount_minor: int | None = None  # per period, across the charges it covers
    charges: frozenset[str] | None = None  # None: every charge

    def covers(self, charge: str) -> bool:
        return self.charges is None or charge in self.charges


@dataclass(frozen=True, slots=True)
class Line:
    charge_code: str
    rule_id: object
    gross: int
    discount: int
    funding: tuple[tuple[str, object, int], ...]  # (source, award id, amount)
    liability: int

    @property
    def funded(self) -> int:
        return sum(a for _, _, a in self.funding)


@dataclass(slots=True)
class Bill:
    lines: list[Line] = field(default_factory=list)

    @property
    def gross(self) -> int:
        return sum(x.gross for x in self.lines)

    @property
    def discount(self) -> int:
        return sum(x.discount for x in self.lines)

    @property
    def funded(self) -> int:
        return sum(x.funded for x in self.lines)

    @property
    def liability(self) -> int:
        return sum(x.liability for x in self.lines)


def pct(amount: int, bp: int) -> int:
    """``bp`` basis points of ``amount``, rounded half up to the minor unit."""
    return (amount * bp + BP // 2) // BP


def compute(
    rules: dict[str, Rule],
    discounts: Sequence[Discount],
    awards: Sequence[Award],
    *,
    stacking: str = "best",
) -> Bill:
    """Price one learner for one period."""
    if stacking not in STACKING:
        raise ValueError(f"unknown stacking policy {stacking}")
    bill = Bill()
    # A fixed award is spread over the charges it covers, in charge order, until used up.
    left = {a.id: a.amount_minor for a in awards if a.amount_minor is not None}
    ordered = sorted(awards, key=lambda a: FUNDING_ORDER.index(a.source))
    for code in sorted(rules, key=list(CHARGES).index):
        r = rules[code]
        bps = [d.percent_bp for d in discounts if d.covers(code)]
        bp = (max(bps) if stacking == "best" else min(BP, sum(bps))) if bps else 0
        disc = pct(r.amount_minor, bp)
        owed = r.amount_minor - disc
        funding: list[tuple[str, object, int]] = []
        for a in ordered:
            if owed <= 0 or not a.covers(code):
                continue
            if a.percent_bp is not None:
                take = min(owed, pct(r.amount_minor - disc, a.percent_bp))
            else:
                take = min(owed, left.get(a.id, 0))
                left[a.id] = left.get(a.id, 0) - take
            if take > 0:
                funding.append((a.source, a.id, take))
                owed -= take
        bill.lines.append(Line(code, r.id, r.amount_minor, disc, tuple(funding), owed))
    return bill


def allocate(amount: int, balances: Sequence[tuple[object, int]]) -> list[tuple[object, int]]:
    """Spread a payment over invoices, oldest first; whatever is left is unallocated."""
    out: list[tuple[object, int]] = []
    for inv, bal in balances:
        if amount <= 0:
            break
        take = min(amount, bal)
        if take > 0:
            out.append((inv, take))
            amount -= take
    return out


def paystack_signature_ok(secret: str, body: bytes, signature: str | None) -> bool:
    """Paystack signs each webhook body with HMAC-SHA512 of the secret key."""
    if not signature:
        return False
    want = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(want, signature.strip().lower())


def soft_duplicate(
    at: datetime, amount: int, payer: str | None, recent: Iterable[tuple[datetime, int, str | None]]
) -> bool:
    """Same payer and amount within ten minutes: probably the same payment entered twice."""
    if not payer:
        return False
    return any(
        p == payer and a == amount and abs(at - t) <= SOFT_DUPLICATE_WINDOW for t, a, p in recent
    )


def ledger_balanced(entries: Iterable[tuple[int, int]]) -> bool:
    """Debits equal credits, and no line is both or neither."""
    rows = list(entries)
    return (
        bool(rows)
        and all((d > 0) != (c > 0) and d >= 0 and c >= 0 for d, c in rows)
        and sum(d for d, _ in rows) == sum(c for _, c in rows)
    )
