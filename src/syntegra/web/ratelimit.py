"""Per-client rate limits for public endpoints (ADR-054).

An in-process sliding window keyed by bucket and client address (and, where a form names one,
a hash of the email). It slows guessing and form flooding on each API instance; the WAF in front
of the service (ADR-014) remains the limit across instances. Per-account limits that must hold
everywhere (sign-in codes per hour, verification emails per application) live in the database.
"""

from __future__ import annotations

import hashlib
import time
from collections import deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from syntegra.core.errors import TooManyRequests
from syntegra.platform.media import MAX_VIDEO_BYTES

MAX_KEYS = 50_000  # memory bound: the oldest keys are forgotten first


class RateLimiter:
    def __init__(self, clock: object = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def hit(self, bucket: str, key: str, *, limit: int, window: float) -> None:
        now: float = self._clock()  # type: ignore[operator]
        q = self._hits.get((bucket, key))
        if q is None:
            if len(self._hits) >= MAX_KEYS:
                self._hits.pop(next(iter(self._hits)))
            q = self._hits[(bucket, key)] = deque()
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) >= limit:
            raise TooManyRequests(
                "too many attempts", next_action="Wait a few minutes, then try again."
            )
        q.append(now)


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


def limit(request: Request, bucket: str, *, per_minute: int, email: str | None = None) -> None:
    """Refuse once the caller has used up the bucket for the last minute. With an email, the
    caller's own allowance for that address is counted too: never a bucket per address alone,
    which anyone could fill to lock its owner out."""
    limiter: RateLimiter = request.app.state.rate_limiter
    who = client_key(request)
    limiter.hit(bucket, who, limit=per_minute, window=60)
    if email:
        key = f"{who}|{email_key(email)}"
        limiter.hit(bucket + ":email", key, limit=max(per_minute // 2, 3), window=60)


# Uploads: the multipart body is parsed before an endpoint can check the file, so the declared
# size is checked first and anything without one is refused (ADR-054, ADR-055).
UPLOAD_PREFIX = "/v1/provider/applications/"
MAX_UPLOAD_BODY = 10 * 1024 * 1024 + 64 * 1024  # one 10 MB file and the form around it
MAX_VIDEO_BODY = MAX_VIDEO_BYTES + 64 * 1024  # one video and its name, time and description
LIMITS: tuple[tuple[str, str, int], ...] = (
    (UPLOAD_PREFIX, "/documents", MAX_UPLOAD_BODY),
    ("/v1/invoices/", "/deposits", 5 * 1024 * 1024 + 64 * 1024),  # a 5 MB proof
    # Videos (ADR-056): every route that takes one.
    ("/v1/inspections/", "/videos", MAX_VIDEO_BODY),
    ("/v1/infrastructure/sites/", "/repairs", MAX_VIDEO_BODY),
    ("/v1/infrastructure/repairs/", "/videos", MAX_VIDEO_BODY),
    ("/v1/infrastructure/repairs/", "/complete", MAX_VIDEO_BODY),
    # Certificate reissue (ADR-058): an affidavit and a police report, 5 MB each.
    ("/v1/public/certificate-reissue", "/certificate-reissue", 10 * 1024 * 1024 + 64 * 1024),
    # Curriculum topics (ADR-059): one CSV of at most 2 MB.
    ("/v1/curricula/", "/topic-loads", 2 * 1024 * 1024 + 64 * 1024),
)


def upload_limit(method: str, path: str) -> int | None:
    if method != "POST":
        return None
    for prefix, suffix, most in LIMITS:
        if path.startswith(prefix) and path.endswith(suffix):
            return most
    return None


class UploadSizeLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        most = upload_limit(scope["method"], scope["path"]) if scope["type"] == "http" else None
        if most is not None:
            headers = dict(scope["headers"])
            length = headers.get(b"content-length")
            if length is None or not length.isdigit() or int(length) > most:
                response = JSONResponse(
                    {
                        "type": "https://errors.syntegra.education/payload-too-large",
                        "title": "The file is too large",
                        "status": 413,
                        "detail": "the file is too large",
                    },
                    status_code=413,
                    media_type="application/problem+json",
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
