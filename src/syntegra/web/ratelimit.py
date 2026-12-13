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

from syntegra.core.errors import TooManyRequests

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
    """Refuse once the caller has used up the bucket for the last minute (and, with an email,
    once that address has, from wherever the requests come)."""
    limiter: RateLimiter = request.app.state.rate_limiter
    limiter.hit(bucket, client_key(request), limit=per_minute, window=60)
    if email:
        limiter.hit(bucket + ":email", email_key(email), limit=per_minute, window=60)
