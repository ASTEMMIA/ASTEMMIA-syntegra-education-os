"""Private education providers (ADR-054): accounts that own several private schools.

* **Sign-up** is public, behind CAPTCHA and email verification. Its answer never says whether
  an address is already known: what differs is only the email the address receives.
* **Verification** opens the account: a provider administrator (role PPA) in the state tenant,
  confined to the providers portal, who signs in with an emailed code and an authenticator app.
  Applications made earlier without an account, from the same verified email, join it.
* **Everything a provider reads or changes is checked against its own id**: another provider's
  application or school is "not found", never "forbidden", so nothing confirms it exists.
* **Documents** (CAC certificate, premises, safety) are checked by their first bytes, capped in
  size, scanned for malware before anyone can open them (ADR-034), and stored encrypted under a
  key the server makes, never under the uploaded name.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, current_context, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.events import EventEnvelope
from syntegra.core.ids import uuid7
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.iam import auth as iam_auth
from syntegra.iam.models import AppUser
from syntegra.institutions import events, registration
from syntegra.institutions.models import (
    ApplicationDocument,
    Institution,
    PrivateProvider,
    ProviderAdministrator,
    RegistrationApplication,
)
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.email import is_suppressed, queue_email
from syntegra.platform.models import OutboundEmail
from syntegra.platform.outbox import publish
from syntegra.platform.scanning import Scanner, ScannerUnavailable
from syntegra.platform.sequence import next_value
from syntegra.platform.session import PLATFORM_BYPASS

KINDS = ("proprietor", "organisation", "individual")
TOKEN_TTL = timedelta(hours=48)
RESEND_GAP = timedelta(seconds=60)
MAX_SENDS = 5
PURPOSE = "provider-verification"
NOTICE = "provider-notice"
PROVIDER_ROLE = "PPA"
# Documents: what each kind may be, and the file types accepted, by their first bytes.
DOC_KINDS = ("cac_certificate", "premises", "safety", "other")
DOC_TYPES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
MAX_DOC_BYTES = 10 * 1024 * 1024
MAX_DOCS = 20
MAX_OPEN = 20  # open applications per provider
OPEN_STATES = ("submitted", "under_review", "site_inspection")
_NAME_OK = re.compile(r"[^\w .()\-]+")


@dataclass(frozen=True, slots=True)
class ProviderView:
    id: uuid.UUID
    reference: str
    kind: str
    name: str
    cac_number: str | None
    contact_name: str
    email: str
    phone: str
    status: str


def view(p: PrivateProvider) -> ProviderView:
    return ProviderView(
        p.id, p.reference, p.kind, p.name, p.cac_number, p.contact_name, p.email, p.phone, p.status
    )


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _clean(form: dict[str, str]) -> dict[str, Any]:
    """Every field checked; one message listing all that is wrong."""
    errors: list[str] = []
    kind = (form.get("kind") or "").strip().lower()
    if kind not in KINDS:
        errors.append("say whether you are a proprietor, an organisation or an individual")
    name = re.sub(r"\s+", " ", (form.get("name") or "").strip())
    if not 3 <= len(name) <= 200:
        errors.append("the provider's name is required (3 to 200 characters)")
    who, problems = registration._proprietor(
        {
            "proprietor_name": form.get("contact_name") or "",
            "proprietor_email": form.get("email") or "",
            "proprietor_phone": form.get("phone") or "",
            "cac_number": form.get("cac_number") or "",
        }
    )
    errors += [p.replace("proprietor", "contact") for p in problems]
    if kind == "organisation" and not who["cac"]:
        errors.append("an organisation needs its CAC registration number")
    if errors:
        raise ValidationFailed("; ".join(errors), next_action="Correct the details and try again.")
    return {
        "kind": kind,
        "name": name,
        "contact_name": who["name"],
        "email": who["email"],
        "phone": who["phone"],
        "cac_number": who["cac"],
    }


def _link(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/app/providers/verify?code={token}"


NOTICES_PER_HOUR = 3


async def _notice(
    session: AsyncSession, tenant_id: uuid.UUID, to: str, subject: str, body: str
) -> None:
    """A notice to an address that cannot sign up, at most a few an hour whatever the form is
    sent from, so the form cannot be used to flood someone's mailbox."""
    sent = (
        await session.execute(
            select(func.count(OutboundEmail.id)).where(
                OutboundEmail.to_address == to,
                OutboundEmail.purpose == NOTICE,
                OutboundEmail.created_at >= utcnow() - timedelta(hours=1),
            )
        )
    ).scalar_one()
    if sent < NOTICES_PER_HOUR:
        queue_email(session, tenant_id=tenant_id, purpose=NOTICE, to=to, subject=subject, body=body)


async def sign_up(session: AsyncSession, form: dict[str, str], *, public_base_url: str) -> None:
    """Public. Always the same outcome for the caller; only the mailbox learns more."""
    ctx = current_context()
    data = _clean(form)
    email = data["email"]
    if await is_suppressed(session, email):
        return  # we cannot reach it, and saying so would tell the caller something
    existing = (
        await session.execute(select(PrivateProvider).where(PrivateProvider.email == email))
    ).scalar_one_or_none()
    now = utcnow()
    recently = (
        existing is not None
        and existing.last_verification_sent_at is not None
        and now - existing.last_verification_sent_at < RESEND_GAP
    )
    if existing is not None and existing.status != "pending":
        if not recently:
            existing.last_verification_sent_at = now
            await _notice(
                session,
                ctx.tenant_id,
                email,
                "You already have a providers portal account",
                "Someone (perhaps you) tried to open a private education provider account with "
                "this address. It already has one: sign in to the providers portal instead.\n\n"
                "If this was not you, you need do nothing.\n",
            )
            await session.flush()
        return
    if existing is None and await iam.user_by_login(session, ctx.tenant_id, email) is not None:
        # Staff or a parent already use this address here; a provider account needs its own.
        await _notice(
            session,
            ctx.tenant_id,
            email,
            "This address cannot be used for a providers portal account",
            "Someone (perhaps you) tried to open a private education provider account with this "
            "address. It is already used for another account on this system, so please sign up "
            "with a different address.\n\nIf this was not you, you need do nothing.\n",
        )
        return
    if existing is None:
        seq = await next_value(session, ctx.tenant_id, "private_provider")
        existing = PrivateProvider(reference=f"PPR-{now.year}-{seq:06d}", status="pending", **data)
        session.add(existing)
        await session.flush()
        publish(
            session,
            EventEnvelope(
                event_type=events.PROVIDER_SIGNED_UP,
                tenant_id=ctx.tenant_id,
                scope_node_id=existing.scope_node_id,
                aggregate_type="private_provider",
                aggregate_id=existing.id,
                actor_id=None,
                correlation_id=ctx.correlation_id,
                payload={"reference": existing.reference, "kind": data["kind"]},
            ),
        )
    else:
        if existing.email_token_expires_at is not None and existing.email_token_expires_at <= now:
            existing.verification_sends = 0  # the last code has lapsed: a fresh start
        if recently or existing.verification_sends >= MAX_SENDS:
            return
        if existing.email_token_expires_at is not None and existing.email_token_expires_at <= now:
            for k, v in data.items():  # the first details stand until their code lapses
                setattr(existing, k, v)
    token = secrets.token_urlsafe(24)
    existing.email_token_hash, existing.email_token_expires_at = _hash(token), now + TOKEN_TTL
    existing.verification_sends += 1
    existing.last_verification_sent_at = now
    queue_email(
        session,
        tenant_id=ctx.tenant_id,
        purpose=PURPOSE,
        ref=existing.reference,
        to=email,
        subject="Confirm your email for the private education providers portal",
        body=(
            # Nothing the form's sender typed appears here: anyone can send the form.
            "Hello,\n\n"
            "To open a private education providers portal account (reference "
            f"{existing.reference}) with this address, confirm it within 48 hours:\n"
            f"{_link(public_base_url, token)}\n\n"
            f"If the link does not open, enter this code on the confirmation page:\n{token}\n\n"
            "If you did not ask for this, ignore this email.\n"
        ),
    )
    await session.flush()


async def verify(session: AsyncSession, code: str) -> dict[str, Any]:
    """Public: confirm the address with the emailed code; this opens the account."""
    ctx = current_context()
    invalid = ValidationFailed(
        "this code is not valid or has expired", next_action="Sign up again for a new email."
    )
    digest = _hash(code.strip())
    p = (
        await session.execute(
            select(PrivateProvider).where(PrivateProvider.email_token_hash == digest)
        )
    ).scalar_one_or_none()
    if p is None:  # looked up by the code's hash: a wrong code finds nothing
        if await _accept_invitation(session, digest):
            return {
                "verified": True,
                "next_action": "Sign in to the providers portal. You will set up an "
                "authenticator app.",
            }
        raise invalid
    if p.status != "pending":
        return {"verified": True, "next_action": "Sign in to the providers portal."}
    if p.email_token_expires_at is None or p.email_token_expires_at <= utcnow():
        raise invalid
    if await iam.user_by_login(session, ctx.tenant_id, p.email) is not None:
        raise invalid  # the address was taken by another account meanwhile
    await activate(session, p)
    return {
        "verified": True,
        "next_action": "Sign in to the providers portal. You will set up an authenticator app.",
    }


async def activate(session: AsyncSession, p: PrivateProvider) -> None:
    """Open the account of a provider whose address is confirmed: its administrator account
    (portal only), and earlier applications from the same verified address joined to it."""
    ctx = current_context()
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    user = await iam.create_user(
        session, tenant_id=ctx.tenant_id, login=p.email, display_name=p.contact_name
    )
    await iam.grant_role(session, user_id=user.id, role_code=PROVIDER_ROLE, scope_node_id=root)
    p.user_id, p.status, p.verified_at = user.id, "active", utcnow()
    p.email_token_expires_at = None
    # Applications made before the account, from the same (verified) address, join it.
    # Row by row, so each change is audited.
    earlier = (
        (
            await session.execute(
                select(RegistrationApplication).where(
                    RegistrationApplication.proprietor_email == p.email,
                    RegistrationApplication.email_verified_at.is_not(None),
                    RegistrationApplication.provider_id.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for a in earlier:
        a.provider_id = p.id
    linked = len(earlier)
    publish(
        session,
        EventEnvelope(
            event_type=events.PROVIDER_VERIFIED,
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            aggregate_type="private_provider",
            aggregate_id=p.id,
            actor_id=None,
            correlation_id=ctx.correlation_id,
            payload={"reference": p.reference, "applications_linked": linked},
        ),
    )
    await session.flush()


# --------------------------------------------------------------------------- signed-in provider


async def of_user(session: AsyncSession, user_id: uuid.UUID) -> PrivateProvider:
    """The provider a signed-in account administers: as its founding account, or as a further
    administrator who has joined and not been removed."""
    p = (
        await session.execute(select(PrivateProvider).where(PrivateProvider.user_id == user_id))
    ).scalar_one_or_none()
    if p is None:
        p = (
            await session.execute(
                select(PrivateProvider)
                .join(
                    ProviderAdministrator, ProviderAdministrator.provider_id == PrivateProvider.id
                )
                .where(
                    ProviderAdministrator.user_id == user_id,
                    ProviderAdministrator.status == "active",
                )
            )
        ).scalar_one_or_none()
    if p is None or p.status != "active":
        raise Forbidden(
            "this account is not an active provider account",
            next_action="Contact the regulator's office.",
        )
    return p


async def own_application(
    session: AsyncSession, provider: PrivateProvider, reference: str
) -> RegistrationApplication:
    app = (
        await session.execute(
            select(RegistrationApplication).where(
                RegistrationApplication.reference == reference.strip().upper(),
                RegistrationApplication.provider_id == provider.id,
            )
        )
    ).scalar_one_or_none()
    if app is None:  # another provider's or none at all: the same answer
        raise NotFound("application not found")
    return app


async def own_applications(
    session: AsyncSession, provider: PrivateProvider
) -> list[registration.ApplicationView]:
    rows = (
        await session.execute(
            select(RegistrationApplication)
            .where(RegistrationApplication.provider_id == provider.id)
            .order_by(RegistrationApplication.created_at.desc(), RegistrationApplication.id)
            .limit(200)
        )
    ).scalars()
    return [await registration._view(session, a) for a in rows]


async def application_view(
    session: AsyncSession, app: RegistrationApplication
) -> registration.ApplicationView:
    return await registration._view(session, app)


async def add_school(
    session: AsyncSession, provider: PrivateProvider, form: dict[str, str], *, public_base_url: str
) -> str:
    """Apply for a further school: the ADR-014 application, owned by the provider. At most
    MAX_OPEN applications at a time, so one account cannot flood the regulator's queue."""
    open_now = len(
        (
            await session.execute(
                select(RegistrationApplication.id).where(
                    RegistrationApplication.provider_id == provider.id,
                    RegistrationApplication.status.in_(OPEN_STATES),
                )
            )
        ).all()
    )
    if open_now >= MAX_OPEN:
        raise Conflict(
            f"you have {MAX_OPEN} applications open",
            next_action="Wait for some to be decided, or contact the regulator's office.",
        )
    return await registration.submit_application(
        session, form, public_base_url=public_base_url, provider=provider
    )


async def answer(session: AsyncSession, app: RegistrationApplication, text: str) -> None:
    await registration.provide_information(session, app, text)


@dataclass(frozen=True, slots=True)
class SchoolView:
    institution_id: uuid.UUID
    reference: str
    name: str
    code: str
    lga: str
    status: str


async def schools(session: AsyncSession, provider: PrivateProvider) -> list[SchoolView]:
    rows = await session.execute(
        select(RegistrationApplication.reference, Institution)
        .join(Institution, Institution.id == RegistrationApplication.institution_id)
        .where(
            RegistrationApplication.provider_id == provider.id,
            RegistrationApplication.status == "approved",
        )
        .order_by(Institution.name)
    )
    return [
        SchoolView(i.id, ref, i.name, i.institution_code, i.location, i.status)
        for ref, i in rows.all()
    ]


async def operational_ids(
    session: AsyncSession, provider: PrivateProvider
) -> dict[uuid.UUID, uuid.UUID]:
    """Each of the provider's approved schools (register entry) → its working record."""
    out: dict[uuid.UUID, uuid.UUID] = {}
    for school in await schools(session, provider):
        inst = (
            await session.execute(
                select(Institution).where(Institution.id == school.institution_id)
            )
        ).scalar_one()
        out[inst.id] = await registration.ensure_operational(session, inst)
    return out


async def workspace_account(
    session: AsyncSession, provider: PrivateProvider, institution_id: uuid.UUID
) -> uuid.UUID:
    """The provider's account in one of its approved schools' own tenants, to sign in there.

    Only for a school this provider owns, and only the administrator account made for the
    proprietor at approval: nothing is created here. The school's own administrators decide
    about that account afterwards; if they switch it off, the provider cannot open it."""
    owned = (
        await session.execute(
            select(Institution)
            .join(
                RegistrationApplication,
                RegistrationApplication.institution_id == Institution.id,
            )
            .where(
                Institution.id == institution_id,
                RegistrationApplication.provider_id == provider.id,
                RegistrationApplication.status == "approved",
            )
        )
    ).scalar_one_or_none()
    if owned is None or owned.own_tenant_id is None:
        raise NotFound("school not found")
    if owned.status != "active":
        raise Forbidden("this school is closed on the register")
    ctx = current_context()
    await registration.ensure_operational(session, owned)
    school = await governance.get_tenant(session, owned.own_tenant_id)
    user = await iam.user_by_login(session, school.id, provider.email)
    if user is None or user.status != "active":
        # Made at approval for the proprietor's (the provider's) email; the school's own
        # administrators may switch it off, and then the provider cannot sign in there.
        raise Forbidden(
            "you have no active account in this school",
            next_action="Ask the school's administrator.",
        )
    publish(
        session,
        EventEnvelope(
            event_type=events.PROVIDER_WORKSPACE_OPENED,
            tenant_id=ctx.tenant_id,
            scope_node_id=owned.scope_node_id,
            aggregate_type="private_provider",
            aggregate_id=provider.id,
            actor_id=ctx.user_id,
            correlation_id=ctx.correlation_id,
            payload={"institution_id": str(owned.id), "school_tenant": str(school.id)},
        ),
    )
    await session.flush()
    return user.id


# --------------------------------------------------------------------------- documents


def safe_filename(name: str) -> str:
    """Only the last part of a path, letters, digits and a few marks; never empty."""
    base = re.split(r"[\\/]", unicodedata.normalize("NFKC", name or ""))[-1]
    base = "".join(c for c in base if unicodedata.category(c)[0] != "C")
    base = _NAME_OK.sub("_", base).strip(" .")
    return (base or "document")[:120]


def sniff(data: bytes) -> str | None:
    """The file's type from its first bytes, if it is one we accept."""
    for mime, magics in DOC_TYPES.items():
        if any(data.startswith(m) for m in magics):
            return mime
    return None


@dataclass(frozen=True, slots=True)
class Upload:
    status: str  # clean | pending | infected
    document_id: uuid.UUID | None
    signature: str | None = None


async def add_document(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    app: RegistrationApplication,
    *,
    kind: str,
    filename: str,
    data: bytes,
) -> Upload:
    """Check, scan and store one supporting document. Malware is refused and recorded (the
    caller commits before saying so); a scanner that is down leaves the file held."""
    ctx = current_context()
    if kind not in DOC_KINDS:
        raise ValidationFailed("say what the document is: CAC certificate, premises, safety")
    if app.status not in OPEN_STATES:
        raise Conflict("documents can be added only while the application is open")
    if not data:
        raise ValidationFailed("the file is empty")
    if len(data) > MAX_DOC_BYTES:
        raise ValidationFailed("the file is larger than 10 MB")
    mime = sniff(data)
    if mime is None:
        raise ValidationFailed("send a PDF, JPEG or PNG file")
    count = len(
        (
            await session.execute(
                select(ApplicationDocument.id).where(ApplicationDocument.application_id == app.id)
            )
        ).all()
    )
    if count >= MAX_DOCS:
        raise Conflict(f"an application can have at most {MAX_DOCS} documents")
    name = safe_filename(filename)
    sha = hashlib.sha256(data).hexdigest()
    try:
        result = await scanner.scan(data)
        status = "clean" if result.clean else "infected"
        signature = result.signature
    except ScannerUnavailable:
        status, signature = "pending", None
    if status == "infected":
        _doc_event(session, app, events.DOCUMENT_REFUSED, {"kind": kind, "sha256": sha})
        await session.flush()
        return Upload("infected", None, signature)
    key = f"{app.tenant_id}/registration/{uuid7()}-{sha[:12]}"
    await store.put(key, data, content_type=mime, sha256=sha)
    doc = ApplicationDocument(
        tenant_id=app.tenant_id,
        scope_node_id=app.scope_node_id,
        application_id=app.id,
        kind=kind,
        filename=name,
        mime=mime,
        size=len(data),
        sha256=sha,
        blob_key=key,
        scan_status=status,
    )
    session.add(doc)
    await session.flush()
    app.history = [
        *app.history,
        {
            "event": "document_added",
            "at": utcnow().isoformat(),
            "by": str(ctx.user_id),
            "note": f"{kind}: {name}",
        },
    ]
    _doc_event(
        session,
        app,
        events.DOCUMENT_UPLOADED,
        {"document_id": str(doc.id), "kind": kind, "scan_status": status},
    )
    await session.flush()
    return Upload(status, doc.id)


def _doc_event(
    session: AsyncSession, app: RegistrationApplication, kind: str, payload: dict[str, Any]
) -> None:
    ctx = current_context()
    publish(
        session,
        EventEnvelope(
            event_type=kind,
            tenant_id=app.tenant_id,
            scope_node_id=app.scope_node_id,
            aggregate_type="registration_application",
            aggregate_id=app.id,
            actor_id=ctx.user_id,
            correlation_id=ctx.correlation_id,
            payload={"reference": app.reference, **payload},
        ),
    )


async def document_file(
    session: AsyncSession, store: BlobStore, app: RegistrationApplication, document_id: uuid.UUID
) -> tuple[str, str, bytes]:
    """A document of this application, once scanned clean."""
    doc = (
        await session.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.id == document_id,
                ApplicationDocument.application_id == app.id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFound("document not found")
    if doc.scan_status != "clean":
        raise Conflict(
            "this file is still being checked for malware"
            if doc.scan_status == "pending"
            else "this file was found to contain malware and cannot be opened",
            next_action="Try again later." if doc.scan_status == "pending" else None,
        )
    return doc.filename, doc.mime, await store.get(doc.blob_key)


async def scan_pending_documents(
    sessionmaker: async_sessionmaker[AsyncSession],
    store: BlobStore,
    scanner: Scanner,
    *,
    batch: int = 50,
) -> int:
    """Scan documents held while the scanner was down. Returns how many were scanned."""
    done = 0
    async with sessionmaker() as session, session.begin():
        docs = (
            await session.execute(
                select(ApplicationDocument)
                .where(ApplicationDocument.scan_status == "pending")
                .order_by(ApplicationDocument.id)
                .limit(batch)
                .execution_options(**{PLATFORM_BYPASS: True})
            )
        ).scalars()
        for d in docs:
            try:
                result = await scanner.scan(await store.get(d.blob_key))
            except ScannerUnavailable:
                return done
            with use_context(RequestContext(d.tenant_id, d.scope_node_id, None, system=True)):
                d.scan_status = "clean" if result.clean else "infected"
                if not result.clean:  # never served; the refusal is recorded as at upload
                    app = (
                        await session.execute(
                            select(RegistrationApplication)
                            .where(RegistrationApplication.id == d.application_id)
                            .execution_options(**{PLATFORM_BYPASS: True})
                        )
                    ).scalar_one()
                    _doc_event(
                        session,
                        app,
                        events.DOCUMENT_REFUSED,
                        {"document_id": str(d.id), "kind": d.kind, "sha256": d.sha256},
                    )
                await session.flush()
            done += 1
    return done


# --------------------------------------------------------------------------- regulator's register


@dataclass(frozen=True, slots=True)
class RegisterEntry:
    provider: ProviderView
    applications: list[dict[str, Any]]


async def register(
    session: AsyncSession, provider_id: uuid.UUID | None = None
) -> list[RegisterEntry]:
    """Providers with applications the caller's scope can see, each with its schools and
    applications. Only providers reached through those applications are listed."""
    ctx = current_context()
    stmt = (
        select(RegistrationApplication)
        .where(RegistrationApplication.provider_id.is_not(None))
        .order_by(RegistrationApplication.created_at)
        .limit(2000)
    )
    if provider_id is not None:
        stmt = stmt.where(RegistrationApplication.provider_id == provider_id)
    apps = list((await session.execute(stmt)).scalars())
    by: dict[uuid.UUID, list[RegistrationApplication]] = {}
    for a in apps:
        assert a.provider_id is not None
        by.setdefault(a.provider_id, []).append(a)
    if not by:
        if provider_id is not None:
            raise NotFound("provider not found")
        return []
    # Provider rows sit at the state's root, above a regulator's scope: read them by the ids
    # the visible applications name, in the caller's own tenant only.
    rows = (
        await session.execute(
            select(PrivateProvider)
            .where(PrivateProvider.id.in_(list(by)), PrivateProvider.tenant_id == ctx.tenant_id)
            .order_by(PrivateProvider.name)
            .execution_options(**{PLATFORM_BYPASS: True})
        )
    ).scalars()
    out = []
    for p in rows:
        out.append(
            RegisterEntry(
                view(p),
                [
                    {
                        "reference": a.reference,
                        "school_name": a.details["name"],
                        "lga": a.details["lga"],
                        "status": a.status,
                        "institution_id": str(a.institution_id) if a.institution_id else None,
                        "information_requested": a.info_requested_at is not None,
                    }
                    for a in by[p.id]
                ],
            )
        )
    return out


# --------------------------------------------------------------------------- administrators

MAX_ADMINS = 5  # founding account included
INVITE_TTL = timedelta(hours=72)
# Invitations a provider may send in a day, whatever became of them: removing one does not free
# another email (ADR-062), so the portal cannot be used to flood or phish an address.
INVITES_PER_DAY = 10
ADMIN_NOTICE_PURPOSE = "provider-admin-notice"
ADMIN_PURPOSE = "provider-administrator-invitation"


@dataclass(frozen=True, slots=True)
class AdministratorView:
    id: uuid.UUID | None  # None: the founding account, which is not removed here
    name: str
    email: str
    status: str  # founding · invited · active · removed
    invited_at: datetime | None
    accepted_at: datetime | None
    removed_at: datetime | None
    removal_reason: str | None
    is_you: bool


def _event(session: AsyncSession, p: PrivateProvider, kind: str, **payload: Any) -> None:
    ctx = current_context()
    publish(
        session,
        EventEnvelope(
            event_type=kind,
            tenant_id=ctx.tenant_id,
            scope_node_id=p.scope_node_id,
            aggregate_type="private_provider",
            aggregate_id=p.id,
            actor_id=ctx.user_id,
            correlation_id=ctx.correlation_id,
            payload=payload,
        ),
    )


async def _admin_rows(session: AsyncSession, p: PrivateProvider) -> list[ProviderAdministrator]:
    return list(
        (
            await session.execute(
                select(ProviderAdministrator)
                .where(ProviderAdministrator.provider_id == p.id)
                .order_by(ProviderAdministrator.invited_at)
            )
        ).scalars()
    )


async def administrators(session: AsyncSession, p: PrivateProvider) -> list[AdministratorView]:
    """The founding account first, then those invited, joined and removed."""
    me = current_context().user_id
    out = [
        AdministratorView(
            None, p.contact_name, p.email, "founding", None, p.verified_at, None, None,
            p.user_id == me,
        )
    ]  # fmt: skip
    for a in await _admin_rows(session, p):
        expired = (
            a.status == "invited"
            and a.invite_expires_at is not None
            and a.invite_expires_at <= utcnow()
        )
        out.append(
            AdministratorView(
                a.id, a.name, a.email, "expired" if expired else a.status, a.invited_at,
                a.accepted_at, a.removed_at, a.removal_reason, a.user_id == me and me is not None,
            )
        )  # fmt: skip
    return out


async def invite_administrator(
    session: AsyncSession,
    p: PrivateProvider,
    *,
    name: str,
    email: str,
    public_base_url: str,
) -> AdministratorView:
    """An administrator invites a colleague. The invitation goes to their address; they join by
    confirming it, then sign in with an emailed code and an authenticator app."""
    ctx = current_context()
    who, problems = registration._proprietor(
        {"proprietor_name": name, "proprietor_email": email, "proprietor_phone": "08000000000"}
    )
    if problems:
        raise ValidationFailed(
            "; ".join(x.replace("proprietor", "administrator") for x in problems)
        )
    address = str(who["email"] or "")
    rows = await _admin_rows(session, p)
    live = [
        a
        for a in rows
        if a.status == "active"
        or (a.status == "invited" and (a.invite_expires_at or utcnow()) > utcnow())
    ]
    if len(live) + 1 >= MAX_ADMINS:
        raise Conflict(f"a provider has at most {MAX_ADMINS} administrators")
    if address == p.email or any(a.email == address for a in live):
        raise Conflict("this address is already an administrator or invited")
    today_sent = sum(1 for a in rows if a.invited_at > utcnow() - timedelta(days=1))
    if today_sent >= INVITES_PER_DAY:
        raise Conflict(
            f"a provider sends at most {INVITES_PER_DAY} invitations a day",
            next_action="Try again tomorrow.",
        )
    # Whether the address already has an account is never said (ADR-062): the answer is the same
    # either way, and only the address's owner learns, by email, that it cannot be used.
    taken = (
        await iam.user_by_login(session, ctx.tenant_id, address) is not None
        or (
            await session.execute(
                select(PrivateProvider.id).where(PrivateProvider.email == address)
            )
        ).first()
        is not None
    )
    token = secrets.token_urlsafe(32)
    a = ProviderAdministrator(
        tenant_id=p.tenant_id,
        scope_node_id=p.scope_node_id,
        provider_id=p.id,
        name=who["name"],
        email=address,
        status="invited",
        invited_by=ctx.user_id,
        invited_at=utcnow(),
        invite_token_hash=_hash(token),
        invite_expires_at=utcnow() + INVITE_TTL,
    )
    session.add(a)
    await session.flush()
    if taken:
        a.invite_token_hash = _hash(secrets.token_urlsafe(32))  # never sent: it cannot be used
        queue_email(
            session,
            tenant_id=ctx.tenant_id,
            purpose=ADMIN_NOTICE_PURPOSE,
            to=address,
            subject="An invitation to the providers portal could not be used",
            body=(
                f"Someone at {p.name} ({p.reference}) tried to add this address as an "
                "administrator on the private education providers portal. It already has an "
                "account there, so it cannot be used for this.\n\nIf you are their colleague, "
                "ask them to invite another address. If you did not expect this, ignore this "
                "email: nothing has changed.\n"
            ),
        )
        _event(session, p, events.PROVIDER_ADMIN_INVITED, administrator_id=str(a.id))
        await session.flush()
        return next(v for v in await administrators(session, p) if v.id == a.id)
    queue_email(
        session,
        tenant_id=ctx.tenant_id,
        purpose=ADMIN_PURPOSE,
        to=address,
        subject=f"You are invited to administer {p.name} on the providers portal",
        body=(
            f"Dear {a.name},\n\n{p.contact_name} has invited you to be an administrator of "
            f"{p.name} ({p.reference}) on the private education providers portal.\n\nTo accept, "
            f"open this link within 72 hours:\n{_link(public_base_url, token)}\n\nYou will then "
            "sign in with a code sent to this address and set up an authenticator app.\n\nIf you "
            "did not expect this, ignore this email: nothing happens unless you accept.\n"
        ),
    )
    _event(session, p, events.PROVIDER_ADMIN_INVITED, administrator_id=str(a.id))
    await session.flush()
    return next(v for v in await administrators(session, p) if v.id == a.id)


async def _accept_invitation(session: AsyncSession, digest: bytes) -> bool:
    a = (
        await session.execute(
            select(ProviderAdministrator).where(ProviderAdministrator.invite_token_hash == digest)
        )
    ).scalar_one_or_none()
    if a is None or a.status != "invited":
        return False
    if a.invite_expires_at is None or a.invite_expires_at <= utcnow():
        return False
    p = await session.get(PrivateProvider, a.provider_id)
    if p is None or p.status != "active":
        return False
    ctx = current_context()
    if await iam.user_by_login(session, ctx.tenant_id, a.email) is not None:
        return False  # the address was taken by another account meanwhile
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    user = await iam.create_user(
        session, tenant_id=ctx.tenant_id, login=a.email, display_name=a.name
    )
    await iam.grant_role(session, user_id=user.id, role_code=PROVIDER_ROLE, scope_node_id=root)
    a.user_id, a.status, a.accepted_at = user.id, "active", utcnow()
    a.invite_token_hash, a.invite_expires_at = None, None
    _event(session, p, events.PROVIDER_ADMIN_JOINED, administrator_id=str(a.id))
    await session.flush()
    return True


async def remove_administrator(
    session: AsyncSession, p: PrivateProvider, administrator_id: uuid.UUID, reason: str
) -> AdministratorView:
    """Another administrator removes one (or withdraws an invitation): their account is
    suspended at once and its provider role withdrawn. Nobody removes themselves, and the
    founding account stays (the regulator changes the registered contact)."""
    ctx = current_context()
    why = " ".join((reason or "").split())
    if len(why) < 5:
        raise ValidationFailed("say why (at least 5 characters)")
    a = next((x for x in await _admin_rows(session, p) if x.id == administrator_id), None)
    if a is None:
        raise NotFound("administrator not found")
    if a.status == "removed":
        raise Conflict("this administrator was already removed")
    if a.user_id is not None and a.user_id == ctx.user_id:
        raise Forbidden("another administrator removes you")
    a.status, a.removed_by, a.removed_at = "removed", ctx.user_id, utcnow()
    a.removal_reason, a.invite_token_hash, a.invite_expires_at = why[:300], None, None
    if a.user_id is not None:
        user = await session.get(AppUser, a.user_id)
        if user is not None:
            user.status = "suspended"  # every request checks this: the sessions end at once
        for g in await iam.grants_for(session, a.user_id):
            await iam.revoke_grant(session, g.grant_id, reason="provider administrator removed")
        # And their sessions are revoked, so any school workspace opened from them ends too.
        await iam_auth.revoke_user_sessions(session, a.user_id, "administrator_removed")
    _event(session, p, events.PROVIDER_ADMIN_REMOVED, administrator_id=str(a.id), reason=why)
    await session.flush()
    return next(v for v in await administrators(session, p) if v.id == a.id)
