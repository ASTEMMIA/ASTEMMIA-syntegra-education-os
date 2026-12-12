"""Army education for the Army's own people (ADR-051): framework-free rules.

* **Service personnel** are recorded by Army number, rank, unit, formation and service status
  (serving, retired, deceased or discharged), and whether they were killed in service.
* A **ward** links a learner to a sponsor among them; an Education Corps officer verifies it.
* **Fee concessions** are the Directorate's rules by service status (a percentage or a fixed
  amount off each period's fees); a verified ward's concession is approved by a second officer.
* A **posting order** moves a sponsor to another formation; the ward transfers to a Command
  School near the new posting, chosen from the schools of that formation, then of that state.
* The **NAEC course catalogue** and **NACOE programmes** are reference data, marked confirmed or
  to confirm, as the estate is (ADR-049).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

REFERENCE = Path(__file__).with_name("data") / "army-reference.json"

SERVICE_STATUSES = ("serving", "retired", "deceased", "discharged")
RANK_GROUPS = ("officers", "soldiers")
WARD_RELATIONSHIPS = ("child", "ward", "dependant")
WARD_STATUSES = ("pending", "verified", "rejected", "ended")
# What a concession rule is for: a service status, or children of personnel killed in service.
CONCESSION_BASES = (*SERVICE_STATUSES, "killed_in_service")
RULE_STATUSES = ("proposed", "active", "retired")
CONCESSION_STATUSES = ("proposed", "approved", "rejected", "ended")
POSTING_STATUSES = ("recorded", "actioned", "cancelled")
COURSE_FOR = ("officers", "soldiers", "all")
SITTING_STATUSES = ("open", "closed")
COURSE_RESULTS = ("enrolled", "passed", "failed", "withdrawn")
NACOE_LEVELS = ("nce", "degree")  # the existing tertiary levels a college of education offers
ENTRY_YEAR = {"nce": "NCE1", "degree": "100L"}
INTAKE_STATUSES = ("open", "closed")
STUDENT_STATUSES = ("admitted", "withdrawn", "graduated")
VERIFICATION = ("confirmed", "to_confirm")
EVENT_ENTITIES = ("person", "ward", "rule", "concession", "posting", "sitting", "intake")
BP = 10_000

_ARMY_NUMBER = re.compile(r"^[A-Z0-9][A-Z0-9/\-]{2,19}$")
_CODE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{1,19}$")


def army_number(raw: str) -> str | None:
    """'n/ 12345' -> 'N/12345', or None when it cannot be an Army number. The exact formats
    for officers and soldiers are to confirm with the Army, so only the characters are checked."""
    v = re.sub(r"\s+", "", raw or "").upper()
    return v if _ARMY_NUMBER.match(v) else None


def code(raw: str) -> str | None:
    """A course or programme code: letters, digits and hyphens, upper case."""
    v = re.sub(r"\s+", "", raw or "").upper()
    return v if _CODE.match(v) else None


@dataclass(frozen=True, slots=True)
class Rank:
    code: str
    name: str
    group: str  # officers or soldiers
    order: int  # seniority within the group, junior first


@cache
def reference() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(REFERENCE.read_text(encoding="utf-8"))
    return data


@cache
def ranks() -> dict[str, Rank]:
    ref = reference()["ranks"]
    out: dict[str, Rank] = {}
    for group in RANK_GROUPS:
        for i, r in enumerate(ref[group]):
            out[r["code"]] = Rank(r["code"], r["name"], group, i)
    return out


def rank(code_: str) -> Rank | None:
    return ranks().get(code_)


def may_attend(course_for: str, rank_group: str) -> bool:
    return course_for == "all" or course_for == rank_group


# --------------------------------------------------------------------------- concessions


@dataclass(frozen=True, slots=True)
class Concession:
    id: object
    basis: str
    percent_bp: int | None
    amount_minor: int | None

    def applies_to(self, status: str, killed_in_service: bool) -> bool:
        if self.basis == "killed_in_service":
            return killed_in_service
        return self.basis == status


def check_concession(basis: str, percent_bp: int | None, amount_minor: int | None) -> str | None:
    """The problem with a concession rule, or None."""
    if basis not in CONCESSION_BASES:
        return f"a concession is for one of: {', '.join(CONCESSION_BASES)}"
    if (percent_bp is None) == (amount_minor is None):
        return "give a percentage or a fixed amount per period, not both"
    if percent_bp is not None and not 1 <= percent_bp <= BP:
        return "a percentage is between 0.01% and 100%"
    if amount_minor is not None and amount_minor <= 0:
        return "a fixed amount must be more than zero"
    return None


def eligible(rules: list[Concession], status: str, killed_in_service: bool) -> list[Concession]:
    """The rules a sponsor's ward may have, the most generous first: percentages from the
    highest, then fixed amounts from the largest."""
    fit = [r for r in rules if r.applies_to(status, killed_in_service)]
    return sorted(fit, key=lambda r: (r.percent_bp is None, -(r.percent_bp or r.amount_minor or 0)))


# --------------------------------------------------------------------------- postings


@dataclass(frozen=True, slots=True)
class Candidate:
    id: object
    name: str
    formation: str
    state: str
    levels: frozenset[str]


@dataclass(frozen=True, slots=True)
class Choice:
    id: object
    name: str
    why: str  # same formation, same state


def schools_near(
    candidates: list[Candidate], *, formation: str, state: str | None, level: str
) -> list[Choice]:
    """The schools a ward may transfer to after a posting: those of the new formation that run
    the ward's level, then those in the state of the new posting."""
    out: list[Choice] = []
    seen: set[object] = set()
    for c in sorted(candidates, key=lambda c: c.name):
        if level in c.levels and c.formation.casefold() == formation.casefold():
            out.append(Choice(c.id, c.name, "same formation"))
            seen.add(c.id)
    if state:
        for c in sorted(candidates, key=lambda c: c.name):
            if c.id not in seen and level in c.levels and c.state == state:
                out.append(Choice(c.id, c.name, "same state"))
    return out


# --------------------------------------------------------------------------- courses


def course_result(score: int | None, pass_mark: int, *, withdrawn: bool = False) -> str:
    if withdrawn:
        return "withdrawn"
    if score is None or not 0 <= score <= 100:
        raise ValueError("a score is from 0 to 100")
    return "passed" if score >= pass_mark else "failed"


def matric_number(session_name: str, programme_code: str, seq: int) -> str:
    """NACOE/2026/NCE-ENG-SOS/001: the year the intake starts, the programme and a serial."""
    return f"NACOE/{session_name[:4]}/{programme_code}/{seq:03d}"
