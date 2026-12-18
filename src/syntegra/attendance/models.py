"""Attendance tables (att schema, ADR-032): learner registers and staff attendance."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Base, Evidential, TenantScoped

S = "att"
LEARNER_STATUSES = ("present", "late", "absent", "excused")
STAFF_STATUSES = ("present", "late", "absent", "leave", "sick", "official_duty")


class SchoolClosure(Base, TenantScoped):
    """A weekday with no school: a public holiday (set by the State for everyone beneath it)
    or a school's own closure. Registers are not taken, and it is not counted as a school day."""

    __tablename__ = "school_closure"
    __audit_entity__ = "school_closure"
    __table_args__ = (UniqueConstraint("tenant_id", "scope_node_id", "on_date"), {"schema": S})

    on_date: Mapped[date] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)


class Register(Base, TenantScoped):
    """One register: a class's morning or afternoon register on a school day."""

    __tablename__ = "register"
    __audit_entity__ = "register"
    __table_args__ = (
        UniqueConstraint("tenant_id", "class_group_id", "on_date", "session"),
        CheckConstraint("session IN ('am','pm')", name="session"),
        Index(None, "tenant_id", "institution_id", "on_date"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    class_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.class_group.id"), nullable=False
    )
    term_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    on_date: Mapped[date] = mapped_column(nullable=False)
    session: Mapped[str] = mapped_column(String(2), nullable=False)
    taken_by: Mapped[uuid.UUID | None]
    taken_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class LearnerMark(Base, TenantScoped):
    __tablename__ = "learner_mark"
    __audit_entity__ = "learner_mark"
    __table_args__ = (
        UniqueConstraint("tenant_id", "register_id", "learner_id"),
        CheckConstraint("status IN ('present','late','absent','excused')", name="status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    register_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("att.register.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    enrolment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.enrolment.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200))
    # The school's own code (ADR-063) and, for a late arrival, when and how late.
    code: Mapped[str | None] = mapped_column(String(2))
    arrived_at: Mapped[time | None]
    minutes_late: Mapped[int | None]


class AttendanceCorrection(Base, Evidential):
    """A mark changed after the day it was taken: who, why, from what to what. Never edited."""

    __tablename__ = "attendance_correction"
    __table_args__ = (Index(None, "tenant_id", "mark_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    mark_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("att.learner_mark.id"), nullable=False)
    old_status: Mapped[str] = mapped_column(String(8), nullable=False)
    new_status: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class StaffAttendance(Base, TenantScoped):
    """A member of staff's day at their institution: signed in themselves, or recorded."""

    __tablename__ = "staff_attendance"
    __audit_entity__ = "staff_attendance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "staff_id", "on_date"),
        CheckConstraint(
            "status IN ('present','late','absent','leave','sick','official_duty')", name="status"
        ),
        Index(None, "tenant_id", "institution_id", "on_date"),
        {"schema": S},
    )

    staff_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.staff.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    on_date: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(14), nullable=False)
    time_in: Mapped[time | None]
    time_out: Mapped[time | None]
    note: Mapped[str | None] = mapped_column(String(200))
    self_recorded: Mapped[bool] = mapped_column(nullable=False, default=False)
    recorded_by: Mapped[uuid.UUID | None]


# --------------------------------------------------------------------------- ADR-035

ABSENCE_CATEGORIES = (
    "illness",
    "medical_appointment",
    "bereavement",
    "religious_observance",
    "family",
    "other",
)
REQUEST_STATUSES = ("requested", "approved", "declined", "withdrawn")


class LessonRegister(Base, TenantScoped):
    """The register of one lesson: a subject (offering) in a numbered period of a school day."""

    __tablename__ = "lesson_register"
    __audit_entity__ = "lesson_register"
    __table_args__ = (
        UniqueConstraint("tenant_id", "offering_id", "on_date", "period_no"),
        CheckConstraint("period_no BETWEEN 1 AND 12", name="period_no"),
        Index(None, "tenant_id", "institution_id", "on_date"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.offering.id"), nullable=False)
    term_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    on_date: Mapped[date] = mapped_column(nullable=False)
    period_no: Mapped[int] = mapped_column(nullable=False)
    taken_by: Mapped[uuid.UUID | None]
    taken_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)
    # ADR-037: the topic of the scheme of work taught, and why someone other than the subject's
    # teacher took the lesson (cover). Empty on registers taken before ADR-037.
    topic_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.scheme_topic.id"))
    cover_reason: Mapped[str | None] = mapped_column(String(200))


class LessonMark(Base, TenantScoped):
    __tablename__ = "lesson_mark"
    __audit_entity__ = "lesson_mark"
    __table_args__ = (
        UniqueConstraint("tenant_id", "lesson_register_id", "learner_id"),
        CheckConstraint("status IN ('present','late','absent','excused')", name="status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    lesson_register_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("att.lesson_register.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    enrolment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.enrolment.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200))


class LessonCorrection(Base, Evidential):
    """A lesson mark changed after the day: who, why, from what to what. Never edited."""

    __tablename__ = "lesson_correction"
    __table_args__ = (Index(None, "tenant_id", "mark_id"), {"schema": S})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    mark_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("att.lesson_mark.id"), nullable=False)
    old_status: Mapped[str] = mapped_column(String(8), nullable=False)
    new_status: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    by_user: Mapped[uuid.UUID | None]
    at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


class AbsenceRequest(Base, TenantScoped):
    """A parent asks the school, in advance or on the day, for a child to be absent. The class
    teacher (or the head) approves or declines it; approved days are recorded as excused."""

    __tablename__ = "absence_request"
    __audit_entity__ = "absence_request"
    __table_args__ = (
        CheckConstraint("to_date >= from_date", name="dates"),
        CheckConstraint(
            "category IN ('illness','medical_appointment','bereavement','religious_observance',"
            "'family','other')",
            name="category",
        ),
        CheckConstraint("status IN ('requested','approved','declined','withdrawn')", name="status"),
        Index(None, "tenant_id", "learner_id", "from_date"),
        Index(None, "tenant_id", "class_group_id", "status"),
        {"schema": S},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    class_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.class_group.id"), nullable=False
    )
    from_date: Mapped[date] = mapped_column(nullable=False)
    to_date: Mapped[date] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="requested")
    requested_by: Mapped[uuid.UUID] = mapped_column(nullable=False)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))


class AbsenceAlert(Base, TenantScoped):
    """Parents were told their child was absent: at most once per learner per school day."""

    __tablename__ = "absence_alert"
    __audit_entity__ = "absence_alert"
    __table_args__ = (UniqueConstraint("tenant_id", "learner_id", "on_date"), {"schema": S})

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    register_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("att.register.id"), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    in_app: Mapped[int] = mapped_column(nullable=False, default=0)  # guardians with accounts
    texts: Mapped[int] = mapped_column(nullable=False, default=0)  # texts to guardians without


# --------------------------------------------------------------------------- SMIS attendance
# The school day and its periods, the school's codes, early leavers, follow-up of unexplained
# absences, persistent-absence interventions and off-site registers (ADR-063, SMIS-ATT).

PERIOD_KINDS = ("session", "lesson", "break", "registration")
CODE_MEANINGS = ("present", "off_site", "late", "authorised", "unauthorised")
# What each meaning is recorded as in the four marks every report already counts.
MEANING_STATUS = {
    "present": "present",
    "off_site": "present",
    "late": "late",
    "authorised": "excused",
    "unauthorised": "absent",
}
FOLLOWUP_STATUSES = ("open", "contacted", "resolved", "closed")
INTERVENTION_KINDS = ("letter", "meeting", "attendance_plan", "home_visit", "referral", "other")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ",".join(f"'{v}'" for v in values) + ")"


class DayPeriod(Base, TenantScoped):
    """One block of a school's day: the morning or afternoon registration session (with the
    time its register closes), a numbered lesson period, a break."""

    __tablename__ = "day_period"
    __audit_entity__ = "day_period"
    __table_args__ = (
        UniqueConstraint("institution_id", "code"),
        CheckConstraint(_in("kind", PERIOD_KINDS), name="kind"),
        CheckConstraint("ends_at > starts_at", name="times"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    code: Mapped[str] = mapped_column(String(8), nullable=False)  # am, pm, P1 … P12, B1
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    starts_at: Mapped[time] = mapped_column(nullable=False)
    ends_at: Mapped[time] = mapped_column(nullable=False)
    register_closes_at: Mapped[time | None]  # sessions: arriving after this is unauthorised
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class AttendanceCode(Base, TenantScoped):
    """A school's attendance code ("I" illness, "M" medical appointment, "B" off-site) and what it
    means, so every report still counts present, late, excused and absent."""

    __tablename__ = "attendance_code"
    __audit_entity__ = "attendance_code"
    __table_args__ = (
        UniqueConstraint("institution_id", "code"),
        CheckConstraint(_in("meaning", CODE_MEANINGS), name="meaning"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(2), nullable=False)
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    meaning: Mapped[str] = mapped_column(String(12), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class EarlyLeave(Base, TenantScoped):
    """A learner signed out during the day: when, why and who collected them; and back, if
    they returned."""

    __tablename__ = "early_leave"
    __audit_entity__ = "early_leave"
    __table_args__ = (Index(None, "institution_id", "on_date"), {"schema": S})

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    left_at: Mapped[time] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    collected_by: Mapped[str | None] = mapped_column(String(200))
    returned_at: Mapped[time | None]
    recorded_by: Mapped[uuid.UUID | None]


class AbsenceFollowUp(Base, TenantScoped):
    """An absence with no reason, chased until the family gives one (or the school closes it)."""

    __tablename__ = "absence_followup"
    __audit_entity__ = "absence_followup"
    __table_args__ = (
        UniqueConstraint("mark_id"),
        CheckConstraint(_in("status", FOLLOWUP_STATUSES), name="status"),
        Index(None, "institution_id", "status"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    mark_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("att.learner_mark.id"), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolution_code: Mapped[str | None] = mapped_column(String(2))
    note: Mapped[str | None] = mapped_column(String(500))
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class AttendanceIntervention(Base, TenantScoped):
    """Action on persistent absence: a letter, a meeting, an attendance plan, a home visit, a
    referral; reviewed against the rate it started from."""

    __tablename__ = "attendance_intervention"
    __audit_entity__ = "attendance_intervention"
    __table_args__ = (
        CheckConstraint(_in("kind", INTERVENTION_KINDS), name="kind"),
        CheckConstraint("status IN ('open','closed')", name="status"),
        Index(None, "institution_id", "status"),
        Index(None, "learner_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")
    opened_on: Mapped[date] = mapped_column(nullable=False)
    review_on: Mapped[date] = mapped_column(nullable=False)
    rate_at_start: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    rate_at_review: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    plan: Mapped[str] = mapped_column(String(1000), nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(1000))
    owner_user_id: Mapped[uuid.UUID | None]


class OffsiteRegister(Base, TenantScoped):
    """A register taken away from school: a trip, a sports fixture, an event."""

    __tablename__ = "offsite_register"
    __audit_entity__ = "offsite_register"
    __table_args__ = (
        CheckConstraint("kind IN ('trip','sport','event','other')", name="kind"),
        Index(None, "institution_id", "on_date"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(6), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    on_date: Mapped[date] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    taken_by: Mapped[uuid.UUID | None]
    taken_at: Mapped[datetime | None]


class OffsiteMark(Base, TenantScoped):
    __tablename__ = "offsite_mark"
    __audit_entity__ = "offsite_mark"
    __table_args__ = (
        UniqueConstraint("register_id", "learner_id"),
        CheckConstraint("status IN ('expected','present','absent')", name="status"),
        {"schema": S},
    )

    register_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("att.offsite_register.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="expected")
