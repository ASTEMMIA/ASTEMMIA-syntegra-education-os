"""The learning management system (lms schema, CEDA §24.2; ADR-048).

* A **course** is a subject's (or tertiary course's) online space for one offering: the teacher's
  resources and assignments for the learners who take it. One per offering.
* A **learning resource** is a document (stored once, scanned for malware before release, with
  its SHA-256), a web link or a video link, published to the course's learners or kept as draft.
* A **rubric** is a school's reusable marking guide: criteria, each with levels worth points.
* An **assignment** is set by the subject's teacher with instructions, a due time, a late
  policy, the most it is out of and optionally a rubric. It may count towards one part of the
  term's result sheet (``component``, e.g. CA1): its grades are then posted there, scaled to the
  part's maximum, without typing them again.
* A **submission** is one version of a learner's work. Every version is kept with the hash of
  each file; a learner submits again only while the assignment accepts work or when the teacher
  asks for a resubmission.
* A **grade** is the gradebook entry for one learner on one assignment: the score (the sum of
  the rubric levels chosen, or entered directly), feedback, and whether it is released to the
  family and posted to the result sheet.
* Every step that matters (set, submitted, returned for resubmission, graded, released, posted,
  closed) is an **LMS event**, never edited.
* A **lecture** (ADR-050) is one teaching session of a course, delivered in a classroom, online or
  both (hybrid): when, where, the online room's provider and join link, who started and ended it,
  and the recording once there is one. It is scheduled, then live, then ended, or cancelled.
* **Lecture attendance** is one learner at one lecture, in the room (marked by the teacher) or
  online (recorded when they join through the platform), with when they joined and left.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.platform.db import Base, Evidential, Permanent, TenantScoped, Text_

S = "lms"
COURSE_STATUSES = ("active", "archived")
RESOURCE_KINDS = ("document", "link", "video")
SCAN_STATUSES = ("clean", "pending", "infected")
LATE_POLICIES = ("accept", "refuse")
ASSIGNMENT_STATUSES = ("draft", "set", "closed")
SUBMISSION_STATUSES = ("submitted", "late", "resubmit", "graded")
GRADE_STATUSES = ("draft", "released")
LECTURE_DELIVERY = ("classroom", "online", "hybrid")
LECTURE_STATUSES = ("scheduled", "live", "ended", "cancelled")
LECTURE_PROVIDERS = ("platform", "zoom", "teams", "meet", "other")
ATTENDANCE_MODES = ("in_room", "online")
EVENT_KINDS = (
    "set",
    "closed",
    "submitted",
    "resubmit",
    "graded",
    "released",
    "posted",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class Course(Base, TenantScoped, Permanent):
    """One offering's online space. ``scope_node_id`` is the school's."""

    __tablename__ = "course"
    __audit_entity__ = "course"
    __table_args__ = (
        UniqueConstraint("tenant_id", "offering_id"),
        CheckConstraint(_in("status", COURSE_STATUSES), name="status"),
        Index(None, "tenant_id", "institution_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.offering.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="active")


class LearningResource(Base, TenantScoped, Permanent):
    """A document, a link or a video for the course's learners. A document is stored once
    (``blob_key``) and opened only when its scan is clean."""

    __tablename__ = "learning_resource"
    __audit_entity__ = "learning_resource"
    __table_args__ = (
        CheckConstraint(_in("kind", RESOURCE_KINDS), name="kind"),
        CheckConstraint(f"scan_status IS NULL OR {_in('scan_status', SCAN_STATUSES)}", name="scan"),
        Index(None, "scan_status"),
        CheckConstraint(
            "(kind = 'document' AND blob_key IS NOT NULL AND url IS NULL) OR "
            "(kind <> 'document' AND url IS NOT NULL AND blob_key IS NULL)",
            name="target",
        ),
        Index(None, "tenant_id", "course_id"),
        {"schema": S},
    )

    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.course.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000))
    url: Mapped[str | None] = mapped_column(String(1000))
    filename: Mapped[str | None] = mapped_column(String(255))
    mime: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    blob_key: Mapped[str | None] = mapped_column(String(255))
    scan_status: Mapped[str | None] = mapped_column(String(8))
    published: Mapped[bool] = mapped_column(nullable=False, default=False)


class Rubric(Base, TenantScoped, Permanent):
    """A school's reusable marking guide. ``scope_node_id`` is the school's."""

    __tablename__ = "rubric"
    __audit_entity__ = "rubric"
    __table_args__ = (Index(None, "tenant_id", "institution_id"), {"schema": S})

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))


class RubricCriterion(Base, TenantScoped, Permanent):
    """One criterion and its levels: ``levels`` is a list of {label, points, descriptor}, best
    first. A criterion is never changed once a grade uses it; a new rubric is made instead."""

    __tablename__ = "rubric_criterion"
    __audit_entity__ = "rubric_criterion"
    __table_args__ = (UniqueConstraint("rubric_id", "position"), {"schema": S})

    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.rubric.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    levels: Mapped[list[Any]] = mapped_column(JSON, nullable=False)


class Assignment(Base, TenantScoped, Permanent):
    """Set by the subject's teacher. ``component`` is the result-sheet part it counts towards in
    ``term_id`` (optional)."""

    __tablename__ = "assignment"
    __audit_entity__ = "assignment"
    __table_args__ = (
        CheckConstraint(_in("status", ASSIGNMENT_STATUSES), name="status"),
        CheckConstraint(_in("late_policy", LATE_POLICIES), name="late_policy"),
        CheckConstraint("max_score > 0", name="max_score"),
        CheckConstraint("component IS NULL OR term_id IS NOT NULL", name="component_term"),
        Index(None, "tenant_id", "course_id"),
        {"schema": S},
    )

    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.course.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str] = mapped_column(Text_(), nullable=False)
    due_at: Mapped[datetime] = mapped_column(nullable=False)
    late_policy: Mapped[str] = mapped_column(String(8), nullable=False, default="accept")
    max_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    rubric_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(f"{S}.rubric.id"))
    term_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.academic_period.id"))
    component: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="draft")
    set_at: Mapped[datetime | None]
    set_by: Mapped[uuid.UUID | None]
    # An online test (SMIS-ASM-012): questions answered on screen within this many minutes,
    # marked automatically; its grade posts to the result sheet like any assignment's.
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer)


class TestQuestion(Base, TenantScoped):
    """A multiple-choice question of an online test, with the index of the right option. A
    draft test's questions can be removed; once the test is set they are fixed."""

    __tablename__ = "test_question"
    __audit_entity__ = "test_question"
    __table_args__ = (
        UniqueConstraint("assignment_id", "position"),
        CheckConstraint("marks > 0", name="marks"),
        {"schema": S},
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.assignment.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    stem: Mapped[str] = mapped_column(Text_(), nullable=False)
    options: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    answer: Mapped[int] = mapped_column(Integer, nullable=False)
    marks: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)


class TestAttempt(Base, TenantScoped, Permanent):
    """One learner's sitting of an online test. ``answers`` maps question id to the chosen
    option's index in the question's own order; the learner saw them shuffled (``seed``)."""

    __tablename__ = "test_attempt"
    __audit_entity__ = "test_attempt"
    __table_args__ = (UniqueConstraint("assignment_id", "learner_id"), {"schema": S})

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.assignment.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    seed: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    deadline: Mapped[datetime] = mapped_column(nullable=False)
    answers: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    submitted_at: Mapped[datetime | None]
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))


class Submission(Base, TenantScoped, Permanent):
    """One version of a learner's work, kept for good. What was handed in (the text and each
    file with its hash) never changes; ``status`` changes when the work is graded or handed back,
    and a file's ``scan_status`` when a file held while the scanner was down is scanned.
    ``files`` is a list of {filename, mime, size, sha256, blob_key, scan_status}."""

    __tablename__ = "submission"
    __audit_entity__ = "submission"
    __table_args__ = (
        UniqueConstraint("assignment_id", "learner_id", "version_no"),
        CheckConstraint(_in("status", SUBMISSION_STATUSES), name="status"),
        Index(None, "tenant_id", "learner_id"),
        Index(None, "scan_pending"),
        {"schema": S},
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.assignment.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(nullable=False)
    submitted_by: Mapped[uuid.UUID | None]
    text: Mapped[str | None] = mapped_column(Text_())
    files: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    scan_pending: Mapped[bool] = mapped_column(nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)


class Grade(Base, TenantScoped, Permanent):
    """The gradebook entry of one learner on one assignment. ``rubric_scores`` is a list of
    {criterion_id, level, points}."""

    __tablename__ = "grade"
    __audit_entity__ = "grade"
    __table_args__ = (
        UniqueConstraint("assignment_id", "learner_id"),
        CheckConstraint(_in("status", GRADE_STATUSES), name="status"),
        CheckConstraint("score >= 0", name="score"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.assignment.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    submission_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(f"{S}.submission.id"))
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    rubric_scores: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    feedback: Mapped[str | None] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="draft")
    graded_by: Mapped[uuid.UUID | None]
    graded_at: Mapped[datetime] = mapped_column(nullable=False)
    released_at: Mapped[datetime | None]
    posted_at: Mapped[datetime | None]
    posted_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))


class LmsEvent(Base, TenantScoped, Evidential):
    """What happened to an assignment, and to whose work: never edited."""

    __tablename__ = "lms_event"
    __audit_entity__ = "lms_event"
    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind"),
        Index(None, "tenant_id", "assignment_id"),
        {"schema": S},
    )

    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.assignment.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.learner.id"))
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    at: Mapped[datetime] = mapped_column(nullable=False)
    by: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(String(500))


class Lecture(Base, TenantScoped, Permanent):
    """One teaching session of a course. ``join_url`` is the online room (online and hybrid);
    ``room`` the classroom (classroom and hybrid)."""

    __tablename__ = "lecture"
    __audit_entity__ = "lecture"
    __table_args__ = (
        CheckConstraint(_in("delivery", LECTURE_DELIVERY), name="delivery"),
        CheckConstraint(_in("status", LECTURE_STATUSES), name="status"),
        CheckConstraint(
            f"provider IS NULL OR {_in('provider', LECTURE_PROVIDERS)}", name="provider"
        ),
        CheckConstraint(
            "(delivery = 'classroom' AND join_url IS NULL) OR "
            "(delivery <> 'classroom' AND join_url IS NOT NULL AND provider IS NOT NULL)",
            name="online",
        ),
        CheckConstraint("ends_at > starts_at", name="times"),
        Index(None, "tenant_id", "course_id", "starts_at"),
        Index(None, "tenant_id", "institution_id", "starts_at"),
        {"schema": S},
    )

    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.course.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000))
    delivery: Mapped[str] = mapped_column(String(9), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    room: Mapped[str | None] = mapped_column(String(120))
    provider: Mapped[str | None] = mapped_column(String(8))
    join_url: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="scheduled")
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    recording_url: Mapped[str | None] = mapped_column(String(500))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))


class LectureAttendance(Base, TenantScoped, Permanent):
    """One learner at one lecture."""

    __tablename__ = "lecture_attendance"
    __audit_entity__ = "lecture_attendance"
    __table_args__ = (
        UniqueConstraint("lecture_id", "learner_id"),
        CheckConstraint(_in("mode", ATTENDANCE_MODES), name="mode"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    lecture_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.lecture.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    mode: Mapped[str] = mapped_column(String(7), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(nullable=False)
    left_at: Mapped[datetime | None]
    recorded_by: Mapped[uuid.UUID | None]
