"""Passport photos after registration (ADR-066): where each school stands, and renewal.

* **Status:** for a school, every learner on roll and every member of staff posted there, with
  their photo's state: ``current``, ``due`` (expires within 60 days), ``overdue`` (expired),
  ``pending`` (uploaded, waiting for someone other than the uploader to approve it) or
  ``missing``. The counts feed the head's dashboard and the photos screen; the rows name the
  people, for the office to act on.
* **Renewal reminders,** run daily (``syntegra photo-renewals``): every approved photo of a
  learner or member of staff that is due or overdue is reminded at most once every 30 days.
  For a learner, their parents with parental responsibility are told; for staff, the member of
  staff and the people who manage staff (``staff:edit``) at their place of work. The reminder
  goes in-app, by push, email and text, as each person's notification preferences allow.
* An expired photo never blocks a person's access. ID cards and examination uses need a current
  photo (``require_current``).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.core.clock import today
from syntegra.core.errors import Conflict
from syntegra.platform import photos
from syntegra.platform.models import Photo

REMIND_EVERY = timedelta(days=30)
STATES = ("current", "due", "overdue", "pending", "missing")


@dataclass(frozen=True, slots=True)
class PhotoRow:
    subject_type: str  # learner or staff
    subject_id: uuid.UUID
    name: str
    detail: str  # the class or the position
    state: str
    photo_id: uuid.UUID | None
    valid_until: date | None
    pending_id: uuid.UUID | None = None  # a photo waiting for someone else to approve it


@dataclass(frozen=True, slots=True)
class PhotoStatus:
    institution_id: uuid.UUID
    learners: dict[str, int]
    staff: dict[str, int]
    rows: list[PhotoRow] = field(default_factory=list)


def _state(approved: Photo | None, pending: bool, on: date) -> str:
    if approved is not None:
        if approved.valid_until <= on:
            return "overdue"
        if approved.valid_until - photos.RENEW_WITHIN <= on:
            return "due"
        return "current"
    return "pending" if pending else "missing"


async def _photos(
    session: AsyncSession, subject_type: str, ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, Photo], dict[uuid.UUID, uuid.UUID]]:
    """Each subject's approved photo, and the subjects with one waiting for approval."""
    approved: dict[uuid.UUID, Photo] = {}
    pending: dict[uuid.UUID, uuid.UUID] = {}
    for i in range(0, len(ids), 500):
        rows = (
            await session.execute(
                select(Photo).where(
                    Photo.subject_type == subject_type,
                    Photo.subject_id.in_(ids[i : i + 500]),
                    Photo.status.in_(("approved", "pending")),
                    Photo.deleted_at.is_(None),
                )
            )
        ).scalars()
        for p in rows:
            if p.status == "approved":
                approved[p.subject_id] = p
            else:
                pending[p.subject_id] = p.id
    return approved, pending


async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, tuple[str, str]]:
    from syntegra.core.context import current_context
    from syntegra.mdm.models import Person
    from syntegra.platform.session import PLATFORM_BYPASS

    out: dict[uuid.UUID, tuple[str, str]] = {}
    ids_ = list(ids)
    for i in range(0, len(ids_), 500):
        rows = await session.execute(
            select(Person.id, Person.given_name, Person.family_name)
            .where(
                Person.id.in_(ids_[i : i + 500]), Person.tenant_id == current_context().tenant_id
            )
            .execution_options(**{PLATFORM_BYPASS: True})
        )
        out.update({pid: (g, f) for pid, g, f in rows.all()})
    return out


async def institution_status(
    session: AsyncSession, institution_id: uuid.UUID, *, on: date | None = None
) -> PhotoStatus:
    """Every learner on roll and member of staff posted at the school, with their photo."""
    from syntegra.hr.models import Staff, StaffPost
    from syntegra.learners.models import Enrolment, Learner

    inst = await academic.institution(session, institution_id)
    d = on or today()
    on_roll = (
        await session.execute(
            select(Learner.id, Learner.person_id, Enrolment.year_code)
            .join(Enrolment, Enrolment.learner_id == Learner.id)
            .where(Enrolment.institution_id == inst.id, Enrolment.status == "active")
        )
    ).all()
    posted = (
        await session.execute(
            select(Staff.id, Staff.person_id, StaffPost.position)
            .join(StaffPost, StaffPost.staff_id == Staff.id)
            .where(
                StaffPost.institution_id == inst.id,
                StaffPost.is_primary.is_(True),
                StaffPost.end_date.is_(None),
                Staff.status != "exited",
            )
        )
    ).all()
    # Names by id: a member of staff's person record is often kept by the employer above the
    # school (the State's board), so it is read by id, within the tenant, for these people only.
    names = await _names(session, {r[1] for r in on_roll} | {r[1] for r in posted})
    from syntegra.academic.domain import YEARS

    learners = [
        (i, *names.get(p, ("", "")), YEARS[y].name if y in YEARS else y) for i, p, y in on_roll
    ]
    staff = [(i, *names.get(p, ("", "")), pos) for i, p, pos in posted]
    rows: list[PhotoRow] = []
    counts: dict[str, Counter[str]] = {"learner": Counter(), "staff": Counter()}
    for kind, people in (("learner", learners), ("staff", staff)):
        approved, pending = await _photos(session, kind, [p[0] for p in people])
        for sid, given, family, detail in people:
            p = approved.get(sid)
            st = _state(p, sid in pending, d)
            counts[kind][st] += 1
            rows.append(
                PhotoRow(
                    kind, sid, f"{given} {family}", str(detail or ""), st,
                    p.id if p else None, p.valid_until if p else None, pending.get(sid),
                )
            )  # fmt: skip
    order = {s: i for i, s in enumerate(("overdue", "missing", "due", "pending", "current"))}
    rows.sort(key=lambda r: (order[r.state], r.subject_type, r.name))
    return PhotoStatus(
        inst.id,
        {s: counts["learner"][s] for s in STATES},
        {s: counts["staff"][s] for s in STATES},
        rows,
    )


async def require_current(session: AsyncSession, subject_type: str, subject_id: uuid.UUID) -> None:
    """For ID cards and examination uses: a current, approved photo."""
    p = await photos.current(session, subject_type, subject_id)
    if p is None or p.status != "approved":
        raise Conflict(
            "an approved passport photograph is needed first",
            next_action="Add a recent photo and have it approved.",
        )
    if p.overdue:
        raise Conflict(
            "the passport photograph has expired (they are renewed every two years)",
            next_action="Add a new photo and have it approved.",
        )


@dataclass(frozen=True, slots=True)
class SweepResult:
    reminded: int
    learners: int
    staff: int


async def renewal_sweep(session: AsyncSession, *, on: date | None = None) -> SweepResult:
    """Remind about photos due within 60 days or expired, at most once every 30 days each. Run
    as the platform at the State's root scope; it covers every school in the State."""
    from syntegra.hr.models import Staff, StaffPost
    from syntegra.iam import api as iam
    from syntegra.iam.models import AppUser
    from syntegra.mdm.models import Person
    from syntegra.notifications import api as ntf

    d = on or today()
    due = list(
        (
            await session.execute(
                select(Photo).where(
                    Photo.subject_type.in_(("learner", "staff")),
                    Photo.status == "approved",
                    Photo.deleted_at.is_(None),
                    Photo.valid_until <= d + photos.RENEW_WITHIN,
                )
            )
        ).scalars()
    )
    due = [p for p in due if p.reminded_on is None or p.reminded_on <= d - REMIND_EVERY]
    from syntegra.learners.models import Enrolment

    on_roll = set(
        (
            await session.execute(
                select(Enrolment.learner_id).where(
                    Enrolment.learner_id.in_(
                        [p.subject_id for p in due if p.subject_type == "learner"] or [uuid.uuid4()]
                    ),
                    Enrolment.status == "active",
                )
            )
        ).scalars()
    )
    due = [p for p in due if p.subject_type == "staff" or p.subject_id in on_roll]
    n_learners = n_staff = 0
    guardians = await ntf.guardian_users(
        session, {p.subject_id for p in due if p.subject_type == "learner"}
    )
    for p in due:
        when = "expired" if p.valid_until <= d else f"expires on {p.valid_until:%d %B %Y}"
        if p.subject_type == "learner":
            users = guardians.get(p.subject_id, set())
            title = "Your child's school photo needs renewing"
            body = (
                f"The passport photo the school holds for your child {when}. Photos are renewed "
                "every two years: please send the school a recent one."
            )
            n_learners += 1
        else:
            row = (
                await session.execute(
                    select(Staff.person_id, Staff.scope_node_id, Person.given_name)
                    .join(Person, Person.id == Staff.person_id)
                    .where(Staff.id == p.subject_id, Staff.status != "exited")
                )
            ).first()
            if row is None:
                continue
            own = set(
                (
                    await session.execute(
                        select(AppUser.id).where(
                            AppUser.person_id == row.person_id, AppUser.status == "active"
                        )
                    )
                ).scalars()
            )
            place = (
                await session.execute(
                    select(StaffPost.post_scope_id).where(
                        StaffPost.staff_id == p.subject_id,
                        StaffPost.is_primary.is_(True),
                        StaffPost.end_date.is_(None),
                    )
                )
            ).scalar() or row.scope_node_id
            managers = await iam.users_with(session, "staff:edit", place)
            if own:
                await ntf.notify(
                    session,
                    own,
                    category="photos",
                    title="Your staff photo needs renewing",
                    body=f"Your passport photo on your staff record {when}. Photos are renewed "
                    "every two years: please give the office a recent one.",
                    source=("photo", p.id),
                )
            users = managers - own
            title = "A staff photo needs renewing"
            body = f"{row.given_name}'s passport photo on their staff record {when}."
            n_staff += 1
        if users:
            await ntf.notify(
                session, users, category="photos", title=title, body=body, source=("photo", p.id)
            )
        p.reminded_on = d
    await session.flush()
    return SweepResult(len(due), n_learners, n_staff)
