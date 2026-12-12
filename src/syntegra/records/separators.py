"""Finding separator and cover sheets in a multi-page scan (ADR-053).

* ``QrDetector`` renders each page and reads any QR code on it (ZXing). It needs no service and
  is what staging and production use.
* ``DevDetector`` (dev/test) reads the code printed on the sheet from a PDF's text layer, which a
  scanned page does not have; staging and production refuse to start with it.

Either returns, for each page, the sheet code found on it or None.
"""

from __future__ import annotations

from typing import Protocol

import zxingcpp

from syntegra.platform.settings import Settings
from syntegra.records import pages
from syntegra.records.domain import SHEET_PREFIX, SheetCode, parse_sheet

QR = zxingcpp.BarcodeFormats(zxingcpp.BarcodeFormat.QRCode)


class Detector(Protocol):
    name: str

    def detect(self, data: bytes, mime: str) -> list[SheetCode | None]: ...


class QrDetector:
    name = "qr"

    def __init__(self, dpi: int = 150) -> None:
        self.dpi = dpi

    def detect(self, data: bytes, mime: str) -> list[SheetCode | None]:
        out: list[SheetCode | None] = []
        for image in pages.page_images(data, mime, self.dpi):
            found = [
                r.text
                for r in zxingcpp.read_barcodes(image, formats=QR)
                if r.text.startswith(SHEET_PREFIX)
            ]
            out.append(parse_sheet(found[0]) if found else None)
        return out


class DevDetector:
    name = "dev"

    def detect(self, data: bytes, mime: str) -> list[SheetCode | None]:
        return [parse_sheet(t) for t in pages.page_texts(data, mime)]


def build_detector(settings: Settings) -> Detector:
    choice = settings.separator_detector
    if choice == "auto":
        choice = "dev" if settings.env in ("dev", "test") else "qr"
    if choice == "qr":
        return QrDetector()
    if settings.env not in ("dev", "test"):
        raise RuntimeError("the dev separator detector is for dev/test (use qr)")
    return DevDetector()
