"""Ranked search of the records repository in OpenSearch (ADR-053).

One index per tenant (``<prefix>-<tenant id>``) holds each document's metadata and OCR text.
Queries rank with BM25 and field boosts (document number, title, keywords, type, then the OCR
text), return a highlighted passage, and carry the caller's permission trimming as filters
**inside the query**: the classifications they may read and their scope (every document is
indexed with the ids of all the scopes above it). Totals and pages are therefore counted after
trimming, so nothing about a record the caller may not open leaks out.

Requests to Amazon OpenSearch Service are signed with SigV4 using the task role's credentials.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

import httpx

from syntegra.platform.settings import Settings

PRE, POST = "", ""  # highlight marks: private-use characters, never in a scan
BOOSTS = ["document_number^8", "title^4", "keywords^3", "names^3", "doc_type^2", "text"]

MAPPING: dict[str, Any] = {
    "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 1}},
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "document_number": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
            "title": {"type": "text"},
            "keywords": {"type": "text"},
            "names": {"type": "text"},
            "doc_type": {"type": "keyword"},
            "text": {"type": "text"},
            "classification": {"type": "keyword"},
            "status": {"type": "keyword"},
            "institution_id": {"type": "keyword"},
            "series_id": {"type": "keyword"},
            "file_id": {"type": "keyword"},
            "batch_id": {"type": "keyword"},
            "scopes": {"type": "keyword"},
            "links": {"type": "keyword"},
            "document_date": {"type": "date"},
        },
    },
}


class SearchUnavailable(Exception):
    """The search service cannot be reached; the caller falls back to the database."""


@dataclass(frozen=True, slots=True)
class IndexDoc:
    id: str
    document_number: str
    title: str
    doc_type: str
    classification: str
    status: str
    institution_id: str
    scopes: list[str]  # the document's scope and every scope above it
    text: str = ""
    keywords: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)  # "learner:<id>", "staff:<id>", …
    series_id: str | None = None
    file_id: str | None = None
    batch_id: str | None = None
    document_date: date | None = None

    def body(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            k: getattr(self, k) for k in MAPPING["mappings"]["properties"] if k != "document_date"
        }
        d["document_date"] = self.document_date.isoformat() if self.document_date else None
        return d


@dataclass(frozen=True, slots=True)
class IndexQuery:
    scope: str  # the caller's active scope: only documents at or beneath it
    levels: list[str]  # the classifications the caller may read there
    text: str | None = None
    filters: dict[str, str] = field(default_factory=dict)  # field -> exact value
    date_from: date | None = None
    date_to: date | None = None
    offset: int = 0
    size: int = 20


@dataclass(frozen=True, slots=True)
class Hit:
    id: str
    score: float | None
    highlight: str | None  # the passage, with matches between PRE and POST


@dataclass(frozen=True, slots=True)
class IndexPage:
    total: int
    hits: list[Hit]


class SearchIndex(Protocol):
    async def ensure(self, tenant: str) -> None: ...

    async def put(self, tenant: str, docs: list[IndexDoc]) -> None: ...

    async def query(self, tenant: str, q: IndexQuery) -> IndexPage: ...

    async def reset(self, tenant: str) -> None: ...


def query_body(q: IndexQuery) -> dict[str, Any]:
    flt: list[dict[str, Any]] = [
        {"terms": {"classification": q.levels}},
        {"term": {"scopes": q.scope}},
    ]
    flt += [{"term": {k: v}} for k, v in sorted(q.filters.items())]
    if q.date_from or q.date_to:
        rng = {"gte": q.date_from, "lte": q.date_to}
        flt.append({"range": {"document_date": {k: v.isoformat() for k, v in rng.items() if v}}})
    must: list[dict[str, Any]] = (
        [{"multi_match": {"query": q.text, "fields": BOOSTS, "operator": "and"}}]
        if q.text
        else [{"match_all": {}}]
    )
    tie = [
        {"document_date": {"order": "desc", "missing": "_last"}},
        {"document_number.raw": "desc"},
    ]
    return {
        "query": {"bool": {"must": must, "filter": flt}},
        "from": q.offset,
        "size": q.size,
        "track_total_hits": True,
        "sort": (["_score", *tie] if q.text else tie),
        "highlight": {
            "pre_tags": [PRE],
            "post_tags": [POST],
            "fields": {"text": {"fragment_size": 180, "number_of_fragments": 1}},
        },
    }


Signer = Callable[[str, str, bytes, dict[str, str]], dict[str, str]]


def sigv4_signer(region: str) -> Signer:
    """Signs each request with the AWS credential chain (the ECS task role in production)."""
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    session = boto3.Session()

    def sign(method: str, url: str, body: bytes, headers: dict[str, str]) -> dict[str, str]:
        creds = session.get_credentials()
        if creds is None:
            raise SearchUnavailable("no AWS credentials for OpenSearch")
        req = AWSRequest(method=method, url=url, data=body, headers=headers)
        SigV4Auth(creds.get_frozen_credentials(), "es", region).add_auth(req)
        return dict(req.headers.items())

    return sign


class OpenSearchIndex:
    def __init__(
        self,
        endpoint: str,
        prefix: str,
        signer: Signer | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base, self._prefix = endpoint.rstrip("/"), prefix
        self._sign = signer
        self._client = client or httpx.AsyncClient(timeout=10)

    def index_name(self, tenant: str) -> str:
        return f"{self._prefix}-{tenant}".lower()

    async def _call(
        self, method: str, path: str, body: Any = None, *, ndjson: bool = False, ok404: bool = False
    ) -> dict[str, Any]:
        url = f"{self._base}/{path}"
        data = b""
        headers = {"content-type": "application/x-ndjson" if ndjson else "application/json"}
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if self._sign:
            headers = self._sign(method, url, data, headers)
        try:
            r = await self._client.request(method, url, content=data or None, headers=headers)
        except httpx.HTTPError as exc:
            raise SearchUnavailable(f"opensearch: {exc!r}") from exc
        if r.status_code == 404 and ok404:
            return {}
        if r.status_code >= 400:
            raise SearchUnavailable(f"opensearch: {r.status_code} {r.text[:200]}")
        out: dict[str, Any] = r.json()
        return out

    async def ensure(self, tenant: str) -> None:
        name = self.index_name(tenant)
        if not await self._call("GET", name, ok404=True):
            await self._call("PUT", name, MAPPING)

    async def put(self, tenant: str, docs: list[IndexDoc]) -> None:
        if not docs:
            return
        name = self.index_name(tenant)
        lines = []
        for d in docs:
            lines.append(json.dumps({"index": {"_index": name, "_id": d.id}}))
            lines.append(json.dumps(d.body()))
        r = await self._call("POST", "_bulk", ("\n".join(lines) + "\n").encode(), ndjson=True)
        if r.get("errors"):
            first = next(i["index"] for i in r["items"] if i["index"].get("error"))
            raise SearchUnavailable(f"opensearch bulk: {first['error']}")

    async def query(self, tenant: str, q: IndexQuery) -> IndexPage:
        r = await self._call("POST", f"{self.index_name(tenant)}/_search", query_body(q))
        hits = [
            Hit(h["_id"], h.get("_score"), (h.get("highlight", {}).get("text") or [None])[0])
            for h in r["hits"]["hits"]
        ]
        return IndexPage(int(r["hits"]["total"]["value"]), hits)

    async def reset(self, tenant: str) -> None:
        name = self.index_name(tenant)
        await self._call("DELETE", name, ok404=True)
        await self._call("PUT", name, MAPPING)


def build_search_index(settings: Settings) -> SearchIndex | None:
    """OpenSearch when configured; None means search runs in the database."""
    if settings.search_backend == "sql":
        return None
    if not settings.opensearch_endpoint:
        raise RuntimeError("SYNTEGRA_OPENSEARCH_ENDPOINT is required for OpenSearch")
    region = settings.opensearch_region or settings.residency_region
    return OpenSearchIndex(
        settings.opensearch_endpoint, settings.opensearch_index_prefix, sigv4_signer(region)
    )
