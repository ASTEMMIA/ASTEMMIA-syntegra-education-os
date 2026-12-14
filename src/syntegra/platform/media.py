"""The platform's one rule for video (ADR-056).

Every video file uploaded anywhere on the platform goes through :func:`check_video` and
carries a :class:`VideoReport`: the **name** of the event, the **time** it happened, and a
**description** of what is being reported. Who uploaded it and when are recorded by the caller
from the request; the file itself is hashed, scanned and held until it scans clean, as every
upload is (ADR-034).

Upload paths that are not built for video (documents, proofs, attachments) refuse it: their
type checks accept documents and pictures only, and a test walks every upload route to keep it
that way.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.models import VideoEvidence
from syntegra.platform.scanning import Scanner, ScannerUnavailable
from syntegra.platform.session import PLATFORM_BYPASS

MAX_VIDEO_MB = 50
MAX_VIDEO_BYTES = MAX_VIDEO_MB * 1024 * 1024
VIDEO_LABEL = "an MP4, MOV, 3GP or WebM video"
_BRANDS = {b"qt  ": "video/quicktime", b"3gp4": "video/3gpp", b"3gp5": "video/3gpp"}
_EXT = {"video/mp4": "mp4", "video/quicktime": "mov", "video/3gpp": "3gp", "video/webm": "webm"}


@dataclass(frozen=True, slots=True)
class VideoReport:
    title: str  # the name of the event
    occurred_at: datetime  # when it happened, UTC without a zone
    description: str  # what is being reported


def sniff_video(data: bytes) -> str | None:
    """The video's type from its first bytes: phones record MP4, MOV, 3GP or WebM."""
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in _BRANDS:
            return _BRANDS[brand]
        if brand.startswith(b"3g"):
            return "video/3gpp"
        return "video/mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    return None


def refuse_video(data: bytes, name: str = "the file") -> None:
    """For upload paths not built for video: a video is kept only with its name, time and
    description, so it is refused here."""
    if sniff_video(data[:16]) is not None:
        raise ValidationFailed(
            f"{name} is a video; videos are uploaded with the name, time and description of "
            "the event (on an inspection or a repair report), or shared as a video link"
        )


def extension(mime: str) -> str:
    return _EXT[mime]


def check_video(data: bytes) -> str:
    """The file's type, once it is a video of an accepted kind and size."""
    if not data:
        raise ValidationFailed("the video is empty")
    if len(data) > MAX_VIDEO_BYTES:
        raise ValidationFailed(f"the video is larger than {MAX_VIDEO_MB} MB")
    mime = sniff_video(data)
    if mime is None:
        raise ValidationFailed(f"send {VIDEO_LABEL}")
    return mime


def check_report(
    title: str | None,
    occurred_at: datetime | None,
    description: str | None,
    *,
    not_before: datetime | None = None,
) -> VideoReport:
    """The name, time and description every video carries; all three are required."""
    name = " ".join((title or "").split())
    if not 3 <= len(name) <= 200:
        raise ValidationFailed("name the event in 3 to 200 characters")
    text = (description or "").strip()
    if not 10 <= len(text) <= 2000:
        raise ValidationFailed("describe the event being reported in 10 to 2,000 characters")
    if occurred_at is None:
        raise ValidationFailed("say when the event happened")
    if occurred_at.tzinfo is not None:
        occurred_at = occurred_at.astimezone(UTC).replace(tzinfo=None)
    at = occurred_at.replace(microsecond=0)
    if at > utcnow() + timedelta(minutes=5):
        raise ValidationFailed("the event cannot happen in the future")
    if not_before is not None and at < not_before:
        raise ValidationFailed("the event happened too long before this record")
    return VideoReport(name, at, text)


# --------------------------------------------------------------------------- the video store


MAX_PER_SUBJECT = 30


@dataclass(frozen=True, slots=True)
class VideoView:
    id: uuid.UUID
    stage: str  # evidence | reported | completed
    area_code: str | None
    title: str  # the name of the event
    occurred_at: datetime  # when it happened
    description: str  # what is being reported
    filename: str
    mime: str
    size: int
    sha256: str
    scan_status: str  # clean | pending | infected
    uploaded_at: datetime
    uploaded_by_id: uuid.UUID | None


def _view(v: VideoEvidence) -> VideoView:
    return VideoView(
        v.id,
        v.stage,
        v.area_code,
        v.title,
        v.occurred_at,
        v.description,
        v.filename,
        v.mime,
        v.size,
        v.sha256,
        v.scan_status,
        v.created_at,
        v.created_by,
    )


async def store_video(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    scope_node_id: uuid.UUID,
    stage: str,
    report: VideoReport,
    data: bytes,
    area_code: str | None = None,
) -> VideoView:
    """Check, scan and keep one video for a record the caller has already authorised. Malware
    is refused and nothing is stored; a scanner that is down leaves the video held until a
    later scan finds it clean."""
    mime = check_video(data)
    count = (
        await session.execute(
            select(func.count()).where(
                VideoEvidence.subject_type == subject_type, VideoEvidence.subject_id == subject_id
            )
        )
    ).scalar_one()
    if count >= MAX_PER_SUBJECT:
        raise Conflict(f"a record can have at most {MAX_PER_SUBJECT} videos")
    sha = hashlib.sha256(data).hexdigest()
    try:
        status = "clean" if (await scanner.scan(data)).clean else "infected"
    except ScannerUnavailable:
        status = "pending"
    if status == "infected":
        raise ValidationFailed("the video contains malware and was refused")
    ctx = current_context()
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", report.title)[:80].strip("._-") or "video"
    name = f"{stem}-{report.occurred_at:%Y%m%d-%H%M}.{extension(mime)}"
    key = f"{ctx.tenant_id}/video/{subject_type}/{subject_id}/{uuid7()}-{sha[:12]}"
    await store.put(key, data, content_type=mime, sha256=sha)
    v = VideoEvidence(
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_node_id,
        subject_type=subject_type,
        subject_id=subject_id,
        stage=stage,
        area_code=area_code,
        title=report.title,
        occurred_at=report.occurred_at,
        description=report.description,
        filename=name,
        mime=mime,
        size=len(data),
        sha256=sha,
        blob_key=key,
        scan_status=status,
        created_by=ctx.user_id,
    )
    session.add(v)
    await session.flush()
    return _view(v)


async def videos(
    session: AsyncSession, subject_type: str, subject_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[VideoView]]:
    """The videos of these records (in the caller's scope), oldest event first."""
    out: dict[uuid.UUID, list[VideoView]] = {i: [] for i in subject_ids}
    if not subject_ids:
        return out
    for v in (
        await session.execute(
            select(VideoEvidence)
            .where(
                VideoEvidence.subject_type == subject_type,
                VideoEvidence.subject_id.in_(subject_ids),
            )
            .order_by(VideoEvidence.occurred_at, VideoEvidence.id)
        )
    ).scalars():
        out[v.subject_id].append(_view(v))
    return out


async def video_file(
    session: AsyncSession,
    store: BlobStore,
    subject_type: str,
    subject_id: uuid.UUID,
    video_id: uuid.UUID,
) -> tuple[str, str, bytes]:
    """One video of a record in the caller's scope, once scanned clean and intact."""
    v = (
        await session.execute(
            select(VideoEvidence).where(
                VideoEvidence.id == video_id,
                VideoEvidence.subject_type == subject_type,
                VideoEvidence.subject_id == subject_id,
            )
        )
    ).scalar_one_or_none()
    if v is None:
        raise NotFound("video not found")
    if v.scan_status != "clean":
        raise Conflict("the video is held until the malware check finds it clean")
    data = await store.get(v.blob_key)
    if hashlib.sha256(data).hexdigest() != v.sha256:
        raise Conflict("the stored video does not match its fingerprint")
    return v.filename, v.mime, data


async def scan_pending(
    sessionmaker: async_sessionmaker[AsyncSession],
    store: BlobStore,
    scanner: Scanner,
    *,
    batch: int = 10,
) -> int:
    """Scan videos held while the scanner was down. Returns how many were scanned."""
    done = 0
    async with sessionmaker() as session, session.begin():
        held = (
            await session.execute(
                select(VideoEvidence)
                .where(VideoEvidence.scan_status == "pending")
                .order_by(VideoEvidence.id)
                .limit(batch)
                .execution_options(**{PLATFORM_BYPASS: True})
            )
        ).scalars()
        for v in held:
            try:
                result = await scanner.scan(await store.get(v.blob_key))
            except ScannerUnavailable:
                return done
            with use_context(RequestContext(v.tenant_id, v.scope_node_id, None, system=True)):
                v.scan_status = "clean" if result.clean else "infected"  # infected: never served
                await session.flush()
            done += 1
    return done
