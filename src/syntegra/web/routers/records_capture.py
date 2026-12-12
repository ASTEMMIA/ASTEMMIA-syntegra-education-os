"""Records, complete (ADR-053): multi-document scans and their split, separator and cover sheets,
the OCR queue, printing, share links and the disclosure log, digitisation billing, and
integrity incidents. ``/v1/shared/{token}`` is the one route an outside party opens without
signing in: the link itself is the credential, and every use is logged."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.core.context import use_context
from syntegra.core.errors import Conflict
from syntegra.records import api as rec
from syntegra.records import billing, disclosure, integrity, transfer
from syntegra.records import capture as cap
from syntegra.web.deps import UowDep, remember, replay
from syntegra.web.routers.common import dump, require_any
from syntegra.web.routers.records import (
    DocType,
    _max_bytes,
    _meta,
    _ocr,
    _read,
    _scan,
    _store,
    ocr_now,
)
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1", tags=["records"])
public = APIRouter(prefix="/v1/shared", tags=["records: shared links"])


def _pdf(content: bytes, name: str, inline: bool = False) -> Response:
    how = "inline" if inline else "attachment"
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{how}; filename="{name}"', "Cache-Control": "no-store"},
    )


# --------------------------------------------------------------------------- multi-document scans


class ScanMeta(Model):
    note: str | None = Field(default=None, max_length=255)


@router.post(
    "/batches/{batch_id}/scans",
    status_code=201,
    summary="Send a multi-document scan; it is split at its separator and cover sheets",
)
async def submit_scan(
    batch_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    file: UploadFile = File(...),  # noqa: B008
    metadata: str = Form("{}"),
) -> JSONResponse:
    _meta(ScanMeta, metadata)
    content, mime = await _read(request, file)
    key, digest, replayed = await replay(
        uow, request, {"b": str(batch_id), "sha": hashlib.sha256(content).hexdigest()}
    )
    if replayed:
        return replayed
    await uow.require("document:capture")
    await _scan(request, content, file.filename)
    sc = await cap.submit_scan(
        uow.session,
        _store(request),
        request.app.state.detector,
        batch_id,
        rec.ContentIn(content, mime, file.filename),
        max_bytes=_max_bytes(request),
    )
    return remember(uow, key, digest, 201, dump(sc))


@router.get("/batches/{batch_id}/scans", summary="A batch's multi-document scans")
async def batch_scans(batch_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "document:capture", "document:index", "records:admin")
    return JSONResponse({"items": dump(await cap.batch_scans(uow.session, batch_id))})


class PartBody(Model):
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    title: str = Field(min_length=2, max_length=255)
    doc_type: DocType | None = None
    file_id: uuid.UUID | None = None


class PartsBody(Model):
    parts: list[PartBody] = Field(min_length=1, max_length=500)


@router.post("/scans/{scan_id}/parts", summary="Correct how a scan is split into documents")
async def correct_scan(
    scan_id: uuid.UUID, body: PartsBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"s": str(scan_id)} | body.model_dump(mode="json")
    )
    if replayed:
        return replayed
    await uow.require("document:capture")
    parts = [cap.PartIn(**p.model_dump()) for p in body.parts]
    return remember(
        uow, key, digest, 200, dump(await cap.correct_scan(uow.session, scan_id, parts))
    )


@router.post("/scans/{scan_id}/file", summary="File a checked scan: each part becomes a document")
async def file_scan(scan_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"s": str(scan_id), "a": "file"})
    if replayed:
        return replayed
    await uow.require("document:capture")
    docs = await cap.file_scan(
        uow.session,
        _store(request),
        scan_id,
        max_bytes=_max_bytes(request),
        ocr_engine=_ocr(request),
    )
    await ocr_now(request, uow, [d.id for d in docs])
    return remember(uow, key, digest, 200, {"items": dump(docs)})


# --------------------------------------------------------------------------- sheets


@router.get(
    "/batches/{batch_id}/separator-sheets.pdf",
    summary="Printable separator sheets for a batch",
    response_class=Response,
)
async def separator_sheets(
    batch_id: uuid.UUID,
    uow: UowDep,
    doc_type: list[DocType] = Query(default=[]),  # noqa: B008
    file_id: uuid.UUID | None = None,
    copies: int = 1,
) -> Response:
    await require_any(uow, "records:admin", "document:capture")
    items = [cap.SheetIn(t, file_id, copies) for t in doc_type] or [
        cap.SheetIn(None, file_id, copies)
    ]
    pdf = await cap.separator_pdf(uow.session, batch_id, items)
    return _pdf(pdf, "separator-sheets.pdf")


@router.get(
    "/files/{file_id}/cover-sheet.pdf",
    summary="A paper file's printable cover sheet",
    response_class=Response,
)
async def cover_sheet(file_id: uuid.UUID, uow: UowDep) -> Response:
    return _pdf(await cap.cover_pdf(uow.session, file_id), "file-cover.pdf")


# --------------------------------------------------------------------------- OCR


async def _fresh(uow: UowDep, run: cap.OcrView) -> cap.OcrView:
    """The run as it stands after being read in the same request (dev)."""
    runs = await cap.document_ocr(uow.session, run.document_id)
    return next(r for r in runs if r.id == run.id)


@router.get("/ocr-runs", summary="The OCR queue (records officer)")
async def ocr_queue(
    uow: UowDep,
    status: Literal["queued", "running", "done", "failed"] | None = None,
) -> JSONResponse:
    return JSONResponse({"items": dump(await cap.ocr_queue(uow.session, status=status))})


@router.post("/ocr-runs/{run_id}/retry", summary="Try a failed OCR run again")
async def retry_ocr(run_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"r": str(run_id), "a": "retry"})
    if replayed:
        return replayed
    run = await cap.retry_ocr(uow.session, run_id)
    await ocr_now(request, uow, [run.document_id])
    return remember(uow, key, digest, 200, dump(await _fresh(uow, run)))


@router.get("/documents/{document_id}/ocr", summary="A document's OCR runs")
async def document_ocr(document_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "document:index", "records:admin", "records:oversight")
    return JSONResponse({"items": dump(await cap.document_ocr(uow.session, document_id))})


@router.post("/documents/{document_id}/ocr", status_code=201, summary="Read a document again")
async def reocr(document_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"d": str(document_id), "a": "ocr"})
    if replayed:
        return replayed
    await require_any(uow, "document:index", "records:admin")
    engine = _ocr(request)
    if engine is None:
        raise Conflict("OCR is switched off on this platform")
    run = await cap.reocr(uow.session, document_id, engine)
    await ocr_now(request, uow, [document_id])
    return remember(uow, key, digest, 201, dump(await _fresh(uow, run)))


# --------------------------------------------------------------------------- print and share


@router.get(
    "/documents/{document_id}/print",
    summary="A printable copy (logged; watermarked if Confidential or higher; QR to the record)",
    response_class=Response,
)
async def print_copy(
    document_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    version: int | None = None,
    purpose: str | None = None,
) -> Response:
    d, _ = await disclosure.rendition(
        uow.session,
        _store(request),
        document_id,
        base_url=request.app.state.settings.public_base_url,
        version=version,
        purpose=purpose,
        printing=True,
    )
    return _pdf(d.content, d.filename, inline=True)


class ShareBody(Model):
    recipient: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=3, max_length=255)
    days: int = Field(ge=1, le=30)


@router.post(
    "/documents/{document_id}/shares",
    status_code=201,
    summary="Share a document with an outside party by a time-limited link",
)
async def create_share(
    document_id: uuid.UUID, body: ShareBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"d": str(document_id)} | body.model_dump())
    if replayed:
        return replayed
    settings = request.app.state.settings
    made = await disclosure.create_share(
        uow.session,
        document_id,
        recipient=body.recipient,
        reason=body.reason,
        days=body.days,
        base_url=settings.public_base_url,
        max_days=settings.share_link_max_days,
    )
    return remember(uow, key, digest, 201, dump(made))


@router.get("/documents/{document_id}/shares", summary="Share links and the disclosure log")
async def list_shares(document_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    await require_any(uow, "document:share", "records:oversight", "audit:view")
    links, log = await disclosure.shares(uow.session, document_id)
    return JSONResponse({"items": dump(links), "disclosures": dump(log)})


@router.post("/shares/{share_id}/revoke", summary="Revoke a share link")
async def revoke_share(share_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"s": str(share_id), "a": "revoke"})
    if replayed:
        return replayed
    return remember(
        uow, key, digest, 200, dump(await disclosure.revoke_share(uow.session, share_id))
    )


@public.get(
    "/{token}",
    summary="Open a shared document (outside parties; no sign-in, logged as a disclosure)",
    response_class=Response,
)
async def open_shared(token: str, request: Request) -> Response:
    async with request.app.state.sessionmaker() as session, session.begin():
        ctx = await disclosure.shared_context(session, token)
        with use_context(ctx):
            d = await disclosure.open_shared(session, _store(request), token)
    return Response(
        d.content,
        media_type=d.mime,
        headers={
            "Content-Disposition": f'inline; filename="{d.filename}"',
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex",
        },
    )


# --------------------------------------------------------------------------- billing


class ContractBody(Model):
    contract_reference: str = Field(min_length=3, max_length=60)
    contractor_name: str = Field(min_length=2, max_length=200)
    rate_per_page: int = Field(ge=0, le=10_000_000)  # kobo
    rate_per_document: int = Field(ge=0, le=100_000_000)
    starts_on: date
    ends_on: date | None = None


@router.get("/digitisation-contracts", summary="Scanning contracts and what they have billed")
async def list_contracts(uow: UowDep) -> JSONResponse:
    await require_any(uow, "records:admin", "records:oversight")
    return JSONResponse({"items": dump(await billing.contracts(uow.session))})


@router.post("/digitisation-contracts", status_code=201, summary="Register a scanning contract")
async def create_contract(body: ContractBody, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, body.model_dump(mode="json"))
    if replayed:
        return replayed
    c = await billing.create_contract(uow.session, billing.ContractIn(**body.model_dump()))
    return remember(uow, key, digest, 201, dump(c))


@router.post("/digitisation-contracts/{contract_id}/close", summary="Close a scanning contract")
async def close_contract(contract_id: uuid.UUID, request: Request, uow: UowDep) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"c": str(contract_id), "a": "close"})
    if replayed:
        return replayed
    return remember(
        uow, key, digest, 200, dump(await billing.close_contract(uow.session, contract_id))
    )


@router.get("/billing-statements", summary="Digitisation billing statements")
async def list_statements(
    uow: UowDep,
    contract_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    status: Literal["draft", "approved", "rejected"] | None = None,
) -> JSONResponse:
    await require_any(uow, "records:admin", "records:oversight")
    items = await billing.statements(
        uow.session, contract_id=contract_id, batch_id=batch_id, status=status
    )
    return JSONResponse({"items": dump(items)})


class DecisionBody(Model):
    approve: bool
    note: str | None = Field(default=None, max_length=255)


@router.post("/billing-statements/{statement_id}/decision", summary="Approve or reject")
async def decide_statement(
    statement_id: uuid.UUID, body: DecisionBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"s": str(statement_id)} | body.model_dump())
    if replayed:
        return replayed
    st = await billing.decide(uow.session, statement_id, approve=body.approve, note=body.note)
    return remember(uow, key, digest, 200, dump(st))


# --------------------------------------------------------------------------- integrity


@router.get("/integrity-incidents", summary="Stored files that failed their checksum")
async def list_incidents(
    uow: UowDep, status: Literal["open", "resolved"] | None = None
) -> JSONResponse:
    items, sweep = await integrity.incidents(uow.session, status=status)
    return JSONResponse({"items": dump(items), "sweep": dump(sweep)})


class ResolveBody(Model):
    note: str = Field(min_length=3, max_length=255)


@router.post("/integrity-incidents/{incident_id}/resolve", summary="Resolve an incident")
async def resolve_incident(
    incident_id: uuid.UUID, body: ResolveBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"i": str(incident_id)} | body.model_dump())
    if replayed:
        return replayed
    i = await integrity.resolve(uow.session, incident_id, body.note)
    return remember(uow, key, digest, 200, dump(i))


# --------------------------------------------------------------------------- State Archives


@router.get(
    "/institutions/{institution_id}/archive-transfers/due",
    summary="Digitised paper files due to go to the State Archives",
)
async def transfers_due(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return JSONResponse({"items": dump(await transfer.due(uow.session, institution_id))})


class ConsignmentFile(Model):
    file_id: uuid.UUID
    box: str = Field(min_length=1, max_length=20)


class ConsignmentBody(Model):
    files: list[ConsignmentFile] = Field(min_length=1, max_length=2000)
    note: str | None = Field(default=None, max_length=255)


@router.post(
    "/institutions/{institution_id}/archive-transfers",
    status_code=201,
    summary="Prepare a consignment of digitised paper files for the State Archives",
)
async def prepare_transfer(
    institution_id: uuid.UUID, body: ConsignmentBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"i": str(institution_id)} | body.model_dump(mode="json")
    )
    if replayed:
        return replayed
    t = await transfer.prepare(
        uow.session,
        institution_id,
        [(f.file_id, f.box) for f in body.files],
        note=body.note,
    )
    return remember(uow, key, digest, 201, dump(t))


@router.get("/archive-transfers", summary="Consignments to the State Archives")
async def list_transfers(
    uow: UowDep,
    institution_id: uuid.UUID | None = None,
    status: Literal["draft", "approved", "handed_over", "received", "cancelled"] | None = None,
) -> JSONResponse:
    items = await transfer.consignments(uow.session, institution_id=institution_id, status=status)
    return JSONResponse({"items": dump(items)})


@router.get("/archive-transfers/{transfer_id}", summary="A consignment and its files")
async def get_transfer(transfer_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return JSONResponse(dump(await transfer.get(uow.session, transfer_id)))


@router.get(
    "/archive-transfers/{transfer_id}/list.csv",
    summary="The consignment list (CSV)",
    response_class=Response,
)
async def transfer_csv(transfer_id: uuid.UUID, uow: UowDep) -> Response:
    t = await transfer.get(uow.session, transfer_id)
    return Response(
        transfer.as_csv(t),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{t.consignment_number}.csv"'},
    )


@router.get(
    "/archive-transfers/{transfer_id}/list.pdf",
    summary="The consignment list to print and sign (PDF)",
    response_class=Response,
)
async def transfer_pdf(transfer_id: uuid.UUID, uow: UowDep) -> Response:
    t = await transfer.get(uow.session, transfer_id)
    return _pdf(transfer.as_pdf(t), f"{t.consignment_number}.pdf")


class HandOverBody(Model):
    reference: str = Field(min_length=3, max_length=60)
    on: date


class ReceiveBody(Model):
    note: str | None = Field(default=None, max_length=255)


@router.post("/archive-transfers/{transfer_id}/hand-over", summary="Record the hand-over")
async def hand_over(
    transfer_id: uuid.UUID, body: HandOverBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(
        uow, request, {"t": str(transfer_id)} | body.model_dump(mode="json")
    )
    if replayed:
        return replayed
    t = await transfer.hand_over(uow.session, transfer_id, reference=body.reference, on=body.on)
    return remember(uow, key, digest, 200, dump(t))


@router.post(
    "/archive-transfers/{transfer_id}/receive",
    summary="Receive a consignment (State Archives): custody of its files moves to them",
)
async def receive(
    transfer_id: uuid.UUID, body: ReceiveBody, request: Request, uow: UowDep
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"t": str(transfer_id)} | body.model_dump())
    if replayed:
        return replayed
    t = await transfer.receive(uow.session, transfer_id, note=body.note)
    return remember(uow, key, digest, 200, dump(t))


@router.post(
    "/archive-transfers/{transfer_id}/{step}",
    summary="Approve (a second person) or cancel a consignment",
)
async def transfer_step(
    transfer_id: uuid.UUID,
    step: Literal["approve", "cancel"],
    request: Request,
    uow: UowDep,
) -> JSONResponse:
    key, digest, replayed = await replay(uow, request, {"t": str(transfer_id), "s": step})
    if replayed:
        return replayed
    fn = transfer.approve if step == "approve" else transfer.cancel
    return remember(uow, key, digest, 200, dump(await fn(uow.session, transfer_id)))
