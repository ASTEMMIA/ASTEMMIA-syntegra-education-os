"""Integration keys (ADR-068): read-only access for a school's other systems (a website, a
finance package, a BI tool such as Power BI).

* A school's head or administrator issues a key for one school, naming what it may read:
  learners, staff, attendance, results. Keys last at most a year and can be revoked at once.
* The key is shown once (``sk_<prefix>_<secret>``); only its SHA-256 is kept, and it is checked
  in constant time. The prefix identifies the key without revealing it.
* A key reads only its own school, only what its scopes allow, and never writes. Every use is
  counted and its time kept; requests are rate-limited per key by the router.
* Data comes as JSON rows or CSV (for spreadsheets and BI tools). Names and numbers only, no
  contact details or sensitive fields.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.assessment import api as assessment
from syntegra.attendance import api as attendance
from syntegra.core.clock import utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed
from syntegra.hr import api as hr
from syntegra.institutions import api as institutions
from syntegra.integrations.models import SCOPES, ApiKey
from syntegra.learners import api as lrn
from syntegra.platform.session import PLATFORM_BYPASS

MAX_KEYS = 20  # live keys per school
MAX_DAYS = 366
BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}


@dataclass(frozen=True, slots=True)
class KeyView:
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None
    uses: int
    live: bool


@dataclass(frozen=True, slots=True)
class NewKey:
    key: KeyView
    secret: str  # shown once


@dataclass(frozen=True, slots=True)
class KeyIn:
    name: str
    scopes: list[str]
    days: int = 365


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _view(k: ApiKey, now: datetime) -> KeyView:
    return KeyView(
        k.id,
        k.name,
        k.prefix,
        list(k.scopes),
        k.created_at,
        k.expires_at,
        k.revoked_at,
        k.last_used_at,
        k.uses,
        k.revoked_at is None and k.expires_at > now,
    )


async def keys(session: AsyncSession, institution_id: uuid.UUID) -> list[KeyView]:
    school = await institutions.get_institution(session, institution_id)
    now = utcnow()
    rows = (
        await session.execute(
            select(ApiKey).where(ApiKey.institution_id == school.id).order_by(ApiKey.created_at)
        )
    ).scalars()
    return [_view(k, now) for k in rows]


async def issue(session: AsyncSession, institution_id: uuid.UUID, data: KeyIn) -> NewKey:
    school = await institutions.get_institution(session, institution_id)
    name = " ".join(data.name.split())
    if not 3 <= len(name) <= 80:
        raise ValidationFailed("name the key after the system that uses it (3 to 80 characters)")
    scopes = sorted(set(data.scopes))
    if not scopes or set(scopes) - set(SCOPES):
        raise ValidationFailed(f"a key reads one or more of {', '.join(SCOPES)}")
    if not 1 <= data.days <= MAX_DAYS:
        raise ValidationFailed("a key lasts 1 to 366 days")
    now = utcnow()
    live = [k for k in await keys(session, school.id) if k.live]
    if len(live) >= MAX_KEYS:
        raise Conflict(f"a school has at most {MAX_KEYS} live keys; revoke one first")
    prefix = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    k = ApiKey(
        scope_node_id=school.scope_node_id,
        institution_id=school.id,
        name=name,
        prefix=prefix,
        secret_hash=_digest(secret),
        scopes=scopes,
        expires_at=now + timedelta(days=data.days),
        uses=0,
    )
    session.add(k)
    await session.flush()
    return NewKey(_view(k, now), f"sk_{prefix}_{secret}")


async def _key(session: AsyncSession, key_id: uuid.UUID) -> ApiKey:
    k = (await session.execute(select(ApiKey).where(ApiKey.id == key_id))).scalar_one_or_none()
    if k is None:
        raise NotFound("key not found")
    return k


async def key_school(session: AsyncSession, key_id: uuid.UUID) -> uuid.UUID:
    return (await _key(session, key_id)).institution_id


async def revoke(session: AsyncSession, key_id: uuid.UUID, by: uuid.UUID | None) -> KeyView:
    k = await _key(session, key_id)
    if k.revoked_at is None:
        k.revoked_at, k.revoked_by = utcnow(), by
        await session.flush()
    return _view(k, utcnow())


# --------------------------------------------------------------------------- using a key


@dataclass(frozen=True, slots=True)
class Caller:
    key_id: uuid.UUID
    prefix: str
    tenant_id: uuid.UUID
    scope_node_id: uuid.UUID
    institution_id: uuid.UUID
    scopes: frozenset[str]


async def authenticate(session: AsyncSession, presented: str | None) -> Caller:
    """The key's school and scopes, or Unauthenticated (one message for every failure)."""
    bad = Unauthenticated("the API key is missing, wrong, expired or revoked")
    if not presented or not presented.startswith("sk_") or presented.count("_") < 2:
        raise bad
    _, prefix, secret = presented.split("_", 2)
    k = (
        await session.execute(
            select(ApiKey).where(ApiKey.prefix == prefix).execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if k is None:
        hmac.compare_digest(_digest(secret), _digest("x"))  # the same work either way
        raise bad
    if not hmac.compare_digest(k.secret_hash, _digest(secret)):
        raise bad
    now = utcnow()
    if k.revoked_at is not None or k.expires_at <= now:
        raise bad
    return Caller(
        k.id, k.prefix, k.tenant_id, k.scope_node_id, k.institution_id, frozenset(k.scopes)
    )


async def record_use(session: AsyncSession, caller: Caller) -> None:
    k = await _key(session, caller.key_id)
    k.last_used_at = utcnow()
    k.uses = (k.uses or 0) + 1
    await session.flush()


def _need(caller: Caller, scope: str) -> None:
    if scope not in caller.scopes:
        raise Forbidden(f"this key cannot read {scope.split(':')[0]}")


async def learners(session: AsyncSession, caller: Caller) -> list[dict[str, Any]]:
    _need(caller, "learners:read")
    return [
        {
            "learner_number": r.learner_number,
            "admission_number": r.admission_number,
            "surname": r.surname,
            "first_name": r.first_name,
            "sex": r.sex,
            "date_of_birth": r.date_of_birth.isoformat() if r.date_of_birth else None,
            "year": r.year_code,
            "class": r.class_name,
            "demo": r.demo,
        }
        for r in await lrn.school_roll(session, caller.institution_id)
    ]


async def staff(session: AsyncSession, caller: Caller) -> list[dict[str, Any]]:
    _need(caller, "staff:read")
    out = []
    for v in await hr.nominal_roll(
        session, hr.RollFilter(institution_id=caller.institution_id), limit=5000
    ):
        post = v.current_post
        out.append(
            {
                "staff_number": v.staff_number,
                "surname": v.surname,
                "first_name": v.first_name,
                "sex": v.sex,
                "category": v.category,
                "position": post.position if post else None,
                "grade_level": post.grade_level if post else None,
                "registered_teacher": v.registered_teacher,
            }
        )
    return out


async def attendance_day(session: AsyncSession, caller: Caller, on: date) -> list[dict[str, Any]]:
    _need(caller, "attendance:read")
    roll = {r.learner_id: r for r in await lrn.school_roll(session, caller.institution_id)}
    out = []
    for m in await attendance.day_marks(session, caller.institution_id, on):
        r = roll.get(m.learner_id)
        out.append(
            {
                "date": on.isoformat(),
                "session": m.session,
                "learner_number": r.learner_number if r else None,
                "class": r.class_name if r else None,
                "status": m.status,
                "code": m.code,
                "minutes_late": m.minutes_late,
            }
        )
    return out


async def results(
    session: AsyncSession, caller: Caller, term_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Approved result sheets only: what the head has signed off."""
    _need(caller, "results:read")
    roll = {r.learner_id: r for r in await lrn.school_roll(session, caller.institution_id)}
    out = []
    for s in await assessment.sheets(session, caller.institution_id, term_id):
        if s.status != "approved":
            continue
        sheet = await assessment.get_sheet(session, s.offering_id, term_id)
        for line in sheet.lines:
            r = roll.get(line.learner_id)
            out.append(
                {
                    "term": sheet.term_name,
                    "subject": sheet.subject,
                    "class": sheet.class_name,
                    "learner_number": r.learner_number if r else None,
                    "total": line.total,
                    "grade": line.grade,
                    "position": line.position,
                }
            )
    return out
