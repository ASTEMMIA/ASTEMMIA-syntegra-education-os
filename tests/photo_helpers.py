"""Passport photographs for tests (ADR-065): a valid portrait JPEG and a quick way to attach one
to an application so it may be reviewed, assessed, interviewed or offered."""

from __future__ import annotations

import io
import uuid
from typing import Any

from syntegra.platform import photos
from syntegra.platform.blobstore import LocalBlobStore
from syntegra.platform.scanning import DevScanner

BLOBS = LocalBlobStore(b"k" * 32)


def jpeg(width: int = 600, height: int = 750, *, exif: bytes | None = None) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    im = Image.new("RGB", (width, height), (200, 180, 160))
    if exif is not None:
        im.save(out, format="JPEG", exif=exif)
    else:
        im.save(out, format="JPEG")
    return out.getvalue()


def png(width: int = 600, height: int = 750) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (90, 120, 160)).save(out, format="PNG")
    return out.getvalue()


async def add_photo(s: Any, application_id: uuid.UUID, scope_node_id: uuid.UUID) -> Any:
    return await photos.store(
        s,
        BLOBS,
        DevScanner(),
        subject_type="application",
        subject_id=application_id,
        scope_node_id=scope_node_id,
        data=jpeg(),
    )
