"""Printable records sheets (ADR-027 §2, §3, §6; ADR-053), written directly in PDF.

* **Separator sheets** go between documents in a box before scanning. Each carries a QR code
  (``SYN1|SEP|…``: the batch, the document type and the paper file) and the same code in print,
  so the scan is cut into documents there and each is filed to the right paper file.
* **File cover sheets** go on the front of a paper file: the cover fields of ADR-027 §6 and a
  QR code (``SYN1|FILE|…``) that sets the paper file for the documents behind it in a scan.
* **Overlays** are stamped onto downloaded and printed copies: the watermark (who, when) for
  Confidential and higher, and a QR code with the record's address for those permitted to open it.

Standard Helvetica only, so no font is embedded; the QR codes are vector squares.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

import segno

from syntegra.records.domain import SheetCode, sheet_payload

A4 = (595.0, 842.0)
DARK = "0.12 0.16 0.16"
GREEN = "0.059 0.361 0.271"
GREY = "0.45 0.45 0.45"
RED = "0.70 0.11 0.11"
_FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold"}
# Helvetica widths (thousandths of an em) for characters 32-126, from the standard metrics.
_HELV = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]  # fmt: skip


def plain(text: str) -> str:
    """Text the standard fonts can print: marks dropped, anything else as '?'."""
    kept = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in kept)


def width(text: str, size: float, bold: bool = False) -> float:
    return sum(_HELV[ord(c) - 32] for c in plain(text)) * size / 1000 * (1.06 if bold else 1.0)


def _esc(text: str) -> str:
    return plain(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text(x: float, y: float, s: str, size: float, bold: bool = False, colour: str = DARK) -> str:
    font = "F2" if bold else "F1"
    return f"BT {colour} rg /{font} {size:g} Tf {x:.2f} {y:.2f} Td ({_esc(s)}) Tj ET"


def fit(s: str, size: float, room: float, bold: bool = False) -> str:
    """Shorten ``s`` with an ellipsis until it fits ``room`` points."""
    if width(s, size, bold) <= room:
        return s
    while s and width(s + "...", size, bold) > room:
        s = s[:-1]
    return s + "..."


def qr(data: str, x: float, y: float, size: float) -> list[str]:
    """A QR code (error correction M, four-module quiet zone) as filled squares."""
    rows = [list(r) for r in segno.make(data, error="m", micro=False).matrix]
    m = size / (len(rows) + 8)
    out = ["1 1 1 rg", f"{x:.2f} {y:.2f} {size:.2f} {size:.2f} re f", "0 0 0 rg"]
    for r, row in enumerate(rows):
        for c, dark in enumerate(row):
            if dark:
                out.append(f"{x + (c + 4) * m:.2f} {y + size - (r + 5) * m:.2f} {m:.2f} {m:.2f} re")
    out.append("f")
    return out


@dataclass(frozen=True, slots=True)
class Page:
    ops: list[str]
    size: tuple[float, float] = A4


def document(pages: list[Page]) -> bytes:
    """A PDF with one content stream per page and the two Helvetica fonts shared."""
    n = len(pages)
    font_ids = {k: 3 + 2 * n + i for i, k in enumerate(_FONTS)}
    fonts = " ".join(f"/{k} {v} 0 R" for k, v in font_ids.items())
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
    ]
    for i, p in enumerate(pages):
        w, h = p.size
        content = "\n".join(p.ops).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w:g} {h:g}] "
            f"/Resources << /Font << {fonts} >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objects.append(
            b"<< /Length "
            + str(len(content)).encode()
            + b" >>\nstream\n"
            + content
            + b"\nendstream"
        )
    objects += [
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode()
        for name in _FONTS.values()
    ]
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


# --------------------------------------------------------------------------- separator sheets


@dataclass(frozen=True, slots=True)
class Separator:
    institution: str
    batch_number: str
    doc_type: str | None = None
    doc_type_label: str | None = None
    file_id: str | None = None
    file_reference: str | None = None
    file_title: str | None = None
    demo: bool = False


def _separator_page(s: Separator) -> Page:
    w, h = A4
    code = sheet_payload(
        SheetCode("separator", s.batch_number, s.doc_type, s.file_id, s.file_reference)
    )
    ops = [
        f"{DARK} RG 4 w 30 30 {w - 60:g} {h - 60:g} re S",
        text(60, h - 90, "DOCUMENT SEPARATOR", 30, True),
        text(60, h - 118, "Scan this sheet face up, in front of the next document.", 12),
        text(60, h - 136, "It is not kept: the scan is cut into documents here.", 12),
        *qr(code, (w - 300) / 2, h - 470, 300),
        text(60, 300, "Batch", 10, colour=GREY),
        text(60, 280, s.batch_number, 20, True),
        text(60, 250, "Institution", 10, colour=GREY),
        text(60, 232, fit(s.institution, 14, w - 120), 14),
        text(60, 202, "Document type", 10, colour=GREY),
        text(60, 184, s.doc_type_label or "Not set: the indexer chooses", 14, True),
        text(60, 154, "Paper file", 10, colour=GREY),
        text(
            60,
            136,
            fit(
                f"{s.file_reference} - {s.file_title}" if s.file_reference else "As before",
                14,
                w - 120,
            ),
            14,
            True,
        ),
        text(60, 70, f"Code: {code}", 6, colour=GREY),
    ]
    if s.demo:
        ops.append(text(60, 50, "Demonstration data: not a real batch.", 9, True, RED))
    return Page(ops)


def separator_sheets(items: list[Separator]) -> bytes:
    """One page per separator sheet, ready to print."""
    if not items:
        raise ValueError("at least one separator sheet")
    return document([_separator_page(s) for s in items])


# --------------------------------------------------------------------------- file cover sheets


@dataclass(frozen=True, slots=True)
class Cover:
    file_id: str
    reference: str
    title: str
    institution: str
    series: str
    classification: str
    opened_on: str
    closed_on: str | None
    home_location: str
    system_reference: str | None
    disposal: str
    keywords: list[str] = field(default_factory=list)
    demo: bool = False


RULES = (
    "File as soon as possible after receipt or creation.",
    "Latest document on top, in order of the document's own date.",
    "Enclosures directly beneath their covering document; bulky items in a labelled pocket.",
    "No loose papers and no duplicates.",
    "Mark the original and the copies; note in other files where the original is.",
)


def cover_sheet(c: Cover) -> bytes:
    w, h = A4
    code = sheet_payload(SheetCode("cover", file_id=c.file_id, file_reference=c.reference))
    rows = [
        ("File reference", c.reference),
        ("File title", c.title),
        ("Institution", c.institution),
        ("Series", c.series),
        ("Classification", c.classification.upper()),
        ("Date opened", c.opened_on),
        ("Date closed", c.closed_on or "-"),
        ("Home location", c.home_location),
        ("System reference", c.system_reference or "-"),
        ("Disposal", c.disposal),
        ("Keywords", ", ".join(c.keywords) or "-"),
    ]
    ops = [
        f"{GREEN} RG 4 w 30 30 {w - 60:g} {h - 60:g} re S",
        text(60, h - 84, "FILE COVER", 26, True, GREEN),
        text(60, h - 108, fit(c.reference, 18, w - 260, True), 18, True),
        *qr(code, w - 60 - 150, h - 210, 150),
    ]
    y = h - 260
    for label, value in rows:
        ops.append(text(60, y, label, 10, colour=GREY))
        ops.append(text(180, y, fit(value, 12, w - 240), 12, label == "File reference"))
        y -= 26
    y -= 10
    ops.append(text(60, y, "Filing rules", 12, True))
    for rule in RULES:
        y -= 18
        ops.append(text(72, y, f"- {rule}", 10))
    ops.append(text(60, 70, "Scan this cover first: the documents behind it are filed here.", 10))
    ops.append(text(60, 56, f"Code: {code}", 6, colour=GREY))
    if c.demo:
        ops.append(text(60, 42, "Demonstration data: not a real file.", 9, True, RED))
    return document([Page(ops)])


# --------------------------------------------------------------------------- overlays


def overlay(size: tuple[float, float], watermark: list[str], link: str | None) -> bytes:
    """One transparent page the size of a document page: the watermark across it (if any) and
    the record's QR code in the bottom right corner (if a link is given)."""
    w, h = size
    ops: list[str] = []
    if watermark:
        big = max(10.0, min(w, h) / 22)
        ops.append("q 0.85 0.15 0.15 rg 0.70 0.11 0.11 RG")
        ops.append(f"0.7071 0.7071 -0.7071 0.7071 {w / 2:.2f} {h / 2:.2f} cm")
        for i, line in enumerate(watermark):
            s = big if i == 0 else big * 0.7
            lw = width(line, s, True)
            ops.append(
                f"BT 1 Tr 0.6 w /F2 {s:.1f} Tf {-lw / 2:.2f} {-i * s * 1.4:.2f} Td "
                f"({_esc(line)}) Tj ET"
            )
        ops.append("Q")
        ops.append(text(12, 8, watermark[0], 7, colour=RED))
    if link:
        side = max(48.0, min(w, h) / 9)
        ops += qr(link, w - side - 8, 8, side)
        ops.append(text(w - side - 8, side + 10, "Open the record", 6, colour=GREY))
    return document([Page(ops, size)])
