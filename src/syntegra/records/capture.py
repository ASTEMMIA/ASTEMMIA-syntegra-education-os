"""Capture after the scanner (ADR-053): OCR, multi-document scans, separator and cover sheets.

* **OCR.** A version captured without OCR text from the capture station is queued. The worker
  (or, in dev, the request itself) sends it to the OCR engine: an image is read at once, a
  multi-page scan by an asynchronous job that is polled. A failure the service may recover from is
  retried with growing waits, up to the limit; one it cannot read fails at once. The records
  officer sees the queue, retries a failed run, and asks for a document to be read again.
  The text and its confidence are kept per version; the metadata it suggests (type, title, date,
  names, numbers) is only proposed, for the indexer to accept or correct.
* **Multi-document scans.** The operator sends a whole box as one scan with separator and cover
  sheets between documents. The scan is kept with its SHA-256; the sheets are found on the
  pages, the scan is cut into documents there, and each is filed to the paper file its sheet
  names. The operator checks and corrects the split, then files it; a batch cannot be finished
  while a scan waits.
* **Sheets.** Separator sheets for a batch (by document type and paper file) and the cover sheet
  of a paper file, as printable PDFs.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.ocr import OcrEngine, OcrFailed, OcrPending, OcrResult, OcrUnavailable
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records import api, pages, sheets
from syntegra.records.domain import (
    DOC_TYPES,
    Classification,
    Part,
    check_parts,
    split_pages,
)
from syntegra.records.models import (
    CaptureScan,
    Document,
    DocumentVersion,
    OcrRun,
    PaperFile,
)
from syntegra.records.separators import Detector

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
POLL_AFTER = timedelta(seconds=20)
MULTI_PAGE = ("application/pdf", "image/tiff")
PAPER_RULE_TEXT = {
    "transfer_archives": "To the Abia State Archives once digitised",
    "destroy": "Destroy (a rule from before the State decision of 11 December 2026)",
    "retain": "Retain (a rule from before the State decision of 11 December 2026)",
}

# --------------------------------------------------------------------------- OCR


@dataclass(frozen=True, slots=True)
class OcrView:
    id: uuid.UUID
    document_id: uuid.UUID
    document_number: str
    version: int
    status: str
    engine: str
    attempts: int
    next_attempt_at: Any
    last_error: str | None
    confidence: float | None
    pages: int | None
    finished_at: Any


def _ocr_view(r: OcrRun, number: str) -> OcrView:
    return OcrView(
        r.id,
        r.document_id,
        number,
        r.version,
        r.status,
        r.engine,
        r.attempts,
        r.next_attempt_at,
        r.last_error,
        r.confidence,
        r.pages,
        r.finished_at,
    )


def _backoff(attempts: int) -> timedelta:
    return timedelta(minutes=min(2**attempts, 240))


async def _finish(session: AsyncSession, run: OcrRun, result: OcrResult) -> None:
    run.status, run.text, run.pages = "done", result.text, result.pages
    run.confidence = round(result.confidence, 2) if result.confidence is not None else None
    run.finished_at, run.last_error, run.job_id = utcnow(), None, None
    doc = await api._document(session, run.document_id)
    if run.version == doc.current_version and result.text.strip():
        # Proposed only: an indexer accepts or corrects it (CEDA §12).
        doc.proposed = api._proposal(doc.proposed, result.text, result.confidence)
        api._reindex(doc, result.text)


async def process(
    session: AsyncSession,
    run: OcrRun,
    engine: OcrEngine,
    store: BlobStore,
    *,
    max_attempts: int = 5,
) -> str:
    """Take one run a step further: start it, poll its job, or record what went wrong."""
    try:
        if run.status == "running" and run.job_id:
            result = await engine.poll(run.job_id)
            if result is None:
                run.next_attempt_at = utcnow() + POLL_AFTER
            else:
                await _finish(session, run, result)
        else:
            v = (
                await session.execute(
                    select(DocumentVersion).where(
                        DocumentVersion.document_id == run.document_id,
                        DocumentVersion.version == run.version,
                    )
                )
            ).scalar_one()
            doc = await api._document(session, run.document_id)
            data = await store.get(v.blob_key)
            started = await engine.start(
                key=v.blob_key, data=data, mime=v.mime, pages=doc.page_count
            )
            if isinstance(started, OcrPending):
                run.status, run.job_id = "running", started.job_id
                run.next_attempt_at = utcnow() + POLL_AFTER
            else:
                await _finish(session, run, started)
    except OcrUnavailable as exc:
        run.attempts += 1
        run.last_error = str(exc)[:500]
        if run.attempts >= max_attempts:
            run.status = "failed"
        else:
            run.next_attempt_at = utcnow() + _backoff(run.attempts)
    except OcrFailed as exc:
        run.attempts += 1
        run.status, run.last_error = "failed", str(exc)[:500]
    await session.flush()
    return run.status


async def run_queued(
    session: AsyncSession,
    engine: OcrEngine,
    store: BlobStore,
    document_ids: list[uuid.UUID],
    *,
    max_attempts: int = 5,
) -> None:
    """Dev: read what was just captured in the same request (production uses the worker)."""
    rows = (
        await session.execute(
            select(OcrRun).where(
                OcrRun.document_id.in_(document_ids), OcrRun.status.in_(("queued", "running"))
            )
        )
    ).scalars()
    for run in list(rows):
        await process(session, run, engine, store, max_attempts=max_attempts)


async def process_due(
    sessionmaker: async_sessionmaker[AsyncSession],
    engine: OcrEngine,
    store: BlobStore,
    *,
    max_attempts: int = 5,
    batch: int = 20,
) -> dict[str, int]:
    """The worker: every run whose time has come, in every tenant."""
    counts: dict[str, int] = {}
    async with sessionmaker() as session, session.begin():
        runs = (
            await session.execute(
                select(OcrRun)
                .where(OcrRun.status.in_(("queued", "running")), OcrRun.next_attempt_at <= utcnow())
                .order_by(OcrRun.next_attempt_at, OcrRun.id)
                .limit(batch)
                .with_for_update(skip_locked=True)
                .execution_options(**BYPASS)
            )
        ).scalars()
        for run in list(runs):
            with use_context(RequestContext(run.tenant_id, run.scope_node_id, None, system=True)):
                status = await process(session, run, engine, store, max_attempts=max_attempts)
            counts[status] = counts.get(status, 0) + 1
    return counts


async def ocr_queue(
    session: AsyncSession, *, status: str | None = None, limit: int = 200
) -> list[OcrView]:
    """The OCR queue the records officer watches: what is waiting, running, done or failed."""
    await api._require(session, "records:admin")
    q = select(OcrRun, Document.document_number).join(Document, Document.id == OcrRun.document_id)
    if status:
        q = q.where(OcrRun.status == status)
    rows = await session.execute(
        q.order_by(OcrRun.created_at.desc(), OcrRun.id.desc()).limit(max(1, min(limit, 500)))
    )
    return [_ocr_view(r, n) for r, n in rows.all()]


async def retry_ocr(session: AsyncSession, run_id: uuid.UUID) -> OcrView:
    await api._require(session, "records:admin")
    run = (await session.execute(select(OcrRun).where(OcrRun.id == run_id))).scalar_one_or_none()
    if run is None:
        raise NotFound("OCR run not found")
    if run.status != "failed":
        raise Conflict(f"this OCR run is {run.status}; only a failed run is retried")
    run.status, run.attempts, run.job_id, run.next_attempt_at = "queued", 0, None, utcnow()
    await session.flush()
    doc = await api._document(session, run.document_id)
    return _ocr_view(run, doc.document_number)


async def reocr(session: AsyncSession, document_id: uuid.UUID, engine: str) -> OcrView:
    """Read the current version again (a better engine, or a rescan that came in with text)."""
    d = await api._document(session, document_id)
    if Classification(d.classification) not in await api.readable(session):
        raise NotFound("document not found")
    busy = (
        await session.execute(
            select(OcrRun.id).where(
                OcrRun.document_id == d.id,
                OcrRun.version == d.current_version,
                OcrRun.status.in_(("queued", "running")),
            )
        )
    ).first()
    if busy:
        raise Conflict("this version is already waiting to be read")
    run = api.enqueue_ocr(session, d, d.current_version, engine)
    await session.flush()
    return _ocr_view(run, d.document_number)


async def document_ocr(session: AsyncSession, document_id: uuid.UUID) -> list[OcrView]:
    """A document's OCR runs, newest first (its record shows the state)."""
    d = await api._document(session, document_id)
    if Classification(d.classification) not in await api.readable(session):
        raise NotFound("document not found")
    rows = (
        await session.execute(
            select(OcrRun)
            .where(OcrRun.document_id == d.id)
            .order_by(OcrRun.created_at.desc(), OcrRun.id.desc())
        )
    ).scalars()
    return [_ocr_view(r, d.document_number) for r in rows]


# --------------------------------------------------------------------------- multi-document scans


@dataclass(frozen=True, slots=True)
class PartView:
    first: int
    last: int
    title: str
    doc_type: str | None
    file_id: uuid.UUID | None
    file_reference: str | None
    note: str | None


@dataclass(frozen=True, slots=True)
class ScanView:
    id: uuid.UUID
    batch_id: uuid.UUID
    original_name: str | None
    sha256: str
    pages: int
    status: str
    parts: list[PartView]
    filed_documents: int | None


async def _file_refs(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    out = {}
    for i in ids:
        out[i] = (await api._file_view(session, await api._file(session, i))).reference
    return out


async def _scan_view(session: AsyncSession, sc: CaptureScan) -> ScanView:
    ids = {uuid.UUID(p["file_id"]) for p in sc.parts if p.get("file_id")}
    refs = await _file_refs(session, ids)
    parts = [
        PartView(
            p["first"],
            p["last"],
            p["title"],
            p.get("doc_type"),
            uuid.UUID(p["file_id"]) if p.get("file_id") else None,
            refs.get(uuid.UUID(p["file_id"])) if p.get("file_id") else None,
            p.get("note"),
        )
        for p in sc.parts
    ]
    return ScanView(
        sc.id, sc.batch_id, sc.original_name, sc.sha256, sc.pages, sc.status, parts,
        sc.filed_documents,
    )  # fmt: skip


async def _resolve_file(
    session: AsyncSession, institution_id: uuid.UUID, raw: str | None
) -> tuple[uuid.UUID | None, str | None]:
    """The paper file a sheet names, if it is this institution's."""
    if not raw:
        return None, None
    try:
        file_id = uuid.UUID(raw)
    except ValueError:
        return None, "the sheet names a paper file that is not on the register"
    f = (
        await session.execute(select(PaperFile).where(PaperFile.id == file_id))
    ).scalar_one_or_none()
    if f is None or f.institution_id != institution_id:
        return None, "the sheet names a paper file of another institution"
    return f.id, None


def _title(part: Part, name: str | None) -> str:
    label = part.doc_type.replace("_", " ").capitalize() if part.doc_type else "Scanned document"
    pages_ = f"page {part.first}" if part.first == part.last else f"pages {part.first}-{part.last}"
    return f"{label} ({name or 'scan'}, {pages_})"[:255]


async def submit_scan(
    session: AsyncSession,
    store: BlobStore,
    detector: Detector,
    batch_id: uuid.UUID,
    file: api.ContentIn,
    *,
    max_bytes: int = 50 * 1024 * 1024,
) -> ScanView:
    """Keep a multi-document scan and propose how it splits at its separator and cover sheets."""
    b = await api._batch(session, batch_id)
    api._operator(b)
    if b.status not in ("open", "rejected"):
        raise Conflict(f"batch {b.batch_number} is {b.status}; capture is finished")
    if file.mime not in MULTI_PAGE:
        raise ValidationFailed("a multi-document scan is a PDF or a TIFF")
    api._check_file(file, max_bytes)
    try:
        n = pages.page_count(file.content, file.mime)
        codes = detector.detect(file.content, file.mime)
    except pages.BadScan as exc:
        raise ValidationFailed(str(exc)) from exc
    found = split_pages(codes, b.batch_number)
    if not found:
        raise ValidationFailed("the scan holds only separator sheets")
    parts = []
    for p in found:
        file_id, problem = await _resolve_file(session, b.institution_id, p.file_id)
        parts.append(
            {
                "first": p.first,
                "last": p.last,
                "doc_type": p.doc_type,
                "file_id": str(file_id) if file_id else None,
                "title": _title(p, file.original_name),
                "note": "; ".join(x for x in (p.note, problem) if x) or None,
            }
        )
    sha = hashlib.sha256(file.content).hexdigest()
    key = f"{b.tenant_id}/scans/{b.id}/{sha[:32]}"
    exists = (
        await session.execute(select(CaptureScan.id).where(CaptureScan.blob_key == key))
    ).first()
    if exists:
        raise Conflict("this scan has already been sent")
    await store.put(key, file.content, content_type=file.mime, sha256=sha)
    sc = CaptureScan(
        tenant_id=b.tenant_id,
        scope_node_id=b.scope_node_id,
        batch_id=b.id,
        blob_key=key,
        sha256=sha,
        size_bytes=len(file.content),
        mime=file.mime,
        original_name=api._clean(file.original_name, 255, "the file name"),
        pages=n,
        parts=parts,
        status="review",
    )
    session.add(sc)
    await session.flush()
    return await _scan_view(session, sc)


async def _scan(session: AsyncSession, scan_id: uuid.UUID) -> CaptureScan:
    sc = (
        await session.execute(select(CaptureScan).where(CaptureScan.id == scan_id))
    ).scalar_one_or_none()
    if sc is None:
        raise NotFound("scan not found")
    return sc


async def batch_scans(session: AsyncSession, batch_id: uuid.UUID) -> list[ScanView]:
    b = await api._batch(session, batch_id)
    if api._actor() != b.operator_user_id and not await api._allowed(session, "records:admin"):
        await api._require(session, "document:index")
    rows = (
        await session.execute(
            select(CaptureScan).where(CaptureScan.batch_id == b.id).order_by(CaptureScan.id)
        )
    ).scalars()
    return [await _scan_view(session, sc) for sc in rows]


@dataclass(frozen=True, slots=True)
class PartIn:
    first: int
    last: int
    title: str
    doc_type: str | None = None
    file_id: uuid.UUID | None = None


async def correct_scan(session: AsyncSession, scan_id: uuid.UUID, parts: list[PartIn]) -> ScanView:
    """The operator's corrections: where each document starts and ends, its title, type and file.
    Pages left out (the separator sheets) are not kept as documents."""
    sc = await _scan(session, scan_id)
    b = await api._batch(session, sc.batch_id)
    api._operator(b)
    if sc.status != "review":
        raise Conflict("this scan has been filed")
    problems = check_parts(sc.pages, [Part(p.first, p.last, p.doc_type) for p in parts])
    out = []
    for n, p in enumerate(parts, start=1):
        title = api._clean(p.title, 255, "the title")
        if not title:
            problems.append(f"document {n}: give it a title")
        if p.file_id:
            f = (
                await session.execute(select(PaperFile).where(PaperFile.id == p.file_id))
            ).scalar_one_or_none()
            if f is None or f.institution_id != b.institution_id:
                problems.append(f"document {n}: the paper file is not this institution's")
        out.append(
            {
                "first": p.first,
                "last": p.last,
                "doc_type": p.doc_type,
                "file_id": str(p.file_id) if p.file_id else None,
                "title": title,
                "note": None,
            }
        )
    if problems:
        raise ValidationFailed("; ".join(problems))
    sc.parts = sorted(out, key=lambda x: x["first"])
    await session.flush()
    return await _scan_view(session, sc)


async def _next_folio(session: AsyncSession, file_id: uuid.UUID) -> int:
    top = (
        await session.execute(select(func.max(Document.folio)).where(Document.file_id == file_id))
    ).scalar_one()
    return int(top or 0) + 1


async def file_scan(
    session: AsyncSession,
    store: BlobStore,
    scan_id: uuid.UUID,
    *,
    max_bytes: int = 50 * 1024 * 1024,
    ocr_engine: str | None = None,
) -> list[api.DocumentView]:
    """Cut the scan as agreed and capture each part as a document in its paper file."""
    sc = await _scan(session, scan_id)
    b = await api._batch(session, sc.batch_id)
    api._operator(b)
    if sc.status != "review":
        raise Conflict("this scan has been filed")
    if b.status not in ("open", "rejected"):
        raise Conflict(f"batch {b.batch_number} is {b.status}; capture is finished")
    data = await store.get(sc.blob_key)
    if hashlib.sha256(data).hexdigest() != sc.sha256:
        raise Conflict("the stored scan does not match its checksum; send it again")
    inst = await api._institution(session, b.institution_id)
    pieces = pages.split(data, sc.mime, [(p["first"], p["last"]) for p in sc.parts])
    out = []
    for p, content in zip(sc.parts, pieces, strict=True):
        file_id = uuid.UUID(p["file_id"]) if p.get("file_id") else None
        doc = await api._register(
            session,
            store,
            inst,
            api.CaptureIn(
                title=p["title"],
                file=api.ContentIn(
                    content,
                    sc.mime,
                    f"{sc.original_name or 'scan'} p{p['first']}-{p['last']}",
                    page_count=p["last"] - p["first"] + 1,
                ),
                file_id=file_id,
                folio=await _next_folio(session, file_id) if file_id else None,
                doc_type=p.get("doc_type") or "other",
            ),
            batch=b,
            max_bytes=max_bytes,
            ocr_engine=ocr_engine,
        )
        out.append(api._doc_view(doc))
    sc.status, sc.filed_at, sc.filed_documents = "filed", utcnow(), len(out)
    await session.flush()
    return out


# --------------------------------------------------------------------------- sheets


@dataclass(frozen=True, slots=True)
class SheetIn:
    doc_type: str | None = None
    file_id: uuid.UUID | None = None
    copies: int = 1


async def separator_pdf(session: AsyncSession, batch_id: uuid.UUID, items: list[SheetIn]) -> bytes:
    """Separator sheets for a batch: one page each, by document type and paper file."""
    b = await api._batch(session, batch_id)
    if api._actor() != b.operator_user_id:
        await api._require(session, "records:admin")
    inst = await api._institution(session, b.institution_id)
    out = []
    for item in items or [SheetIn()]:
        if item.doc_type and item.doc_type not in DOC_TYPES:
            raise ValidationFailed(f"document type must be one of {', '.join(DOC_TYPES)}")
        if not 1 <= item.copies <= 200:
            raise ValidationFailed("print 1-200 copies of a sheet")
        ref = title = None
        if item.file_id:
            f = await api._file(session, item.file_id)
            if f.institution_id != inst.id:
                raise ValidationFailed("the paper file belongs to another institution")
            ref, title = (await api._file_view(session, f)).reference, f.title
        sheet = sheets.Separator(
            inst.name,
            b.batch_number,
            item.doc_type,
            item.doc_type.replace("_", " ").capitalize() if item.doc_type else None,
            str(item.file_id) if item.file_id else None,
            ref,
            title,
            demo=bool(b.description.lower().startswith("demonstration")),
        )
        out += [sheet] * item.copies
    if len(out) > 500:
        raise ValidationFailed("print at most 500 sheets at a time")
    return sheets.separator_sheets(out)


async def cover_pdf(session: AsyncSession, file_id: uuid.UUID) -> bytes:
    """The cover sheet of a paper file (the cover fields of ADR-027 §6 and its QR code)."""
    await api._require(session, "file:manage")
    f = await api._file(session, file_id)
    v = await api._file_view(session, f)
    disposal = PAPER_RULE_TEXT.get(v.paper_rule, v.paper_rule)
    return sheets.cover_sheet(
        sheets.Cover(
            str(f.id),
            v.reference,
            v.title,
            v.institution_name,
            f"{v.series_code} {v.series_title}",
            v.classification,
            v.opened_on.isoformat(),
            v.closed_on.isoformat() if v.closed_on else None,
            v.home_location,
            str(v.person_id) if v.person_id else None,
            disposal,
            v.keywords,
        )
    )
