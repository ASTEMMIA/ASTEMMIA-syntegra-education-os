"""Results exchange with examination bodies (ADR-036).

WAEC, NECO, NABTEB, JAMB and the international boards give a school its candidates' results as
a file from their portals (the school's e-results or centre results download); none of them
offers schools an API today. A school imports that file (``syntegra.assessment.external``). An
adapter for a body that opens an API plugs in behind this port, fetching a series' results by
centre and candidate number. The dev stand-in (dev/test only) makes up plausible results so
the whole journey can be tried.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from syntegra.platform.settings import Settings


@dataclass(frozen=True, slots=True)
class SeriesRef:
    body: str
    exam: str
    year: int
    sitting: str
    centre_number: str | None
    grades: tuple[str, ...]  # the grading's grades, best first; empty for scored examinations
    low: Decimal | None = None
    high: Decimal | None = None
    step: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ResultLine:
    candidate_number: str
    subject_code: str
    grade: str | None
    score: Decimal | None
    status: str = "released"  # or "withheld": the body is holding the candidate's results


class ResultsExchange(Protocol):
    name: str

    def supports(self, body: str) -> bool: ...

    async def fetch_results(
        self, series: SeriesRef, candidates: list[tuple[str, list[str]]]
    ) -> list[ResultLine]: ...


class NoExchange:
    """No body is connected: results come in the body's results file."""

    name = "none"

    def supports(self, body: str) -> bool:
        return False

    async def fetch_results(
        self, series: SeriesRef, candidates: list[tuple[str, list[str]]]
    ) -> list[ResultLine]:
        raise RuntimeError("no examination body is connected")  # callers check supports()


class DevExchange:
    """Dev/test only: the same made-up results every time for a candidate and subject, mostly
    good ones, and the last candidate's results withheld when there are more than two."""

    name = "dev"

    def supports(self, body: str) -> bool:
        return True

    async def fetch_results(
        self, series: SeriesRef, candidates: list[tuple[str, list[str]]]
    ) -> list[ResultLine]:
        out: list[ResultLine] = []
        for i, (number, subjects) in enumerate(candidates):
            withheld = len(candidates) > 2 and i == len(candidates) - 1
            for code in subjects:
                h = int(hashlib.sha256(f"{series.exam}{number}{code}".encode()).hexdigest(), 16)
                if withheld:
                    out.append(ResultLine(number, code, None, None, "withheld"))
                elif series.grades:
                    # Skewed towards the better grades, as a school's results usually are.
                    best = series.grades[: max(1, (len(series.grades) * 2) // 3)]
                    out.append(ResultLine(number, code, best[h % len(best)], None))
                else:
                    low, high = series.low or Decimal(0), series.high or Decimal(100)
                    step = series.step or Decimal(1)
                    steps = int((high - low) / step)
                    pick = steps // 2 + h % (steps // 2 + 1)  # the upper half of the range
                    out.append(ResultLine(number, code, None, low + step * pick))
        return out


def build_exchange(settings: Settings) -> ResultsExchange:
    dev_env = settings.env in ("dev", "test")
    if settings.exam_exchange == "dev" and not dev_env:
        raise RuntimeError("the dev results exchange is for dev/test only")
    if settings.exam_exchange == "dev" or (settings.exam_exchange == "auto" and dev_env):
        return DevExchange()
    return NoExchange()
