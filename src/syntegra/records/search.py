"""Ranked search of the repository (ADR-053).

With OpenSearch configured, a search runs there: BM25 with field boosts, a highlighted passage,
and the caller's trimming (the classifications they may read, and their scope) as filters in the
query. The documents it names are then read back through the database, whose own tenant, scope
and classification rules apply again, so a stale index can never show more than the database
would. If OpenSearch cannot be reached, the search runs in the database (``api.ranked_sql``).

Every change search shows raises a document's ``search_revision``; the worker sends those
documents to the index (``push_due``). ``reindex`` rebuilds a tenant's index from the database.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.governance import api as governance
from syntegra.platform.search_index import (
    PRE,
    IndexDoc,
    IndexQuery,
    SearchIndex,
    SearchUnavailable,
)
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.records import api
from syntegra.records.domain import marked_segments, snippet
from syntegra.records.models import Document, DocumentLink

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}


async def index_doc(session: AsyncSession, d: Document) -> IndexDoc:
    links = (
        await session.execute(
            select(DocumentLink.kind, DocumentLink.target_id)
            .where(DocumentLink.document_id == d.id)
            .execution_options(**BYPASS)
        )
    ).all()
    return IndexDoc(
        id=str(d.id),
        document_number=d.document_number,
        title=d.title,
        doc_type=d.doc_type,
        classification=d.classification,
        status=d.status,
        institution_id=str(d.institution_id),
        scopes=sorted(str(s) for s in await governance.ancestor_ids(session, d.scope_node_id)),
        text=await api.version_text(session, d.id, d.current_version) or "",
        keywords=list(d.keywords or []),
        links=sorted({str(t) for _, t in links} | {f"{k}:{t}" for k, t in links}),
        series_id=str(d.series_id) if d.series_id else None,
        file_id=str(d.file_id) if d.file_id else None,
        batch_id=str(d.batch_id) if d.batch_id else None,
        document_date=d.document_date,
    )


def _index_query(q: api.SearchIn, levels: list[str]) -> IndexQuery:
    ctx = current_context()
    filters = {
        k: str(v)
        for k, v in {
            "institution_id": q.institution_id,
            "doc_type": q.doc_type,
            "series_id": q.series_id,
            "file_id": q.file_id,
            "batch_id": q.batch_id,
            "status": q.status,
        }.items()
        if v
    }
    if q.link_target:
        filters["links"] = f"{q.link_kind}:{q.link_target}" if q.link_kind else str(q.link_target)
    return IndexQuery(
        scope=str(ctx.scope_node_id),
        levels=levels,
        text=" ".join(api.terms_of(q.text)) or None,
        filters=filters,
        date_from=q.date_from,
        date_to=q.date_to,
        offset=max(0, q.offset),
        size=max(1, min(q.limit, api.MAX_SEARCH)),
    )


async def ranked(
    session: AsyncSession, q: api.SearchIn, index: SearchIndex | None
) -> api.SearchPage:
    """Search, ranked: in OpenSearch when there is one (and it answers), else in the database."""
    if index is None or (q.link_kind and not q.link_target):
        return await api.ranked_sql(session, q)
    levels = await api.levels_for(session, q)
    try:
        page = await index.query(str(current_context().tenant_id), _index_query(q, levels))
    except SearchUnavailable:
        return await api.ranked_sql(session, q)
    ids = [uuid.UUID(h.id) for h in page.hits]
    rows = (
        await session.execute(
            select(Document).where(Document.id.in_(ids), Document.classification.in_(levels))
        )
    ).scalars()
    docs = {d.id: d for d in rows}  # read back under the database's own trimming
    terms = api.terms_of(q.text)
    items = []
    for h in page.hits:
        d = docs.get(uuid.UUID(h.id))
        if d is None:
            continue  # gone from view since it was indexed
        if h.highlight and PRE in h.highlight:
            passage = marked_segments(h.highlight)
        else:
            passage = snippet(await api.version_text(session, d.id, d.current_version), terms)
        items.append(api.Found(api._doc_view(d), h.score, passage))
    return api.SearchPage(page.total, q.offset, q.limit, "opensearch", items)


async def push_due(
    sessionmaker: async_sessionmaker[AsyncSession], index: SearchIndex, *, batch: int = 200
) -> int:
    """Send changed documents to the index. Returns how many were sent."""
    async with sessionmaker() as session, session.begin():
        docs = (
            await session.execute(
                select(Document)
                .where(Document.search_revision > Document.indexed_revision)
                .order_by(Document.tenant_id, Document.id)
                .limit(batch)
                .execution_options(**BYPASS)
            )
        ).scalars()
        by_tenant: dict[uuid.UUID, list[Document]] = {}
        for d in docs:
            by_tenant.setdefault(d.tenant_id, []).append(d)
        sent = 0
        for tenant, group in by_tenant.items():
            root = await governance.tenant_root_scope(session, tenant)
            with use_context(RequestContext(tenant, root, None, system=True)):
                bodies = [await index_doc(session, d) for d in group]
            try:
                await index.ensure(str(tenant))
                await index.put(str(tenant), bodies)
            except SearchUnavailable:
                continue  # tried again on the next round
            for d in group:
                await session.execute(
                    update(Document)
                    .where(Document.id == d.id)
                    .values(indexed_revision=d.search_revision)
                    .execution_options(**BYPASS, synchronize_session=False)
                )
            sent += len(group)
    return sent


async def reindex(
    sessionmaker: async_sessionmaker[AsyncSession], index: SearchIndex, tenant_code: str
) -> int:
    """Rebuild a tenant's index from the database: empty it, then send every document."""
    async with sessionmaker() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code)
        if tenant is None:
            raise ValueError(f"no active tenant {tenant_code}")
        with use_context(RequestContext(tenant.id, tenant.root_scope_node_id, None, system=True)):
            await index.reset(str(tenant.id))
            await session.execute(
                update(Document)
                .where(Document.tenant_id == tenant.id)
                .values(indexed_revision=-1)
                .execution_options(**BYPASS, synchronize_session=False)
            )
    total = 0
    while sent := await push_due(sessionmaker, index):
        total += sent
    return total
