"""Certificate 360: eligibility, award lists, issue, verification, reissue and revocation
(CEDA §9.3, ADR-047).

**Who does what.** The State's certificate authority (role CERT, ``certificate:issue`` at the
State's root) keeps the qualifications and their award rules, approves each school's award list
and so issues the certificates, and decides reissue and revocation requests
(``certificate:revoke``, never the person who asked). A school's head, institution administrator
or registrar (``certificate:prepare``) checks eligibility, resolves exceptions with a reason,
submits the list, and asks for corrections.

**Eligibility** reads the learner's published report cards for every term of the session
(averages, subjects passed, the subjects that must be passed, attendance) and conduct holds (a
suspension or internal exclusion not yet served). It is advice for people: the school can award
against it, or withhold, with a reason, and the authority sees both.

**Issue** signs an Open Badge 3.0 credential with the authority's Ed25519 key and gives the
certificate a never-reused number and a printed code. **Verification** needs the number and the
code (the QR code carries both) or the credential itself, answers only the status, the holder's
initials, the award and the date, and is logged and rate-limited per client.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import YEARS
from syntegra.academic.models import AcademicPeriod
from syntegra.assessment import api as assessment
from syntegra.certificates import credential, pdf
from syntegra.certificates.models import (
    AWARD_YEARS,
    QUALIFICATION_KINDS,
    AwardCandidate,
    AwardRound,
    Certificate,
    CertificateEvent,
    CertificateRequest,
    CertificateVerification,
    Qualification,
)
from syntegra.core.canonical import canonical_json
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, TooManyRequests, ValidationFailed
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.iam.models import AppUser
from syntegra.learners import api as learners
from syntegra.learners.models import Enrolment, Learner
from syntegra.notifications import api as notifications
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.platform.settings import get_settings
from syntegra.wellbeing.models import Sanction

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
PREPARE, ISSUE, REVOKE = "certificate:prepare", "certificate:issue", "certificate:revoke"
DEV_SEED = hashlib.sha256(b"syntegra development certificate authority").digest()
LIMIT, WINDOW = 20, timedelta(minutes=10)  # verifications per client
DEFAULT_RULES: dict[str, Any] = {
    "min_average": 40,
    "pass_mark": 40,
    "min_subjects": 5,
    "required_subjects": ["ENG", "MTH"],
    "min_attendance": 75,
    "all_terms": True,
    "no_conduct_hold": True,
}
_CODE = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, for reading off paper


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class QualificationView:
    id: uuid.UUID
    code: str
    name: str
    kind: str
    year_code: str | None
    year_name: str | None
    description: str
    rules: dict[str, Any]
    status: str
    can_manage: bool


@dataclass(frozen=True, slots=True)
class Check:
    rule: str
    label: str
    ok: bool
    found: str


@dataclass(frozen=True, slots=True)
class CandidateView:
    learner_id: uuid.UUID
    name: str
    learner_number: str
    eligible: bool | None
    checks: list[dict[str, Any]]
    decision: str
    reason: str | None
    exception: bool  # the decision goes against the check
    certificate_id: uuid.UUID | None
    certificate_no: str | None


@dataclass(frozen=True, slots=True)
class RoundView:
    id: uuid.UUID
    qualification_id: uuid.UUID
    qualification: str
    kind: str
    institution_id: uuid.UUID
    school: str
    session_id: uuid.UUID
    session: str
    status: str
    rules: dict[str, Any]
    checked_at: datetime | None
    submitted_by: str | None
    submitted_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    returned_reason: str | None
    awarded: int
    withheld: int
    exceptions: int
    candidates: list[CandidateView] = field(default_factory=list)
    can_prepare: bool = False
    can_decide: bool = False


@dataclass(frozen=True, slots=True)
class EventView:
    kind: str
    at: datetime
    by: str | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class RequestView:
    id: uuid.UUID
    certificate_id: uuid.UUID
    certificate_no: str
    holder: str
    award: str
    kind: str
    reason: str
    evidence: str
    status: str
    requested_by: str | None
    requested_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    new_certificate_no: str | None
    can_decide: bool


@dataclass(frozen=True, slots=True)
class CertificateView:
    id: uuid.UUID
    certificate_no: str
    learner_id: uuid.UUID
    holder: str
    award: str
    kind: str
    school: str
    session: str
    issued_on: date
    status: str
    content_hash: str
    verify_url: str
    superseded_by_no: str | None
    supersedes_no: str | None
    events: list[EventView] = field(default_factory=list)
    requests: list[RequestView] = field(default_factory=list)
    verifications: int = 0
    last_verified_at: datetime | None = None
    can_request: bool = False


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """All a verifier learns: no name, no learner number, nothing else."""

    outcome: str  # valid, revoked, superseded, not_found, invalid
    certificate_no: str
    initials: str | None = None
    award: str | None = None
    issued_on: date | None = None
    issuer: str | None = None
    replaces: str | None = None  # a reissue: the number it replaced (ADR-058)
    qr_signed: bool | None = None  # the QR code's signature checked: True; none given: None


@dataclass(frozen=True, slots=True)
class QualificationIn:
    code: str
    name: str
    kind: str
    year_code: str | None
    description: str
    rules: dict[str, Any] | None = None


# --------------------------------------------------------------------------- helpers


def authority() -> credential.Authority:
    """The signing key: from Secrets Manager, or the fixed development key in dev and test."""
    s = get_settings()
    if s.credential_signing_key is not None:
        raw = s.credential_signing_key.get_secret_value()
        return credential.Authority(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    if s.env in ("dev", "test"):
        return credential.Authority(DEV_SEED)
    raise Conflict("certificates cannot be issued: the authority's signing key is not configured")


def _text(value: str, name: str, low: int, high: int) -> str:
    t = " ".join(value.split())
    if not low <= len(t) <= high:
        raise ValidationFailed(f"{name} is {low}-{high} characters")
    return t


async def _holds(session: AsyncSession, permission: str, scope_id: uuid.UUID) -> bool:
    user = current_context().user_id
    if user is None:
        return False
    d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope_id)
    return d.allowed


async def _require(session: AsyncSession, permission: str, scope_id: uuid.UUID, who: str) -> None:
    if not await _holds(session, permission, scope_id):
        raise Forbidden(f"only {who} can do this")


async def _root(session: AsyncSession) -> uuid.UUID:
    return await governance.tenant_root_scope(session, current_context().tenant_id)


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = [i for i in ids if i]
    return await iam.user_names(session, current_context().tenant_id, wanted) if wanted else {}


def _full(v: learners.LearnerView) -> str:
    return " ".join(x for x in (v.first_name, v.other_names, v.surname) if x)


def initials(name: str) -> str:
    return " ".join(f"{part[0].upper()}." for part in name.split() if part)


def check_digit(digits: str) -> int:
    """Luhn: catches a mistyped digit and most swapped pairs."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return (10 - total % 10) % 10


def _number_ok(number: str) -> bool:
    parts = _split(number)
    if parts is None:
        return False
    _, year, seq = parts
    if len(year) != 4 or len(seq) != 6 or not (year + seq).isdigit():
        return False
    return check_digit(year + seq[:5]) == int(seq[5])


def _code(cert_id: uuid.UUID) -> str:
    """The code printed with the certificate: keyed to its id, so the PDF can be printed again."""
    mac = hmac.new(authority().seed, b"code:" + cert_id.bytes, hashlib.sha256).digest()
    return "".join(_CODE[b % len(_CODE)] for b in mac[:10])


def _code_hash(code: str) -> bytes:
    return hashlib.sha256(code.strip().upper().encode()).digest()


def verify_url(number: str, code: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/app/verify?n={number}&c={code}"


def _qr_message(c: Certificate) -> bytes:
    replaces = str(c.content.get("replaces") or "")
    return (
        f"syntegra-qr:v1|{c.certificate_no}|{c.content_hash}|{c.issued_on.isoformat()}|{replaces}"
    ).encode()


def qr_signature(c: Certificate) -> str:
    """The authority's Ed25519 signature over the certificate's number, content fingerprint,
    date and what it replaces, for the QR code (ADR-058): a QR code copied onto a forgery, or
    pointing at a look-alike site, does not carry it."""
    sig = authority()._key.sign(_qr_message(c))
    return base64.urlsafe_b64encode(sig).rstrip(b"=").decode()


def qr_signature_ok(c: Certificate, signature: str) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        raw = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        Ed25519PublicKey.from_public_bytes(authority().public).verify(raw, _qr_message(c))
    except InvalidSignature, ValueError:
        return False
    return True


def qr_data(c: Certificate) -> str:
    """What the QR code holds: the verification address with the number, the printed code and
    the authority's signature."""
    return f"{verify_url(c.certificate_no, _code(c.id))}&s={qr_signature(c)}"


# --------------------------------------------------------------------------- qualifications


def _rules(kind: str, rules: dict[str, Any] | None) -> dict[str, Any]:
    if kind == "micro_credential":
        if rules:
            raise ValidationFailed("a micro-credential is awarded on nomination, without rules")
        return {}
    r = {**DEFAULT_RULES, **(rules or {})}
    unknown = set(r) - set(DEFAULT_RULES)
    if unknown:
        raise ValidationFailed(f"unknown rules: {', '.join(sorted(unknown))}")
    for k in ("min_average", "pass_mark", "min_attendance"):
        if not isinstance(r[k], int) or not 0 <= r[k] <= 100:
            raise ValidationFailed(f"{k} is a whole number from 0 to 100")
    if not isinstance(r["min_subjects"], int) or not 0 <= r["min_subjects"] <= 20:
        raise ValidationFailed("min_subjects is a whole number from 0 to 20")
    subjects = r["required_subjects"]
    if not isinstance(subjects, list) or not all(
        isinstance(s, str) and 1 <= len(s) <= 12 for s in subjects
    ):
        raise ValidationFailed("required_subjects is a list of subject codes")
    r["required_subjects"] = sorted({s.strip().upper() for s in subjects})
    for k in ("all_terms", "no_conduct_hold"):
        if not isinstance(r[k], bool):
            raise ValidationFailed(f"{k} is true or false")
    return r


async def _qview(session: AsyncSession, q: Qualification) -> QualificationView:
    y = YEARS.get(q.year_code or "")
    return QualificationView(
        q.id,
        q.code,
        q.name,
        q.kind,
        q.year_code,
        y.name if y else None,
        q.description,
        q.rules,
        q.status,
        await _holds(session, ISSUE, q.scope_node_id),
    )


async def create_qualification(session: AsyncSession, data: QualificationIn) -> QualificationView:
    await _require(session, ISSUE, await _root(session), "the certificate authority")
    if data.kind not in QUALIFICATION_KINDS:
        raise ValidationFailed("kind is certificate or micro_credential")
    if data.kind == "certificate":
        last = await academic.last_primary_year(session, await _root(session), None)
        if data.year_code not in AWARD_YEARS or (
            data.year_code in ("P5", "P6") and data.year_code != last.code
        ):
            raise ValidationFailed(f"a certificate closes {last.name}, JSS 3 or SSS 3")
    code = _text(data.code, "code", 2, 16).upper().replace(" ", "-")
    clash = await session.execute(
        select(Qualification.id).where(Qualification.code == code).execution_options(**BYPASS)
    )
    if clash.first():
        raise Conflict(f"a qualification with the code {code} already exists")
    q = Qualification(
        code=code,
        name=_text(data.name, "name", 3, 160),
        kind=data.kind,
        year_code=data.year_code if data.kind == "certificate" else None,
        description=_text(data.description, "description", 10, 1000),
        rules=_rules(data.kind, data.rules),
        scope_node_id=await _root(session),
    )
    session.add(q)
    await session.flush()
    return await _qview(session, q)


async def _qualification(session: AsyncSession, qualification_id: uuid.UUID) -> Qualification:
    q = (
        await session.execute(
            select(Qualification)
            .where(
                Qualification.id == qualification_id,
                Qualification.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if q is None:
        raise NotFound("qualification not found")
    return q


async def update_qualification(
    session: AsyncSession,
    qualification_id: uuid.UUID,
    *,
    rules: dict[str, Any] | None = None,
    description: str | None = None,
    status: str | None = None,
) -> QualificationView:
    """New rules apply to lists checked from now on; a list keeps the rules it was checked with."""
    q = await _qualification(session, qualification_id)
    await _require(session, ISSUE, q.scope_node_id, "the certificate authority")
    if rules is not None:
        q.rules = _rules(q.kind, rules)
    if description is not None:
        q.description = _text(description, "description", 10, 1000)
    if status is not None:
        if status not in ("active", "retired"):
            raise ValidationFailed("status is active or retired")
        q.status = status
    await session.flush()
    return await _qview(session, q)


async def qualifications(session: AsyncSession) -> list[QualificationView]:
    rows = await session.execute(
        select(Qualification)
        .where(Qualification.tenant_id == current_context().tenant_id)
        .order_by(Qualification.status, Qualification.name)
        .execution_options(**BYPASS)
    )
    return [await _qview(session, q) for q in rows.scalars()]


# --------------------------------------------------------------------------- eligibility


async def _terms(session: AsyncSession, session_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.execute(
        select(AcademicPeriod.id)
        .where(AcademicPeriod.parent_id == session_id)
        .order_by(AcademicPeriod.seq)
        .execution_options(**BYPASS)
    )
    return list(rows.scalars())


async def _hold(session: AsyncSession, learner_id: uuid.UUID, institution_id: uuid.UUID) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(Sanction)
        .where(
            Sanction.learner_id == learner_id,
            Sanction.institution_id == institution_id,
            Sanction.kind.in_(("suspension", "internal_exclusion")),
            Sanction.status == "set",
        )
        .execution_options(**BYPASS)
    )
    return int(n or 0)


async def eligibility(
    session: AsyncSession,
    learner_id: uuid.UUID,
    session_id: uuid.UUID,
    institution_id: uuid.UUID,
    rules: dict[str, Any],
) -> list[Check]:
    """Each award rule against the learner's published report cards for the session."""
    terms = await _terms(session, session_id)
    cards = [
        c for c in await assessment.report_cards(session, learner_id) if c.term_id in set(terms)
    ]
    checks: list[Check] = []
    if rules["all_terms"]:
        checks.append(
            Check(
                "all_terms",
                "A published report card for every term",
                len(cards) == len(terms) and bool(terms),
                f"{len(cards)} of {len(terms)}",
            )
        )
    averages = [Decimal(str(c.content["summary"]["average"])) for c in cards]
    average = sum(averages, Decimal(0)) / len(averages) if averages else Decimal(0)
    checks.append(
        Check(
            "min_average",
            f"Average of at least {rules['min_average']}%",
            bool(averages) and average >= rules["min_average"],
            f"{average:.1f}%" if averages else "no results",
        )
    )
    last = max(cards, key=lambda c: terms.index(c.term_id)) if cards else None
    passed = (
        {
            str(s["code"]).upper()
            for s in last.content["subjects"]
            if Decimal(str(s["total"])) >= rules["pass_mark"]
        }
        if last
        else set()
    )
    checks.append(
        Check(
            "min_subjects",
            f"At least {rules['min_subjects']} subjects passed ({rules['pass_mark']}% or more)",
            len(passed) >= rules["min_subjects"],
            f"{len(passed)} passed",
        )
    )
    if rules["required_subjects"]:
        missing = [s for s in rules["required_subjects"] if s not in passed]
        checks.append(
            Check(
                "required_subjects",
                f"Passed {', '.join(rules['required_subjects'])}",
                not missing,
                f"not passed: {', '.join(missing)}" if missing else "all passed",
            )
        )
    opened = sum(int(c.content["attendance"]["opened"]) for c in cards)
    present = sum(int(c.content["attendance"]["present"]) for c in cards)
    rate = round(100 * present / opened) if opened else None
    checks.append(
        Check(
            "min_attendance",
            f"Attendance of at least {rules['min_attendance']}%",
            rate is not None and rate >= rules["min_attendance"],
            f"{rate}%" if rate is not None else "no registers",
        )
    )
    if rules["no_conduct_hold"]:
        holds = await _hold(session, learner_id, institution_id)
        checks.append(
            Check(
                "no_conduct_hold",
                "No suspension or exclusion still to be served",
                holds == 0,
                f"{holds} open" if holds else "none",
            )
        )
    return checks


# --------------------------------------------------------------------------- award lists


async def _round(session: AsyncSession, round_id: uuid.UUID) -> AwardRound:
    r = (
        await session.execute(
            select(AwardRound)
            .where(AwardRound.id == round_id, AwardRound.tenant_id == current_context().tenant_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("award list not found")
    if not (
        await _holds(session, PREPARE, r.scope_node_id)
        or await _holds(session, ISSUE, await _root(session))
    ):
        raise NotFound("award list not found")
    return r


async def _prepared(session: AsyncSession, round_id: uuid.UUID) -> AwardRound:
    r = await _round(session, round_id)
    await _require(
        session, PREPARE, r.scope_node_id, "the school's head, administrator or registrar"
    )
    if r.status not in ("draft", "returned"):
        raise Conflict(f"the award list is {r.status}")
    return r


async def open_round(
    session: AsyncSession,
    qualification_id: uuid.UUID,
    institution_id: uuid.UUID,
    session_id: uuid.UUID,
) -> RoundView:
    q = await _qualification(session, qualification_id)
    if q.status != "active":
        raise Conflict("that qualification is retired")
    inst = await academic.institution(session, institution_id)
    await _require(
        session, PREPARE, inst.scope_node_id, "the school's head, administrator or registrar"
    )
    await academic.get_session(session, session_id)
    exists = await session.execute(
        select(AwardRound.id)
        .where(
            AwardRound.qualification_id == q.id,
            AwardRound.institution_id == inst.id,
            AwardRound.session_id == session_id,
        )
        .execution_options(**BYPASS)
    )
    if exists.first():
        raise Conflict("the school already has an award list for this qualification and session")
    r = AwardRound(
        qualification_id=q.id,
        institution_id=inst.id,
        session_id=session_id,
        rules=dict(q.rules),
        scope_node_id=inst.scope_node_id,
    )
    session.add(r)
    await session.flush()
    if q.kind == "certificate":
        await _check(session, r, q)
    return await round_view(session, r.id)


async def _candidates(session: AsyncSession, round_id: uuid.UUID) -> list[AwardCandidate]:
    rows = await session.execute(
        select(AwardCandidate)
        .where(AwardCandidate.round_id == round_id)
        .execution_options(**BYPASS)
    )
    return list(rows.scalars())


async def _check(session: AsyncSession, r: AwardRound, q: Qualification) -> None:
    """Everyone enrolled in the qualification's year at the school in the session, checked
    against the qualification's current rules. A decision made against an earlier check keeps
    its reason and stays."""
    r.rules = dict(q.rules)
    rows = await session.execute(
        select(Enrolment.learner_id)
        .where(
            Enrolment.institution_id == r.institution_id,
            Enrolment.session_id == r.session_id,
            Enrolment.year_code == q.year_code,
            Enrolment.status.in_(("active", "completed", "graduated")),
        )
        .distinct()
        .execution_options(**BYPASS)
    )
    have = {c.learner_id: c for c in await _candidates(session, r.id)}
    for learner_id in rows.scalars():
        checks = await eligibility(session, learner_id, r.session_id, r.institution_id, r.rules)
        ok = all(c.ok for c in checks)
        as_dicts = [
            {"rule": c.rule, "label": c.label, "ok": c.ok, "found": c.found} for c in checks
        ]
        c = have.get(learner_id)
        if c is None:
            session.add(
                AwardCandidate(
                    round_id=r.id,
                    learner_id=learner_id,
                    eligible=ok,
                    checks=as_dicts,
                    decision="award" if ok else "withhold",
                    scope_node_id=r.scope_node_id,
                )
            )
            continue
        c.eligible, c.checks = ok, as_dicts
        if c.reason is None:
            c.decision = "award" if ok else "withhold"
    r.checked_at = utcnow()
    await session.flush()


async def check_round(session: AsyncSession, round_id: uuid.UUID) -> RoundView:
    """Check eligibility again, e.g. after a late report card or a served suspension."""
    r = await _prepared(session, round_id)
    q = await _qualification(session, r.qualification_id)
    if q.kind != "certificate":
        raise Conflict("a micro-credential is awarded on nomination; there are no rules to check")
    await _check(session, r, q)
    return await round_view(session, r.id)


async def nominate(
    session: AsyncSession, round_id: uuid.UUID, learner_id: uuid.UUID, reason: str
) -> RoundView:
    """Put a learner forward for a micro-credential, with what they did to earn it."""
    r = await _prepared(session, round_id)
    q = await _qualification(session, r.qualification_id)
    if q.kind != "micro_credential":
        raise Conflict("a certificate's list comes from the eligibility check")
    v = await learners.get_learner(session, learner_id)
    if not any(e.institution_id == r.institution_id for e in v.history):
        raise ValidationFailed("the learner was never enrolled at this school")
    if any(c.learner_id == learner_id for c in await _candidates(session, r.id)):
        raise Conflict("the learner is already on the list")
    session.add(
        AwardCandidate(
            round_id=r.id,
            learner_id=learner_id,
            eligible=None,
            checks=[],
            decision="award",
            reason=_text(reason, "the reason", 10, 500),
            scope_node_id=r.scope_node_id,
        )
    )
    await session.flush()
    return await round_view(session, r.id)


async def decide(
    session: AsyncSession,
    round_id: uuid.UUID,
    learner_id: uuid.UUID,
    decision: str,
    reason: str | None = None,
) -> RoundView:
    """Award or withhold. Going against the check is an exception and needs a reason."""
    r = await _prepared(session, round_id)
    if decision not in ("award", "withhold"):
        raise ValidationFailed("the decision is award or withhold")
    c = next((c for c in await _candidates(session, r.id) if c.learner_id == learner_id), None)
    if c is None:
        raise NotFound("the learner is not on the list")
    exception = c.eligible is not None and (decision == "award") != c.eligible
    if exception or (c.eligible is None and decision == "award"):
        if not reason:
            raise ValidationFailed("say why: the decision goes against the eligibility check")
        c.reason = _text(reason, "the reason", 10, 500)
    else:
        c.reason = _text(reason, "the reason", 10, 500) if reason else None
    c.decision = decision
    await session.flush()
    return await round_view(session, r.id)


async def submit(session: AsyncSession, round_id: uuid.UUID) -> RoundView:
    r = await _prepared(session, round_id)
    if not any(c.decision == "award" for c in await _candidates(session, r.id)):
        raise Conflict("nobody on the list is to be awarded")
    r.status, r.submitted_by, r.submitted_at = "submitted", current_context().user_id, utcnow()
    r.returned_reason = None
    await session.flush()
    q = await _qualification(session, r.qualification_id)
    inst = await academic.institution(session, r.institution_id)
    await notifications.notify(
        session,
        await iam.users_with(session, ISSUE, await _root(session)),
        category="results",
        title="An award list to approve",
        body=f"{inst.name}: {q.name}.",
        link=f"/certificates/lists/{r.id}",
    )
    return await round_view(session, r.id)


async def _decidable(session: AsyncSession, round_id: uuid.UUID) -> AwardRound:
    r = await _round(session, round_id)
    await _require(session, ISSUE, await _root(session), "the certificate authority")
    if r.status != "submitted":
        raise Conflict(f"the award list is {r.status}")
    if r.submitted_by == current_context().user_id:
        raise Forbidden("whoever submitted an award list cannot approve or return it")
    return r


async def return_round(session: AsyncSession, round_id: uuid.UUID, reason: str) -> RoundView:
    r = await _decidable(session, round_id)
    r.status, r.returned_reason = "returned", _text(reason, "the reason", 10, 500)
    r.decided_by, r.decided_at = current_context().user_id, utcnow()
    await session.flush()
    q = await _qualification(session, r.qualification_id)
    await notifications.notify(
        session,
        {r.submitted_by} if r.submitted_by else set(),
        category="results",
        title="Award list returned",
        body=f"{q.name}: {r.returned_reason}",
        link=f"/certificates/lists/{r.id}",
    )
    return await round_view(session, r.id)


async def approve(session: AsyncSession, round_id: uuid.UUID) -> RoundView:
    """Approve the list: every learner to be awarded gets a signed certificate."""
    r = await _decidable(session, round_id)
    q = await _qualification(session, r.qualification_id)
    awarded = [c for c in await _candidates(session, r.id) if c.decision == "award"]
    issued: set[uuid.UUID] = set()
    for c in awarded:
        cert = await _issue(session, r, q, c.learner_id)
        c.certificate_id = cert.id
        issued.add(c.learner_id)
    r.status, r.decided_by, r.decided_at = "issued", current_context().user_id, utcnow()
    await session.flush()
    await _tell(session, issued, f"{q.name} issued", "Your child's certificate is ready.")
    return await round_view(session, r.id)


async def _tell(session: AsyncSession, learner_ids: set[uuid.UUID], title: str, body: str) -> None:
    users = await notifications.guardian_users(session, learner_ids)
    students = await session.execute(
        select(Learner.person_id).where(Learner.id.in_(learner_ids)).execution_options(**BYPASS)
    )
    people = set(students.scalars())
    own = set(
        (
            await session.execute(
                select(AppUser.id)
                .where(
                    AppUser.tenant_id == current_context().tenant_id,
                    AppUser.person_id.in_(people),
                )
                .execution_options(**BYPASS)
            )
        ).scalars()
    )
    await notifications.notify(
        session,
        {u for us in users.values() for u in us} | own,
        category="results",
        title=title,
        body=body,
        link="/certificates/mine",
    )


async def _cview(session: AsyncSession, c: AwardCandidate) -> CandidateView:
    v = await learners.get_learner(session, c.learner_id)
    no = (
        await session.scalar(
            select(Certificate.certificate_no)
            .where(Certificate.id == c.certificate_id)
            .execution_options(**BYPASS)
        )
        if c.certificate_id
        else None
    )
    return CandidateView(
        c.learner_id,
        _full(v),
        v.learner_number,
        c.eligible,
        c.checks,
        c.decision,
        c.reason,
        c.eligible is not None and (c.decision == "award") != c.eligible,
        c.certificate_id,
        no,
    )


async def round_view(session: AsyncSession, round_id: uuid.UUID, *, full: bool = True) -> RoundView:
    r = await _round(session, round_id)
    q = await _qualification(session, r.qualification_id)
    inst = await academic.institution(session, r.institution_id)
    sess = await academic.get_session(session, r.session_id)
    cands = await _candidates(session, r.id)
    views = sorted([await _cview(session, c) for c in cands], key=lambda c: c.name) if full else []
    names = await _names(session, [r.submitted_by, r.decided_by])
    me = current_context().user_id
    return RoundView(
        r.id,
        q.id,
        q.name,
        q.kind,
        inst.id,
        inst.name,
        r.session_id,
        sess.name,
        r.status,
        r.rules,
        r.checked_at,
        names.get(r.submitted_by) if r.submitted_by else None,
        r.submitted_at,
        names.get(r.decided_by) if r.decided_by else None,
        r.decided_at,
        r.returned_reason,
        sum(c.decision == "award" for c in cands),
        sum(c.decision == "withhold" for c in cands),
        sum(c.eligible is not None and (c.decision == "award") != c.eligible for c in cands),
        views,
        r.status in ("draft", "returned") and await _holds(session, PREPARE, r.scope_node_id),
        r.status == "submitted"
        and r.submitted_by != me
        and await _holds(session, ISSUE, await _root(session)),
    )


async def rounds(session: AsyncSession, institution_id: uuid.UUID | None = None) -> list[RoundView]:
    """The authority sees every school's lists; a school its own."""
    authority_view = await _holds(session, ISSUE, await _root(session))
    stmt = select(AwardRound).where(AwardRound.tenant_id == current_context().tenant_id)
    if institution_id is not None:
        stmt = stmt.where(AwardRound.institution_id == institution_id)
    rows = await session.execute(
        stmt.order_by(AwardRound.created_at.desc()).execution_options(**BYPASS)
    )
    out = []
    for r in rows.scalars():
        if authority_view or await _holds(session, PREPARE, r.scope_node_id):
            out.append(await round_view(session, r.id, full=False))
    return out


# --------------------------------------------------------------------------- issue


async def _issue(
    session: AsyncSession,
    r: AwardRound,
    q: Qualification,
    learner_id: uuid.UUID,
    *,
    supersedes: Certificate | None = None,
    request_id: uuid.UUID | None = None,
) -> Certificate:
    signer = authority()
    ctx = current_context()
    tenant = await governance.get_tenant(session, ctx.tenant_id)
    v = await learners.get_learner(session, learner_id)
    inst = await academic.institution(session, r.institution_id)
    sess = await academic.get_session(session, r.session_id)
    now, on = utcnow(), today()
    seq = await next_value(session, ctx.tenant_id, "certificate_no")
    digits = f"{on.year}{seq:05d}"
    number = f"{tenant.code}-{on.year}-{seq:05d}{check_digit(digits)}"
    holder = _full(v)
    content = {
        "certificate_no": number,
        "holder": {"name": holder, "initials": initials(holder)},
        "learner_number": v.learner_number,
        "award": {"code": q.code, "name": q.name, "kind": q.kind},
        "school": {"name": inst.name, "code": inst.institution_code},
        "session": sess.name,
        "issued_on": on.isoformat(),
        "issuer": tenant.name,
        "demo": v.demo,
    }
    if supersedes is not None:  # printed and verified: what this certificate replaces (ADR-058)
        content["replaces"] = supersedes.certificate_no
    content_hash = hashlib.sha256(canonical_json(content)).hexdigest()
    cert_id = uuid.uuid4()
    narrative = (
        "Nominated by the school for what the learner did."
        if q.kind == "micro_credential"
        else "; ".join(
            c.label
            for c in await eligibility(session, learner_id, r.session_id, r.institution_id, r.rules)
        )
    )
    vc = signer.sign(
        {
            "@context": credential.CONTEXTS,
            "id": f"urn:syntegra:certificate:{number}",
            "type": ["VerifiableCredential", "OpenBadgeCredential"],
            "issuer": {"id": signer.did, "type": ["Profile"], "name": tenant.name},
            "validFrom": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "name": q.name,
            "credentialSubject": {
                "type": ["AchievementSubject"],
                "identifier": [
                    {
                        "type": "IdentityObject",
                        "identityHash": holder,
                        "identityType": "name",
                        "hashed": False,
                    }
                ],
                "achievement": {
                    "id": f"urn:syntegra:{tenant.code}:qualification:{q.code}",
                    "type": ["Achievement"],
                    "name": q.name,
                    "description": q.description,
                    "criteria": {"narrative": narrative},
                    "achievementType": "Badge" if q.kind == "micro_credential" else "Certificate",
                },
            },
            "evidence": [{"type": ["Evidence"], "name": f"{inst.name}, {sess.name}"}],
        },
        now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    cert = Certificate(
        id=cert_id,
        certificate_no=number,
        learner_id=learner_id,
        qualification_id=q.id,
        round_id=r.id,
        institution_id=r.institution_id,
        issued_on=on,
        content=content,
        content_hash=content_hash,
        vc_json=vc,
        signature=vc["proof"]["proofValue"],
        code_hash=_code_hash(_code(cert_id)),
        supersedes_id=supersedes.id if supersedes else None,
        scope_node_id=r.scope_node_id,
    )
    session.add(cert)
    await session.flush()
    _event(session, cert, "issued", None, request_id)
    return cert


def _event(
    session: AsyncSession,
    c: Certificate,
    kind: str,
    reason: str | None,
    request_id: uuid.UUID | None = None,
) -> None:
    session.add(
        CertificateEvent(
            certificate_id=c.id,
            kind=kind,
            at=utcnow(),
            by=current_context().user_id,
            reason=reason,
            request_id=request_id,
            scope_node_id=c.scope_node_id,
        )
    )


# --------------------------------------------------------------------------- certificates


async def _certificate(session: AsyncSession, certificate_id: uuid.UUID) -> Certificate:
    c = (
        await session.execute(
            select(Certificate)
            .where(
                Certificate.id == certificate_id,
                Certificate.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("certificate not found")
    return c


async def _family(session: AsyncSession, learner_id: uuid.UUID) -> bool:
    person = await iam.person_of_user(session, current_context().user_id)
    if person is None:
        return False
    if learner_id in await assessment.children_of(session, person):
        return True
    own = await session.scalar(
        select(Learner.id)
        .where(Learner.id == learner_id, Learner.person_id == person)
        .execution_options(**BYPASS)
    )
    return own is not None


async def _staff(session: AsyncSession, c: Certificate) -> bool:
    return await _holds(session, PREPARE, c.scope_node_id) or await _holds(
        session, ISSUE, await _root(session)
    )


async def _readable(session: AsyncSession, certificate_id: uuid.UUID) -> Certificate:
    c = await _certificate(session, certificate_id)
    if not (await _staff(session, c) or await _family(session, c.learner_id)):
        raise NotFound("certificate not found")
    return c


async def _number_of(session: AsyncSession, certificate_id: uuid.UUID | None) -> str | None:
    if certificate_id is None:
        return None
    return await session.scalar(
        select(Certificate.certificate_no)
        .where(Certificate.id == certificate_id)
        .execution_options(**BYPASS)
    )


async def _view(session: AsyncSession, c: Certificate, *, full: bool) -> CertificateView:
    events: list[EventView] = []
    reqs: list[RequestView] = []
    count, last = 0, None
    staff = full and await _staff(session, c)
    if staff:
        rows = list(
            (
                await session.execute(
                    select(CertificateEvent)
                    .where(CertificateEvent.certificate_id == c.id)
                    .order_by(CertificateEvent.at)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        names = await _names(session, [e.by for e in rows])
        events = [
            EventView(e.kind, e.at, names.get(e.by) if e.by else None, e.reason) for e in rows
        ]
        reqs = [
            await _rview(session, x)
            for x in (
                await session.execute(
                    select(CertificateRequest)
                    .where(CertificateRequest.certificate_id == c.id)
                    .order_by(CertificateRequest.requested_at.desc())
                    .execution_options(**BYPASS)
                )
            ).scalars()
        ]
        count, last = (
            await session.execute(
                select(func.count(), func.max(CertificateVerification.checked_at))
                .where(CertificateVerification.certificate_id == c.id)
                .execution_options(**BYPASS)
            )
        ).one()
    return CertificateView(
        c.id,
        c.certificate_no,
        c.learner_id,
        c.content["holder"]["name"],
        c.content["award"]["name"],
        c.content["award"]["kind"],
        c.content["school"]["name"],
        c.content["session"],
        c.issued_on,
        c.status,
        c.content_hash,
        verify_url(c.certificate_no, _code(c.id)),
        await _number_of(session, c.superseded_by),
        await _number_of(session, c.supersedes_id),
        events,
        reqs,
        int(count or 0),
        last,
        staff and c.status == "valid",
    )


async def get_certificate(session: AsyncSession, certificate_id: uuid.UUID) -> CertificateView:
    return await _view(session, await _readable(session, certificate_id), full=True)


async def certificates_for(session: AsyncSession, learner_id: uuid.UUID) -> list[CertificateView]:
    """A learner's certificates, newest first. The caller has checked that the viewer may see
    the learner (Learner 360)."""
    rows = await session.execute(
        select(Certificate)
        .where(
            Certificate.learner_id == learner_id,
            Certificate.tenant_id == current_context().tenant_id,
        )
        .order_by(Certificate.issued_on.desc(), Certificate.certificate_no.desc())
        .execution_options(**BYPASS)
    )
    return [await _view(session, c, full=False) for c in rows.scalars()]


async def my_certificates(session: AsyncSession) -> list[CertificateView]:
    """A parent's children's certificates, or a student's own."""
    person = await iam.person_of_user(session, current_context().user_id)
    ids = set(await assessment.children_of(session, person))
    if person is not None:
        own = await session.execute(
            select(Learner.id).where(Learner.person_id == person).execution_options(**BYPASS)
        )
        ids |= set(own.scalars())
    return [c for lid in sorted(ids) for c in await certificates_for(session, lid)]


async def school_certificates(
    session: AsyncSession, institution_id: uuid.UUID
) -> list[CertificateView]:
    inst = await academic.institution(session, institution_id)
    if not (
        await _holds(session, PREPARE, inst.scope_node_id)
        or await _holds(session, ISSUE, await _root(session))
    ):
        raise Forbidden("only the school's head, administrator or registrar can do this")
    rows = await session.execute(
        select(Certificate)
        .where(Certificate.institution_id == inst.id)
        .order_by(Certificate.certificate_no.desc())
        .execution_options(**BYPASS)
    )
    return [await _view(session, c, full=False) for c in rows.scalars()]


async def certificate_pdf(session: AsyncSession, certificate_id: uuid.UUID) -> tuple[str, bytes]:
    return render_pdf(await _readable(session, certificate_id))


def render_pdf(c: Certificate) -> tuple[str, bytes]:
    """The printable certificate (callers check who may have it)."""
    sheet = pdf.Sheet(
        authority=c.content["issuer"],
        title=c.content["award"]["name"],
        holder=c.content["holder"]["name"],
        school=c.content["school"]["name"],
        session=c.content["session"],
        awarded=date.fromisoformat(c.content["issued_on"]).strftime("%-d %B %Y"),
        number=c.certificate_no,
        verify_url=verify_url(c.certificate_no, _code(c.id)),
        qr_data=qr_data(c),
        replaces=c.content.get("replaces"),
        signed_by=str(c.vc_json["issuer"]["id"]),
        content_hash=c.content_hash,
        status=c.status,
        demo=bool(c.content.get("demo")),
    )
    return f"{c.certificate_no}.pdf", pdf.render(sheet)


async def certificate_credential(
    session: AsyncSession, certificate_id: uuid.UUID
) -> dict[str, Any]:
    return (await _readable(session, certificate_id)).vc_json


def issuer() -> dict[str, Any]:
    """The authority's public key, for anyone checking a credential offline."""
    a = authority()
    return {
        "id": a.did,
        "verificationMethod": a.method,
        "publicKeyMultibase": "z" + credential.b58encode(b"\xed\x01" + a.public),
        "cryptosuite": "eddsa-jcs-2022",
    }


# --------------------------------------------------------------------------- reissue and revoke


async def _rview(session: AsyncSession, x: CertificateRequest) -> RequestView:
    c = await _certificate(session, x.certificate_id)
    names = await _names(session, [x.requested_by, x.decided_by])
    me = current_context().user_id
    return RequestView(
        x.id,
        c.id,
        c.certificate_no,
        c.content["holder"]["name"],
        c.content["award"]["name"],
        x.kind,
        x.reason,
        x.evidence,
        x.status,
        names.get(x.requested_by) if x.requested_by else None,
        x.requested_at,
        names.get(x.decided_by) if x.decided_by else None,
        x.decided_at,
        x.decision_note,
        await _number_of(session, x.new_certificate_id),
        x.status == "pending"
        and x.requested_by != me
        and await _holds(session, REVOKE, await _root(session)),
    )


async def request_change(
    session: AsyncSession, certificate_id: uuid.UUID, kind: str, reason: str, evidence: str
) -> RequestView:
    """Ask for a reissue (a corrected name, a lost certificate) or a revocation."""
    c = await _certificate(session, certificate_id)
    if not await _staff(session, c):
        raise NotFound("certificate not found")
    if kind not in ("reissue", "revoke"):
        raise ValidationFailed("the request is reissue or revoke")
    if c.status != "valid":
        raise Conflict(f"the certificate is {c.status}")
    pending = await session.execute(
        select(CertificateRequest.id)
        .where(
            CertificateRequest.certificate_id == c.id,
            CertificateRequest.status == "pending",
        )
        .execution_options(**BYPASS)
    )
    if pending.first():
        raise Conflict("a request for this certificate is already waiting")
    x = CertificateRequest(
        certificate_id=c.id,
        kind=kind,
        reason=_text(reason, "the reason", 10, 500),
        evidence=_text(evidence, "the evidence", 10, 4000),
        requested_by=current_context().user_id,
        requested_at=utcnow(),
        scope_node_id=c.scope_node_id,
    )
    session.add(x)
    await session.flush()
    await notifications.notify(
        session,
        await iam.users_with(session, REVOKE, await _root(session)) - {current_context().user_id},
        category="results",
        title=f"A request to {kind} a certificate",
        body=f"{c.certificate_no}: {x.reason}",
        link="/certificates/requests",
    )
    return await _rview(session, x)


async def decide_request(
    session: AsyncSession, request_id: uuid.UUID, approve: bool, note: str
) -> RequestView:
    """Four eyes: the authority decides, never whoever asked. A reissue gives a new certificate
    with a new number from the learner's record as it is now; the old one is superseded."""
    await _require(session, REVOKE, await _root(session), "the certificate authority")
    x = (
        await session.execute(
            select(CertificateRequest)
            .where(
                CertificateRequest.id == request_id,
                CertificateRequest.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if x is None:
        raise NotFound("request not found")
    if x.status != "pending":
        raise Conflict(f"the request is {x.status}")
    if x.requested_by == current_context().user_id:
        raise Forbidden("whoever asked cannot decide the request")
    x.decision_note = _text(note, "the note", 3, 500)
    x.decided_by, x.decided_at = current_context().user_id, utcnow()
    x.status = "approved" if approve else "rejected"
    c = await _certificate(session, x.certificate_id)
    if approve and x.kind == "revoke":
        c.status = "revoked"
        _event(session, c, "revoked", x.reason, x.id)
        await _tell(
            session, {c.learner_id}, "Certificate revoked", f"{c.certificate_no}: {x.reason}"
        )
    elif approve:
        r = await _round(session, c.round_id)
        q = await _qualification(session, c.qualification_id)
        new = await _issue(session, r, q, c.learner_id, supersedes=c, request_id=x.id)
        c.status, c.superseded_by = "superseded", new.id
        x.new_certificate_id = new.id
        _event(session, c, "superseded", x.reason, x.id)
        await _tell(
            session,
            {c.learner_id},
            "Certificate reissued",
            f"{c.certificate_no} is replaced by {new.certificate_no}.",
        )
    await session.flush()
    return await _rview(session, x)


async def requests(session: AsyncSession, status: str | None = "pending") -> list[RequestView]:
    await _require(session, REVOKE, await _root(session), "the certificate authority")
    stmt = select(CertificateRequest).where(
        CertificateRequest.tenant_id == current_context().tenant_id
    )
    if status:
        stmt = stmt.where(CertificateRequest.status == status)
    rows = await session.execute(
        stmt.order_by(CertificateRequest.requested_at.desc()).execution_options(**BYPASS)
    )
    return [await _rview(session, x) for x in rows.scalars()]


# --------------------------------------------------------------------------- public verification


def _split(number: str) -> tuple[str, str, str] | None:
    """The authority's code (the tenant's), the year, and the sequence with its check digit."""
    parts = number.rsplit("-", 2)
    if len(parts) != 3 or not parts[0]:
        return None
    return parts[0], parts[1], parts[2]


async def public_context(session: AsyncSession, number: str) -> RequestContext | None:
    """Verification acts, with no user, for the authority named at the start of the number."""
    parts = _split(number.strip().upper())
    t = await governance.tenant_by_code(session, parts[0]) if parts else None
    if t is None or t.root_scope_node_id is None:
        return None
    return RequestContext(t.id, t.root_scope_node_id, None, system=True)


def _client(address: str) -> bytes:
    return hmac.new(authority().seed, b"client:" + address.encode(), hashlib.sha256).digest()


async def _log(
    session: AsyncSession,
    number: str,
    via: str,
    outcome: str,
    client: bytes,
    c: Certificate | None,
) -> None:
    session.add(
        CertificateVerification(
            certificate_no=number[:40],
            certificate_id=c.id if c else None,
            via=via,
            outcome=outcome,
            checked_at=utcnow(),
            client_hash=client,
            scope_node_id=c.scope_node_id if c else await _root(session),
        )
    )
    await session.flush()


async def _limited(session: AsyncSession, client: bytes) -> bool:
    n = await session.scalar(
        select(func.count())
        .select_from(CertificateVerification)
        .where(
            CertificateVerification.client_hash == client,
            CertificateVerification.checked_at >= utcnow() - WINDOW,
        )
        .execution_options(**BYPASS)
    )
    return int(n or 0) >= LIMIT


async def _answer(
    session: AsyncSession,
    number: str,
    via: str,
    client: bytes,
    c: Certificate | None,
    qr_signed: bool | None = None,
) -> VerifyResult:
    if c is None:
        await _log(session, number, via, "not_found", client, None)
        return VerifyResult("not_found", number)
    await _log(session, number, via, c.status, client, c)
    return VerifyResult(
        c.status,
        c.certificate_no,
        c.content["holder"]["initials"],
        c.content["award"]["name"],
        c.issued_on,
        c.content["issuer"],
        c.content.get("replaces"),
        qr_signed,
    )


async def verify(
    session: AsyncSession,
    number: str,
    code: str,
    *,
    client: str,
    via: str = "page",
    signature: str | None = None,
) -> VerifyResult | TooManyRequests:
    """By number and code (both on the certificate; the QR code carries them, and the
    authority's signature, which must then be right: a QR code that does not match its
    certificate reads as invalid). Too many checks are returned, not raised, so that the
    refusal is logged with the rest."""
    number = number.strip().upper()
    who = _client(client)
    if await _limited(session, who):
        await _log(session, number, via, "limited", who, None)
        return TooManyRequests("too many checks from here; try again in ten minutes")
    c = None
    if _number_ok(number):
        c = (
            await session.execute(
                select(Certificate)
                .where(
                    Certificate.certificate_no == number,
                    Certificate.tenant_id == current_context().tenant_id,
                )
                .execution_options(**BYPASS)
            )
        ).scalar_one_or_none()
        if c is not None and not hmac.compare_digest(c.code_hash, _code_hash(code)):
            c = None  # a wrong code reads exactly like a wrong number
    if c is not None and signature:
        if not qr_signature_ok(c, signature):
            await _log(session, number, via, "invalid", who, c)
            return VerifyResult("invalid", number)
        return await _answer(session, number, via, who, c, True)
    return await _answer(session, number, via, who, c)


def number_of_credential(vc: dict[str, Any]) -> str:
    cid = str(vc.get("id", ""))
    if not cid.startswith("urn:syntegra:certificate:"):
        raise ValidationFailed("this is not a certificate credential from this platform")
    return cid.removeprefix("urn:syntegra:certificate:")


async def verify_credential(
    session: AsyncSession, vc: dict[str, Any], *, client: str
) -> VerifyResult | TooManyRequests:
    """By the credential itself: its signature must be the authority's and it must be exactly the
    credential issued with that number."""
    number = number_of_credential(vc)
    who = _client(client)
    if await _limited(session, who):
        await _log(session, number, "credential", "limited", who, None)
        return TooManyRequests("too many checks from here; try again in ten minutes")
    issuer_id = (vc.get("issuer") or {}).get("id") if isinstance(vc.get("issuer"), dict) else None
    c = (
        await session.execute(
            select(Certificate)
            .where(
                Certificate.certificate_no == number,
                Certificate.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    genuine = (
        issuer_id == authority().did
        and credential.verify(vc)
        and c is not None
        and canonical_json(c.vc_json) == canonical_json(vc)
    )
    if not genuine:
        await _log(session, number, "credential", "invalid", who, c)
        return VerifyResult("invalid", number)
    return await _answer(session, number, "credential", who, c)
