"""Learner 360: one integrated record of a learner, put together from every part of the platform
(ADR-046).

Nothing is copied. Each section is read, when asked for, from the module that owns it, through
that module's own rules: identity, guardians and enrolments (learners), learning this term and
report cards (portal, assessment, attendance), transcripts, certificates, coursework (lms), the
learning profile (compliance),
behaviour (wellbeing), SEND (inclusion), fees (billing), entrance examinations (entrance),
transfer records, and recent activity (daybook). A section the viewer may not see is listed as
restricted, with the reason and where to go; special-category records are never opened from
here, so reading them stays logged with its purpose where it belongs.

**How the portal finds a student's own record.** A signed-in account (``iam.app_user``) points
to the person it belongs to (``app_user.person_id``, set when the school gave the learner a
student account, ADR-039). The learner record is the one whose ``learner.person_id`` is that
person, in the same tenant. The account must hold only the Student role. ``find_my_record``
returns each step with what it found, so the portal can say why a record is, or is not, shown.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.assessment import api as assessment
from syntegra.billing import api as billing
from syntegra.certificates import api as certificates
from syntegra.compliance import api as compliance
from syntegra.core.context import current_context
from syntegra.core.errors import Forbidden, NotFound
from syntegra.daybook import api as daybook
from syntegra.entrance import api as entrance
from syntegra.iam import api as iam
from syntegra.inclusion import api as inclusion
from syntegra.learners import api as lrn
from syntegra.learners import record as transfer
from syntegra.lms import api as lms
from syntegra.portal import api as portal
from syntegra.wellbeing import api as wellbeing

__all__ = ["VIEWERS", "LearnerRecord", "RecordLink", "find_my_record", "learner_record"]

VIEWERS = ("staff", "parent", "learner")


@dataclass(frozen=True, slots=True)
class Step:
    label: str
    found: str | None  # what this step found; None when the chain stops here


@dataclass(frozen=True, slots=True)
class RecordLink:
    """How a signed-in account leads to a learner record."""

    learner_id: uuid.UUID | None
    steps: list[Step]
    reason: str | None  # why no record is shown


@dataclass(frozen=True, slots=True)
class Guardian:
    name: str
    relationship: str
    parental_responsibility: bool
    phone: str | None
    has_account: bool


@dataclass(frozen=True, slots=True)
class Profile:
    learner_id: uuid.UUID
    name: str
    learner_number: str
    sex: str
    date_of_birth: date | None
    status: str
    school: str | None
    class_name: str | None
    year: str | None
    guardians: list[Guardian]
    student_login: str | None
    demo: bool


@dataclass(frozen=True, slots=True)
class Section:
    key: str
    title: str
    source: str  # the module and decision the section comes from
    status: str  # shown, empty or restricted
    note: str | None = None
    data: Any = None


@dataclass(frozen=True, slots=True)
class Check:
    label: str
    ok: bool
    action: str | None = None


@dataclass(frozen=True, slots=True)
class LearnerRecord:
    viewer: str
    profile: Profile
    sections: list[Section]
    completeness: list[Check] = field(default_factory=list)  # staff only


# --------------------------------------------------------------------------- finding the record


async def find_my_record(session: AsyncSession, user_id: uuid.UUID | None) -> RecordLink:
    """Follow the signed-in account to its learner record, saying what each step found."""
    ctx = current_context()
    steps: list[Step] = []
    if user_id is None:
        return RecordLink(None, [Step("Signed-in account", None)], "nobody is signed in")
    names = await iam.user_names(session, ctx.tenant_id, [user_id])
    steps.append(Step("Signed-in account", names.get(user_id)))
    grants = await iam.grants_for(session, user_id)
    roles = sorted({g.role_code for g in grants})
    student = bool(grants) and roles == ["STU"]
    steps.append(Step("Role", "Student" if student else (", ".join(roles) or None)))
    if not student:
        return RecordLink(None, steps, "only a student account opens its own learner record")
    person = await iam.person_of_user(session, user_id)
    steps.append(
        Step(
            "The person the account belongs to",
            f"linked (person record ending {str(person)[-6:]})" if person else None,
        )
    )
    if person is None:
        return RecordLink(None, steps, "the account is not linked to a person; ask the school")
    learner_id = await portal.learner_of(session, person)
    if learner_id is None:
        steps.append(Step("The learner record of that person", None))
        return RecordLink(None, steps, "no learner record belongs to that person; ask the school")
    v = await lrn.get_learner(session, learner_id)
    steps.append(Step("The learner record of that person", f"{_name(v)}, {v.learner_number}"))
    cur = v.current
    steps.append(
        Step(
            "Enrolled now at",
            " ".join(x for x in (f"{cur.institution_name},", cur.year_name, cur.class_name) if x)
            if cur
            else None,
        )
    )
    return RecordLink(learner_id, steps, None)


# --------------------------------------------------------------------------- the record


def _name(v: lrn.LearnerView) -> str:
    return " ".join(x for x in (v.first_name, v.other_names, v.surname) if x)


async def learner_record(
    session: AsyncSession, learner_id: uuid.UUID, viewer: str, on: date
) -> LearnerRecord:
    """The whole record of one learner, as this viewer may see it. The caller has checked that
    the viewer may see the learner at all (staff with learner:view, a parent of the child, or
    the learner)."""
    if viewer not in VIEWERS:
        raise ValueError(viewer)
    family = viewer != "staff"
    v = await lrn.get_learner(session, learner_id)
    profile = Profile(
        v.id,
        _name(v),
        v.learner_number,
        v.sex,
        v.date_of_birth,
        v.status,
        v.current.institution_name if v.current else None,
        v.current.class_name if v.current else None,
        v.current.year_name if v.current else None,
        [
            Guardian(
                g.name,
                g.relationship,
                g.parental_responsibility,
                g.phone if viewer != "learner" else None,
                g.has_account,
            )
            for g in v.guardians
        ],
        v.student_login if viewer == "staff" else None,
        v.demo,
    )
    scope = (
        (await academic.institution(session, v.current.institution_id)).scope_node_id
        if v.current
        else None
    )

    async def holds(permission: str) -> bool:
        user = current_context().user_id
        if scope is None or user is None:
            return False
        d = await iam.check(session, user_id=user, permission=permission, target_scope_id=scope)
        return d.allowed

    sections = [
        Section(
            "enrolments",
            "Schools and classes",
            "Learners (ADR-029)",
            "shown" if v.history else "empty",
            data=v.history,
        ),
        await _section(
            "learning",
            "This term",
            "Portal, attendance and assessment (ADR-032, ADR-039)",
            lambda: portal.my_learning(session, learner_id, on),
        ),
        await _section(
            "transcripts",
            "Transcripts",
            "Assessment (ADR-032)",
            lambda: assessment.transcripts(session, learner_id),
        ),
        await _section(
            "certificates",
            "Certificates",
            "Certificate 360 (ADR-047)",
            lambda: certificates.certificates_for(session, learner_id),
        ),
        await _section(
            "coursework",
            "Coursework",
            "Learning (LMS, ADR-048)",
            lambda: lms.coursework_for(session, learner_id),
        ),
        await _section(
            "learning_profile",
            "Learning profile",
            "Curriculum compliance (ADR-052)",
            lambda: compliance.learner_profile(session, learner_id, viewer, on),
        ),
        await _section(
            "entrance",
            "Entrance examinations",
            "Entrance examinations (ADR-045)",
            lambda: entrance.family_entrance(session, [learner_id]),
        ),
        await _section(
            "transfers",
            "Transfer records",
            "Learners (ADR-039)",
            lambda: transfer.records_for(session, learner_id),
        ),
    ]
    if family:
        sections += [
            await _section(
                "lessons",
                "Lessons published",
                "Curriculum delivery (ADR-037)",
                lambda: portal.lessons(session, learner_id, on),
            ),
            await _section(
                "behaviour",
                "Behaviour",
                "Behaviour and wellbeing (ADR-042)",
                lambda: wellbeing.family_behaviour(session, [learner_id]),
            ),
            await _section(
                "send",
                "Support (SEND)",
                "SEND and inclusion (ADR-043, ADR-044)",
                lambda: inclusion.family_send(session, [learner_id], mode=viewer),
            ),
        ]
    else:
        sections += [
            await _section(
                "behaviour",
                "Behaviour",
                "Behaviour and wellbeing (ADR-042)",
                lambda: wellbeing.learner_behaviour(session, learner_id),
                denied="Behaviour is for staff who record it at the learner's school.",
            ),
            Section(
                "send",
                "Support (SEND)",
                "SEND and inclusion (ADR-043, ADR-044)",
                "restricted",
                "SEND is special category information: open the learner's profile in SEND and "
                "give a reason, so the reading is logged. Teachers see adjustments there.",
            ),
        ]
    if viewer == "parent" or (viewer == "staff" and await holds("invoice:view_pay")):
        sections.append(
            await _section(
                "fees",
                "Fees",
                "Fees and payments (ADR-033)",
                lambda: billing.statement(session, learner_id, bypass=family),
            )
        )
    else:
        sections.append(
            Section(
                "fees",
                "Fees",
                "Fees and payments (ADR-033)",
                "restricted",
                "Fees are for the family and the bursary."
                if viewer == "learner"
                else "Fees are for the bursary and the head.",
            )
        )
    if viewer == "staff":
        sections.append(
            await _section(
                "activity",
                "Recent activity",
                "The Daybook (ADR-038)",
                lambda: daybook.learner_history(session, learner_id),
            )
            if await holds("daybook:use")
            else Section(
                "activity",
                "Recent activity",
                "The Daybook (ADR-038)",
                "restricted",
                "For staff who use the Daybook at the learner's school.",
            )
        )
    sections.append(
        Section(
            "safeguarding",
            "Safeguarding",
            "Safeguarding (ADR-041)",
            "restricted",
            "Safeguarding records are never shown here. A concern is raised from Report a "
            "concern; cases are kept by the designated safeguarding lead.",
        )
    )
    return LearnerRecord(viewer, profile, sections, _completeness(v) if viewer == "staff" else [])


async def _section(
    key: str,
    title: str,
    source: str,
    read: Callable[[], Awaitable[Any]],
    *,
    denied: str = "Not open to you.",
) -> Section:
    """Read one section through its owning module; its rules decide whether it is shown."""
    try:
        data = await read()
    except Forbidden, NotFound:
        return Section(key, title, source, "restricted", denied)
    empty = data is None or (isinstance(data, list) and not data)
    return Section(key, title, source, "empty" if empty else "shown", data=data)


def _completeness(v: lrn.LearnerView) -> list[Check]:
    """What the school still has to record for the record to be complete."""
    responsible = [g for g in v.guardians if g.parental_responsibility]
    checks = [
        Check("Date of birth recorded", v.date_of_birth is not None, "Add it on the learner page."),
        Check(
            "A parent or guardian with parental responsibility",
            bool(responsible),
            "Add a guardian.",
        ),
        Check(
            "A phone number for a parent or guardian",
            any(g.phone for g in v.guardians),
            "Add a phone number to a guardian.",
        ),
        Check(
            "A parent account, so the family sees this record",
            any(g.has_account for g in v.guardians),
            "Give a parent an account.",
        ),
        Check(
            "Enrolled and placed in a class",
            bool(v.current and v.current.class_id),
            "Place the learner in a class.",
        ),
    ]
    if v.student_account_allowed:
        checks.append(
            Check(
                "The learner's own account (JSS 1 and above)",
                v.student_login is not None,
                "Give the learner a student account.",
            )
        )
    return [Check(c.label, True) if c.ok else c for c in checks]
