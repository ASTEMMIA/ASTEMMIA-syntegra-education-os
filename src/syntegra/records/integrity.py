"""Integrity of stored files (ADR-027 §5; ADR-053).

Every version's SHA-256 is checked when it is read, and by a periodic sweep that works through
each tenant's versions a batch at a time, wrapping round when it reaches the end. A file that is
missing or no longer matches its checksum opens an **integrity incident** (once per version
while it is open) and raises an event for the operators; the records officer restores it from
the replica or backup and resolves the incident with a note.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import distinct, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.platform.blobstore import BlobMissing, BlobStore
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records import api, events
from syntegra.records.models import (
    Document,
    DocumentVersion,
    IntegrityIncident,
    IntegritySweep,
)

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}


async def _check(
    session: AsyncSession, store: BlobStore, v: DocumentVersion
) -> IntegrityIncident | None:
    try:
        data = await store.get(v.blob_key)
    except BlobMissing:
        kind, actual = "missing", None
    else:
        actual = hashlib.sha256(data).hexdigest()
        if actual == v.sha256:
            return None
        kind = "mismatch"
    already = (
        await session.execute(
            select(IntegrityIncident.id).where(
                IntegrityIncident.version_id == v.id, IntegrityIncident.status == "open"
            )
        )
    ).first()
    if already:
        return None
    inc = IntegrityIncident(
        tenant_id=v.tenant_id,
        scope_node_id=v.scope_node_id,
        version_id=v.id,
        document_id=v.document_id,
        kind=kind,
        expected_sha256=v.sha256,
        actual_sha256=actual,
        detected_at=utcnow(),
        status="open",
    )
    session.add(inc)
    await session.flush()
    api._emit(session, inc, "integrity_incident", events.INTEGRITY_INCIDENT, kind=kind)
    return inc


async def sweep(
    sessionmaker: async_sessionmaker[AsyncSession], store: BlobStore, *, batch: int = 200
) -> dict[str, int]:
    """Check the next ``batch`` stored versions of every tenant."""
    out = {"checked": 0, "incidents": 0}
    async with sessionmaker() as session, session.begin():
        tenants = (
            await session.execute(
                select(distinct(DocumentVersion.tenant_id)).execution_options(**BYPASS)
            )
        ).scalars()
        for tenant_id in list(tenants):
            root = await governance.tenant_root_scope(session, tenant_id)
            with use_context(RequestContext(tenant_id, root, None, system=True)):
                pos = (await session.execute(select(IntegritySweep))).scalar_one_or_none()
                if pos is None:
                    pos = IntegritySweep(tenant_id=tenant_id, scope_node_id=root)
                    session.add(pos)
                    await session.flush()
                q = select(DocumentVersion).order_by(DocumentVersion.id).limit(batch)
                if pos.after_version_id:
                    q = q.where(DocumentVersion.id > pos.after_version_id)
                versions = list((await session.execute(q)).scalars())
                for v in versions:
                    if await _check(session, store, v):
                        out["incidents"] += 1
                        pos.failures = (pos.failures or 0) + 1
                out["checked"] += len(versions)
                pos.checked = (pos.checked or 0) + len(versions)
                if len(versions) < batch:
                    pos.after_version_id, pos.passes = None, (pos.passes or 0) + 1
                else:
                    pos.after_version_id = versions[-1].id
                pos.last_run_at = utcnow()
                await session.flush()
    return out


@dataclass(frozen=True, slots=True)
class IncidentView:
    id: uuid.UUID
    document_id: uuid.UUID
    document_number: str
    version_id: uuid.UUID
    kind: str
    expected_sha256: str
    actual_sha256: str | None
    detected_at: datetime
    status: str
    resolved_by: uuid.UUID | None
    resolved_at: datetime | None
    resolution: str | None


async def _view(session: AsyncSession, i: IntegrityIncident) -> IncidentView:
    d = await api._document(session, i.document_id)
    return IncidentView(
        i.id,
        i.document_id,
        d.document_number,
        i.version_id,
        i.kind,
        i.expected_sha256,
        i.actual_sha256,
        i.detected_at,
        i.status,
        i.resolved_by,
        i.resolved_at,
        i.resolution,
    )


@dataclass(frozen=True, slots=True)
class SweepView:
    checked: int
    failures: int
    passes: int
    last_run_at: datetime | None


async def incidents(
    session: AsyncSession, *, status: str | None = None
) -> tuple[list[IncidentView], SweepView | None]:
    if not await api._allowed(session, "records:oversight"):
        await api._require(session, "records:admin")
    q = select(IntegrityIncident).join(Document, Document.id == IntegrityIncident.document_id)
    if status:
        q = q.where(IntegrityIncident.status == status)
    rows = (await session.execute(q.order_by(IntegrityIncident.detected_at.desc()))).scalars()
    pos = (
        await session.execute(
            select(IntegritySweep)
            .execution_options(**BYPASS)
            .where(IntegritySweep.tenant_id == current_context().tenant_id)
        )
    ).scalar_one_or_none()
    sweep_view = SweepView(pos.checked, pos.failures, pos.passes, pos.last_run_at) if pos else None
    return [await _view(session, i) for i in rows], sweep_view


async def resolve(session: AsyncSession, incident_id: uuid.UUID, note: str) -> IncidentView:
    await api._require(session, "records:admin")
    i = (
        await session.execute(select(IntegrityIncident).where(IntegrityIncident.id == incident_id))
    ).scalar_one_or_none()
    if i is None:
        raise NotFound("incident not found")
    if i.status != "open":
        raise Conflict("the incident is already resolved")
    why = api._clean(note, 255, "the note")
    if not why:
        raise ValidationFailed("say how it was put right (e.g. 'restored from the replica')")
    i.status, i.resolved_by, i.resolved_at, i.resolution = "resolved", api._actor(), utcnow(), why
    await session.flush()
    return await _view(session, i)
