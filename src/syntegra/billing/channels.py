"""Payment channels, school payment accounts and authorised deposits (ADR-055).

* **A payment account per school (or regulator):** its own gateway secret (field-encrypted,
  never returned or logged), its own webhook address, its own bank account for transfers and
  deposits, and the channels its payers may use: card (the gateway's hosted page), bank transfer
  and cash or teller deposit. Money settles into that account only.
* **A webhook names its account.** It is checked with that account's secret and reaches only that
  account's tenant: a notification signed for one school can never credit another.
* **Automatic matching:** a verified transfer into the school's virtual account that names an
  invoice is receipted at once; partial payments are allocated, and anything over the balance is
  kept as unallocated money (ADR-033).
* **Deposit claims:** a transfer or teller deposit no gateway confirmed is recorded with its
  reference (and a scanned proof), and stays pending until a finance officer who did not record
  it authorises it. Only then is it a payment, with a receipt, ledger entries and notices.
* **Reconciliation:** each school's day by channel, with what is still pending or unmatched.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.billing import api as bil
from syntegra.billing import events
from syntegra.billing.models import (
    DepositClaim,
    Invoice,
    Payment,
    PaymentAccount,
    PaymentAccountChange,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.core.ids import uuid7
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.institutions.models import Institution
from syntegra.notifications import api as notifications
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.crypto import FieldCipher
from syntegra.platform.scanning import Scanner, ScannerUnavailable
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
CHANNELS = ("card", "bank_transfer", "cash_deposit")
TABLE, COLUMN = "fin.payment_account", "secret_enc"
CHANGE_TABLE = "fin.payment_account_change"
# A school with no second officer able to approve: the one who proposed a change confirms it
# only after this long, having been told (with every approver) when it was proposed (ADR-062).
SOLE_OFFICER_WAIT = timedelta(hours=24)
PROOF_TYPES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
MAX_PROOF_BYTES = 5 * 1024 * 1024
NUBAN = re.compile(r"^\d{10}$")
SECRET = re.compile(r"^sk_(live|test)_[A-Za-z0-9]{20,100}$")
REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._-]{3,63}$")


# --------------------------------------------------------------------------- payment accounts


@dataclass(frozen=True, slots=True)
class AccountView:
    scope_node_id: uuid.UUID
    gateway: str
    has_secret: bool
    secret_hint: str | None  # last four characters only
    webhook_path: str
    channels: list[str]
    bank_name: str | None
    account_name: str | None
    account_number: str | None
    instructions: str | None


def _aview(a: PaymentAccount) -> AccountView:
    return AccountView(
        a.scope_node_id,
        a.gateway,
        a.secret_enc is not None,
        a.secret_hint,
        f"/v1/payments/webhooks/paystack/{a.webhook_key}",
        list(a.channels),
        a.bank_name,
        a.account_name,
        a.account_number,
        a.instructions,
    )


@dataclass(frozen=True, slots=True)
class AccountIn:
    channels: list[str]
    secret_key: str | None = None  # None keeps the stored secret
    bank_name: str | None = None
    account_name: str | None = None
    account_number: str | None = None
    instructions: str | None = None


async def _account_at(session: AsyncSession, scope_id: uuid.UUID) -> PaymentAccount | None:
    return (
        await session.execute(
            select(PaymentAccount).where(PaymentAccount.scope_node_id == scope_id)
        )
    ).scalar_one_or_none()


async def account(session: AsyncSession, scope_id: uuid.UUID) -> AccountView | None:
    a = await _account_at(session, scope_id)
    return _aview(a) if a else None


async def set_account(
    session: AsyncSession, cipher: FieldCipher, scope_id: uuid.UUID, data: AccountIn
) -> AccountView:
    """Set where this school's money goes. The secret is stored encrypted and never shown
    again; only its last four characters are kept in clear, to recognise it."""
    ctx = current_context()
    node = await governance.get_scope_node(session, scope_id)
    if node.tenant_id != ctx.tenant_id:
        # A private school's root sits under its LGEA, but its money is the school's own
        # business: only the school (its tenant) sets where it goes.
        raise Forbidden("only the school itself sets where its money goes")
    chosen = list(dict.fromkeys(data.channels))
    if not chosen or any(c not in CHANNELS for c in chosen):
        raise ValidationFailed("choose card, bank transfer or cash deposit (one or more)")
    secret = (data.secret_key or "").strip() or None
    if secret is not None and not SECRET.match(secret):
        raise ValidationFailed("the gateway secret key looks like sk_live_… or sk_test_…")
    bank = (data.bank_name or "").strip() or None
    name = (data.account_name or "").strip() or None
    number = (data.account_number or "").strip() or None
    if number is not None and not NUBAN.match(number):
        raise ValidationFailed("the account number is the bank's 10-digit NUBAN")
    a = await _account_at(session, scope_id)
    if a is None:
        a = PaymentAccount(
            id=uuid7(),
            tenant_id=ctx.tenant_id,
            scope_node_id=scope_id,
            webhook_key=secrets.token_urlsafe(24),
            channels=[],
        )
        session.add(a)
    if secret is not None:
        a.secret_enc = cipher.encrypt(
            secret, tenant_id=a.tenant_id, table=TABLE, column=COLUMN, row_id=a.id
        )
        a.secret_hint = secret[-4:]
    if "card" in chosen and a.secret_enc is None:
        raise ValidationFailed(
            "card payments need the school's own gateway secret key",
            next_action="Add the secret key from the school's Paystack account.",
        )
    if ({"bank_transfer", "cash_deposit"} & set(chosen)) and not (bank and name and number):
        raise ValidationFailed("transfers and deposits need the bank, account name and number")
    a.channels = chosen
    a.bank_name, a.account_name, a.account_number = bank, name, number
    a.instructions = (data.instructions or "").strip()[:500] or None
    await session.flush()
    return _aview(a)


# ----------------------------------------------------- changes that move money (ADR-062)


@dataclass(frozen=True, slots=True)
class ChangeView:
    id: uuid.UUID
    scope_node_id: uuid.UUID
    status: str
    channels: list[str]
    new_secret_hint: str | None  # last four characters of a proposed new secret, if any
    bank_name: str | None
    account_name: str | None
    account_number: str | None
    instructions: str | None
    requested_by: uuid.UUID | None
    requested_at: datetime
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    first_set_up: bool


def _change_view(c: PaymentAccountChange, first: bool) -> ChangeView:
    return ChangeView(
        c.id, c.scope_node_id, c.status, list(c.channels), c.secret_hint, c.bank_name,
        c.account_name, c.account_number, c.instructions, c.requested_by, c.requested_at,
        c.decided_by, c.decided_at, c.decision_note, first,
    )  # fmt: skip


def _clean(data: AccountIn) -> AccountIn:
    """The same checks ``set_account`` makes, before anything is stored."""
    chosen = list(dict.fromkeys(data.channels))
    if not chosen or any(c not in CHANNELS for c in chosen):
        raise ValidationFailed("choose card, bank transfer or cash deposit (one or more)")
    secret = (data.secret_key or "").strip() or None
    if secret is not None and not SECRET.match(secret):
        raise ValidationFailed("the gateway secret key looks like sk_live_… or sk_test_…")
    number = (data.account_number or "").strip() or None
    if number is not None and not NUBAN.match(number):
        raise ValidationFailed("the account number is the bank's 10-digit NUBAN")
    return AccountIn(
        chosen,
        secret,
        (data.bank_name or "").strip() or None,
        (data.account_name or "").strip() or None,
        number,
        (data.instructions or "").strip()[:500] or None,
    )


def moves_money(current: PaymentAccount | None, data: AccountIn) -> bool:
    """Whether a change alters where money goes: the first set-up, a new secret, or a different
    bank account. Choosing channels or rewording the instructions does not."""
    if current is None or data.secret_key is not None:
        return True
    return (data.bank_name, data.account_name, data.account_number) != (
        current.bank_name,
        current.account_name,
        current.account_number,
    )


async def propose_account(
    session: AsyncSession, cipher: FieldCipher, scope_id: uuid.UUID, data: AccountIn
) -> AccountView | ChangeView:
    """Change the payment account. A change that moves money waits for a second officer;
    anything else is applied at once."""
    ctx = current_context()
    node = await governance.get_scope_node(session, scope_id)
    if node.tenant_id != ctx.tenant_id:
        raise Forbidden("only the school itself sets where its money goes")
    clean = _clean(data)
    current = await _account_at(session, scope_id)
    if not moves_money(current, clean):
        return await set_account(session, cipher, scope_id, clean)
    has_secret = clean.secret_key is not None or (current is not None and current.secret_enc)
    if "card" in clean.channels and not has_secret:
        raise ValidationFailed(
            "card payments need the school's own gateway secret key",
            next_action="Add the secret key from the school's Paystack account.",
        )
    if ({"bank_transfer", "cash_deposit"} & set(clean.channels)) and not (
        clean.bank_name and clean.account_name and clean.account_number
    ):
        raise ValidationFailed("transfers and deposits need the bank, account name and number")
    waiting = (
        await session.execute(
            select(PaymentAccountChange.id).where(
                PaymentAccountChange.scope_node_id == scope_id,
                PaymentAccountChange.status == "pending",
            )
        )
    ).first()
    if waiting:
        raise Conflict(
            "a change to this payment account is already waiting for approval",
            next_action="Ask an approver to decide it first.",
        )
    c = PaymentAccountChange(
        id=uuid7(),
        tenant_id=ctx.tenant_id,
        scope_node_id=scope_id,
        channels=clean.channels,
        bank_name=clean.bank_name,
        account_name=clean.account_name,
        account_number=clean.account_number,
        instructions=clean.instructions,
        requested_by=ctx.user_id,
    )
    if clean.secret_key is not None:
        c.secret_enc = cipher.encrypt(
            clean.secret_key, tenant_id=c.tenant_id, table=CHANGE_TABLE, column=COLUMN,
            row_id=c.id,
        )  # fmt: skip
        c.secret_hint = clean.secret_key[-4:]
    session.add(c)
    await session.flush()
    approvers = await iam.users_with(session, "finance:approve", scope_id)
    what = "set up" if current is None else "changed"
    await notifications.notify(
        session, approvers | ({ctx.user_id} if ctx.user_id else set()), category="fees",
        title=f"Payment account to be {what}: approval needed",
        body="Where the school's money goes is to change. It takes effect only once approved; "
        "if you did not expect this, reject it.",
        link="/app/fees/channels", source=("payment_account_change", c.id),
    )  # fmt: skip
    return _change_view(c, current is None)


async def account_changes(
    session: AsyncSession, scope_id: uuid.UUID, *, waiting_only: bool = True
) -> list[ChangeView]:
    stmt = (
        select(PaymentAccountChange)
        .where(PaymentAccountChange.scope_node_id == scope_id)
        .order_by(PaymentAccountChange.requested_at.desc())
    )
    if waiting_only:
        stmt = stmt.where(PaymentAccountChange.status == "pending")
    first = await _account_at(session, scope_id) is None
    return [_change_view(c, first) for c in (await session.execute(stmt)).scalars()]


async def decide_account_change(
    session: AsyncSession,
    cipher: FieldCipher,
    change_id: uuid.UUID,
    approve: bool,
    note: str | None = None,
) -> ChangeView:
    """Approve or reject a proposed change. Never by the officer who proposed it. Approved, it
    is applied; a new secret also gets a new webhook address, so notices signed with the old
    account's secret stop arriving."""
    ctx = current_context()
    c = (
        await session.execute(
            select(PaymentAccountChange)
            .where(PaymentAccountChange.id == change_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("payment account change not found")
    if c.status != "pending":
        raise Conflict("this change is already decided")
    if approve and c.requested_by is not None and c.requested_by == ctx.user_id:
        # Never one's own, unless the school has nobody else who can approve: then only after
        # the waiting time, so a stolen session cannot redirect the money at once.
        others = await iam.users_with(session, "finance:approve", c.scope_node_id) - {ctx.user_id}
        if others or utcnow() - c.requested_at < SOLE_OFFICER_WAIT:
            raise Forbidden(
                "someone other than the officer who proposed it approves the change",
                next_action="Ask another approver."
                if others
                else "With no other approver, confirm it yourself after 24 hours.",
            )
    why = " ".join((note or "").split()) or None
    if not approve and (why is None or len(why) < 5):
        raise ValidationFailed("say why the change is rejected")
    current = await _account_at(session, c.scope_node_id)
    first = current is None
    secret = (
        cipher.decrypt(
            c.secret_enc, tenant_id=c.tenant_id, table=CHANGE_TABLE, column=COLUMN, row_id=c.id
        )
        if c.secret_enc is not None
        else None
    )
    c.status = "approved" if approve else "rejected"
    c.decided_by, c.decided_at, c.decision_note = ctx.user_id, utcnow(), why
    c.secret_enc = None  # applied or dropped: never kept twice
    if approve:
        had_secret = current is not None and current.secret_enc is not None
        await set_account(
            session, cipher, c.scope_node_id,
            AccountIn(list(c.channels), secret, c.bank_name, c.account_name, c.account_number,
                      c.instructions),
        )  # fmt: skip
        if secret is not None and had_secret:
            a = await _account_at(session, c.scope_node_id)
            assert a is not None
            a.webhook_key = secrets.token_urlsafe(24)
    await session.flush()
    return _change_view(c, first)


def gateway_secret(cipher: FieldCipher, a: PaymentAccount) -> str | None:
    if a.secret_enc is None:
        return None
    return cipher.decrypt(
        a.secret_enc, tenant_id=a.tenant_id, table=TABLE, column=COLUMN, row_id=a.id
    )


async def account_for_invoice(
    session: AsyncSession, invoice_id: uuid.UUID
) -> tuple[PaymentAccount | None, bool]:
    """The account an invoice is paid into (the school's), and whether the school is private.
    A private school's money never goes to a platform account."""
    inv = (
        await session.execute(
            select(Invoice.institution_id)
            .where(Invoice.id == invoice_id)
            .execution_options(**BYPASS)
        )
    ).scalar_one()
    inst = (
        await session.execute(
            select(Institution).where(Institution.id == inv).execution_options(**BYPASS)
        )
    ).scalar_one()
    a = (
        await session.execute(
            select(PaymentAccount)
            .where(
                PaymentAccount.tenant_id == inst.tenant_id,
                PaymentAccount.scope_node_id == inst.scope_node_id,
            )
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()
    return a, inst.ownership == "private"


async def has_own_account(session: AsyncSession, tenant_id: uuid.UUID, scope_id: uuid.UUID) -> bool:
    """Whether payments at this scope go to an account of its own (with its own secret)."""
    return (
        await session.execute(
            select(PaymentAccount.id)
            .where(
                PaymentAccount.tenant_id == tenant_id,
                PaymentAccount.scope_node_id == scope_id,
                PaymentAccount.secret_enc.is_not(None),
            )
            .execution_options(**BYPASS)
        )
    ).first() is not None


async def payment_status(session: AsyncSession, gateway_ref: str) -> str:
    return (
        await session.execute(select(Payment.status).where(Payment.gateway_ref == gateway_ref))
    ).scalar_one()


async def by_webhook_key(session: AsyncSession, key: str) -> PaymentAccount | None:
    return (
        await session.execute(
            select(PaymentAccount)
            .where(PaymentAccount.webhook_key == key)
            .execution_options(**BYPASS)
        )
    ).scalar_one_or_none()


# --------------------------------------------------------------------------- invoice options


@dataclass(frozen=True, slots=True)
class Option:
    channel: str
    reference: str  # quote this with the payment
    instructions: str


async def options(
    session: AsyncSession, invoice_id: uuid.UUID, platform_card: bool
) -> list[Option]:
    """How a family can pay this invoice. ``platform_card``: a government school without its own
    account still takes cards through the State's gateway (ADR-033)."""
    inv = await bil._invoice(session, invoice_id)
    a, private = await account_for_invoice(session, invoice_id)
    chosen = list(a.channels) if a else []
    out: list[Option] = []
    if "card" in chosen or (a is None and platform_card and not private):
        out.append(Option("card", inv.number, "Pay by card or bank app on the payment page."))
    bank = f"{a.bank_name}, {a.account_name}, account {a.account_number}" if a else ""
    extra = f" {a.instructions}" if a and a.instructions else ""
    if a and "bank_transfer" in chosen:
        out.append(
            Option(
                "bank_transfer",
                inv.number,
                f"Transfer to {bank}, with {inv.number} as the narration. Then tell the school "
                f"the transfer reference.{extra}",
            )
        )
    if a and "cash_deposit" in chosen:
        out.append(
            Option(
                "cash_deposit",
                inv.number,
                f"Pay cash at any branch of {a.bank_name} into {a.account_name}, account "
                f"{a.account_number}, quoting {inv.number}. Then tell the school the teller "
                f"number.{extra}",
            )
        )
    return out


# --------------------------------------------------------------------------- deposit claims


def sniff(data: bytes) -> str | None:
    for mime, magics in PROOF_TYPES.items():
        if any(data.startswith(m) for m in magics):
            return mime
    return None


@dataclass(frozen=True, slots=True)
class ClaimIn:
    channel: str
    amount_minor: int
    reference: str
    paid_on: date
    payer_name: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimView:
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    learner_id: uuid.UUID
    channel: str
    amount_minor: int
    currency: str
    reference: str
    paid_on: date
    payer_name: str | None
    has_proof: bool
    proof_scan: str | None
    status: str
    recorded_by: uuid.UUID | None
    decided_by: uuid.UUID | None
    reason: str | None
    receipt_number: str | None


async def _cview(session: AsyncSession, c: DepositClaim) -> ClaimView:
    number = (
        await session.execute(
            select(Invoice.number).where(Invoice.id == c.invoice_id).execution_options(**BYPASS)
        )
    ).scalar_one()
    receipt = None
    if c.payment_id:
        receipt = (
            await session.execute(select(Payment.receipt_number).where(Payment.id == c.payment_id))
        ).scalar_one_or_none()
    return ClaimView(
        c.id, c.invoice_id, number, c.learner_id, c.channel, c.amount_minor, c.currency,
        c.reference, c.paid_on, c.payer_name, c.proof_key is not None, c.proof_scan, c.status,
        c.recorded_by, c.decided_by, c.reason, receipt,
    )  # fmt: skip


async def record_claim(
    session: AsyncSession,
    store: BlobStore,
    scanner: Scanner,
    invoice_id: uuid.UUID,
    data: ClaimIn,
    proof: bytes | None,
) -> ClaimView:
    """A family or the bursar says a transfer or deposit was made. Nothing is paid yet."""
    ctx = current_context()
    inv = await bil._invoice(session, invoice_id)
    a, _private = await account_for_invoice(session, invoice_id)
    if a is None or data.channel not in a.channels:
        raise ValidationFailed("this school does not take payments this way")
    if inv.status != "open" or bil.balance(inv) <= 0:
        raise Conflict("this invoice has nothing to pay")
    if data.amount_minor <= 0:
        raise ValidationFailed("a payment is more than zero")
    ref = data.reference.strip().upper()
    if not REFERENCE.match(ref):
        raise ValidationFailed("give the bank's transfer or teller reference")
    if data.paid_on > today() or data.paid_on < today() - timedelta(days=90):
        raise ValidationFailed("the payment date is in the last 90 days")
    taken = (
        await session.execute(
            select(DepositClaim.id)
            .where(DepositClaim.tenant_id == inv.tenant_id, DepositClaim.reference == ref)
            .execution_options(**BYPASS)
        )
    ).first() or (
        await session.execute(
            select(Payment.id)
            .where(Payment.tenant_id == inv.tenant_id, Payment.gateway_ref == ref)
            .execution_options(**BYPASS)
        )
    ).first()
    if taken:
        raise Conflict("a payment with this reference is already recorded")
    c = DepositClaim(
        tenant_id=inv.tenant_id,
        scope_node_id=inv.scope_node_id,
        institution_id=inv.institution_id,
        invoice_id=inv.id,
        learner_id=inv.learner_id,
        channel=data.channel,
        amount_minor=data.amount_minor,
        currency=inv.currency,
        reference=ref,
        paid_on=data.paid_on,
        payer_name=(data.payer_name or "").strip()[:120] or None,
        recorded_by=ctx.user_id,
    )
    if proof is not None:
        if not proof or len(proof) > MAX_PROOF_BYTES:
            raise ValidationFailed("the proof is a PDF, JPEG or PNG of at most 5 MB")
        mime = sniff(proof)
        if mime is None:
            raise ValidationFailed("the proof is a PDF, JPEG or PNG of at most 5 MB")
        try:
            result = await scanner.scan(proof)
            if not result.clean:
                raise ValidationFailed("the proof contains malware and was refused")
            c.proof_scan = "clean"
        except ScannerUnavailable:
            c.proof_scan = "pending"
        sha = hashlib.sha256(proof).hexdigest()
        c.proof_key = f"{inv.tenant_id}/deposit/{uuid7()}-{sha[:12]}"
        c.proof_mime = mime
        await store.put(c.proof_key, proof, content_type=mime, sha256=sha)
    session.add(c)
    await session.flush()
    bil._emit(session, c, "deposit_claim", events.DEPOSIT_RECORDED, channel=c.channel,
              amount=c.amount_minor)  # fmt: skip
    staff = await iam.users_with(session, "payment:record", inv.scope_node_id)
    await notifications.notify(
        session, staff - ({ctx.user_id} if ctx.user_id else set()), category="fees",
        title=f"Deposit to authorise: {inv.number}",
        body=f"{bil.naira(c.amount_minor)} by {c.channel.replace('_', ' ')}, reference {ref}.",
        link="/app/fees/deposits", source=("deposit_claim", c.id),
    )  # fmt: skip
    await session.flush()
    return await _cview(session, c)


async def _claim(session: AsyncSession, claim_id: uuid.UUID) -> DepositClaim:
    c = (
        await session.execute(
            select(DepositClaim).where(DepositClaim.id == claim_id).with_for_update()
        )
    ).scalar_one_or_none()
    if c is None:
        raise NotFound("deposit not found")
    return c


async def decide_claim(
    session: AsyncSession, claim_id: uuid.UUID, *, approve: bool, reason: str | None
) -> ClaimView:
    """A finance officer authorises (or rejects) a deposit. The person who recorded it cannot.
    Authorising makes the payment, its receipt, its ledger entries and the family's notice."""
    ctx = current_context()
    c = await _claim(session, claim_id)
    if c.status != "pending":
        raise Conflict(f"this deposit is already {c.status}")
    if c.recorded_by is not None and c.recorded_by == ctx.user_id:
        raise Forbidden(
            "you recorded this deposit, so someone else must authorise it",
            next_action="Ask another finance officer.",
        )
    if not approve and not (reason and reason.strip()):
        raise ValidationFailed("give the reason for rejecting")
    c.decided_by, c.decided_at = ctx.user_id, utcnow()
    c.reason = (reason or "").strip()[:300] or None
    if approve:
        payment = await bil.record_payment(
            session,
            c.institution_id,
            bil.PaymentIn(
                "bank_transfer" if c.channel == "bank_transfer" else "cash",
                c.amount_minor,
                gateway_ref=c.reference,
                reference=None,
                learner_id=c.learner_id,
                invoice_id=c.invoice_id,
                payer_name=c.payer_name,
                received_on=c.paid_on,
            ),
        )
        c.payment_id, c.status = payment.id, "authorised"
        event = events.DEPOSIT_AUTHORISED
    else:
        c.status = "rejected"
        event = events.DEPOSIT_REJECTED
        families = await notifications.guardian_users(session, {c.learner_id})
        await notifications.notify(
            session, families.get(c.learner_id, set()), category="fees",
            title=f"Payment not confirmed: {c.reference}",
            body=f"The school could not confirm your payment: {c.reason}",
            link="/app/fees", source=("deposit_claim", c.id),
        )  # fmt: skip
    await session.flush()
    bil._emit(session, c, "deposit_claim", event, reference=c.reference)
    return await _cview(session, c)


async def claims(
    session: AsyncSession, institution_id: uuid.UUID, status: str | None = "pending"
) -> list[ClaimView]:
    stmt = (
        select(DepositClaim)
        .where(DepositClaim.institution_id == institution_id)
        .order_by(DepositClaim.created_at)
        .limit(500)
    )
    if status:
        stmt = stmt.where(DepositClaim.status == status)
    return [await _cview(session, c) for c in (await session.execute(stmt)).scalars()]


async def claims_for_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> list[ClaimView]:
    rows = (
        await session.execute(
            select(DepositClaim)
            .where(DepositClaim.invoice_id == invoice_id)
            .order_by(DepositClaim.created_at)
        )
    ).scalars()
    return [await _cview(session, c) for c in rows]


async def proof(session: AsyncSession, store: BlobStore, claim_id: uuid.UUID) -> tuple[str, bytes]:
    c = await _claim(session, claim_id)
    if c.proof_key is None:
        raise NotFound("no proof was attached")
    if c.proof_scan != "clean":
        raise Conflict("the proof is still being checked for malware", next_action="Try later.")
    assert c.proof_mime is not None
    return c.proof_mime, await store.get(c.proof_key)


async def scan_pending_proofs(session: AsyncSession, store: BlobStore, scanner: Scanner) -> int:
    from syntegra.core.context import RequestContext, use_context

    done = 0
    rows = (
        await session.execute(
            select(DepositClaim)
            .where(DepositClaim.proof_scan == "pending")
            .limit(50)
            .execution_options(**BYPASS)
        )
    ).scalars()
    for c in rows:
        assert c.proof_key is not None
        try:
            result = await scanner.scan(await store.get(c.proof_key))
        except ScannerUnavailable:
            return done
        with use_context(RequestContext(c.tenant_id, c.scope_node_id, None, system=True)):
            if result.clean:
                c.proof_scan = "clean"
            else:  # never opened: the key is dropped, the claim stays for the bursar to reject
                c.proof_key = c.proof_mime = c.proof_scan = None
            await session.flush()
        done += 1
    return done


# --------------------------------------------------------------------------- webhooks


async def automatic_transfer(
    session: AsyncSession, account: PaymentAccount, gateway_ref: str, invoice_number: str,
    amount_minor: int, currency: str, payer: str | None,
) -> bil.PaymentView | None:  # fmt: skip
    """A verified transfer into the school's virtual account naming an invoice: receipted at
    once. Partial payments are allocated; anything above the balance waits as unallocated money.
    Returns None when the invoice is not this account's (nothing is credited)."""
    inv = (
        await session.execute(
            select(Invoice).where(
                Invoice.tenant_id == account.tenant_id,
                Invoice.number == invoice_number.strip().upper(),
            )
        )
    ).scalar_one_or_none()
    if inv is None or inv.scope_node_id != account.scope_node_id:
        return None
    if currency != inv.currency:
        raise ValidationFailed("the transfer's currency is not the invoice's: not applied")
    existing = (
        await session.execute(select(Payment).where(Payment.gateway_ref == gateway_ref))
    ).scalar_one_or_none()
    if existing is not None:
        return await bil._pview(session, existing)  # delivered twice: credited once
    return await bil.record_payment(
        session,
        inv.institution_id,
        bil.PaymentIn(
            "bank_transfer", amount_minor, gateway_ref=gateway_ref, reference=inv.number,
            learner_id=inv.learner_id, invoice_id=inv.id, payer_name=payer,
        ),
    )  # fmt: skip


# --------------------------------------------------------------------------- reconciliation


@dataclass
class ChannelLine:
    channel: str
    confirmed: int = 0
    confirmed_minor: int = 0


@dataclass
class Reconciliation:
    institution_id: uuid.UUID
    on: date
    by_channel: list[ChannelLine] = field(default_factory=list)
    pending_online: int = 0
    pending_deposits: int = 0
    pending_deposits_minor: int = 0
    unallocated: int = 0
    unallocated_minor: int = 0
    flags: list[str] = field(default_factory=list)


async def reconciliation(
    session: AsyncSession, institution_id: uuid.UUID, on: date
) -> Reconciliation:
    """One school's day: confirmed money by channel, and what is still pending or unmatched."""
    inst = await bil._institution(session, institution_id)
    start = datetime.combine(on, time.min)
    end = start + timedelta(days=1)
    out = Reconciliation(institution_id, on)
    lines: dict[str, ChannelLine] = defaultdict(lambda: ChannelLine(""))
    rows = await session.execute(
        select(Payment.channel, func.count(Payment.id), func.sum(Payment.amount_minor))
        .where(
            Payment.scope_node_id == inst.scope_node_id,
            Payment.status == "confirmed",
            Payment.confirmed_at >= start,
            Payment.confirmed_at < end,
        )
        .group_by(Payment.channel)
    )
    for channel, n, total in rows.all():
        line = lines[channel]
        line.channel, line.confirmed, line.confirmed_minor = channel, int(n), int(total or 0)
    out.by_channel = sorted(lines.values(), key=lambda x: x.channel)
    out.pending_online = int(
        (
            await session.execute(
                select(func.count(Payment.id)).where(
                    Payment.scope_node_id == inst.scope_node_id,
                    Payment.status == "pending",
                    Payment.received_at < end,
                )
            )
        ).scalar_one()
    )
    n, total = (
        await session.execute(
            select(func.count(DepositClaim.id), func.sum(DepositClaim.amount_minor)).where(
                DepositClaim.institution_id == institution_id, DepositClaim.status == "pending"
            )
        )
    ).one()
    out.pending_deposits, out.pending_deposits_minor = int(n), int(total or 0)
    n, total = (
        await session.execute(
            select(func.count(Payment.id), func.sum(Payment.unallocated_minor)).where(
                Payment.scope_node_id == inst.scope_node_id,
                Payment.status == "confirmed",
                Payment.unallocated_minor > 0,
            )
        )
    ).one()
    out.unallocated, out.unallocated_minor = int(n), int(total or 0)
    if out.pending_deposits:
        out.flags.append(f"{out.pending_deposits} deposits wait for authorisation")
    if out.unallocated:
        out.flags.append(f"{out.unallocated} payments are not matched to an invoice")
    if out.pending_online:
        out.flags.append(f"{out.pending_online} online payments were started and not confirmed")
    return out


# --------------------------------------------------------------------------- totals


@dataclass
class Totals:
    invoiced_minor: int = 0
    collected_minor: int = 0
    outstanding_minor: int = 0
    overdue_minor: int = 0
    invoices: int = 0


async def totals(
    session: AsyncSession, institution_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Totals]:
    """Fees, collections and arrears per institution, as figures only (for a provider's own
    schools and the authority's dashboard): no learner, payer or payment detail."""
    out: dict[uuid.UUID, Totals] = {}
    if not institution_ids:
        return out
    on = today()
    rows = await session.execute(
        select(
            Invoice.institution_id,
            Invoice.status,
            Invoice.due_on < on,
            func.count(Invoice.id),
            func.sum(Invoice.liability_minor),
            func.sum(Invoice.paid_minor),
            func.sum(Invoice.credited_minor),
        )
        .where(Invoice.institution_id.in_(institution_ids), Invoice.status != "void")
        .group_by(Invoice.institution_id, Invoice.status, Invoice.due_on < on)
        .execution_options(**BYPASS)
    )
    for inst, status, past_due, n, owed, paid, credited in rows.all():
        t = out.setdefault(inst, Totals())
        owed, paid, credited = int(owed or 0), int(paid or 0), int(credited or 0)
        t.invoices += int(n)
        t.invoiced_minor += owed
        t.collected_minor += paid
        left = max(owed - paid - credited, 0) if status == "open" else 0
        t.outstanding_minor += left
        t.overdue_minor += left if past_due else 0
    return out
