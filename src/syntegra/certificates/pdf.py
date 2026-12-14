"""The printable certificate: one A4 landscape PDF page with a QR code (CEDA §9.3, ADR-047).

Written directly in PDF with the standard Helvetica and Times fonts, so no font is embedded and
the same certificate always gives the same file. The QR code is drawn as vector squares and
carries the verification address with the certificate's code. Letters outside the PDF standard
encoding (for example the dots under Ọ and ụ) are printed without their marks; the record and
the credential keep the name exactly.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import segno

W, H = 842.0, 595.0  # A4 landscape, in points
GREEN = "0.059 0.361 0.271"
DARK = "0.12 0.16 0.16"
RED = "0.70 0.11 0.11"

# Helvetica widths (thousandths of an em) for characters 32-126, from the standard metrics.
_HELV = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]  # fmt: skip
_FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Times-Italic"}
_SCALE = {"F1": 1.0, "F2": 1.06, "F3": 0.92}  # rough widths of the other faces, for centring


@dataclass(frozen=True, slots=True)
class Sheet:
    authority: str
    title: str
    holder: str
    school: str
    session: str
    awarded: str
    number: str
    verify_url: str
    signed_by: str
    content_hash: str
    status: str = "valid"
    demo: bool = False
    qr_data: str | None = None  # the verification address, signed (ADR-058)
    replaces: str | None = None  # a reissue: the certificate it replaces


def plain(text: str) -> str:
    """Text the standard PDF fonts can print: marks dropped, anything else as '?'."""
    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(c for c in decomposed if not unicodedata.combining(c))
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in kept)


def width(text: str, size: float, font: str = "F1") -> float:
    return sum(_HELV[ord(c) - 32] for c in plain(text)) * size / 1000 * _SCALE[font]


def _escape(text: str) -> str:
    return plain(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _text(x: float, y: float, text: str, size: float, font: str = "F1", colour: str = DARK) -> str:
    return f"BT {colour} rg /{font} {size:g} Tf {x:.2f} {y:.2f} Td ({_escape(text)}) Tj ET"


def _centre(y: float, text: str, size: float, font: str = "F1", colour: str = DARK) -> str:
    return _text((W - width(text, size, font)) / 2, y, text, size, font, colour)


def _qr(data: str, x: float, y: float, size: float) -> list[str]:
    q = segno.make(data, error="m", micro=False)
    rows = [list(r) for r in q.matrix]
    n = len(rows) + 8  # four modules of quiet zone on each side
    m = size / n
    out = ["1 1 1 rg", f"{x:.2f} {y:.2f} {size:.2f} {size:.2f} re f", "0 0 0 rg"]
    for r, row in enumerate(rows):
        for c, dark in enumerate(row):
            if dark:
                out.append(f"{x + (c + 4) * m:.2f} {y + size - (r + 5) * m:.2f} {m:.2f} {m:.2f} re")
    out.append("f")
    return out


def render(s: Sheet) -> bytes:
    ops = [
        f"{GREEN} RG 6 w 24 24 {W - 48:g} {H - 48:g} re S",
        f"{GREEN} RG 1 w 36 36 {W - 72:g} {H - 72:g} re S",
        _centre(H - 90, s.authority.upper(), 13, "F2", GREEN),
        _centre(H - 108, "Certificate authority", 10),
        _centre(H - 160, s.title, 26, "F2", GREEN),
        _centre(H - 205, "This is to certify that", 14, "F3"),
        _centre(H - 248, s.holder, 30, "F2"),
        _centre(H - 285, "has met the requirements for this award at", 14, "F3"),
        _centre(H - 312, s.school, 16, "F2"),
        _centre(H - 338, f"Session {s.session}  -  awarded {s.awarded}", 12),
        _text(72, 150, "Certificate number", 9),
        _text(72, 128, s.number, 18, "F2"),
        _text(72, 104, "Check it at", 9),
        _text(72, 90, s.verify_url, 9, "F1", GREEN),
        _text(72, 66, f"Signed digitally by {s.signed_by[:56]}...", 7),
        _text(72, 56, f"Content SHA-256 {s.content_hash}", 7),
        *_qr(s.qr_data or s.verify_url, W - 72 - 130, 52, 130),
        _text(W - 72 - 130, 44, "Scan to verify: signed by the authority", 7),
    ]
    if s.replaces:
        ops.append(
            _centre(H - 362, f"Reissued: replaces certificate {s.replaces}, which is no longer "
                    "valid.", 11, "F2", GREEN)
        )  # fmt: skip
    if s.status != "valid":
        ops.append(_centre(H - 372, f"This certificate has been {s.status}.", 16, "F2", RED))
    if s.demo:
        ops.append(_centre(46, "Demonstration data: not a real award.", 9, "F2", RED))
    return _document("\n".join(ops).encode("latin-1"))


def _document(content: bytes) -> bytes:
    fonts = " ".join(f"/{k} {5 + i} 0 R" for i, k in enumerate(_FONTS))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W:g} {H:g}] "
            f"/Resources << /Font << {fonts} >> >> /Contents 4 0 R >>"
        ).encode(),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        *(
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} "
            f"/Encoding /WinAnsiEncoding >>".encode()
            for name in _FONTS.values()
        ),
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
