"""The online application portal (ADR-065): families apply to a school's open intake from the web.

* **Intakes:** a school opens an intake (the session, the years, the dates, the fee, which
  optional sections the form has: medical, SEND, previous school, a second parent or guardian;
  which documents it asks for; the school's own questions) and interview or test slots.
* **Applicant accounts** by emailed code: one account per email address in the tenant; a code is
  kept only as a hash, lasts ten minutes and allows five tries; signing in gives an opaque token,
  kept only as a hash, for eight hours. The account reaches only its own applications.
* **Drafts** are saved and resumed. **Documents** (birth certificate, reports) are sniffed, capped
  at 10 MB, scanned and stored privately; a **passport photo** goes through the platform's photo
  rule (ADR-065, ``platform.photos``).
* **Submission** needs the child's and parent's details, the required sections and documents,
  the photo, consent to the school's use of the data, and the fee when the intake has one (paid
  through the school's own account, ADR-055). It becomes an ordinary ADR-029 application (the
  school's inbox, the dashboard, the funnel), acknowledged by email and text.
* **After submitting** the family sees the status, books an interview or test slot, and accepts
  or declines an offer. Withdrawing deletes the photo and documents (retention, ADR-065).

Every family-side call runs as the platform at the school's scope, after the account's own
ownership of the application has been checked: the school's applications are never reachable by
id from another account or another school.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import YEARS
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, NotFound, Unauthenticated, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.learners import api as lrn
from syntegra.learners import pipeline as pl
from syntegra.learners.models import (
    AdmissionApplication,
    AdmissionIntake,
    AdmissionInterview,
    ApplicantAccount,
    ApplicantCode,
    ApplicantDocument,
    ApplicantSession,
    IntakeSlot,
    OnlineApplication,
)
from syntegra.platform import photos
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.scanning import Scanner, ScannerUnavailable

CODE_MINUTES = 10
CODE_TRIES = 5
SESSION_HOURS = 8
MAX_DOC_BYTES = 10 * 1024 * 1024
MAX_DOCS = 12
MAX_DRAFT_BYTES = 20_000
SECTIONS = ("medical", "send", "previous_school", "second_guardian")
DOC_KINDS = ("birth_certificate", "report", "other")
DOC_TYPES = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}


def _h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _email(value: str) -> str:
    v = (value or "").strip().lower()
    if len(v) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValidationFailed("the email address is not valid")
    return v


def _system(tenant_id: uuid.UUID, scope_id: uuid.UUID) -> RequestContext:
    return RequestContext(tenant_id, scope_id, None, system=True, purpose="online-admission")


# --------------------------------------------------------------------------- intakes (staff)


@dataclass(frozen=True, slots=True)
class IntakeIn:
    session_id: uuid.UUID
    title: str
    year_codes: list[str]
    opens_on: date
    closes_on: date
    fee_minor: int = 0
    sections: dict[str, bool] = field(default_factory=dict)
    documents: list[str] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    welcome: str | None = None


@dataclass(frozen=True, slots=True)
class SlotView:
    id: uuid.UUID
    kind: str
    starts_at: datetime
    location: str
    capacity: int
    booked: int


@dataclass(frozen=True, slots=True)
class IntakeView:
    id: uuid.UUID
    institution_id: uuid.UUID
    school_name: str
    session_id: uuid.UUID
    title: str
    years: list[dict[str, str]]
    opens_on: date
    closes_on: date
    fee_minor: int
    status: str
    open_now: bool
    form: dict[str, Any]
    welcome: str | None
    slots: list[SlotView]
    applications: int


def _check_form(data: IntakeIn) -> dict[str, Any]:
    sections = {k: bool(data.sections.get(k)) for k in SECTIONS}
    docs = [d for d in data.documents if d in DOC_KINDS]
    if len(set(docs)) != len(data.documents):
        raise ValidationFailed(f"documents are among {', '.join(DOC_KINDS)}, each once")
    questions = []
    if len(data.questions) > 10:
        raise ValidationFailed("at most ten questions of the school's own")
    for i, q in enumerate(data.questions):
        label = " ".join(str(q.get("label") or "").split())[:200]
        if len(label) < 3:
            raise ValidationFailed("each question needs a label")
        questions.append({"key": f"q{i + 1}", "label": label, "required": bool(q.get("required"))})
    return {"sections": sections, "documents": docs, "questions": questions}


async def _slot_views(session: AsyncSession, intake: AdmissionIntake) -> list[SlotView]:
    out = []
    for s in (
        await session.execute(
            select(IntakeSlot)
            .where(IntakeSlot.intake_id == intake.id)
            .order_by(IntakeSlot.starts_at)
        )
    ).scalars():
        out.append(
            SlotView(s.id, s.kind, s.starts_at, s.location, s.capacity, await _booked(session, s))
        )
    return out


async def _booked(session: AsyncSession, s: IntakeSlot) -> int:
    intake = await session.get(AdmissionIntake, s.intake_id)
    assert intake is not None
    return int(
        await session.scalar(
            select(func.count())
            .select_from(AdmissionInterview)
            .where(
                AdmissionInterview.institution_id == intake.institution_id,
                AdmissionInterview.scheduled_at == s.starts_at,
                AdmissionInterview.location == s.location,
                AdmissionInterview.status.in_(("scheduled", "completed")),
            )
        )
        or 0
    )


async def _iview(session: AsyncSession, i: AdmissionIntake) -> IntakeView:
    inst = await academic.institution(session, i.institution_id)
    n = int(
        await session.scalar(
            select(func.count())
            .select_from(OnlineApplication)
            .where(OnlineApplication.intake_id == i.id, OnlineApplication.status == "submitted")
        )
        or 0
    )
    d = today()
    return IntakeView(
        i.id,
        i.institution_id,
        inst.name,
        i.session_id,
        i.title,
        [{"code": c, "name": YEARS[c].name} for c in i.year_codes if c in YEARS],
        i.opens_on,
        i.closes_on,
        i.fee_minor,
        i.status,
        i.status == "open" and i.opens_on <= d <= i.closes_on,
        i.form,
        i.welcome,
        await _slot_views(session, i),
        n,
    )


async def create_intake(
    session: AsyncSession, institution_id: uuid.UUID, data: IntakeIn
) -> IntakeView:
    inst = await academic.institution(session, institution_id)
    await academic.get_session(session, data.session_id)
    title = " ".join(data.title.split())[:150]
    if len(title) < 3:
        raise ValidationFailed("give the intake a title")
    levels = await academic.institution_levels(session, inst.id)
    codes = []
    for c in data.year_codes:
        y = YEARS.get(c.upper()) or YEARS.get(c)
        if y is None or y.level not in levels:
            raise ValidationFailed(f"{inst.name} does not admit into {c}")
        codes.append(y.code)
    if not codes:
        raise ValidationFailed("choose at least one year")
    if data.closes_on < data.opens_on:
        raise ValidationFailed("the intake closes after it opens")
    if not 0 <= data.fee_minor <= 10_000_000_00:
        raise ValidationFailed("the fee is not negative")
    i = AdmissionIntake(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        session_id=data.session_id,
        title=title,
        year_codes=sorted(set(codes), key=list(YEARS).index),
        opens_on=data.opens_on,
        closes_on=data.closes_on,
        fee_minor=data.fee_minor,
        status="draft",
        form=_check_form(data),
        welcome=" ".join((data.welcome or "").split())[:2000] or None,
    )
    session.add(i)
    await session.flush()
    return await _iview(session, i)


async def _intake(session: AsyncSession, intake_id: uuid.UUID) -> AdmissionIntake:
    i = await session.get(AdmissionIntake, intake_id)
    if i is None:
        raise NotFound("intake not found")
    await academic.institution(session, i.institution_id)
    return i


async def set_intake_status(session: AsyncSession, intake_id: uuid.UUID, status: str) -> IntakeView:
    i = await _intake(session, intake_id)
    if status not in ("open", "closed"):
        raise ValidationFailed("an intake is opened or closed")
    i.status = status
    await session.flush()
    return await _iview(session, i)


async def add_slot(
    session: AsyncSession,
    intake_id: uuid.UUID,
    *,
    kind: str,
    starts_at: datetime,
    location: str,
    capacity: int,
) -> IntakeView:
    i = await _intake(session, intake_id)
    if kind not in ("interview", "assessment"):
        raise ValidationFailed("a slot is for an interview or an assessment")
    loc = " ".join(location.split())[:200]
    if len(loc) < 2 or not 1 <= capacity <= 500:
        raise ValidationFailed("give the place and a capacity of 1-500")
    if starts_at < utcnow():
        raise ValidationFailed("the slot is in the future")
    session.add(
        IntakeSlot(
            tenant_id=i.tenant_id,
            scope_node_id=i.scope_node_id,
            intake_id=i.id,
            kind=kind,
            starts_at=starts_at,
            location=loc,
            capacity=capacity,
        )
    )
    await session.flush()
    return await _iview(session, i)


async def intakes(session: AsyncSession, institution_id: uuid.UUID) -> list[IntakeView]:
    inst = await academic.institution(session, institution_id)
    rows = (
        await session.execute(
            select(AdmissionIntake)
            .where(AdmissionIntake.institution_id == inst.id)
            .order_by(AdmissionIntake.opens_on.desc())
        )
    ).scalars()
    return [await _iview(session, i) for i in rows]


async def open_intakes(session: AsyncSession, institution_id: uuid.UUID) -> list[IntakeView]:
    """What the school's public admissions page lists (no family's details)."""
    return [i for i in await intakes(session, institution_id) if i.open_now]


# --------------------------------------------------------------------------- accounts


async def request_code(
    session: AsyncSession, tenant_id: uuid.UUID, root_scope: uuid.UUID, email: str
) -> None:
    """Email a sign-in code. The same answer whether or not the address has an account."""
    from syntegra.platform.email import queue_email

    addr = _email(email)
    with use_context(_system(tenant_id, root_scope)):
        acct = await session.scalar(
            select(ApplicantAccount).where(
                ApplicantAccount.tenant_id == tenant_id, ApplicantAccount.email == addr
            )
        )
        if acct is None:
            acct = ApplicantAccount(tenant_id=tenant_id, scope_node_id=root_scope, email=addr)
            session.add(acct)
            await session.flush()
        live = int(
            await session.scalar(
                select(func.count())
                .select_from(ApplicantCode)
                .where(
                    ApplicantCode.account_id == acct.id,
                    ApplicantCode.created_at >= utcnow() - timedelta(minutes=CODE_MINUTES),
                )
            )
            or 0
        )
        if live >= 3:
            return  # quietly: the rate limit on the route tells the caller to wait
        code = f"{secrets.randbelow(1_000_000):06d}"
        session.add(
            ApplicantCode(
                tenant_id=tenant_id,
                scope_node_id=root_scope,
                account_id=acct.id,
                code_hash=_h(f"{acct.id}:{code}"),
                expires_at=utcnow() + timedelta(minutes=CODE_MINUTES),
                attempts=0,
            )
        )
        queue_email(
            session,
            tenant_id=tenant_id,
            purpose="applicant-code",
            to=addr,
            subject="Your sign-in code",
            body=f"Your code to sign in and apply for a school place is {code}.\n\n"
            f"It works for {CODE_MINUTES} minutes. If you did not ask for it, ignore this email.",
        )
        await session.flush()


async def verify_code(
    session: AsyncSession, tenant_id: uuid.UUID, root_scope: uuid.UUID, email: str, code: str
) -> str:
    """A token for eight hours, or the same refusal for every wrong address, code or expiry."""
    addr = _email(email)
    refuse = ValidationFailed(
        "that code is not right or has expired", next_action="Ask for a new code."
    )
    with use_context(_system(tenant_id, root_scope)):
        acct = await session.scalar(
            select(ApplicantAccount).where(
                ApplicantAccount.tenant_id == tenant_id, ApplicantAccount.email == addr
            )
        )
        if acct is None:
            raise refuse
        row = await session.scalar(
            select(ApplicantCode)
            .where(
                ApplicantCode.account_id == acct.id,
                ApplicantCode.used_at.is_(None),
                ApplicantCode.expires_at >= utcnow(),
            )
            .order_by(ApplicantCode.created_at.desc())
            .limit(1)
        )
        if row is None or row.attempts >= CODE_TRIES:
            raise refuse
        clean = "".join(ch for ch in code if ch.isdigit())
        if not secrets.compare_digest(row.code_hash, _h(f"{acct.id}:{clean}")):
            row.attempts += 1
            await session.flush()
            raise refuse
        row.used_at = utcnow()
        token = secrets.token_urlsafe(32)
        session.add(
            ApplicantSession(
                tenant_id=tenant_id,
                scope_node_id=root_scope,
                account_id=acct.id,
                token_hash=_h(token),
                expires_at=utcnow() + timedelta(hours=SESSION_HOURS),
            )
        )
        acct.last_sign_in_at = utcnow()
        await session.flush()
        return token


async def account(
    session: AsyncSession, tenant_id: uuid.UUID, root_scope: uuid.UUID, token: str | None
) -> ApplicantAccount:
    if not token or len(token) > 100:
        raise Unauthenticated("sign in with the code we email you")
    with use_context(_system(tenant_id, root_scope)):
        s = await session.scalar(
            select(ApplicantSession).where(
                ApplicantSession.token_hash == _h(token),
                ApplicantSession.tenant_id == tenant_id,
                ApplicantSession.revoked_at.is_(None),
                ApplicantSession.expires_at >= utcnow(),
            )
        )
        if s is None:
            raise Unauthenticated("your sign-in has ended; sign in again")
        acct = await session.get(ApplicantAccount, s.account_id)
        if acct is None:
            raise Unauthenticated("sign in again")
        return acct


async def sign_out(
    session: AsyncSession, tenant_id: uuid.UUID, root_scope: uuid.UUID, token: str
) -> None:
    with use_context(_system(tenant_id, root_scope)):
        s = await session.scalar(
            select(ApplicantSession).where(ApplicantSession.token_hash == _h(token))
        )
        if s is not None:
            s.revoked_at = utcnow()
            await session.flush()


# --------------------------------------------------------------------------- the family's side


@dataclass(frozen=True, slots=True)
class DocView:
    id: uuid.UUID
    kind: str
    filename: str
    size: int
    scan_status: str


@dataclass(frozen=True, slots=True)
class MineView:
    id: uuid.UUID
    intake_id: uuid.UUID
    intake_title: str
    school_name: str
    status: str  # draft, withdrawn, or the application's own status
    reference: str | None
    draft: dict[str, Any]
    form: dict[str, Any]
    years: list[dict[str, str]]
    fee_minor: int
    fee_paid: bool
    documents: list[DocView]
    photo: photos.PhotoView_ | None
    offer_expires_on: date | None
    interviews: list[dict[str, Any]]
    slots: list[SlotView]
    missing: list[str]  # what still stops submission
    history: list[dict[str, Any]] = field(default_factory=list)


async def _owned(
    session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID
) -> tuple[OnlineApplication, AdmissionIntake]:
    """The account's own application, in the school's context; anything else is not found."""
    from syntegra.platform.session import PLATFORM_BYPASS

    oa = (
        await session.execute(
            select(OnlineApplication)
            .where(
                OnlineApplication.id == oa_id,
                OnlineApplication.account_id == acct.id,
                OnlineApplication.tenant_id == acct.tenant_id,
            )
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalar_one_or_none()
    if oa is None:
        raise NotFound("application not found")
    intake = (
        await session.execute(
            select(AdmissionIntake)
            .where(AdmissionIntake.id == oa.intake_id)
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalar_one()
    return oa, intake


def _missing(
    oa: OnlineApplication, intake: AdmissionIntake, docs: list[DocView], has_photo: bool
) -> list[str]:
    d = oa.draft or {}
    child = d.get("child") or {}
    g = d.get("guardian") or {}
    out = []
    if not (child.get("given_name") and child.get("family_name")):
        out.append("the child's names")
    if not child.get("date_of_birth") or child.get("sex") not in ("F", "M"):
        out.append("the child's date of birth and sex")
    if child.get("year_code") not in intake.year_codes:
        out.append("the year applied for")
    if not (g.get("name") and g.get("phone") and g.get("relationship")):
        out.append("the parent or guardian's name, phone and relationship")
    sections = (intake.form or {}).get("sections", {})
    if sections.get("previous_school") and not (d.get("previous_school") or {}).get("name"):
        out.append("the previous school (or 'none')")
    if sections.get("medical") and "medical" not in d:
        out.append("the medical section")
    if sections.get("send") and "send" not in d:
        out.append("the special educational needs section")
    for q in (intake.form or {}).get("questions", []):
        if q.get("required") and not str((d.get("answers") or {}).get(q["key"]) or "").strip():
            out.append(f"the answer to: {q['label']}")
    clean = {x.kind for x in docs if x.scan_status != "infected"}
    for k in (intake.form or {}).get("documents", []):
        if k not in clean:
            out.append(f"the {k.replace('_', ' ')}")
    if not has_photo:
        out.append("a recent passport photograph")
    if not d.get("consent"):
        out.append("your consent")
    if oa.fee_minor and oa.fee_paid_at is None:
        out.append("the application fee")
    return out


async def _docs(session: AsyncSession, oa_id: uuid.UUID) -> list[DocView]:
    rows = (
        await session.execute(
            select(ApplicantDocument).where(
                ApplicantDocument.online_application_id == oa_id,
                ApplicantDocument.deleted_at.is_(None),
            )
        )
    ).scalars()
    return [DocView(r.id, r.kind, r.filename, r.size, r.scan_status) for r in rows]


def _photo_subject(oa: OnlineApplication) -> uuid.UUID:
    return oa.application_id or oa.id


async def _mine_view(
    session: AsyncSession, oa: OnlineApplication, intake: AdmissionIntake
) -> MineView:
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        inst = await academic.institution(session, oa.institution_id)
        docs = await _docs(session, oa.id)
        photo = await photos.current(session, "application", _photo_subject(oa))
        app = (
            await session.get(AdmissionApplication, oa.application_id)
            if oa.application_id
            else None
        )
        if oa.fee_minor and oa.fee_paid_at is None and oa.payment_ref:
            from syntegra.billing import api as bil

            if await bil.confirmed_payment(session, oa.payment_ref):
                oa.fee_paid_at = utcnow()
                await session.flush()
        ivs = []
        if app is not None:
            for i in (
                await session.execute(
                    select(AdmissionInterview).where(AdmissionInterview.application_id == app.id)
                )
            ).scalars():
                ivs.append(
                    {
                        "kind": i.kind,
                        "scheduled_at": i.scheduled_at.isoformat(),
                        "location": i.location,
                        "status": i.status,
                    }
                )
        status = app.status if app is not None else oa.status
        slots = []
        if (
            app is not None
            and app.status in ("submitted", "under_review", "assessment")
            and not any(i["status"] == "scheduled" for i in ivs)
        ):
            slots = [
                s
                for s in await _slot_views(session, intake)
                if s.booked < s.capacity and s.starts_at > utcnow()
            ]
        return MineView(
            oa.id,
            intake.id,
            intake.title,
            inst.name,
            status,
            app.reference if app else None,
            oa.draft or {},
            intake.form or {},
            [{"code": c, "name": YEARS[c].name} for c in intake.year_codes if c in YEARS],
            oa.fee_minor,
            oa.fee_paid_at is not None,
            docs,
            photo,
            app.offer_expires_on if app else None,
            ivs,
            slots,
            [] if oa.status != "draft" else _missing(oa, intake, docs, photo is not None),
            [{"at": h["at"], "status": h["status"]} for h in (app.history if app else [])],
        )


async def start(session: AsyncSession, acct: ApplicantAccount, intake_id: uuid.UUID) -> MineView:
    from syntegra.platform.session import PLATFORM_BYPASS

    intake = (
        await session.execute(
            select(AdmissionIntake)
            .where(AdmissionIntake.id == intake_id, AdmissionIntake.tenant_id == acct.tenant_id)
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalar_one_or_none()
    if intake is None:
        raise NotFound("intake not found")
    d = today()
    if not (intake.status == "open" and intake.opens_on <= d <= intake.closes_on):
        raise Conflict("this intake is not taking applications")
    n = int(
        await session.scalar(
            select(func.count())
            .select_from(OnlineApplication)
            .where(OnlineApplication.account_id == acct.id, OnlineApplication.status == "draft")
            .execution_options(**{PLATFORM_BYPASS: True})
        )
        or 0
    )
    if n >= 6:
        raise Conflict("you have six applications in draft; finish or withdraw one first")
    oa = OnlineApplication(
        tenant_id=intake.tenant_id,
        scope_node_id=intake.scope_node_id,
        account_id=acct.id,
        intake_id=intake.id,
        institution_id=intake.institution_id,
        status="draft",
        draft={"guardian": {"email": acct.email}},
        fee_minor=intake.fee_minor,
    )
    with use_context(_system(intake.tenant_id, intake.scope_node_id)):
        session.add(oa)
        await session.flush()
    return await _mine_view(session, oa, intake)


def _clean_draft(raw: dict[str, Any], intake: AdmissionIntake) -> dict[str, Any]:
    """Keep only the form's own fields, as short text."""

    def txt(v: Any, n: int = 200) -> str | None:
        t = " ".join(str(v or "").split())[:n]
        return t or None

    out: dict[str, Any] = {}
    c = raw.get("child") or {}
    out["child"] = {
        "given_name": txt(c.get("given_name"), 100),
        "family_name": txt(c.get("family_name"), 100),
        "other_names": txt(c.get("other_names"), 150),
        "date_of_birth": txt(c.get("date_of_birth"), 10),
        "sex": c.get("sex") if c.get("sex") in ("F", "M") else None,
        "year_code": c.get("year_code") if c.get("year_code") in intake.year_codes else None,
    }
    g = raw.get("guardian") or {}
    out["guardian"] = {
        "name": txt(g.get("name")),
        "phone": txt(g.get("phone"), 20),
        "email": txt(g.get("email"), 254),
        "relationship": txt(g.get("relationship"), 14),
        "address": txt(g.get("address"), 300),
    }
    s = (intake.form or {}).get("sections", {})
    if s.get("second_guardian") and raw.get("guardian2"):
        g2 = raw["guardian2"]
        out["guardian2"] = {k: txt(g2.get(k)) for k in ("name", "phone", "relationship")}
    if s.get("previous_school") and raw.get("previous_school") is not None:
        p = raw["previous_school"]
        out["previous_school"] = {"name": txt(p.get("name")), "class": txt(p.get("class"), 40)}
    if s.get("medical") and raw.get("medical") is not None:
        m = raw["medical"]
        out["medical"] = {
            k: txt(m.get(k), 500) for k in ("conditions", "allergies", "medication", "doctor")
        }
    if s.get("send") and raw.get("send") is not None:
        n = raw["send"]
        out["send"] = {"needs": bool(n.get("needs")), "details": txt(n.get("details"), 1000)}
    keys = {q["key"] for q in (intake.form or {}).get("questions", [])}
    out["answers"] = {k: txt(v, 1000) for k, v in (raw.get("answers") or {}).items() if k in keys}
    out["consent"] = bool(raw.get("consent"))
    return out


async def save(
    session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID, raw: dict[str, Any]
) -> MineView:
    import json

    oa, intake = await _owned(session, acct, oa_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    if len(json.dumps(raw)) > MAX_DRAFT_BYTES:
        raise ValidationFailed("the form is too long")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        oa.draft = _clean_draft(raw, intake)
        if oa.draft["consent"] and oa.consent_at is None:
            oa.consent_at = utcnow()
        await session.flush()
    return await _mine_view(session, oa, intake)


async def upload_document(
    session: AsyncSession,
    acct: ApplicantAccount,
    blobs: BlobStore,
    scanner: Scanner,
    oa_id: uuid.UUID,
    *,
    kind: str,
    filename: str,
    data: bytes,
) -> MineView:
    oa, intake = await _owned(session, acct, oa_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    if kind not in DOC_KINDS:
        raise ValidationFailed(f"the document is one of {', '.join(DOC_KINDS)}")
    if len(data) > MAX_DOC_BYTES:
        raise ValidationFailed("a document is at most 10 MB")
    mime = next(
        (m for m, magics in DOC_TYPES.items() if any(data.startswith(x) for x in magics)), None
    )
    if mime is None:
        raise ValidationFailed("a document is a PDF, JPEG or PNG")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        if len(await _docs(session, oa.id)) >= MAX_DOCS:
            raise Conflict(f"at most {MAX_DOCS} documents")
        try:
            scan = "clean" if (await scanner.scan(data)).clean else "infected"
        except ScannerUnavailable:
            scan = "pending"
        if scan == "infected":
            raise ValidationFailed("the file contains malware and was refused")
        sha = hashlib.sha256(data).hexdigest()
        key = f"{oa.tenant_id}/applicant/{oa.id}/{uuid7()}"
        await blobs.put(key, data, content_type=mime, sha256=sha)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[:100].strip("._-") or kind
        session.add(
            ApplicantDocument(
                tenant_id=oa.tenant_id,
                scope_node_id=oa.scope_node_id,
                online_application_id=oa.id,
                kind=kind,
                filename=stem,
                mime=mime,
                size=len(data),
                sha256=sha,
                blob_key=key,
                scan_status=scan,
            )
        )
        await session.flush()
    return await _mine_view(session, oa, intake)


async def upload_photo(
    session: AsyncSession,
    acct: ApplicantAccount,
    blobs: BlobStore,
    scanner: Scanner,
    oa_id: uuid.UUID,
    data: bytes,
    taken_on: date | None,
) -> MineView:
    oa, intake = await _owned(session, acct, oa_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        await photos.store(
            session,
            blobs,
            scanner,
            subject_type="application",
            subject_id=oa.id,
            scope_node_id=oa.scope_node_id,
            data=data,
            taken_on=taken_on,
        )
    return await _mine_view(session, oa, intake)


async def start_payment(
    session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID
) -> tuple[OnlineApplication, str]:
    from syntegra.billing import api as bil

    oa, _intake = await _owned(session, acct, oa_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    if not oa.fee_minor:
        raise Conflict("this intake has no application fee")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        if oa.payment_ref and await bil.confirmed_payment(session, oa.payment_ref):
            raise Conflict("the fee is already paid")
        _p, ref = await bil.start_fee_payment(
            session, oa.scope_node_id, f"APPLY-{str(oa.id)[:8].upper()}", oa.fee_minor, "NGN"
        )
        oa.payment_ref = ref
        await session.flush()
    return oa, ref


async def submit(session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID) -> MineView:
    """Turn the finished draft into the school's application, and acknowledge it."""
    from syntegra.platform.email import queue_email
    from syntegra.platform.sms import queue_sms

    oa, intake = await _owned(session, acct, oa_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    view = await _mine_view(session, oa, intake)
    if not (intake.status == "open" and intake.opens_on <= today() <= intake.closes_on):
        raise Conflict("this intake has closed")
    if view.missing:
        raise ValidationFailed(
            "the application is not complete: " + "; ".join(view.missing),
            next_action="Fill in what is missing, then submit again.",
        )
    d = oa.draft
    c, g = d["child"], d["guardian"]
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        try:
            born = date.fromisoformat(c["date_of_birth"])
        except ValueError as exc:
            raise ValidationFailed("the date of birth is not a date") from exc
        app = await lrn.submit_application(
            session,
            oa.institution_id,
            lrn.ApplicationIn(
                session_id=intake.session_id,
                year_code=c["year_code"],
                given_name=c["given_name"],
                family_name=c["family_name"],
                other_names=c.get("other_names"),
                date_of_birth=born,
                sex=c["sex"],
                guardian_name=g["name"],
                guardian_phone=g["phone"],
                guardian_relationship=g["relationship"],
                guardian_email=g.get("email") or acct.email,
                previous_school=(d.get("previous_school") or {}).get("name"),
            ),
            channel="online",
        )
        oa.status, oa.application_id, oa.submitted_at = "submitted", app.id, utcnow()
        # The photo now belongs to the application the school reviews.
        from syntegra.platform.models import Photo

        for p in (
            await session.execute(
                select(Photo).where(Photo.subject_type == "application", Photo.subject_id == oa.id)
            )
        ).scalars():
            p.subject_id = app.id
        inst = await academic.institution(session, oa.institution_id)
        queue_email(
            session,
            tenant_id=oa.tenant_id,
            purpose="application-received",
            to=acct.email,
            subject=f"{inst.name}: application {app.reference} received",
            body=f"Thank you. {inst.name} has received the application for "
            f"{c['given_name']} {c['family_name']}, reference {app.reference}.\n\n"
            "Sign in again with your email address to see its progress, book an interview "
            "when one is offered, and answer an offer.",
            ref=str(oa.id),
        )
        queue_sms(
            session,
            tenant_id=oa.tenant_id,
            purpose="application-received",
            to=app.guardian_phone,
            text=f"{inst.name[:40]}: application {app.reference} received. We will be in touch.",
            ref=str(oa.id),
        )
        await session.flush()
    return await _mine_view(session, oa, intake)


async def mine(session: AsyncSession, acct: ApplicantAccount) -> list[MineView]:
    from syntegra.platform.session import PLATFORM_BYPASS

    rows = (
        await session.execute(
            select(OnlineApplication)
            .where(OnlineApplication.account_id == acct.id)
            .order_by(OnlineApplication.created_at.desc())
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalars()
    out = []
    for oa in rows:
        _, intake = await _owned(session, acct, oa.id)
        out.append(await _mine_view(session, oa, intake))
    return out


async def get_mine(session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID) -> MineView:
    oa, intake = await _owned(session, acct, oa_id)
    return await _mine_view(session, oa, intake)


async def book_slot(
    session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID, slot_id: uuid.UUID
) -> MineView:
    oa, intake = await _owned(session, acct, oa_id)
    view = await _mine_view(session, oa, intake)
    if not any(s.id == slot_id for s in view.slots):
        raise Conflict("that time is not available", next_action="Choose another time.")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        slot = await session.get(IntakeSlot, slot_id)
        assert slot is not None and oa.application_id is not None
        await pl.schedule_interview(
            session,
            oa.application_id,
            kind=slot.kind,
            scheduled_at=slot.starts_at,
            location=slot.location,
            interviewer_user_id=None,
        )
    return await _mine_view(session, oa, intake)


async def respond(
    session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID, accept: bool
) -> MineView:
    oa, intake = await _owned(session, acct, oa_id)
    if oa.application_id is None:
        raise Conflict("this application is not submitted")
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        await lrn.move_application(
            session,
            oa.application_id,
            "accept" if accept else "decline",
            note="by the family online",
        )
    return await _mine_view(session, oa, intake)


async def withdraw(session: AsyncSession, acct: ApplicantAccount, oa_id: uuid.UUID) -> MineView:
    """Withdraw: the draft, or the application while it is open. The photo and documents go."""
    oa, intake = await _owned(session, acct, oa_id)
    with use_context(_system(oa.tenant_id, oa.scope_node_id)):
        if oa.application_id is not None:
            app = await session.get(AdmissionApplication, oa.application_id)
            if app is not None and app.status in lrn.OPEN:
                await lrn.move_application(
                    session, app.id, "withdraw", note="withdrawn by the family online"
                )
            elif app is not None:
                raise Conflict(f"this application is {app.status}")
        oa.status = "withdrawn"
        await erase(session, oa)
    return await _mine_view(session, oa, intake)


async def erase(session: AsyncSession, oa: OnlineApplication) -> None:
    """Retention: a withdrawn or rejected application's photo and documents are deleted."""
    await photos.erase(session, "application", oa.application_id or oa.id)
    for d in (
        await session.execute(
            select(ApplicantDocument).where(ApplicantDocument.online_application_id == oa.id)
        )
    ).scalars():
        d.deleted_at = utcnow()
    await session.flush()


# --------------------------------------------------------------------------- the school's side


@dataclass(frozen=True, slots=True)
class OnlineDetail:
    online_application_id: uuid.UUID
    intake_title: str
    draft: dict[str, Any]
    documents: list[DocView]
    fee_minor: int
    fee_paid: bool
    consent_at: datetime | None


async def for_application(session: AsyncSession, application_id: uuid.UUID) -> OnlineDetail | None:
    """The online form behind an application, for the school reviewing it."""
    app = await session.get(AdmissionApplication, application_id)
    if app is None:
        raise NotFound("application not found")
    await academic.institution(session, app.institution_id)
    oa = await session.scalar(
        select(OnlineApplication).where(OnlineApplication.application_id == app.id)
    )
    if oa is None:
        return None
    return await _online(session, oa)


async def record_office_fee(
    session: AsyncSession, oa_id: uuid.UUID, *, channel: str, bank_ref: str | None
) -> OnlineDetail:
    """The fee paid at the school's office (cash) or by bank transfer, recorded by the bursar or
    registrar with its receipt in billing; the family can then submit."""
    from syntegra.billing import api as bil

    oa = await session.get(OnlineApplication, oa_id)
    if oa is None:
        raise NotFound("application not found")
    await academic.institution(session, oa.institution_id)
    if oa.status != "draft":
        raise Conflict("this application is already submitted")
    if not oa.fee_minor:
        raise Conflict("this intake has no application fee")
    if oa.fee_paid_at is not None:
        raise Conflict("the fee is already paid")
    email = (await _emails(session, {oa.account_id})).get(oa.account_id)
    p = await bil.record_payment(
        session,
        oa.institution_id,
        bil.PaymentIn(
            channel=channel,
            amount_minor=oa.fee_minor,
            gateway_ref=bank_ref,
            reference=f"APPLY-{str(oa.id)[:8].upper()}",
            payer_contact=email,
        ),
    )
    oa.payment_ref, oa.fee_paid_at = p.gateway_ref, utcnow()
    await session.flush()
    return await _online(session, oa)


async def _online(session: AsyncSession, oa: OnlineApplication) -> OnlineDetail:
    intake = await session.get(AdmissionIntake, oa.intake_id)
    return OnlineDetail(
        oa.id,
        intake.title if intake else "",
        oa.draft or {},
        await _docs(session, oa.id),
        oa.fee_minor,
        oa.fee_paid_at is not None,
        oa.consent_at,
    )


async def _emails(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Applicant accounts belong to the State, not the school: read the addresses of the
    accounts behind the school's own applications by id, within the caller's tenant."""
    from syntegra.core.context import current_context
    from syntegra.platform.session import PLATFORM_BYPASS

    if not ids:
        return {}
    rows = await session.execute(
        select(ApplicantAccount.id, ApplicantAccount.email)
        .where(
            ApplicantAccount.id.in_(ids),
            ApplicantAccount.tenant_id == current_context().tenant_id,
        )
        .execution_options(**{PLATFORM_BYPASS: True})
    )
    return {i: e for i, e in rows.all()}


async def drafts_awaiting_fee(
    session: AsyncSession, institution_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Drafts with a fee still to pay, for the office to record a cash or transfer payment."""
    await academic.institution(session, institution_id)
    rows = list(
        (
            await session.execute(
                select(OnlineApplication)
                .where(
                    OnlineApplication.institution_id == institution_id,
                    OnlineApplication.status == "draft",
                    OnlineApplication.fee_minor > 0,
                    OnlineApplication.fee_paid_at.is_(None),
                )
                .order_by(OnlineApplication.created_at)
            )
        ).scalars()
    )
    emails = await _emails(session, {oa.account_id for oa in rows})
    out = []
    for oa in rows:
        email = emails.get(oa.account_id)
        c = (oa.draft or {}).get("child") or {}
        out.append(
            {
                "id": oa.id,
                "fee_reference": f"APPLY-{str(oa.id)[:8].upper()}",
                "child": " ".join(x for x in (c.get("given_name"), c.get("family_name")) if x),
                "email": email,
                "fee_minor": oa.fee_minor,
            }
        )
    return out


async def document_file(
    session: AsyncSession, blobs: BlobStore, document_id: uuid.UUID
) -> tuple[ApplicantDocument, bytes]:
    d = await session.get(ApplicantDocument, document_id)
    if d is None or d.deleted_at is not None:
        raise NotFound("document not found")
    oa = await session.get(OnlineApplication, d.online_application_id)
    if oa is None:
        raise NotFound("document not found")
    await academic.institution(session, oa.institution_id)
    if d.scan_status != "clean":
        raise Conflict("the document has not been scanned clean")
    return d, await blobs.get(d.blob_key)


async def require_photo(session: AsyncSession, a: AdmissionApplication) -> None:
    """ADR-065: no review, assessment, interview or offer of an application keyed in by the
    school or made online without a passport photograph. Entrance placements and transfers are
    the State's and the sending school's decisions; their photos follow at enrolment."""
    if a.channel not in ("school", "online"):
        return
    if await photos.current(session, "application", a.id) is None:
        raise Conflict(
            "the applicant's passport photograph is needed first",
            next_action="Add a recent passport photo to the application.",
        )


async def carry_photo(
    session: AsyncSession, a: AdmissionApplication, learner_id: uuid.UUID, scope_id: uuid.UUID
) -> None:
    """At enrolment the applicant's photo becomes the learner's: the family is not asked again."""
    p = await photos.current(session, "application", a.id)
    if p is not None:
        await photos.carry(
            session, p.id, subject_type="learner", subject_id=learner_id, scope_node_id=scope_id
        )


async def erase_for(session: AsyncSession, a: AdmissionApplication) -> None:
    """Retention when an application is rejected or withdrawn: its photo and, for an online
    application, its documents are deleted (ADR-065)."""
    await photos.erase(session, "application", a.id)
    oa = await session.scalar(
        select(OnlineApplication).where(OnlineApplication.application_id == a.id)
    )
    if oa is not None:
        await erase(session, oa)
