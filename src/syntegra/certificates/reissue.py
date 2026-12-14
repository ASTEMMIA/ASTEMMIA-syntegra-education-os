"""Reissue of a lost or misplaced certificate, asked for by the past student (ADR-058).

For government schools and institutions and every Nigerian Army school and institution: any
organisation whose certificate authority has set a reissue fee offers it. Nobody needs an
account; the checks below stand in for one, and are strict because a certificate opens doors.

1. **Apply** (public page, behind a CAPTCHA and rate limits): the authority, the name and date of
   birth as on the certificate, the **NIN** (always) and the **BVN** (from 16 years of age), an
   email address and phone number, why it is needed, the sworn **affidavit of loss** and the
   **police report** (PDF, JPEG or PNG, scanned for malware), and a declaration. The number of
   the lost certificate helps but is not required. A code goes to the email address.
2. **Confirm the email address** with the code (five tries, fifteen minutes). Only then are the
   details checked, so nobody learns anything from an address they do not hold.
3. **Checks**, each recorded:
   * the NIN against NIMC, and the BVN against NIBSS: the registered name and date of birth must
     be the applicant's (and the two registrations each other's);
   * the NIN against the school's record of the person: the record's name and date of birth;
   * a valid certificate on that record, from a government school (the number, if given, must be
     one of the person's certificates);
   * not too many applications for the same NIN, none open for the same certificate.
   A failed check **rejects** the application, and the applicant is told only that the details
   could not be matched. A check that needs a person (no NIN on the school's record yet, a
   recent reissue, documents still being scanned, the verification service down, development
   answers) sends it to the State's **certificate authority** for review.
4. **Pay** the fee online through the payment gateway, into the authority's own account. Only
   the gateway's signed confirmation counts.
5. **Issue, send, tell** (the worker, at once after payment): a new certificate with a new number
   replaces the old one, which verification now shows as superseded; the PDF goes to the
   confirmed email address; the certificate authority, the State's officers, the school's head
   and the statutory bodies configured by the State are told, with the payment's details.

Nothing about the person is shown on the public pages beyond what they typed themselves.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.certificates import api as certs
from syntegra.certificates.models import (
    AwardRound,
    Certificate,
    CertificateRequest,
    ReissueApplication,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, NotFound, TooManyRequests, ValidationFailed
from syntegra.core.events import EventEnvelope
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.mdm import api as mdm
from syntegra.mdm.domain import ContactKind, IdentifierScheme, normalize_contact
from syntegra.notifications import api as notifications
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.crypto import FieldCrypto
from syntegra.platform.email import Attachment, queue_email
from syntegra.platform.identity import (
    IdentityRecord,
    IdentityUnavailable,
    IdentityVerifier,
    names_match,
    record_matches,
)
from syntegra.platform.outbox import publish
from syntegra.platform.scanning import Scanner, ScannerUnavailable
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
AUTHORITY_KIND = "regional"  # the States and the Army: the certificate authorities
FEE_SETTING = "certificate.reissue_fee"  # {"amount_minor": 500000}
NOTICE_SETTING = "certificate.statutory_notices"  # {"emails": [...]}
TABLE = "acad.reissue_application"
CODE_MINUTES, CODE_TRIES = 15, 5
CONFIRM_HOURS, PAY_DAYS = 24, 14
PER_NIN_30_DAYS, PER_CLIENT_DAY = 3, 5
RECENT_REISSUE = timedelta(days=365)
BVN_FROM_AGE = 16
DOC_KINDS = {"affidavit": "Sworn affidavit of loss", "police_report": "Police report"}
MAX_DOC_BYTES = 5 * 1024 * 1024
OPEN = ("unconfirmed", "choose", "review", "payment", "paid")
NOT_MATCHED = "We could not match these details to a certificate."

# What each check means, for the authority's screen.
CHECKS = {
    "email": "Email address confirmed with a code",
    "nin_nimc": "NIN registered to this name and date of birth (NIMC)",
    "bvn_nibss": "BVN registered to this name and date of birth (NIBSS)",
    "bvn_nin": "BVN and NIN registered to the same person",
    "record": "The school's record of the person matches (NIN, name, date of birth)",
    "certificate": "A valid certificate from a government school",
    "velocity": "No other application open for the certificate, few for the NIN",
    "recent": "Not reissued in the last 12 months",
    "documents": "Affidavit and police report received and scanned clean",
}


# --------------------------------------------------------------------------- input and views


@dataclass(frozen=True, slots=True)
class Document:
    kind: str
    filename: str
    data: bytes


@dataclass(frozen=True, slots=True)
class ApplyIn:
    authority: str
    full_name: str
    date_of_birth: date
    nin: str
    bvn: str | None
    email: str
    phone: str
    reason: str
    circumstances: str
    certificate_no: str | None
    declaration: bool


@dataclass(frozen=True, slots=True)
class Started:
    reference: str
    token: str  # the applicant's key to the application; shown once


@dataclass(frozen=True, slots=True)
class Authority:
    code: str
    name: str
    fee_minor: int


@dataclass(frozen=True, slots=True)
class Choice:
    certificate_id: uuid.UUID
    award: str
    session: str
    school: str


@dataclass(frozen=True, slots=True)
class PublicView:
    """What the applicant sees: their own details and where the application stands."""

    reference: str
    status: str
    authority: str
    full_name: str
    email: str
    fee_minor: int | None
    message: str
    choices: list[Choice]
    new_certificate_no: str | None


@dataclass(frozen=True, slots=True)
class CheckRow:
    code: str
    label: str
    outcome: str  # pass | fail | review
    detail: str


@dataclass(frozen=True, slots=True)
class StaffView:
    id: uuid.UUID
    reference: str
    status: str
    full_name: str
    date_of_birth: date
    email: str
    phone: str
    reason: str
    circumstances: str
    nin: str  # masked
    bvn: str | None  # masked
    certificate_no: str | None
    school: str | None
    award: str | None
    checks: list[CheckRow]
    documents: list[dict[str, Any]]
    fee_minor: int | None
    payment_ref: str | None
    paid_at: datetime | None
    decided_by: str | None
    decision_note: str | None
    new_certificate_no: str | None
    created_at: datetime


# --------------------------------------------------------------------------- helpers


def _hash(row_id: uuid.UUID, secret: str) -> bytes:
    return hashlib.sha256(f"{row_id}:{secret.strip()}".encode()).digest()


def _client(address: str) -> bytes:
    return hashlib.sha256(f"reissue:{address}".encode()).digest()


def _age(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _system(tenant_id: uuid.UUID, root: uuid.UUID) -> RequestContext:
    return RequestContext(tenant_id, root, None, system=True, purpose="certificate-reissue")


async def fee(session: AsyncSession, root: uuid.UUID) -> int | None:
    value = await governance.resolve_config(session, root, FEE_SETTING)
    amount = value.get("amount_minor") if isinstance(value, dict) else None
    return int(amount) if isinstance(amount, int) and amount > 0 else None


async def authorities(session: AsyncSession) -> list[Authority]:
    """Organisations whose certificate authority offers reissue (has set a fee)."""
    out = []
    for t in await governance.active_tenants(session):
        if t.kind != AUTHORITY_KIND:  # a private school's tenant inherits the State's settings
            continue
        with use_context(_system(t.id, t.root_scope_node_id)):
            amount = await fee(session, t.root_scope_node_id)
        if amount:
            out.append(Authority(t.code, t.name, amount))
    return out


async def _tenant(session: AsyncSession, code: str) -> governance.TenantView:
    t = await governance.tenant_by_code(session, (code or "").strip().upper())
    if t is None:
        raise NotFound("organisation not found")
    return t


def _digest(crypto: FieldCrypto, scheme: str, value: str) -> bytes:
    return crypto.index.digest(f"reissue:{scheme}", value)


def _seal(crypto: FieldCrypto, a: ReissueApplication, column: str, value: str) -> bytes:
    return crypto.cipher.encrypt(
        value, tenant_id=a.tenant_id, table=TABLE, column=column, row_id=a.id
    )


def _open(crypto: FieldCrypto, a: ReissueApplication, column: str) -> str:
    blob = getattr(a, column)
    return crypto.cipher.decrypt(
        blob, tenant_id=a.tenant_id, table=TABLE, column=column, row_id=a.id
    )


def _mask(suffix: str | None) -> str | None:
    return None if suffix is None else f"•••••••{suffix}"


def _check(a: ReissueApplication, code: str, outcome: str, detail: str = "") -> None:
    a.checks = [
        *[c for c in a.checks if c["code"] != code],
        {"code": code, "outcome": outcome, "detail": detail},
    ]


# --------------------------------------------------------------------------- applying


async def apply(
    session: AsyncSession,
    crypto: FieldCrypto,
    store: BlobStore,
    scanner: Scanner,
    data: ApplyIn,
    documents: list[Document],
    *,
    client_address: str,
) -> Started:
    """Record an application and send the code to confirm the email address."""
    from email_validator import EmailNotValidError, validate_email

    from syntegra.institutions import providers

    t = await _tenant(session, data.authority)
    with use_context(_system(t.id, t.root_scope_node_id)):
        amount = await fee(session, t.root_scope_node_id) if t.kind == AUTHORITY_KIND else None
        if not amount:
            raise Conflict(
                f"{t.name} does not offer certificate reissue online yet",
                next_action="Contact the certificate authority's office.",
            )
        name = " ".join((data.full_name or "").split())
        if len(name) < 5 or len(name.split()) < 2 or len(name) > 200:
            raise ValidationFailed("give your full name as it is on the certificate")
        on = today()
        if not date(1940, 1, 1) <= data.date_of_birth <= on - timedelta(days=365 * 8):
            raise ValidationFailed("the date of birth is not possible")
        nin = "".join(ch for ch in data.nin if ch.isdigit())
        if len(nin) != 11:
            raise ValidationFailed("the NIN is 11 digits")
        bvn = "".join(ch for ch in (data.bvn or "") if ch.isdigit()) or None
        if _age(data.date_of_birth, on) >= BVN_FROM_AGE and bvn is None:
            raise ValidationFailed(
                f"the BVN is needed from {BVN_FROM_AGE} years of age",
                next_action="Your bank can tell you your BVN (dial *565*0#).",
            )
        if bvn is not None and len(bvn) != 11:
            raise ValidationFailed("the BVN is 11 digits")
        try:
            email = validate_email(
                data.email.strip(), check_deliverability=False
            ).normalized.lower()
        except EmailNotValidError as exc:
            raise ValidationFailed(f"the email address is not valid: {exc}") from exc
        phone = normalize_contact(ContactKind.PHONE, data.phone)
        if data.reason not in ("lost", "misplaced"):
            raise ValidationFailed("the certificate was lost or misplaced")
        circumstances = (data.circumstances or "").strip()
        if not 20 <= len(circumstances) <= 1000:
            raise ValidationFailed("say how and when it was lost, in 20 to 1,000 characters")
        number = (data.certificate_no or "").strip().upper() or None
        if number is not None and not certs._number_ok(number):
            raise ValidationFailed("the certificate number is not in the right form")
        if not data.declaration:
            raise ValidationFailed("you must declare that the details are true")
        kinds = {d.kind for d in documents}
        if kinds != set(DOC_KINDS) or len(documents) != len(DOC_KINDS):
            raise ValidationFailed("send the sworn affidavit of loss and the police report")
        for d in documents:
            if not d.data or len(d.data) > MAX_DOC_BYTES:
                raise ValidationFailed(f"the {DOC_KINDS[d.kind].lower()} must be at most 5 MB")
            if providers.sniff(d.data) is None:
                raise ValidationFailed(
                    f"the {DOC_KINDS[d.kind].lower()} must be a PDF, JPEG or PNG"
                )
        # Velocity: few applications per NIN and per connection.
        nin_hmac = _digest(crypto, "NIN", nin)
        since = utcnow() - timedelta(days=30)
        recent = await session.scalar(
            select(func.count()).where(
                ReissueApplication.tenant_id == t.id,
                ReissueApplication.nin_hmac == nin_hmac,
                ReissueApplication.created_at >= since,
            )
        )
        if int(recent or 0) >= PER_NIN_30_DAYS:
            raise TooManyRequests(
                "too many applications for this NIN recently",
                next_action="Contact the certificate authority's office.",
            )
        client = _client(client_address)
        today_count = await session.scalar(
            select(func.count())
            .where(
                ReissueApplication.client_hash == client,
                ReissueApplication.created_at >= utcnow() - timedelta(days=1),
            )
            .execution_options(**BYPASS)
        )
        if int(today_count or 0) >= PER_CLIENT_DAY:
            raise TooManyRequests("too many applications from this connection today")
        # The documents: scanned, stored under server-made keys.
        stored = []
        for d in sorted(documents, key=lambda x: x.kind):
            sha = hashlib.sha256(d.data).hexdigest()
            try:
                clean = (await scanner.scan(d.data)).clean
                scan = "clean" if clean else "infected"
            except ScannerUnavailable:
                scan = "pending"
            if scan == "infected":
                raise ValidationFailed(f"the {DOC_KINDS[d.kind].lower()} contains malware")
            key = f"{t.id}/reissue/{uuid.uuid4()}-{sha[:12]}"
            mime = providers.sniff(d.data) or "application/octet-stream"
            await store.put(key, d.data, content_type=mime, sha256=sha)
            stored.append(
                {
                    "kind": d.kind,
                    "filename": providers.safe_filename(d.filename),
                    "mime": mime,
                    "size": len(d.data),
                    "sha256": sha,
                    "blob_key": key,
                    "scan_status": scan,
                }
            )
        seq = await next_value(session, t.id, "reissue_application")
        token, code = secrets.token_urlsafe(24), f"{secrets.randbelow(1_000_000):06d}"
        a = ReissueApplication(
            id=uuid.uuid4(),
            tenant_id=t.id,
            scope_node_id=t.root_scope_node_id,
            reference=f"RI-{on:%Y}-{seq:06d}",
            status="unconfirmed",
            full_name=name,
            date_of_birth=data.date_of_birth,
            email=email,
            phone=phone,
            reason=data.reason,
            circumstances=circumstances,
            certificate_no_given=number,
            nin_enc=b"",
            nin_hmac=nin_hmac,
            nin_suffix=nin[-4:],
            bvn_hmac=_digest(crypto, "BVN", bvn) if bvn else None,
            token_hash=b"",
            code_expires_at=utcnow() + timedelta(minutes=CODE_MINUTES),
            client_hash=client,
            documents=stored,
            checks=[],
            candidates=[],
            fee_minor=amount,
        )
        a.nin_enc = _seal(crypto, a, "nin_enc", nin)
        a.bvn_enc = _seal(crypto, a, "bvn_enc", bvn) if bvn else None
        a.token_hash, a.code_hash = _hash(a.id, token), _hash(a.id, code)
        session.add(a)
        await session.flush()
        queue_email(
            session,
            tenant_id=t.id,
            purpose="reissue-code",
            to=email,
            subject=f"Your code for certificate reissue {a.reference}",
            body=(
                f"Your code is {code}. It is valid for {CODE_MINUTES} minutes.\n\n"
                f"It confirms this email address for your application {a.reference} to "
                f"{t.name} to reissue a lost certificate. If you did not apply, ignore this "
                "email: nothing happens without the code.\n"
            ),
            ref=a.reference,
        )
        return Started(a.reference, token)


async def _mine(
    session: AsyncSession, authority: str, reference: str, token: str
) -> tuple[governance.TenantView, ReissueApplication]:
    """The applicant's own application: the reference and the secret key, or nothing."""
    t = await _tenant(session, authority)
    a = (
        await session.execute(
            select(ReissueApplication)
            .where(
                ReissueApplication.tenant_id == t.id,
                ReissueApplication.reference == (reference or "").strip().upper(),
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if a is None or not hmac.compare_digest(a.token_hash, _hash(a.id, token or "")):
        raise NotFound("application not found")
    return t, a


async def confirm(
    session: AsyncSession,
    crypto: FieldCrypto,
    identity: IdentityVerifier,
    *,
    authority: str,
    reference: str,
    token: str,
    code: str,
) -> PublicView | None:
    """Confirm the email address with the code, then run every check. A wrong code is counted
    and answered with None, so the caller keeps the count (it must not roll back)."""
    t, a = await _mine(session, authority, reference, token)
    with use_context(_system(t.id, t.root_scope_node_id)):
        if a.status != "unconfirmed":
            raise Conflict("the email address is already confirmed")
        if a.code_expires_at is None or a.code_expires_at < utcnow():
            raise Conflict("the code has expired", next_action="Ask for a new code.")
        if a.code_attempts >= CODE_TRIES:
            raise Conflict("too many wrong codes", next_action="Ask for a new code.")
        if a.code_hash is None or not hmac.compare_digest(a.code_hash, _hash(a.id, code or "")):
            a.code_attempts += 1
            await session.flush()
            return None
        a.email_confirmed_at, a.code_hash = utcnow(), None
        _check(a, "email", "pass")
        await _run_checks(session, crypto, identity, t, a)
        await session.flush()
        return await public_view(session, t, a)


async def new_code(session: AsyncSession, *, authority: str, reference: str, token: str) -> None:
    """Send a fresh code (at most one a minute)."""
    t, a = await _mine(session, authority, reference, token)
    if a.status != "unconfirmed":
        raise Conflict("the email address is already confirmed")
    if a.code_expires_at and a.code_expires_at - timedelta(minutes=CODE_MINUTES - 1) > utcnow():
        raise TooManyRequests("wait a minute before asking for another code")
    code = f"{secrets.randbelow(1_000_000):06d}"
    a.code_hash, a.code_attempts = _hash(a.id, code), 0
    a.code_expires_at = utcnow() + timedelta(minutes=CODE_MINUTES)
    with use_context(_system(t.id, t.root_scope_node_id)):
        queue_email(
            session,
            tenant_id=t.id,
            purpose="reissue-code",
            to=a.email,
            subject=f"Your code for certificate reissue {a.reference}",
            body=f"Your new code is {code}. It is valid for {CODE_MINUTES} minutes.\n",
            ref=a.reference,
        )
        await session.flush()


# --------------------------------------------------------------------------- the checks


async def _identity(
    identity: IdentityVerifier, kind: str, number: str
) -> tuple[str, IdentityRecord | None]:
    """'found' | 'unknown' | 'unavailable' | 'unverified' (development answers prove nothing)."""
    try:
        r = await (identity.nin(number) if kind == "nin" else identity.bvn(number))
    except IdentityUnavailable:
        return "unavailable", None
    if r is None:
        return ("unknown" if identity.live else "unverified"), None
    return "found", r


async def _run_checks(
    session: AsyncSession,
    crypto: FieldCrypto,
    identity: IdentityVerifier,
    t: governance.TenantView,
    a: ReissueApplication,
) -> None:
    fails: list[str] = []
    review: list[str] = []

    def outcome(code: str, ok: bool | None, detail: str = "") -> None:
        if ok is None:
            review.append(code)
        elif not ok:
            fails.append(code)
        _check(a, code, "review" if ok is None else "pass" if ok else "fail", detail)

    nin = _open(crypto, a, "nin_enc")
    # NIMC.
    state, nimc = await _identity(identity, "nin", nin)
    if state == "found" and nimc is not None:
        outcome(
            "nin_nimc",
            record_matches(a.full_name, a.date_of_birth, nimc),
            "" if identity.live else "development answer",
        )
        if not identity.live:
            review.append("nin_nimc")
    else:
        outcome("nin_nimc", False if state == "unknown" else None, f"NIMC: {state}")
    # NIBSS, from 16.
    if a.bvn_enc is not None:
        bvn = _open(crypto, a, "bvn_enc")
        state, nibss = await _identity(identity, "bvn", bvn)
        if state == "found" and nibss is not None:
            outcome(
                "bvn_nibss",
                record_matches(a.full_name, a.date_of_birth, nibss),
                "" if identity.live else "development answer",
            )
            if not identity.live:
                review.append("bvn_nibss")
            if nimc is not None:
                same = nimc.date_of_birth == nibss.date_of_birth and names_match(
                    f"{nibss.given_name} {nibss.family_name}",
                    nimc.given_name,
                    nimc.family_name,
                    nimc.other_names,
                )
                outcome("bvn_nin", same)
        else:
            outcome("bvn_nibss", False if state == "unknown" else None, f"NIBSS: {state}")
    # The school's record of the person.
    learner_ids: list[uuid.UUID] = []
    person_id = await mdm.person_by_identifier(session, crypto, IdentifierScheme.NIN, nin)
    if person_id is not None:
        p = await mdm.get_person(session, person_id)
        ok = p.date_of_birth == a.date_of_birth and names_match(
            a.full_name, p.given_name, p.family_name, p.other_names
        )
        outcome("record", ok, "NIN on the school's record")
        if ok:
            learner_ids = await _learners_of(session, p.id)
    else:
        learner_ids = await _by_name(session, a)
        if len(learner_ids) == 1:
            outcome(
                "record",
                None,
                "the NIN is not on the school's record yet; name and date "
                "of birth match one learner",
            )
        else:
            outcome(
                "record", False, f"{len(learner_ids)} learners match the name and date of birth"
            )
            learner_ids = []
    # The certificate.
    valid = await _valid_certificates(session, learner_ids) if learner_ids else []
    if a.certificate_no_given:
        valid = [c for c in valid if c.certificate_no == a.certificate_no_given] or (
            await _successor(session, learner_ids, a.certificate_no_given)
        )
    if not valid:
        outcome("certificate", False, "no valid certificate from a government school")
    else:
        outcome("certificate", True)
        a.learner_id = valid[0].learner_id
    # Velocity and repeats.
    if len(valid) == 1:
        await _settle_certificate(session, a, valid[0], outcome)
    # Documents.
    pending = [d["kind"] for d in a.documents if d["scan_status"] != "clean"]
    outcome("documents", None if pending else True, ", ".join(pending))
    if fails:
        a.status = "rejected"
        return
    if len(valid) > 1:
        a.status = "choose"
        a.candidates = [str(c.id) for c in valid]
        a.checks = [
            *a.checks,
            {
                "code": "_review",
                "outcome": "review" if review else "pass",
                "detail": ",".join(review),
            },
        ]
        return
    await _route(session, t, a, review)


async def _settle_certificate(
    session: AsyncSession, a: ReissueApplication, c: Certificate, outcome: Any
) -> None:
    a.certificate_id = c.id
    other = await session.scalar(
        select(func.count()).where(
            ReissueApplication.certificate_id == c.id,
            ReissueApplication.id != a.id,
            ReissueApplication.status.in_(OPEN),
        )
    )
    outcome("velocity", not other, "another application is open" if other else "")
    recent = c.supersedes_id is not None and c.issued_on >= today() - RECENT_REISSUE
    outcome("recent", None if recent else True, "reissued in the last 12 months" if recent else "")


async def _route(
    session: AsyncSession, t: governance.TenantView, a: ReissueApplication, review: list[str]
) -> None:
    if review:
        a.status = "review"
        await notifications.notify(
            session,
            await iam.users_with(session, certs.REVOKE, t.root_scope_node_id),
            category="results",
            title=f"Certificate reissue to review: {a.reference}",
            body=f"{a.full_name}: " + ", ".join(CHECKS.get(r, r) for r in review),
            link="/certificates/reissues",
            source=("reissue", a.id),
        )
    else:
        a.status = "payment"


async def _learners_of(session: AsyncSession, person_id: uuid.UUID) -> list[uuid.UUID]:
    from syntegra.learners.models import Learner

    return list(
        (
            await session.execute(
                select(Learner.id).where(Learner.person_id == person_id).execution_options(**BYPASS)
            )
        ).scalars()
    )


async def _by_name(session: AsyncSession, a: ReissueApplication) -> list[uuid.UUID]:
    """Learners holding a certificate whose holder and date of birth match (no NIN on record)."""
    from syntegra.learners.models import Learner

    rows = (
        await session.execute(
            select(Certificate.learner_id, Learner.person_id)
            .join(Learner, Learner.id == Certificate.learner_id)
            .where(Certificate.tenant_id == a.tenant_id, Certificate.status == "valid")
            .distinct()
            .execution_options(**BYPASS)
        )
    ).all()
    out = []
    for learner_id, person_id in rows:
        p = await mdm.get_person(session, person_id)
        if p.date_of_birth == a.date_of_birth and names_match(
            a.full_name, p.given_name, p.family_name, p.other_names
        ):
            out.append(learner_id)
    return out


async def _valid_certificates(
    session: AsyncSession, learner_ids: list[uuid.UUID]
) -> list[Certificate]:
    rows = list(
        (
            await session.execute(
                select(Certificate, Institution.ownership)
                .join(Institution, Institution.id == Certificate.institution_id)
                .where(Certificate.learner_id.in_(learner_ids), Certificate.status == "valid")
                .order_by(Certificate.issued_on)
                .execution_options(**BYPASS)
            )
        ).all()
    )
    return [c for c, ownership in rows if ownership == "public"]


async def _successor(
    session: AsyncSession, learner_ids: list[uuid.UUID], number: str
) -> list[Certificate]:
    """The number given was replaced before: its current valid successor."""
    c = (
        await session.execute(
            select(Certificate)
            .where(Certificate.learner_id.in_(learner_ids), Certificate.certificate_no == number)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    seen = 0
    while c is not None and c.status == "superseded" and c.superseded_by and seen < 20:
        c = await session.get(Certificate, c.superseded_by, execution_options=BYPASS)
        seen += 1
    if c is None or c.status != "valid":
        return []
    return [x for x in await _valid_certificates(session, [c.learner_id]) if x.id == c.id]


async def choose(
    session: AsyncSession,
    *,
    authority: str,
    reference: str,
    token: str,
    certificate_id: uuid.UUID,
) -> PublicView:
    """When the person holds more than one certificate: which one was lost."""
    t, a = await _mine(session, authority, reference, token)
    with use_context(_system(t.id, t.root_scope_node_id)):
        if a.status != "choose":
            raise Conflict("there is nothing to choose")
        if str(certificate_id) not in a.candidates:
            raise NotFound("certificate not found")
        c = await session.get(Certificate, certificate_id, execution_options=BYPASS)
        assert c is not None
        fails: list[str] = []

        def outcome(code: str, ok: bool | None, detail: str = "") -> None:
            if ok is False:
                fails.append(code)
            _check(a, code, "review" if ok is None else "pass" if ok else "fail", detail)

        await _settle_certificate(session, a, c, outcome)
        prior = next((x for x in a.checks if x["code"] == "_review"), None)
        review = [r for r in (prior["detail"].split(",") if prior else []) if r]
        review += [
            x["code"] for x in a.checks if x["outcome"] == "review" and x["code"] in ("recent",)
        ]
        a.checks = [x for x in a.checks if x["code"] != "_review"]
        a.candidates = []
        if fails:
            a.status = "rejected"
        else:
            await _route(session, t, a, sorted(set(review)))
        await session.flush()
        return await public_view(session, t, a)


# --------------------------------------------------------------------------- paying


async def start_payment(
    session: AsyncSession, *, authority: str, reference: str, token: str
) -> tuple[ReissueApplication, governance.TenantView, str]:
    """A pending payment of the fee into the certificate authority's account; the router sends
    the applicant to the gateway's page with the returned gateway reference."""
    from syntegra.billing import api as bil

    t, a = await _mine(session, authority, reference, token)
    with use_context(_system(t.id, t.root_scope_node_id)):
        if a.status != "payment":
            raise Conflict("the application is not waiting for payment")
        if a.payment_ref and await bil.confirmed_payment(session, a.payment_ref):
            raise Conflict("the fee is already paid")
        _payment, ref = await bil.start_fee_payment(
            session, t.root_scope_node_id, a.reference, int(a.fee_minor or 0), "NGN"
        )
        a.payment_ref = ref
        await session.flush()
        return a, t, ref


# --------------------------------------------------------------------------- what people see


async def public_view(
    session: AsyncSession, t: governance.TenantView, a: ReissueApplication
) -> PublicView:
    choices = []
    if a.status == "choose":
        for cid in a.candidates:
            c = await session.get(Certificate, uuid.UUID(cid), execution_options=BYPASS)
            if c is not None:
                choices.append(
                    Choice(
                        c.id,
                        c.content["award"]["name"],
                        c.content["session"],
                        c.content["school"]["name"],
                    )
                )
    messages = {
        "unconfirmed": "Enter the code we sent to your email address.",
        "choose": "You hold more than one certificate: choose the one that was lost.",
        "review": "The certificate authority is checking your application. We will email you.",
        "payment": "Your details are confirmed. Pay the fee to receive the new certificate.",
        "paid": "Payment received. Your new certificate is on its way to your email.",
        "issued": "Your new certificate has been emailed to you.",
        "rejected": NOT_MATCHED + " If you think this is wrong, contact the certificate "
        "authority's office with your reference.",
        "refused": "The certificate authority refused the application. We have emailed you why.",
        "expired": "The application expired. You can apply again.",
    }
    new_no = None
    if a.new_certificate_id:
        n = await session.get(Certificate, a.new_certificate_id, execution_options=BYPASS)
        new_no = n.certificate_no if n else None
    return PublicView(
        a.reference,
        a.status,
        t.name,
        a.full_name,
        a.email,
        a.fee_minor if a.status in ("payment", "paid", "issued") else None,
        messages[a.status],
        choices,
        new_no,
    )


async def status(
    session: AsyncSession, *, authority: str, reference: str, token: str
) -> PublicView:
    t, a = await _mine(session, authority, reference, token)
    with use_context(_system(t.id, t.root_scope_node_id)):
        if a.status == "payment" and a.payment_ref:
            await _issue_paid(session, a, "")  # paid: issue now, without waiting for the worker
        return await public_view(session, t, a)


async def _staff_view(session: AsyncSession, a: ReissueApplication) -> StaffView:
    c = (
        await session.get(Certificate, a.certificate_id, execution_options=BYPASS)
        if (a.certificate_id)
        else None
    )
    new = (
        await session.get(Certificate, a.new_certificate_id, execution_options=BYPASS)
        if (a.new_certificate_id)
        else None
    )
    names = await iam.user_names(session, a.tenant_id, [a.decided_by] if a.decided_by else [])
    return StaffView(
        a.id,
        a.reference,
        a.status,
        a.full_name,
        a.date_of_birth,
        a.email,
        a.phone,
        a.reason,
        a.circumstances,
        _mask(a.nin_suffix) or "",
        "•••••••" if a.bvn_hmac else None,
        c.certificate_no if c else a.certificate_no_given,
        c.content["school"]["name"] if c else None,
        c.content["award"]["name"] if c else None,
        [
            CheckRow(x["code"], CHECKS.get(x["code"], x["code"]), x["outcome"], x["detail"])
            for x in a.checks
            if not x["code"].startswith("_")
        ],
        [{k: v for k, v in d.items() if k != "blob_key"} for d in a.documents],
        a.fee_minor,
        a.payment_ref,
        a.paid_at,
        names.get(a.decided_by) if a.decided_by else None,
        a.decision_note,
        new.certificate_no if new else None,
        a.created_at,
    )


async def _authority_only(session: AsyncSession) -> uuid.UUID:
    root = await certs._root(session)
    await certs._require(session, certs.REVOKE, root, "the certificate authority")
    return root


async def applications(session: AsyncSession, status: str | None = "review") -> list[StaffView]:
    """The certificate authority's list."""
    await _authority_only(session)
    stmt = select(ReissueApplication).where(
        ReissueApplication.tenant_id == current_context().tenant_id
    )
    if status:
        stmt = stmt.where(ReissueApplication.status == status)
    rows = (
        await session.execute(
            stmt.order_by(ReissueApplication.created_at.desc())
            .limit(500)
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [await _staff_view(session, a) for a in rows]


async def _application(session: AsyncSession, application_id: uuid.UUID) -> ReissueApplication:
    a = (
        await session.execute(
            select(ReissueApplication)
            .where(
                ReissueApplication.id == application_id,
                ReissueApplication.tenant_id == current_context().tenant_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    if a is None:
        raise NotFound("application not found")
    return a


async def application(session: AsyncSession, application_id: uuid.UUID) -> StaffView:
    await _authority_only(session)
    return await _staff_view(session, await _application(session, application_id))


async def document(
    session: AsyncSession, store: BlobStore, application_id: uuid.UUID, kind: str
) -> tuple[str, str, bytes]:
    await _authority_only(session)
    a = await _application(session, application_id)
    d = next((x for x in a.documents if x["kind"] == kind), None)
    if d is None:
        raise NotFound("document not found")
    if d["scan_status"] != "clean":
        raise Conflict("the document is held until the malware check finds it clean")
    data = await store.get(d["blob_key"])
    if hashlib.sha256(data).hexdigest() != d["sha256"]:
        raise Conflict("the stored document does not match its fingerprint")
    return d["filename"], d["mime"], data


async def decide(
    session: AsyncSession, application_id: uuid.UUID, *, approve: bool, note: str
) -> StaffView:
    """The certificate authority, after looking at what needed a person: let it go on to
    payment, or refuse it (the applicant is told why by email)."""
    await _authority_only(session)
    a = await _application(session, application_id)
    if a.status != "review":
        raise Conflict(f"the application is {a.status}")
    text = (note or "").strip()
    if not 5 <= len(text) <= 500:
        raise ValidationFailed("give the reason in 5 to 500 characters")
    if approve and a.certificate_id is None:
        raise Conflict("no certificate was matched")
    ctx = current_context()
    a.decided_by, a.decided_at, a.decision_note = ctx.user_id, utcnow(), text
    t = await governance.get_tenant(session, a.tenant_id)
    if approve:
        from syntegra.billing import api as bil

        a.status = "payment"  # the worker issues at once when the fee is already paid
        if a.payment_ref and await bil.confirmed_payment(session, a.payment_ref):
            body = (
                f"Your application {a.reference} to {t.name} has been checked. Your fee is "
                "already paid: your new certificate will be emailed to you shortly."
            )
            subject = f"Certificate reissue {a.reference}: approved"
        else:
            body = (
                f"Your application {a.reference} to {t.name} has been checked. Pay the fee of "
                f"₦{(a.fee_minor or 0) / 100:,.2f} online to receive your new certificate: open "
                "the certificate reissue page, choose your organisation and enter your reference "
                "and key."
            )
            subject = f"Certificate reissue {a.reference}: pay the fee"
    else:
        a.status = "refused"
        body = f"Your application {a.reference} to {t.name} was refused: {text}"
        subject = f"Certificate reissue {a.reference}: refused"
    queue_email(
        session,
        tenant_id=a.tenant_id,
        purpose="reissue-decision",
        to=a.email,
        subject=subject,
        body=body,
        ref=a.reference,
    )
    await session.flush()
    return await _staff_view(session, a)


# --------------------------------------------------------------------------- issuing (worker)


async def _issue_paid(session: AsyncSession, a: ReissueApplication, base_url: str) -> None:
    from syntegra.billing import api as bil

    paid = await bil.confirmed_payment(session, a.payment_ref or "")
    if paid is None:
        return
    t = await governance.get_tenant(session, a.tenant_id)
    old = await session.get(Certificate, a.certificate_id, execution_options=BYPASS)
    assert old is not None
    a.status, a.paid_at = "paid", paid.confirmed_at
    if old.status != "valid":  # replaced meanwhile by another route: refer to the authority
        a.status = "review"
        _check(a, "certificate", "review", f"the certificate became {old.status} before issue")
        await session.flush()
        return
    x = CertificateRequest(
        certificate_id=old.id,
        kind="reissue",
        reason=f"Lost or misplaced: public reissue {a.reference}",
        evidence=(
            f"Checks: {', '.join(c['code'] + '=' + c['outcome'] for c in a.checks)}. "
            f"Affidavit and police report on {a.reference}. Paid: receipt "
            f"{paid.receipt_number}, gateway reference {paid.gateway_ref}."
        )[:4000],
        status="approved",
        requested_by=None,
        requested_at=a.created_at,
        decided_by=a.decided_by,
        decided_at=utcnow(),
        decision_note="Checks passed and fee paid (ADR-058)",
        scope_node_id=old.scope_node_id,
    )
    session.add(x)
    await session.flush()
    r = await session.get(AwardRound, old.round_id, execution_options=BYPASS)  # a system job
    assert r is not None
    q = await certs._qualification(session, old.qualification_id)
    new = await certs._issue(session, r, q, old.learner_id, supersedes=old, request_id=x.id)
    old.status, old.superseded_by = "superseded", new.id
    x.new_certificate_id = new.id
    certs._event(session, old, "superseded", x.reason, x.id)
    a.new_certificate_id, a.request_id = new.id, x.id
    filename, pdf_bytes = certs.render_pdf(new)
    code = certs._code(new.id)
    queue_email(
        session,
        tenant_id=a.tenant_id,
        purpose="reissue-certificate",
        to=a.email,
        subject=f"Your reissued certificate {new.certificate_no}",
        body=(
            f"Dear {a.full_name},\n\nYour new certificate from {t.name} is attached: "
            f"{new.content['award']['name']}, {new.content['school']['name']}, "
            f"{new.content['session']}.\n\nCertificate number: {new.certificate_no}\n"
            f"Verification code: {code}\nAnyone can check it at "
            f"{certs.qr_data(new)}\n(the same address as its QR code, signed by the "
            "authority)\n\nIt replaces "
            f"{old.certificate_no}, which is no longer valid.\n\nPayment: receipt "
            f"{paid.receipt_number}, ₦{paid.amount_minor / 100:,.2f}.\n"
        ),
        ref=a.reference,
        attachment=Attachment(filename, "application/pdf", pdf_bytes),
    )
    await _tell_authorities(session, t, a, old, new, paid, base_url)
    a.status, a.issued_at = "issued", utcnow()
    await session.flush()


async def _tell_authorities(
    session: AsyncSession,
    t: governance.TenantView,
    a: ReissueApplication,
    old: Certificate,
    new: Certificate,
    paid: Any,
    base_url: str,
) -> None:
    """The statutory authorities: the certificate authority and the State's (or the Army's)
    officers at the root, the school's head, and the bodies the State has listed."""
    lines = [
        f"Certificate reissued on {today():%d %B %Y} by {t.name} (ADR-058).",
        f"Holder: {new.content['holder']['name']}",
        f"Award: {new.content['award']['name']}, {new.content['school']['name']}, "
        f"{new.content['session']}",
        f"New certificate: {new.certificate_no} (replaces {old.certificate_no}, now superseded)",
        f"Application: {a.reference}, {a.reason}; NIN {_mask(a.nin_suffix)}; "
        f"BVN {'given' if a.bvn_hmac else 'not required (under 16)'}",
        f"Payment: receipt {paid.receipt_number}, gateway reference {paid.gateway_ref}, "
        f"{paid.channel}, ₦{paid.amount_minor / 100:,.2f} {paid.currency}, confirmed "
        f"{paid.confirmed_at:%d %B %Y %H:%M} UTC",
        f"Verify: {certs.verify_url(new.certificate_no, certs._code(new.id))}",
    ]
    body = "\n".join(lines) + "\n"
    root = t.root_scope_node_id
    people = (
        await iam.users_with(session, certs.ISSUE, root)
        | await iam.users_with(session, certs.REVOKE, root)
        | await iam.users_with(session, "monitoring:view", root)
        | await iam.users_with(session, certs.PREPARE, old.scope_node_id)
    )
    await notifications.notify(
        session,
        people,
        category="results",
        title=f"Certificate reissued: {new.certificate_no}",
        body=body,
        link="/certificates/reissues",
        source=("reissue", a.id),
    )
    configured = await governance.resolve_config(session, root, NOTICE_SETTING)
    emails = configured.get("emails", []) if isinstance(configured, dict) else []
    for to in [e for e in emails if isinstance(e, str) and "@" in e][:20]:
        queue_email(
            session,
            tenant_id=a.tenant_id,
            purpose="reissue-notice",
            to=to,
            subject=f"Certificate reissued: {new.certificate_no}",
            body=body,
            ref=a.reference,
        )
    publish(
        session,
        EventEnvelope(
            event_type="CRT.REISSUED",
            tenant_id=a.tenant_id,
            scope_node_id=new.scope_node_id,
            aggregate_type="certificate",
            aggregate_id=new.id,
            actor_id=None,
            correlation_id=None,
            payload={
                "application": a.reference,
                "certificate_no": new.certificate_no,
                "replaces": old.certificate_no,
                "receipt": paid.receipt_number,
                "gateway_ref": paid.gateway_ref,
                "amount_minor": paid.amount_minor,
            },
        ),
    )


async def process(
    sessionmaker: async_sessionmaker[AsyncSession], base_url: str, *, now: datetime | None = None
) -> dict[str, int]:
    """Issue what has been paid for; expire what was not confirmed or paid in time."""
    out = {"issued": 0, "expired": 0}
    at = now or utcnow()
    async with sessionmaker() as session, session.begin():
        rows = list(
            (
                await session.execute(
                    select(ReissueApplication)
                    .where(ReissueApplication.status.in_(("unconfirmed", "choose", "payment")))
                    .order_by(ReissueApplication.created_at)
                    .limit(200)
                    .execution_options(**BYPASS)
                )
            ).scalars()
        )
        for a in rows:
            t = await governance.get_tenant(session, a.tenant_id)
            with use_context(_system(t.id, t.root_scope_node_id)):
                if a.status == "payment" and a.payment_ref:
                    before = a.status
                    await _issue_paid(session, a, base_url)
                    if a.status == "issued":
                        out["issued"] += 1
                    if a.status != before:
                        continue
                limit = (
                    timedelta(hours=CONFIRM_HOURS)
                    if a.status in ("unconfirmed", "choose")
                    else timedelta(days=PAY_DAYS)
                )
                if a.updated_at < at - limit:
                    a.status = "expired"
                    out["expired"] += 1
                    await session.flush()
    return out
