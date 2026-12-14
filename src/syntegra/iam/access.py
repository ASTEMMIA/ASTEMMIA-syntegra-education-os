"""Staff access and privileges (ADR-057).

Every member of staff, teaching and non-teaching, and every education administrator signs in
with an account of their own and holds the roles their work needs, at the place they work:

* **Accounts** are made from the staff member's HR record (so a person, not an email address,
  holds them), one per person in an organisation, signed in through the State's sign-in with a
  second factor. The person is sent an invitation.
* **Roles** are granted at a scope (a school, an LGEA, a board, the State), for a period if
  wished. Who may grant what is fixed here, never wider than the granter's own place:
  a school's administrator grants the school's staff roles; the head also the school
  administrator; an education administrator the staff roles of the schools beneath them, works
  officers and fellow education administrators; the State everything else, heads included.
  Nobody grants a role whose clearance is above their own, and nobody changes their own access.
* **Administrator roles** (those that manage people, money or personal data) take effect only
  when a second administrator approves them.
* **Suspending** an account stops it at once (every request checks it). When employment ends
  (HR), the account is suspended and every role withdrawn.

Accounts for parents and students are made elsewhere (ADR-030, ADR-039) and never hold staff
roles.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.iam import api as iam
from syntegra.iam.baseline import BASELINE, PERMISSIONS, ROLES
from syntegra.iam.domain import Clearance, role_clearance
from syntegra.iam.models import AccessGrant, AccessRequest, AppUser, AuthSession, Role

# --------------------------------------------------------------------------- the rules

GROUPS: dict[str, tuple[str, ...]] = {
    "teaching": ("TCH", "PAST", "DSL", "SENCO"),
    "non_teaching": ("NTS", "REG", "FINO", "REC", "WRK", "CAPT"),
    "leadership": ("HEAD", "IADM"),
    "administration": (
        "EDA",
        "HRO",
        "INSP",
        "CURA",
        "CERT",
        "SSEN",
        "ARCH",
        "DPO",
        "AEO",
        "STA",
    ),
}
GROUP_NAMES = {
    "teaching": "Teaching staff",
    "non_teaching": "Non-teaching staff",
    "leadership": "School leadership",
    "administration": "Education administration",
}
STAFF_ROLES = frozenset(r for rs in GROUPS.values() for r in rs)
SCHOOL_ROLES = frozenset(GROUPS["teaching"]) | {"NTS", "REG", "FINO", "REC"}
# Which roles each administrator role may grant (beneath the place it is held).
DELEGATION: dict[str, frozenset[str]] = {
    "IADM": SCHOOL_ROLES,
    "HEAD": SCHOOL_ROLES | {"IADM"},
    # Heads and school administrators hold more than an education administrator may give:
    # the State (or its board) grants those.
    "EDA": SCHOOL_ROLES | {"WRK", "EDA"},
    "STA": STAFF_ROLES,
}
# Roles that manage people, money or personal data: a second administrator approves.
FOUR_EYES = frozenset({"HEAD", "IADM", "EDA", "STA", "HRO", "DPO", "FINO", "ARCH"})
LEARNER_ROLES = frozenset({"PAR", "STU"})
MAX_YEARS = 5


def _clearance(role: str) -> Clearance:
    return role_clearance(BASELINE[role], PERMISSIONS)


@dataclass(frozen=True, slots=True)
class RoleCard:
    code: str
    name: str
    group: str
    group_name: str
    clearance: int
    approval: bool  # needs a second administrator
    permissions: list[tuple[str, str, str]]  # code, what it allows, Y or P (in part)


def catalogue() -> list[RoleCard]:
    """Every staff role and what it allows, in plain words."""
    out = []
    for group, codes in GROUPS.items():
        for code in codes:
            perms = sorted((p, PERMISSIONS[p].label, c.value) for p, c in BASELINE[code].items())
            out.append(
                RoleCard(
                    code,
                    ROLES[code],
                    group,
                    GROUP_NAMES[group],
                    int(_clearance(code)),
                    code in FOUR_EYES,
                    perms,
                )
            )
    return out


# --------------------------------------------------------------------------- authority


async def _live_grants(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[AccessGrant, str]]:
    d = today()
    return [
        (g, code)
        for g, code in (
            await session.execute(
                select(AccessGrant, Role.code)
                .join(Role, Role.id == AccessGrant.role_id)
                .where(AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None))
            )
        ).all()
        if g.valid_from <= d and (g.valid_to is None or g.valid_to >= d)
    ]


async def authority(session: AsyncSession, scope_id: uuid.UUID) -> set[str]:
    """The roles the caller may grant at this scope: from their administrator roles held there
    or above it, never beyond their own clearance."""
    ctx = current_context()
    if ctx.user_id is None:
        return set()
    chain = await governance.ancestor_ids(session, scope_id) | {scope_id}
    may: set[str] = set()
    for g, code in await _live_grants(session, ctx.user_id):
        if g.tenant_id == ctx.tenant_id and g.scope_node_id in chain and code in DELEGATION:
            may |= DELEGATION[code]
    if not may:
        return set()
    mine = await iam.effective_clearance(session, ctx.user_id)
    return {r for r in may if _clearance(r) <= mine}


async def _require(session: AsyncSession, role: str, scope_id: uuid.UUID) -> None:
    if role not in STAFF_ROLES:
        raise ValidationFailed(f"{role} is not a staff role")
    if role not in await authority(session, scope_id):
        raise Forbidden(
            f"you cannot grant {ROLES[role]} here",
            next_action="Ask an administrator over this place.",
        )


async def _scope_in_tenant(session: AsyncSession, scope_id: uuid.UUID) -> None:
    ctx = current_context()
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    if not await governance.is_within(session, root, scope_id):
        raise NotFound("place not found")


async def _user(session: AsyncSession, user_id: uuid.UUID) -> AppUser:
    u = await session.get(AppUser, user_id)
    if u is None or u.tenant_id != current_context().tenant_id:
        raise NotFound("account not found")
    return u


def _not_me(user_id: uuid.UUID) -> None:
    if user_id == current_context().user_id:
        raise Forbidden(
            "you cannot change your own access", next_action="Ask another administrator."
        )


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class GrantRow:
    id: uuid.UUID
    role: str
    role_name: str
    scope_node_id: uuid.UUID
    place: str
    valid_from: date
    valid_to: date | None


@dataclass(frozen=True, slots=True)
class RequestRow:
    id: uuid.UUID
    user_id: uuid.UUID
    person: str
    role: str
    role_name: str
    scope_node_id: uuid.UUID
    place: str
    valid_to: date | None
    reason: str
    status: str
    requested_by: str | None
    requested_at: datetime
    decided_by: str | None = None
    decision_note: str | None = None
    mine: bool = False


@dataclass(frozen=True, slots=True)
class StaffAccess:
    staff_id: uuid.UUID
    staff_number: str
    name: str
    category: str  # teaching | non_teaching
    position: str | None
    place: str | None
    place_scope_id: uuid.UUID | None
    user_id: uuid.UUID | None
    login: str | None
    account_status: str | None  # active | suspended | None (no account)
    last_sign_in: datetime | None
    grants: list[GrantRow] = field(default_factory=list)
    pending: list[RequestRow] = field(default_factory=list)


async def _places(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    return {i: (await governance.get_scope_node(session, i)).name for i in set(ids)}


async def _grant_rows(session: AsyncSession, user_id: uuid.UUID) -> list[GrantRow]:
    live = await _live_grants(session, user_id)
    names = await _places(session, [g.scope_node_id for g, _ in live])
    return [
        GrantRow(
            g.id,
            code,
            ROLES.get(code, code),
            g.scope_node_id,
            names[g.scope_node_id],
            g.valid_from,
            g.valid_to,
        )
        for g, code in sorted(live, key=lambda x: (x[1], x[0].valid_from))
    ]


async def _request_rows(session: AsyncSession, rows: list[AccessRequest]) -> list[RequestRow]:
    ctx = current_context()
    people = await iam.user_names(
        session,
        ctx.tenant_id,
        list(
            {r.user_id for r in rows}
            | {r.requested_by for r in rows}
            | {r.decided_by for r in rows if r.decided_by}
        ),
    )
    places = await _places(session, [r.scope_node_id for r in rows])
    return [
        RequestRow(
            r.id,
            r.user_id,
            people.get(r.user_id, ""),
            r.role_code,
            ROLES.get(r.role_code, r.role_code),
            r.scope_node_id,
            places[r.scope_node_id],
            r.valid_to,
            r.reason,
            r.status,
            people.get(r.requested_by),
            r.requested_at,
            people.get(r.decided_by) if r.decided_by else None,
            r.decision_note,
            r.requested_by == ctx.user_id,
        )
        for r in rows
    ]


async def _last_sign_in(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    if not ids:
        return {}
    rows = await session.execute(
        select(AuthSession.user_id, func.max(AuthSession.created_at))
        .where(AuthSession.user_id.in_(ids))
        .group_by(AuthSession.user_id)
    )
    return {u: at for u, at in rows.all()}


async def staff_access(
    session: AsyncSession,
    *,
    category: str | None = None,
    institution_id: uuid.UUID | None = None,
) -> list[StaffAccess]:
    """Staff in the caller's scope, with their account and roles."""
    from syntegra.hr import api as hr

    ctx = current_context()
    staff = await hr.nominal_roll(
        session, hr.RollFilter(institution_id=institution_id, category=category), limit=2000
    )
    users = {
        u.person_id: u
        for u in (
            await session.execute(
                select(AppUser).where(
                    AppUser.tenant_id == ctx.tenant_id,
                    AppUser.person_id.in_([s.person_id for s in staff]),
                )
            )
        ).scalars()
    }
    seen = await _last_sign_in(session, [u.id for u in users.values()])
    pending = list(
        (
            await session.execute(
                select(AccessRequest).where(
                    AccessRequest.tenant_id == ctx.tenant_id,
                    AccessRequest.status == "pending",
                    AccessRequest.user_id.in_([u.id for u in users.values()]),
                )
            )
        ).scalars()
    )
    req = await _request_rows(session, pending)
    out = []
    for s in sorted(staff, key=lambda x: (x.surname, x.first_name)):
        post = next((p for p in s.posts if p.is_primary and p.current), None)
        u = users.get(s.person_id)
        out.append(
            StaffAccess(
                s.id,
                s.staff_number,
                f"{s.first_name} {s.surname}",
                s.category,
                post.position if post else None,
                post.place_name if post else None,
                post.place_scope_id if post else None,
                u.id if u else None,
                u.login if u else None,
                u.status if u else None,
                seen.get(u.id) if u else None,
                await _grant_rows(session, u.id) if u else [],
                [r for r in req if u and r.user_id == u.id],
            )
        )
    return out


# --------------------------------------------------------------------------- accounts


@dataclass(frozen=True, slots=True)
class Assigned:
    grant_id: uuid.UUID | None  # granted now
    request_id: uuid.UUID | None  # waiting for a second administrator


async def create_account(
    session: AsyncSession,
    staff_id: uuid.UUID,
    email: str,
    *,
    sign_in_url: str,
    role: str | None = None,
    scope_id: uuid.UUID | None = None,
    reason: str | None = None,
) -> tuple[uuid.UUID, Assigned | None]:
    """An account for a member of staff in the caller's scope, with an invitation, and their
    first role at their place of work (or the place given)."""
    from email_validator import EmailNotValidError, validate_email

    from syntegra.hr import api as hr
    from syntegra.platform.email import queue_email

    ctx = current_context()
    staff = await hr.get_staff(session, staff_id)  # NotFound outside the caller's scope
    if staff.status != "active":
        raise Conflict("only a serving member of staff gets an account")
    post = next((p for p in staff.posts if p.is_primary and p.current), None)
    place = scope_id or (post.place_scope_id if post else None)
    if place is None:
        raise ValidationFailed("say where they work: they have no current post")
    if not await authority(session, place):
        raise Forbidden("you cannot give accounts here", next_action="Ask an administrator.")
    try:
        address = validate_email(email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise ValidationFailed(f"the email address is not valid: {exc}") from exc
    if (
        await session.execute(
            select(AppUser.id).where(
                AppUser.tenant_id == ctx.tenant_id, AppUser.person_id == staff.person_id
            )
        )
    ).first() is not None:
        raise Conflict("this member of staff already has an account")
    if await iam.user_by_login(session, ctx.tenant_id, address) is not None:
        raise Conflict("that email address already belongs to another account")
    view = await iam.create_user(
        session,
        tenant_id=ctx.tenant_id,
        login=address,
        display_name=f"{staff.first_name} {staff.surname}",
    )
    user = await _user(session, view.id)
    user.person_id = staff.person_id
    user.mfa_required = True
    await session.flush()
    done = None
    if role:
        done = await assign(
            session, user.id, role, place, reason=reason or "First role with the new account"
        )
    queue_email(
        session,
        tenant_id=ctx.tenant_id,
        purpose="staff-account",
        to=address,
        subject="Your Syntegra Education account",
        body=(
            f"Dear {user.display_name},\n\nYou have been given an account on Syntegra Education "
            f"for your work{f' at {post.place_name}' if post else ''}.\n\nSign in at "
            f"{sign_in_url} with this email address through your organisation's sign-in; you "
            "will be asked to set up a second factor the first time.\n\nIf you did not expect "
            "this, tell your school or office.\n"
        ),
    )
    return user.id, done


async def set_status(
    session: AsyncSession, user_id: uuid.UUID, *, active: bool, reason: str
) -> str:
    """Suspend an account (it stops at once) or restore it. Only by someone who may manage
    every role the account holds."""
    _not_me(user_id)
    u = await _user(session, user_id)
    why = (reason or "").strip()
    if not 5 <= len(why) <= 500:
        raise ValidationFailed("give the reason in 5 to 500 characters")
    live = await _live_grants(session, u.id)
    if any(code in LEARNER_ROLES for _, code in live):
        raise Forbidden("parent and student accounts are managed by their school")
    if not live and not await _staff_in_reach(session, u):
        raise NotFound("account not found")
    for g, code in live:
        if code not in await authority(session, g.scope_node_id):
            raise Forbidden(
                "this account holds a role you cannot manage",
                next_action="Ask an administrator over all its places.",
            )
    u.status = "active" if active else "suspended"
    await session.flush()
    return u.status


async def _staff_in_reach(session: AsyncSession, u: AppUser) -> bool:
    """The caller may manage this person's account: they serve at a place the caller
    administers."""
    from syntegra.hr import api as hr

    if u.person_id is None:
        return False
    place = await hr.serving_place(session, u.person_id)
    return place is not None and bool(await authority(session, place))


# --------------------------------------------------------------------------- roles


async def _staff_account(session: AsyncSession, u: AppUser) -> None:
    from syntegra.hr import api as hr

    if u.status != "active":
        raise Conflict("the account is suspended")
    if any(code in LEARNER_ROLES for _, code in await _live_grants(session, u.id)):
        raise Conflict("a parent or student account cannot hold staff roles")
    if u.person_id is None or await hr.serving_place(session, u.person_id) is None:
        raise Conflict(
            "roles are given to serving staff",
            next_action="Record them in HR first, then give them an account.",
        )


def _until(valid_to: date | None) -> date | None:
    if valid_to is not None and not today() <= valid_to <= today() + timedelta(
        days=366 * MAX_YEARS
    ):
        raise ValidationFailed(f"the end date is from today and within {MAX_YEARS} years")
    return valid_to


async def assign(
    session: AsyncSession,
    user_id: uuid.UUID,
    role: str,
    scope_id: uuid.UUID,
    *,
    valid_to: date | None = None,
    reason: str,
) -> Assigned:
    """Give a member of staff a role at a place: at once, or (for an administrator role) once a
    second administrator approves."""
    from syntegra.notifications import api as notifications

    ctx = current_context()
    _not_me(user_id)
    u = await _user(session, user_id)
    await _scope_in_tenant(session, scope_id)
    await _require(session, role, scope_id)
    await _staff_account(session, u)
    until = _until(valid_to)
    why = (reason or "").strip()
    if not 5 <= len(why) <= 500:
        raise ValidationFailed("give the reason in 5 to 500 characters")
    if any(
        code == role and g.scope_node_id == scope_id
        for g, code in await _live_grants(session, u.id)
    ):
        raise Conflict("they already hold this role here")
    if role in FOUR_EYES:
        if (
            await session.execute(
                select(AccessRequest.id).where(
                    AccessRequest.user_id == u.id,
                    AccessRequest.role_code == role,
                    AccessRequest.scope_node_id == scope_id,
                    AccessRequest.status == "pending",
                )
            )
        ).first():
            raise Conflict("this role is already waiting for approval")
        r = AccessRequest(
            tenant_id=ctx.tenant_id,
            user_id=u.id,
            role_code=role,
            scope_node_id=scope_id,
            valid_to=until,
            reason=why,
            status="pending",
            requested_by=ctx.user_id,
            requested_at=utcnow(),
        )
        session.add(r)
        await session.flush()
        approvers = await iam.users_with(session, "user:manage", scope_id)
        await notifications.notify(
            session,
            approvers - {ctx.user_id, u.id},
            category="system",
            title=f"Approve access: {ROLES[role]} for {u.display_name}",
            body=why,
            link="/access?tab=approvals",
            source=("access_request", r.id),
        )
        return Assigned(None, r.id)
    gid = await iam.grant_role(
        session, user_id=u.id, role_code=role, scope_node_id=scope_id, valid_to=until
    )
    await _tell_holder(session, u, role, scope_id)
    return Assigned(gid, None)


async def _tell_holder(session: AsyncSession, u: AppUser, role: str, scope_id: uuid.UUID) -> None:
    from syntegra.notifications import api as notifications

    place = (await _places(session, [scope_id]))[scope_id]
    await notifications.notify(
        session,
        [u.id],
        category="system",
        title=f"You now have the {ROLES[role]} role",
        body=f"At {place}. Sign out and in again if the new screens do not show.",
        link="/",
    )


async def _request(session: AsyncSession, request_id: uuid.UUID) -> AccessRequest:
    r = await session.get(AccessRequest, request_id)
    if r is None or r.tenant_id != current_context().tenant_id:
        raise NotFound("request not found")
    if r.status != "pending":
        raise Conflict(f"the request is already {r.status}")
    return r


async def decide(
    session: AsyncSession, request_id: uuid.UUID, *, approve: bool, note: str | None
) -> RequestRow:
    """A second administrator approves or refuses an administrator role."""
    ctx = current_context()
    r = await _request(session, request_id)
    if ctx.user_id in (r.requested_by, r.user_id):
        raise Forbidden(
            "a second administrator decides",
            next_action="Another administrator over this place must approve it.",
        )
    await _require(session, r.role_code, r.scope_node_id)
    text = (note or "").strip()[:500] or None
    if not approve and (text is None or len(text) < 5):
        raise ValidationFailed("say why the request is refused")
    r.decided_by, r.decided_at, r.decision_note = ctx.user_id, utcnow(), text
    if approve:
        u = await _user(session, r.user_id)
        await _staff_account(session, u)
        _until(r.valid_to)
        r.grant_id = await iam.grant_role(
            session,
            user_id=u.id,
            role_code=r.role_code,
            scope_node_id=r.scope_node_id,
            valid_to=r.valid_to,
        )
        r.status = "approved"
        await _tell_holder(session, u, r.role_code, r.scope_node_id)
    else:
        r.status = "refused"
    await session.flush()
    return (await _request_rows(session, [r]))[0]


async def cancel(session: AsyncSession, request_id: uuid.UUID) -> None:
    r = await _request(session, request_id)
    if r.requested_by != current_context().user_id:
        raise Forbidden("only the person who asked can withdraw a request")
    r.status = "cancelled"
    await session.flush()


async def requests(session: AsyncSession) -> list[RequestRow]:
    """Requests waiting at places the caller administers."""
    ctx = current_context()
    rows = list(
        (
            await session.execute(
                select(AccessRequest)
                .where(AccessRequest.tenant_id == ctx.tenant_id, AccessRequest.status == "pending")
                .order_by(AccessRequest.requested_at)
            )
        ).scalars()
    )
    mine = [
        r
        for r in rows
        if r.requested_by == ctx.user_id or r.role_code in await authority(session, r.scope_node_id)
    ]
    return await _request_rows(session, mine)


async def revoke(session: AsyncSession, grant_id: uuid.UUID, reason: str) -> None:
    """Withdraw a role, by someone who could have granted it there."""
    ctx = current_context()
    g = await session.get(AccessGrant, grant_id)
    if g is None or g.tenant_id != ctx.tenant_id or g.revoked_at is not None:
        raise NotFound("role not found")
    _not_me(g.user_id)
    code = (await session.execute(select(Role.code).where(Role.id == g.role_id))).scalar_one()
    if code not in STAFF_ROLES:
        raise Forbidden("this role is not managed here")
    await _require(session, code, g.scope_node_id)
    why = (reason or "").strip()
    if not 5 <= len(why) <= 500:
        raise ValidationFailed("give the reason in 5 to 500 characters")
    await iam.revoke_grant(session, g.id, reason=why)


async def user_access(session: AsyncSession, user_id: uuid.UUID) -> list[GrantRow]:
    u = await _user(session, user_id)
    rows = await _grant_rows(session, u.id)
    reach = [r for r in rows if await authority(session, r.scope_node_id)]
    if not reach and not await _staff_in_reach(session, u):
        raise NotFound("account not found")
    return rows
