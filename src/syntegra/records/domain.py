"""Pure records rules: classification, file plans, file numbering, paper retention (ADR-027).

* **Digital records are permanent.** Once captured, a document and every version of it stays in
  the state's education repository for good; nothing here deletes one. The State Government and
  the State Archives oversee the whole repository.
* **Paper originals** go to the Abia State Archives once the file is digitised (State decision,
  11 December 2026). Schools destroy nothing; the Archives decide the paper's later retention
  under their own authority (``destroy`` and ``retain`` remain only for records made before).
* **Model file plans** for primary, secondary and tertiary institutions are data
  (``file_plans/*.json``); an institution adopts one and may add its own series.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

PLANS_DIR = Path(__file__).with_name("file_plans")


class Classification(StrEnum):
    """CEDA §8.1 tiers as they apply to records, lowest to highest."""

    PUBLIC = "public"  # prospectus, published policy, curricula
    INTERNAL = "internal"  # timetables, minutes, circulars
    CONFIDENTIAL = "confidential"  # learner records, results, staff files
    RESTRICTED = "restricted"  # medical, SEND, discipline, HR casework
    SPECIAL = "special"  # safeguarding


RANK = {c: i for i, c in enumerate(Classification)}

# The permission that reads each tier. Public needs only a role at the scope.
VIEW_PERMISSION: dict[Classification, str | None] = {
    Classification.PUBLIC: None,
    Classification.INTERNAL: "document:view_internal",
    Classification.CONFIDENTIAL: "document:view_confidential",
    Classification.RESTRICTED: "document:view_restricted",
    Classification.SPECIAL: "document:view_special",
}
# Restricted and Special records are opened only for a stated purpose, which the access log keeps.
NEEDS_PURPOSE = frozenset({Classification.RESTRICTED, Classification.SPECIAL})


class Numbering(StrEnum):
    SINGLE = "single"  # one running file: GOV/6, then volumes
    ANNUAL = "annual"  # a new file each year: FIN/1/2026/1
    SELF = "self"  # one file per person: STF/1/0042
    ALPHABETICAL = "alphabetical"  # by subject's initial: GOV/4/A/3


class PaperRule(StrEnum):
    DESTROY = "destroy"
    TRANSFER = "transfer_archives"
    RETAIN = "retain"


PLAN_NAMES = ("primary", "secondary", "tertiary")
DOC_TYPES = (
    "admission_form",
    "report_card",
    "result_sheet",
    "certificate",
    "transcript",
    "letter",
    "circular",
    "minutes",
    "policy",
    "report",
    "form",
    "receipt",
    "voucher",
    "contract",
    "plan",
    "photograph",
    "other",
)
SOURCES = ("scanned", "born_digital", "email", "upload")
MIME_TYPES = {
    "application/pdf": b"%PDF",
    "image/tiff": None,  # II*\0 or MM\0*
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG",
}
LINK_KINDS = ("learner", "staff", "person", "institution", "application")
SERIES_CODE = re.compile(r"^[A-Z]{2,5}(/[0-9A-Z]{1,4}){1,2}$")


def check_content(mime: str, head: bytes) -> str | None:
    """A problem with the file, or None. Capture stations send PDF/A at 300 dpi."""
    if mime not in MIME_TYPES:
        return f"file type must be one of {', '.join(MIME_TYPES)}"
    magic = MIME_TYPES[mime]
    if mime == "image/tiff":
        ok = head[:4] in (b"II*\x00", b"MM\x00*")
    else:
        ok = magic is not None and head.startswith(magic)
    return None if ok else f"the file is not a valid {mime}"


def can_view(granted: set[Classification], level: Classification) -> bool:
    return level is Classification.PUBLIC or level in granted


@dataclass(frozen=True, slots=True)
class SeriesDef:
    function_code: str
    function_name: str
    code: str
    title: str
    activity: str
    numbering: Numbering
    classification: Classification
    paper_retain_years: int | None
    paper_rule: PaperRule
    vital: bool


def check_series(d: SeriesDef) -> list[str]:
    out = []
    if not SERIES_CODE.match(d.code):
        out.append(f"{d.code}: a series code looks like ADM/1 (letters, slash, number)")
    if not d.title.strip():
        out.append(f"{d.code}: a title is required")
    if d.paper_rule is not PaperRule.TRANSFER:
        # State decision, 11 December 2026: paper originals go to the Abia State Archives once
        # digitised; schools neither keep them for good nor destroy them.
        out.append(f"{d.code}: paper originals go to the State Archives after digitisation")
    if d.paper_retain_years is not None:
        out.append(f"{d.code}: the State Archives set the paper's retention, not the file plan")
    return out


def _series(fn: dict[str, Any], s: dict[str, Any]) -> SeriesDef:
    return SeriesDef(
        function_code=fn["code"],
        function_name=fn["name"],
        code=s["code"],
        title=s["title"],
        activity=s.get("activity", ""),
        numbering=Numbering(s["numbering"]),
        classification=Classification(s["classification"]),
        paper_retain_years=s["paper"]["retain_years"],
        paper_rule=PaperRule(s["paper"]["then"]),
        vital=bool(s.get("vital", False)),
    )


@cache
def model_plan(name: str) -> tuple[str, tuple[SeriesDef, ...]]:
    """(title, series) of a model file plan. Raises ValueError if unknown or malformed."""
    if name not in PLAN_NAMES:
        raise ValueError(f"model file plan must be one of {', '.join(PLAN_NAMES)}")
    doc = json.loads((PLANS_DIR / f"{name}.json").read_text(encoding="utf-8"))
    series = tuple(_series(fn, s) for fn in doc["functions"] for s in fn["series"])
    problems = [p for d in series for p in check_series(d)]
    codes = [d.code for d in series]
    if len(set(codes)) != len(codes):
        problems.append("series codes repeat")
    if problems:
        raise ValueError("; ".join(problems))
    return doc["title"], series


def plan_for_levels(levels: set[str]) -> str:
    """The model plan that suits an institution's levels (it may choose another)."""
    if levels & {"tvet", "nce", "nd", "hnd", "degree", "postgraduate"}:
        return "tertiary"
    if levels & {"jss", "sss"}:
        return "secondary"
    return "primary"


def file_number(
    series_code: str,
    numbering: Numbering,
    *,
    seq: int,
    year: int | None = None,
    letter: str | None = None,
) -> str:
    """The reference written on the file cover. ``seq`` counts within the series (and the year
    for annual files, the letter for alphabetical ones)."""
    if numbering is Numbering.SINGLE:
        return series_code if seq == 1 else f"{series_code}/V{seq}"
    if numbering is Numbering.ANNUAL:
        if year is None:
            raise ValueError("annual files need a year")
        return f"{series_code}/{year}/{seq}"
    if numbering is Numbering.SELF:
        return f"{series_code}/{seq:04d}"
    if not letter or not letter.isalpha():
        raise ValueError("alphabetical files need the subject's initial")
    return f"{series_code}/{letter.upper()}/{seq}"


def initial(name: str) -> str:
    for ch in name.strip().upper():
        if "A" <= ch <= "Z":
            return ch
    raise ValueError("the subject name needs a letter")


def paper_due(closed_on: date, years: int | None) -> date | None:
    """When the paper original may be dispositioned, or None if it is kept for good."""
    if years is None:
        return None
    try:
        return closed_on.replace(year=closed_on.year + years)
    except ValueError:  # 29 February
        return closed_on.replace(year=closed_on.year + years, day=28)


def search_terms(*parts: str | None) -> str:
    """Normalised text the search runs over: lower case, single spaces, no punctuation."""
    text = " ".join(p for p in parts if p)
    return re.sub(r"\s+", " ", re.sub(r"[^\w/]+", " ", text.lower())).strip()


# --------------------------------------------------------------------------- capture (ADR-053)

# What OCR found is only ever *proposed*: an indexer accepts or corrects it (CEDA §12).
_TYPE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("admission_form", ("admission form", "application for admission", "admission")),
    ("report_card", ("report card", "terminal report", "progress report")),
    ("result_sheet", ("result sheet", "broadsheet", "mark sheet")),
    ("transcript", ("transcript",)),
    ("certificate", ("certificate", "testimonial")),
    ("minutes", ("minutes of", "minutes")),
    ("circular", ("circular",)),
    ("voucher", ("payment voucher", "voucher")),
    ("receipt", ("receipt",)),
    ("contract", ("agreement", "contract")),
    ("policy", ("policy",)),
    ("letter", ("dear sir", "dear madam", "yours faithfully", "yours sincerely")),
    ("form", (" form",)),
)
_MONTHS: tuple[str, ...] = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
)
_MONTHS += ("september", "october", "november", "december")
_I = re.I
_ORD = "(?:st|nd|rd|th)?"
_MONTH = "|".join(m[:3] + f"(?:{m[3:]})?" for m in _MONTHS)
_DATE_PATTERNS = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b"), ("d", "m", "y")),
    (re.compile(rf"\b(\d{{1,2}}){_ORD}\s+({_MONTH})\.?,?\s+(\d{{4}})\b", _I), ("d", "M", "y")),
    (re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}}){_ORD},?\s+(\d{{4}})\b", _I), ("M", "d", "y")),
)
_NAME = re.compile(
    r"(?<!other )(?<!sur)(?:name of (?:pupil|learner|student|child|candidate|staff|officer)|"
    r"(?:pupil|learner|student|child|candidate)'?s? name|full name|surname and other names|name)"
    r"\s*[:\-]\s*([A-Z][A-Za-z'\-]+(?:[ \t]+[A-Z][A-Za-z'\-]+){1,3})",
    re.I,
)
_NUMBERS = (
    re.compile(r"\b(?:LRN|STF|INS|DOC|CRT|BAT)-[A-Z0-9][A-Z0-9-]{3,30}\b"),
    re.compile(
        r"\b(?:admission|adm|registration|reg|staff|file|ref)\.?\s*(?:no|number)\.?\s*[:\-]?\s*"
        r"([A-Z0-9][A-Z0-9/\-]{2,20})",
        re.I,
    ),
)


def _month(word: str) -> int:
    return [m[:3] for m in _MONTHS].index(word[:3].lower()) + 1


def find_dates(text: str, *, not_after: date) -> list[date]:
    """Dates written on the page, in the order they appear (day/month/year, as in Nigeria)."""
    found: list[tuple[int, date]] = []
    for pattern, order in _DATE_PATTERNS:
        for m in pattern.finditer(text):
            parts = dict(zip(order, m.groups(), strict=True))
            month = _month(parts["M"]) if "M" in parts else int(parts["m"])
            try:
                d = date(int(parts["y"]), month, int(parts["d"]))
            except ValueError:
                continue
            label = text[max(0, m.start() - 30) : m.start()].lower()
            if "birth" in label or "born" in label:
                continue  # a date of birth is not the document's date
            if date(1900, 1, 1) <= d <= not_after:
                found.append((m.start(), d))
    out: list[date] = []
    for _, d in sorted(found, key=lambda x: x[0]):
        if d not in out:
            out.append(d)
    return out


def guess_type(text: str) -> str | None:
    low = f" {text.lower()} "
    for doc_type, cues in _TYPE_CUES:
        if any(c in low for c in cues):
            return doc_type
    return None


_SURNAME = re.compile(r"surname(?: of \w+)?\s*[:\-]\s*([A-Z][A-Za-z'\-]+)", re.I)
_OTHERS = re.compile(
    r"other names?\s*[:\-]\s*([A-Z][A-Za-z'\-]+(?:[ \t]+[A-Z][A-Za-z'\-]+){0,2})", re.I
)


def find_names(text: str) -> list[str]:
    out: list[str] = []
    surname, others = _SURNAME.search(text), _OTHERS.search(text)
    if surname and others:
        out.append(" ".join(w.capitalize() for w in f"{others[1]} {surname[1]}".split()))
    for m in _NAME.finditer(text):
        name = " ".join(w.capitalize() for w in m.group(1).split())
        if name not in out:
            out.append(name)
    return out[:5]


def find_numbers(text: str) -> list[str]:
    out: list[str] = []
    for pattern in _NUMBERS:
        for m in pattern.finditer(text):
            value = (m.group(1) if m.groups() else m.group(0)).upper().rstrip("/-")
            if any(ch.isdigit() for ch in value) and value not in out:
                out.append(value)
    return out[:10]


def propose_metadata(text: str, confidence: float | None, *, today_: date) -> dict[str, Any]:
    """Metadata suggested from OCR text: type, title, date, names and numbers. Never applied
    until a person accepts it at indexing."""
    if not text.strip():
        return {}
    out: dict[str, Any] = {"source": "ocr"}
    if confidence is not None:
        out["confidence"] = round(confidence, 1)
    doc_type = guess_type(text)
    names, numbers = find_names(text), find_numbers(text)
    dates = find_dates(text, not_after=today_)
    if doc_type:
        out["doc_type"] = doc_type
    if dates:
        out["document_date"] = dates[0].isoformat()
    if names:
        out["names"] = names
    if numbers:
        out["numbers"] = numbers
    first = next((ln.strip() for ln in text.splitlines() if sum(c.isalpha() for c in ln) >= 3), "")
    label = doc_type.replace("_", " ").capitalize() if doc_type else first[:120]
    if label:
        out["title"] = f"{label}, {names[0]}" if names and doc_type else label
    keywords = [*names, *numbers]
    if keywords:
        out["keywords"] = keywords
    return out


Segment = tuple[str, bool]  # a piece of text, and whether it matched the search


def snippet(text: str | None, terms: list[str], *, width: int = 180) -> list[Segment]:
    """The passage of OCR text around the first matching word, with every match marked."""
    if not text or not terms:
        return []
    flat = " ".join(text.split())
    pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I)
    first = pattern.search(flat)
    if first is None:
        return []
    start = max(0, first.start() - width // 3)
    if start:
        space = flat.find(" ", start)
        start = space + 1 if 0 <= space < first.start() else start
    window = flat[start : start + width]
    out: list[Segment] = [("…", False)] if start else []
    pos = 0
    for m in pattern.finditer(window):
        if m.start() > pos:
            out.append((window[pos : m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(window):
        out.append((window[pos:], False))
    if start + width < len(flat):
        out.append(("…", False))
    return out


def marked_segments(text: str, pre: str = "", post: str = "") -> list[Segment]:
    """Segments from a search engine's highlight, which wraps each match in ``pre``/``post``."""
    out: list[Segment] = []
    for i, part in enumerate(text.split(pre)):
        if i == 0:
            if part:
                out.append((part, False))
            continue
        hit, _, rest = part.partition(post)
        out.append((hit, True))
        if rest:
            out.append((rest, False))
    return out


# Separator and cover sheets carry a QR code: SYN1|SEP|<batch>|<doc type>|<file id>|<file ref>
# or SYN1|FILE|<file id>|<file ref>. Pages that carry one are dropped when a scan is split.
SHEET_PREFIX = "SYN1|"


@dataclass(frozen=True, slots=True)
class SheetCode:
    kind: str  # "separator" | "cover"
    batch_number: str | None = None
    doc_type: str | None = None
    file_id: str | None = None
    file_reference: str | None = None


def sheet_payload(code: SheetCode) -> str:
    if code.kind == "cover":
        return f"{SHEET_PREFIX}FILE|{code.file_id or ''}|{code.file_reference or ''}"
    return (
        f"{SHEET_PREFIX}SEP|{code.batch_number or ''}|{code.doc_type or ''}|"
        f"{code.file_id or ''}|{code.file_reference or ''}"
    )


def parse_sheet(text: str) -> SheetCode | None:
    """The sheet a QR payload (or text containing one) names, or None."""
    at = text.find(SHEET_PREFIX)
    if at < 0:
        return None
    parts = text[at:].splitlines()[0].strip().split("|")
    if len(parts) >= 4 and parts[1] == "FILE" and parts[2]:
        return SheetCode("cover", file_id=parts[2], file_reference=parts[3] or None)
    if len(parts) >= 6 and parts[1] == "SEP":
        return SheetCode(
            "separator",
            batch_number=parts[2] or None,
            doc_type=parts[3] if parts[3] in DOC_TYPES else None,
            file_id=parts[4] or None,
            file_reference=parts[5] or None,
        )
    return None


@dataclass(frozen=True, slots=True)
class Part:
    """One document found in a multi-document scan: its pages (1-based, inclusive)."""

    first: int
    last: int
    doc_type: str | None = None
    file_id: str | None = None
    note: str | None = None


def split_pages(codes: list[SheetCode | None], batch_number: str) -> list[Part]:
    """Cut a scan at its separator and cover sheets. A cover sheet sets the paper file for the
    documents behind it; a separator starts a new document (with its type and, if printed for
    one, its file). Pages before any sheet form a document too."""
    parts: list[Part] = []
    file_id: str | None = None
    doc_type: str | None = None
    note: str | None = None
    start: int | None = None

    def close(end: int) -> None:
        if start is not None:
            parts.append(Part(start, end, doc_type, file_id, note))

    for i, code in enumerate(codes, start=1):
        if code is None:
            if start is None:
                start = i
            continue
        close(i - 1)
        start = None
        if code.kind == "cover":
            file_id, doc_type, note = code.file_id, None, None
        else:
            file_id = code.file_id or file_id
            doc_type = code.doc_type
            note = (
                f"separator printed for batch {code.batch_number}"
                if code.batch_number and code.batch_number != batch_number
                else None
            )
    close(len(codes))
    return parts


def check_parts(pages: int, parts: list[Part]) -> list[str]:
    """Problems with an operator's split: pages out of range, or used twice."""
    out: list[str] = []
    if not parts:
        out.append("a scan must hold at least one document")
    used: set[int] = set()
    for n, p in enumerate(parts, start=1):
        if not 1 <= p.first <= p.last <= pages:
            out.append(f"document {n}: pages must run from 1 to {pages}, first to last")
            continue
        span = set(range(p.first, p.last + 1))
        if span & used:
            out.append(f"document {n}: pages {p.first}-{p.last} are already in another document")
        used |= span
        if p.doc_type is not None and p.doc_type not in DOC_TYPES:
            out.append(f"document {n}: unknown document type")
    return out


# --------------------------------------------------------------------------- digitisation billing


def statement_amount(pages: int, documents: int, rate_page: int, rate_document: int) -> int:
    """Amount due in minor units (kobo): pages and documents at the contract's rates."""
    if min(pages, documents, rate_page, rate_document) < 0:
        raise ValueError("counts and rates cannot be negative")
    return pages * rate_page + documents * rate_document


# --------------------------------------------------------------------------- disclosure

MAX_SHARE_DAYS = 30
WATERMARKED = frozenset({Classification.CONFIDENTIAL, *NEEDS_PURPOSE})


def can_share(level: Classification) -> bool:
    """Safeguarding (Special) records are never released by link; the DSL discloses them."""
    return level is not Classification.SPECIAL


def watermark_text(who: str, at: datetime, number: str, purpose: str | None = None) -> list[str]:
    lines = [f"{number} - {who} - {at:%Y-%m-%d %H:%M} UTC"]
    if purpose:
        lines.append(f"Purpose: {purpose}"[:110])
    return lines
