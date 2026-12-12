"""Pages of stored scans (ADR-053): count, split, read the text layer, render, and stamp.

PDF work uses pypdf (split, text layer, stamping) and PDFium (rendering a page to pixels for the
QR reader); images use Pillow. Nothing here touches the database or the network.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable, Iterator

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image, ImageDraw, ImageFont, ImageSequence
from pypdf import PdfReader, PdfWriter

PDF = "application/pdf"
TIFF = "image/tiff"
_SAVE = {"image/jpeg": "JPEG", "image/png": "PNG", TIFF: "TIFF"}


class BadScan(ValueError):
    """The file cannot be read as the type it claims to be."""


def _reader(data: bytes) -> PdfReader:
    try:
        r = PdfReader(io.BytesIO(data))
        _ = len(r.pages)
    except Exception as exc:
        raise BadScan("the PDF cannot be read") from exc
    return r


def _image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:
        raise BadScan("the image cannot be read") from exc
    return img


def page_count(data: bytes, mime: str) -> int:
    if mime == PDF:
        return len(_reader(data).pages)
    return int(getattr(_image(data), "n_frames", 1))


def split(data: bytes, mime: str, ranges: list[tuple[int, int]]) -> list[bytes]:
    """One file per (first, last) range of 1-based pages, in the scan's own format."""
    if mime == PDF:
        reader = _reader(data)
        out = []
        for first, last in ranges:
            w = PdfWriter()
            for i in range(first - 1, last):
                w.add_page(reader.pages[i])
            buf = io.BytesIO()
            w.write(buf)
            out.append(buf.getvalue())
        return out
    if mime != TIFF:
        raise BadScan("only PDF and TIFF scans hold several pages")
    frames = [f.copy() for f in ImageSequence.Iterator(_image(data))]
    out = []
    for first, last in ranges:
        buf = io.BytesIO()
        part = frames[first - 1 : last]
        part[0].save(buf, "TIFF", save_all=True, append_images=part[1:], compression="tiff_lzw")
        out.append(buf.getvalue())
    return out


def page_texts(data: bytes, mime: str) -> list[str]:
    """The text layer of each page (empty for images and image-only PDF pages)."""
    if mime != PDF:
        return [""] * page_count(data, mime)
    return [(p.extract_text() or "") for p in _reader(data).pages]


def page_images(data: bytes, mime: str, dpi: int = 150) -> Iterator[Image.Image]:
    """Each page as pixels, for the QR reader."""
    if mime == PDF:
        doc = pdfium.PdfDocument(data)
        try:
            for i in range(len(doc)):
                page = doc[i]
                yield page.render(scale=dpi / 72).to_pil()
                page.close()
        finally:
            doc.close()
        return
    for frame in ImageSequence.Iterator(_image(data)):
        yield frame.convert("L")


# --------------------------------------------------------------------------- stamping


def stamp_pdf(data: bytes, overlay_for: Callable[[tuple[float, float]], bytes]) -> bytes:
    """Every page with the overlay made for its size drawn on top."""
    w = PdfWriter(clone_from=_reader(data))
    for page in w.pages:
        size = (float(page.mediabox.width), float(page.mediabox.height))
        page.merge_page(PdfReader(io.BytesIO(overlay_for(size))).pages[0])
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _stamp_frame(img: Image.Image, lines: list[str]) -> Image.Image:
    base = img.convert("RGB")
    w, h = base.size
    size = max(12, min(w, h) // 22)
    font = ImageFont.load_default(size=size)
    diag = int(math.hypot(w, h))
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    y = diag // 2 - size
    for i, line in enumerate(lines):
        f = font if i == 0 else ImageFont.load_default(size=max(10, size * 7 // 10))
        tw = draw.textlength(line, font=f)
        draw.text(((diag - tw) / 2, y), line, font=f, fill=(180, 28, 28, 110))
        y += int(size * 1.4)
    layer = layer.rotate(45, resample=Image.Resampling.BICUBIC)
    left, top = (diag - w) // 2, (diag - h) // 2
    out = base.convert("RGBA")
    out.alpha_composite(layer.crop((left, top, left + w, top + h)))
    ImageDraw.Draw(out).text(
        (8, h - size // 2 - 8), lines[0], font=ImageFont.load_default(size=max(10, size // 2)),
        fill=(180, 28, 28, 255),
    )  # fmt: skip
    return out.convert("RGB")


def stamp_image(data: bytes, mime: str, lines: list[str]) -> bytes:
    """The image (every frame of a TIFF) with the watermark across it, in its own format."""
    frames = [_stamp_frame(f, lines) for f in ImageSequence.Iterator(_image(data))]
    buf = io.BytesIO()
    if mime == TIFF:
        frames[0].save(buf, "TIFF", save_all=True, append_images=frames[1:], compression="tiff_lzw")
    else:
        frames[0].save(buf, _SAVE[mime])
    return buf.getvalue()


def to_pdf(data: bytes, mime: str) -> bytes:
    """A PDF of the scan, for printing (an image becomes one page per frame at its own dpi)."""
    if mime == PDF:
        return data
    frames = [f.convert("RGB") for f in ImageSequence.Iterator(_image(data))]
    buf = io.BytesIO()
    frames[0].save(buf, "PDF", save_all=True, append_images=frames[1:], resolution=150.0)
    return buf.getvalue()
