"""Identity verification: NIN (NIMC) and BVN (NIBSS) (ADR-058).

The platform never holds the national databases. A licensed verification partner answers, for a
number, the name and date of birth registered against it; the caller compares them with what the
person gave and with the school's record. Until the partner is chosen and its keys are set, the
port is **not configured** outside development: features that need it refuse with "not available"
rather than run without the check.

In development and tests, :class:`DevIdentity` answers from records put into it; a number it does
not know is reported as *unverifiable in development*, never as a match.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from syntegra.platform.settings import Settings

ELEVEN = re.compile(r"^\d{11}$")


@dataclass(frozen=True, slots=True)
class IdentityRecord:
    given_name: str
    family_name: str
    other_names: str | None
    date_of_birth: date | None


class IdentityUnavailable(Exception):
    """The verification service cannot answer now (or is not configured)."""


class IdentityVerifier(Protocol):
    name: str
    live: bool  # False: development answers, never proof

    async def nin(self, number: str) -> IdentityRecord | None: ...

    async def bvn(self, number: str) -> IdentityRecord | None: ...


@dataclass
class DevIdentity:
    """Development: answers only for numbers given to it; never treated as proof."""

    name: str = "dev"
    live: bool = False
    nins: dict[str, IdentityRecord] = field(default_factory=dict)
    bvns: dict[str, IdentityRecord] = field(default_factory=dict)
    down: bool = False

    async def nin(self, number: str) -> IdentityRecord | None:
        if self.down:
            raise IdentityUnavailable("dev identity service is down")
        return self.nins.get(number)

    async def bvn(self, number: str) -> IdentityRecord | None:
        if self.down:
            raise IdentityUnavailable("dev identity service is down")
        return self.bvns.get(number)


class NotConfigured:
    """Outside development, until a verification partner is configured."""

    name = "none"
    live = False

    async def nin(self, number: str) -> IdentityRecord | None:
        raise IdentityUnavailable("NIN verification is not configured")

    async def bvn(self, number: str) -> IdentityRecord | None:
        raise IdentityUnavailable("BVN verification is not configured")


def build_identity(settings: Settings) -> IdentityVerifier:
    if settings.env in ("dev", "test"):
        return DevIdentity()
    return NotConfigured()


# --------------------------------------------------------------------------- comparing names


def name_tokens(*parts: str | None) -> set[str]:
    """Letters only, without accents or case; "Adaeze-Ngozi O'Neil" → {adaeze, ngozi, oneil}."""
    text = " ".join(p for p in parts if p)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub("['\u2019`]", "", text)
    return {t for t in re.split(r"[^a-z]+", text) if len(t) > 1}


def names_match(full_name: str, given: str, family: str, other: str | None = None) -> bool:
    """The name someone gave against a record: it holds the record's given and family names,
    and nothing the record does not (other names may be left out, never added or changed)."""
    mine = name_tokens(full_name)
    core = name_tokens(given, family)
    return bool(core) and core <= mine <= core | name_tokens(other)


def record_matches(full_name: str, born: date, r: IdentityRecord) -> bool:
    return r.date_of_birth == born and names_match(
        full_name, r.given_name, r.family_name, r.other_names
    )
