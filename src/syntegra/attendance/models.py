"""Attendance tables (att schema, ADR-032): learner registers and staff attendance."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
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
