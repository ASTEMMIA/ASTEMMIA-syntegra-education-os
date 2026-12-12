"""Paper originals to the Abia State Archives (State decision, 11 December 2026; ADR-053).

Once a paper file is digitised (every document in it verified), its next step is transfer to the
State Archives: schools neither keep the paper for good nor destroy it, and the Archives set its
retention under their own authority.

1. The records officer lists the digitised files due for transfer and **prepares a consignment**:
   the files, the box each is packed in, what was digitised from each (documents, pages, batches).
2. A **second person approves** it (four-eyes).
3. It is **handed over** with the transfer reference and date.
4. A **State Archives officer receives** it on the platform. Each file's custody moves to the
   State Archives with a custody event, and the file is marked transferred.

A legal hold keeps a file at the school until it is released. The consignment list can be
downloaded as CSV or PDF.
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.platform.sequence import next_value
from syntegra.records import api, sheets
from syntegra.records.models import (
    ArchiveTransfer,
    ArchiveTransferItem,
    DigitisationBatch,
    Document,
    FileMovement,
    PaperFile,
)

ARCHIVES_NAME = "Abia State Archives"
OPEN = ("draft", "approved", "handed_over")


@dataclass(frozen=True, slots=True)
class DueFile:
    file: api.FileView
    documents: int
    pages: int
    held: bool  # a legal hold keeps it at the school
    out: bool  # booked out: it must be back first


async def _counts(session: AsyncSession, file_id: uuid.UUID) -> tuple[int, int, list[str]]:
    n, pages = (
        await session.execute(
            select(
                func.count(), func.coalesce(func.sum(func.coalesce(Document.page_count, 1)), 0)
            ).where(Document.file_id == file_id)
        )
    ).one()
    batches = (
        await session.execute(
            select(DigitisationBatch.batch_number)
            .join(Document, Document.batch_id == DigitisationBatch.id)
            .where(Document.file_id == file_id)
            .distinct()
        )
    ).scalars()
    return int(n), int(pages or 0), sorted(batches)


def _in_consignment() -> object:
    return (
        select(ArchiveTransferItem.file_id)
        .join(ArchiveTransfer, ArchiveTransfer.id == ArchiveTransferItem.transfer_id)
        .where(ArchiveTransfer.status.in_(OPEN))
    )


async def due(session: AsyncSession, institution_id: uuid.UUID) -> list[DueFile]:
    """Digitised files still at the school and not yet in a consignment."""
    await api._require(session, "records:admin")
    await api._institution(session, institution_id)
    rows = (
        await session.execute(
            select(PaperFile)
            .where(
                PaperFile.institution_id == institution_id,
                PaperFile.digitised.is_(True),
                PaperFile.status.in_(("open", "closed")),
                PaperFile.id.not_in(_in_consignment()),  # type: ignore[arg-type]
            )
            .order_by(PaperFile.file_number, PaperFile.volume)
        )
    ).scalars()
    out = []
    for f in rows:
        n, pages, _ = await _counts(session, f.id)
        out.append(
            DueFile(await api._file_view(session, f), n, pages, f.legal_hold, api._is_out(f))
        )
    return out


@dataclass(frozen=True, slots=True)
class ItemView:
    file_id: uuid.UUID
    reference: str
    title: str
    box: str
    documents: int
    pages: int
    batches: list[str]


@dataclass(frozen=True, slots=True)
class TransferView:
    id: uuid.UUID
    consignment_number: str
    institution_id: uuid.UUID
    institution_name: str
    status: str
    boxes: int
    note: str | None
    prepared_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    transfer_reference: str | None
    handed_over_on: date | None
    received_by: uuid.UUID | None
    received_at: datetime | None
    receipt_note: str | None
    files: int
    documents: int
    pages: int
    items: list[ItemView]


async def _view(session: AsyncSession, t: ArchiveTransfer) -> TransferView:
    inst = await api._institution(session, t.institution_id)
    rows = (
        await session.execute(
            select(ArchiveTransferItem)
            .where(ArchiveTransferItem.transfer_id == t.id)
            .order_by(ArchiveTransferItem.box, ArchiveTransferItem.id)
        )
    ).scalars()
    items = []
    for i in rows:
        f = await api._file_view(session, await api._file(session, i.file_id))
        items.append(
            ItemView(i.file_id, f.reference, f.title, i.box, i.documents, i.pages, i.batches)
        )
    return TransferView(
        t.id,
        t.consignment_number,
        t.institution_id,
        inst.name,
        t.status,
        t.boxes,
        t.note,
        t.created_by,
        t.approved_by,
        t.approved_at,
        t.transfer_reference,
        t.handed_over_on,
        t.received_by,
        t.received_at,
        t.receipt_note,
        len(items),
        sum(i.documents for i in items),
        sum(i.pages for i in items),
        items,
    )


async def _transfer(session: AsyncSession, transfer_id: uuid.UUID) -> ArchiveTransfer:
    t = (
        await session.execute(select(ArchiveTransfer).where(ArchiveTransfer.id == transfer_id))
    ).scalar_one_or_none()
    if t is None:
        raise NotFound("consignment not found")
    return t


def _ready(f: PaperFile) -> str | None:
    """Why a file cannot go to the State Archives yet, or None."""
    if not f.digitised:
        return "is not digitised yet (every document verified)"
    if f.status not in ("open", "closed"):
        return f"is {f.status}"
    if f.legal_hold:
        return "is under a legal hold; release it first"
    if api._is_out(f):
        return "is booked out; it must be back in the registry"
    return None


async def prepare(
    session: AsyncSession,
    institution_id: uuid.UUID,
    files: list[tuple[uuid.UUID, str]],
    *,
    note: str | None = None,
) -> TransferView:
    """A consignment of digitised files (each with the box it is packed in)."""
    await api._require(session, "records:admin")
    inst = await api._institution(session, institution_id)
    if not files:
        raise ValidationFailed("choose the files to send")
    if len({f for f, _ in files}) != len(files):
        raise ValidationFailed("a file is listed twice")
    taken = set((await session.execute(_in_consignment())).scalars())  # type: ignore[call-overload]
    problems, rows = [], []
    for file_id, box in files:
        f = await api._file(session, file_id)
        label = (await api._file_view(session, f)).reference
        why = _ready(f)
        if f.institution_id != inst.id:
            why = "belongs to another institution"
        elif f.id in taken:
            why = "is already in another consignment"
        if not (box or "").strip() or len(box.strip()) > 20:
            why = why or "needs its box label (up to 20 characters)"
        if why:
            problems.append(f"{label} {why}")
        rows.append((f, box.strip()))
    if problems:
        raise ValidationFailed("; ".join(problems))
    seq = await next_value(session, current_context().tenant_id, f"rec.consignment.{today().year}")
    t = ArchiveTransfer(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        consignment_number=f"ATC-{today().year}-{seq:06d}",
        institution_id=inst.id,
        status="draft",
        boxes=len({b for _, b in rows}),
        note=api._clean(note, 255, "the note"),
    )
    session.add(t)
    await session.flush()
    for f, box in rows:
        n, pages, batches = await _counts(session, f.id)
        session.add(
            ArchiveTransferItem(
                tenant_id=t.tenant_id,
                scope_node_id=t.scope_node_id,
                transfer_id=t.id,
                file_id=f.id,
                box=box,
                documents=n,
                pages=pages,
                batches=batches,
            )
        )
    await session.flush()
    return await _view(session, t)


async def approve(session: AsyncSession, transfer_id: uuid.UUID) -> TransferView:
    """A second records officer approves the consignment (four-eyes)."""
    await api._require(session, "records:admin")
    t = await _transfer(session, transfer_id)
    if t.status != "draft":
        raise Conflict(f"consignment {t.consignment_number} is {t.status}")
    me = api._actor()
    if me is not None and me == t.created_by:
        raise Conflict("whoever prepared the consignment cannot approve it (four-eyes)")
    t.status, t.approved_by, t.approved_at = "approved", me, utcnow()
    await session.flush()
    return await _view(session, t)


async def cancel(session: AsyncSession, transfer_id: uuid.UUID) -> TransferView:
    """Withdraw a consignment before it is handed over: its files are due again."""
    await api._require(session, "records:admin")
    t = await _transfer(session, transfer_id)
    if t.status not in ("draft", "approved"):
        raise Conflict(f"consignment {t.consignment_number} is {t.status}")
    t.status = "cancelled"
    await session.flush()
    return await _view(session, t)


async def hand_over(
    session: AsyncSession, transfer_id: uuid.UUID, *, reference: str, on: date
) -> TransferView:
    await api._require(session, "records:admin")
    t = await _transfer(session, transfer_id)
    if t.status != "approved":
        raise Conflict(f"consignment {t.consignment_number} is {t.status}; approve it first")
    ref = api._clean(reference, 60, "the transfer reference")
    if not ref:
        raise ValidationFailed("give the transfer reference agreed with the State Archives")
    if on > today():
        raise ValidationFailed("the hand-over date is in the future")
    t.status, t.transfer_reference, t.handed_over_on = "handed_over", ref, on
    t.handed_over_by = api._actor()
    await session.flush()
    return await _view(session, t)


async def receive(
    session: AsyncSession, transfer_id: uuid.UUID, *, note: str | None = None
) -> TransferView:
    """A State Archives officer acknowledges receipt: custody of each file moves to them."""
    await api._require(session, api.ARCHIVES)
    t = await _transfer(session, transfer_id)
    if t.status != "handed_over":
        raise Conflict(f"consignment {t.consignment_number} is {t.status}, not handed over")
    items = (
        await session.execute(
            select(ArchiveTransferItem).where(ArchiveTransferItem.transfer_id == t.id)
        )
    ).scalars()
    now = utcnow()
    for i in list(items):
        f = await api._file(session, i.file_id)
        if f.legal_hold:
            raise Conflict(
                f"{(await api._file_view(session, f)).reference} was placed under a legal hold "
                "after hand-over; it goes back to the school until the hold is released"
            )
        f.status, f.holder_user_id, f.holder_name = "transferred", None, ARCHIVES_NAME
        f.out_since, f.due_back = now, None
        session.add(
            FileMovement(
                tenant_id=f.tenant_id,
                scope_node_id=f.scope_node_id,
                file_id=f.id,
                kind="to_archives",
                to_user_id=None,
                to_name=ARCHIVES_NAME,
                moved_at=now,
                note=f"{t.consignment_number} / {t.transfer_reference} / box {i.box}"[:255],
            )
        )
    t.status, t.received_by, t.received_at = "received", api._actor(), now
    t.receipt_note = api._clean(note, 255, "the note")
    await session.flush()
    return await _view(session, t)


async def consignments(
    session: AsyncSession, *, institution_id: uuid.UUID | None = None, status: str | None = None
) -> list[TransferView]:
    if not await api._allowed(session, api.ARCHIVES):
        await api._require(session, "records:admin")
    q = select(ArchiveTransfer)
    if institution_id:
        q = q.where(ArchiveTransfer.institution_id == institution_id)
    if status:
        q = q.where(ArchiveTransfer.status == status)
    rows = (await session.execute(q.order_by(ArchiveTransfer.consignment_number))).scalars()
    return [await _view(session, t) for t in rows]


async def get(session: AsyncSession, transfer_id: uuid.UUID) -> TransferView:
    if not await api._allowed(session, api.ARCHIVES):
        await api._require(session, "records:admin")
    return await _view(session, await _transfer(session, transfer_id))


HEAD = ["box", "file_reference", "title", "documents", "pages", "batches"]


def as_csv(t: TransferView) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEAD)
    for i in t.items:
        w.writerow([i.box, i.reference, i.title, i.documents, i.pages, " ".join(i.batches)])
    return buf.getvalue()


def as_pdf(t: TransferView) -> bytes:
    """The consignment list to print, sign at hand-over and keep with the boxes."""
    h = sheets.A4[1]
    pages: list[sheets.Page] = []
    lines = [
        (f"{i.box}", f"{i.reference}", i.title, f"{i.documents}", f"{i.pages}") for i in t.items
    ]
    per_page = 30
    for start in range(0, max(1, len(lines)), per_page):
        ops = [
            sheets.text(50, h - 60, "CONSIGNMENT TO THE ABIA STATE ARCHIVES", 15, True),
            sheets.text(50, h - 80, f"{t.consignment_number} - {t.institution_name}", 11),
            sheets.text(
                50,
                h - 96,
                f"{t.files} files, {t.boxes} boxes, {t.documents} documents, {t.pages} pages. "
                f"Status: {t.status.replace('_', ' ')}. Reference: {t.transfer_reference or '-'}",
                9,
            ),
        ]
        y = h - 130
        for x, label in ((50, "Box"), (100, "File reference"), (260, "Title"), (470, "Docs"),
                         (510, "Pages")):  # fmt: skip
            ops.append(sheets.text(x, y, label, 9, True))
        for box, ref, title, docs, pgs in lines[start : start + per_page]:
            y -= 18
            ops += [
                sheets.text(50, y, sheets.fit(box, 9, 45), 9),
                sheets.text(100, y, sheets.fit(ref, 9, 155), 9),
                sheets.text(260, y, sheets.fit(title, 9, 205), 9),
                sheets.text(470, y, docs, 9),
                sheets.text(510, y, pgs, 9),
            ]
        ops += [
            sheets.text(
                50, 90, "Handed over by (school): ______________________  Date: ________", 9
            ),
            sheets.text(
                50, 66, "Received by (State Archives): _________________  Date: ________", 9
            ),
        ]
        pages.append(sheets.Page(ops))
    return sheets.document(pages)
