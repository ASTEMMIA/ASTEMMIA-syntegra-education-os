"""Passport photographs (ADR-065): the platform's one rule for photos of applicants, learners and
staff. These are children's images and staff identities, so:

* **Checked on the server:** the content is sniffed (JPEG or PNG only, whatever the name says),
  at most ``MAX_BYTES``, at least ``MIN_SIDE`` pixels on each side, in passport proportions
  (portrait or square: width over height from ``MIN_RATIO`` to 1.0), decoded with a pixel cap
  so a crafted file cannot exhaust memory.
* **Re-encoded** as a fresh JPEG: the camera's EXIF (including GPS location) and anything else
  carried in the file is dropped; only the pixels survive, turned upright first.
* **Scanned** for malware as every upload is (ADR-034); refused if infected, held if the scanner
  is down.
* **Valid two years** from upload (``valid_until``); renewal reminders and overdue counts follow
  from it (S1c).
* **Maker-checker:** a new photo of a learner or member of staff waits for an authorised user
  who did not upload it; approving supersedes the previous one, whose record stays (history).
* **Private:** stored under a server-made key; served only through a URL signed for one photo
  and a few minutes, issued to someone already authorised for the subject; every issue is
  logged (:class:`PhotoView`). Never public, never in logs.
* **Retention:** an application's photo is deleted when the application is rejected or
  withdrawn; a learner's when they leave, by the records' retention rules (:func:`erase`).
"""

from __future__ import annotations

import hashlib
import hmac
import io
import time as _time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.crypto import BlindIndex
from syntegra.platform.models import Photo, PhotoView
from syntegra.platform.scanning import Scanner, ScannerUnavailable

MAX_BYTES = 6 * 1024 * 1024
MIN_SIDE = 600
MAX_SIDE = 1600  # larger photos are scaled down when re-encoded
MIN_RATIO = 0.65  # width / height: 35x45 mm is 0.78; square is 1.0
MAX_PIXELS = 40_000_000
VALID_YEARS = 2
URL_SECONDS = 300
SUBJECTS = ("application", "learner", "staff")


def _sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


@dataclass(frozen=True, slots=True)
class Processed:
    data: bytes
    width: int
    height: int


def process(data: bytes) -> Processed:
    """Check a passport photograph and re-encode it without any metadata."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if len(data) > MAX_BYTES:
        raise ValidationFailed(f"the photo is at most {MAX_BYTES // (1024 * 1024)} MB")
    if _sniff(data) is None:
        raise ValidationFailed("the photo is a JPEG or PNG image")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            upright = ImageOps.exif_transpose(im) or im
            rgb = upright.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValidationFailed("the photo could not be read as an image") from exc
    w, h = rgb.size
    if w < MIN_SIDE or h < MIN_SIDE:
        raise ValidationFailed(
            f"the photo is at least {MIN_SIDE} by {MIN_SIDE} pixels (this one is {w} by {h})"
        )
    ratio = w / h
    if not MIN_RATIO <= ratio <= 1.0:
        raise ValidationFailed(
            "a passport photo is portrait or square, head and shoulders",
            next_action="Crop it to about 35 by 45 mm proportions and try again.",
        )
    if max(w, h) > MAX_SIDE:
        scale = MAX_SIDE / max(w, h)
        rgb = rgb.resize((max(MIN_SIDE, round(w * scale)), max(MIN_SIDE, round(h * scale))))
        w, h = rgb.size
    out = io.BytesIO()
    # A new image: no EXIF, no ICC, no comments; only the pixels.
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    clean.save(out, format="JPEG", quality=88, optimize=True)
    return Processed(out.getvalue(), w, h)


@dataclass(frozen=True, slots=True)
class Upload:
    """A photo handed to a registration (a member of staff's, at appointment)."""

    blobs: BlobStore
    scanner: Scanner
    data: bytes
    taken_on: date | None = None


def demo_jpeg(label: str = "DEMO") -> bytes:
    """A placeholder head-and-shoulders silhouette for demonstration applicants: never a real
    face, and marked DEMO across the image."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (600, 750), (214, 220, 228))
    d = ImageDraw.Draw(im)
    d.ellipse((200, 150, 400, 380), fill=(150, 160, 172))
    d.ellipse((90, 420, 510, 900), fill=(150, 160, 172))
    d.rectangle((0, 660, 600, 750), fill=(60, 70, 84))
    d.text((24, 690), f"{label} - demonstration photo", fill=(255, 255, 255))
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=80)
    return out.getvalue()


@dataclass(frozen=True, slots=True)
class PhotoView_:
    id: uuid.UUID
    subject_type: str
    subject_id: uuid.UUID
    status: str
    width: int
    height: int
    taken_on: date | None
    uploaded_on: date
    valid_until: date
    renewal_due: bool  # within 60 days
    overdue: bool
    scan_status: str
    decision_reason: str | None


RENEW_WITHIN = timedelta(days=60)


def view(p: Photo) -> PhotoView_:
    d = today()
    return PhotoView_(
        p.id,
        p.subject_type,
        p.subject_id,
        p.status,
        p.width,
        p.height,
        p.taken_on,
        p.uploaded_on,
        p.valid_until,
        p.valid_until - RENEW_WITHIN <= d < p.valid_until,
        p.valid_until <= d,
        p.scan_status,
        p.decision_reason,
    )


def _plus_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return d.replace(year=d.year + years, day=28)


async def store(
    session: AsyncSession,
    blobs: BlobStore,
    scanner: Scanner,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    scope_node_id: uuid.UUID,
    data: bytes,
    taken_on: date | None = None,
    approved: bool = False,
) -> PhotoView_:
    """Check, re-encode, scan and keep one photo for a subject the caller has already
    authorised. ``approved`` only where the upload is itself the school's check."""
    if subject_type not in SUBJECTS:
        raise ValueError(subject_type)
    if taken_on is not None and not today() - timedelta(days=366) <= taken_on <= today():
        raise ValidationFailed("the photo was taken within the last year")
    try:
        infected = not (await scanner.scan(data)).clean
        scan = "clean"
    except ScannerUnavailable:
        infected, scan = False, "pending"
    if infected:
        raise ValidationFailed("the file contains malware and was refused")
    p = process(data)
    ctx = current_context()
    sha = hashlib.sha256(p.data).hexdigest()
    key = f"{ctx.tenant_id}/photo/{subject_type}/{subject_id}/{uuid7()}"
    await blobs.put(key, p.data, content_type="image/jpeg", sha256=sha)
    up = today()
    row = Photo(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_node_id,
        subject_type=subject_type,
        subject_id=subject_id,
        status="pending",
        width=p.width,
        height=p.height,
        size=len(p.data),
        sha256=sha,
        blob_key=key,
        scan_status=scan,
        taken_on=taken_on,
        uploaded_on=up,
        valid_until=_plus_years(up, VALID_YEARS),
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    if approved:
        await _approve(session, row, None)
    elif subject_type == "application":
        # An applicant's photo replaces their earlier one; the school checks it at review.
        for old in await _rows(session, subject_type, subject_id, ("pending",)):
            if old.id != row.id:
                old.status = "superseded"
    await session.flush()
    return view(row)


async def _rows(
    session: AsyncSession, subject_type: str, subject_id: uuid.UUID, statuses: tuple[str, ...]
) -> list[Photo]:
    return list(
        (
            await session.execute(
                select(Photo).where(
                    Photo.subject_type == subject_type,
                    Photo.subject_id == subject_id,
                    Photo.status.in_(statuses),
                    Photo.deleted_at.is_(None),
                )
            )
        ).scalars()
    )


async def _approve(session: AsyncSession, row: Photo, reason: str | None) -> None:
    for old in await _rows(session, row.subject_type, row.subject_id, ("approved",)):
        if old.id != row.id:
            old.status = "superseded"
    row.status = "approved"
    row.decided_by, row.decided_at = current_context().user_id, utcnow()
    row.decision_reason = reason


async def current(
    session: AsyncSession, subject_type: str, subject_id: uuid.UUID
) -> PhotoView_ | None:
    """The subject's photo now: the approved one, else (for an application) the latest."""
    rows = await _rows(session, subject_type, subject_id, ("approved",))
    if not rows and subject_type == "application":
        rows = await _rows(session, subject_type, subject_id, ("pending",))
    rows.sort(key=lambda r: r.created_at, reverse=True)
    return view(rows[0]) if rows else None


async def pending(
    session: AsyncSession, subject_type: str, subject_id: uuid.UUID
) -> PhotoView_ | None:
    rows = await _rows(session, subject_type, subject_id, ("pending",))
    rows.sort(key=lambda r: r.created_at, reverse=True)
    return view(rows[0]) if rows else None


async def history(
    session: AsyncSession, subject_type: str, subject_id: uuid.UUID
) -> list[PhotoView_]:
    rows = (
        await session.execute(
            select(Photo)
            .where(Photo.subject_type == subject_type, Photo.subject_id == subject_id)
            .order_by(Photo.created_at.desc())
        )
    ).scalars()
    return [view(r) for r in rows]


async def get(session: AsyncSession, photo_id: uuid.UUID) -> Photo:
    """A photo the caller's tenant and scope can reach (the scope filter applies)."""
    row = (await session.execute(select(Photo).where(Photo.id == photo_id))).scalar_one_or_none()
    if row is None or row.deleted_at is not None:
        raise NotFound("photo not found")
    return row


async def decide(
    session: AsyncSession, photo_id: uuid.UUID, *, approve: bool, reason: str | None
) -> PhotoView_:
    """An authorised user who did not upload the photo approves or rejects it (with a reason)."""
    row = await get(session, photo_id)
    if row.status != "pending":
        raise Conflict(f"this photo is {row.status}")
    ctx = current_context()
    if row.created_by is not None and row.created_by == ctx.user_id:
        raise Forbidden(
            "someone other than the uploader approves a photo",
            next_action="Ask another authorised member of staff.",
        )
    if row.scan_status != "clean":
        raise Conflict("the photo has not been scanned clean yet")
    text = " ".join((reason or "").split())[:255] or None
    if approve:
        await _approve(session, row, text)
    else:
        if not text:
            raise ValidationFailed("give the reason; the person is told")
        row.status, row.decision_reason = "rejected", text
        row.decided_by, row.decided_at = ctx.user_id, utcnow()
    await session.flush()
    return view(row)


async def carry(
    session: AsyncSession,
    photo_id: uuid.UUID,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    scope_node_id: uuid.UUID,
) -> PhotoView_:
    """The same file for a new subject, approved: an applicant's photo becomes the learner's at
    enrolment, with the same dates, so the family is never asked again."""
    src = await get(session, photo_id)
    ctx = current_context()
    row = Photo(
        tenant_id=src.tenant_id,
        scope_node_id=scope_node_id,
        subject_type=subject_type,
        subject_id=subject_id,
        status="pending",
        width=src.width,
        height=src.height,
        size=src.size,
        sha256=src.sha256,
        blob_key=src.blob_key,
        scan_status=src.scan_status,
        taken_on=src.taken_on,
        uploaded_on=src.uploaded_on,
        valid_until=src.valid_until,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await _approve(session, row, "carried from the application at enrolment")
    await session.flush()
    return view(row)


# --------------------------------------------------------------------------- serving


def sign(index: BlindIndex, photo_id: uuid.UUID, *, now: float | None = None) -> str:
    """A path that serves this one photo for ``URL_SECONDS``."""
    exp = int((now or _time.time()) + URL_SECONDS)
    sig = index.digest("photo-url", f"{photo_id}:{exp}").hex()[:40]
    return f"/v1/photo-files/{photo_id}?exp={exp}&sig={sig}"


def verify(index: BlindIndex, photo_id: uuid.UUID, exp: int, sig: str) -> bool:
    if exp < _time.time() or exp > _time.time() + URL_SECONDS + 5:
        return False
    want = index.digest("photo-url", f"{photo_id}:{exp}").hex()[:40]
    return hmac.compare_digest(want, sig)


async def issue_url(
    session: AsyncSession, index: BlindIndex, photo_id: uuid.UUID, purpose: str
) -> str:
    """Sign a URL for a photo the caller may already see, and log the viewing."""
    row = await get(session, photo_id)
    ctx = current_context()
    session.add(
        PhotoView(
            tenant_id=row.tenant_id,
            photo_id=row.id,
            viewer_user_id=ctx.user_id,
            purpose=purpose[:40],
        )
    )
    await session.flush()
    return sign(index, row.id)


async def file_bytes(session: AsyncSession, blobs: BlobStore, photo_id: uuid.UUID) -> bytes:
    """The file behind a verified signed URL (read without a user: the signature is the key)."""
    from syntegra.platform.session import PLATFORM_BYPASS

    row = (
        await session.execute(
            select(Photo).where(Photo.id == photo_id).execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalar_one_or_none()
    if row is None or row.deleted_at is not None or row.scan_status != "clean":
        raise NotFound("photo not found")
    return await blobs.get(row.blob_key)


async def erase(session: AsyncSession, subject_type: str, subject_id: uuid.UUID) -> int:
    """Retention: forget a subject's photos (an application rejected or withdrawn). The record of
    who uploaded, decided and viewed stays; the file is no longer served."""
    n = 0
    for row in await _rows(
        session, subject_type, subject_id, ("pending", "approved", "rejected", "superseded")
    ):
        row.deleted_at = utcnow()
        n += 1
    await session.flush()
    return n
