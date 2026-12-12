"""Stand in for the scanner in the records walk-through (ADR-053): join the separator and cover
sheets the app printed with pages of text into one multi-document PDF, as a box comes off a
capture station. The dev OCR engine and separator detector read the text layer.

    uv run python web/e2e/make_scan.py OUT.pdf pdf:cover.pdf "text:PUPIL ADMISSION FORM|..." ...

A text page's lines are separated by "|".
"""

import io
import sys

from pypdf import PdfReader, PdfWriter

from syntegra.records import sheets


def text_page(text: str) -> bytes:
    lines = text.split("|")
    ops = [sheets.text(60, 780 - 18 * i, ln, 12) for i, ln in enumerate(lines)]
    return sheets.document([sheets.Page(ops)])


def main(out: str, parts: list[str]) -> None:
    w = PdfWriter()
    for part in parts:
        kind, _, value = part.partition(":")
        data = open(value, "rb").read() if kind == "pdf" else text_page(value)  # noqa: SIM115
        for page in PdfReader(io.BytesIO(data)).pages:
            w.add_page(page)
    with open(out, "wb") as f:
        w.write(f)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
