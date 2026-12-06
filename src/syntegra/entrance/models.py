"""Entrance examinations from Primary to JSS 1 (ent schema, CEDA §24.4, ADR-045).

An **entrance examination** is set by the State (the placement examination into its junior
secondary schools, or the National Common Entrance Examination that NECO conducts for the
Federal Unity Colleges) or by a school (a private secondary school's own entrance test). It has
two papers: Paper I (core: Mathematics, English, Basic Science and Technology, Social Studies and
National Values) and Paper II (aptitude: quantitative and verbal reasoning). A private school may
add a theory section (a short composition, Mathematics workings).

* An **item** is a question in the provider's item bank, written against the Primary 4-6
  syllabus: a multiple-choice question with four or five options and a key, or a theory question
  with its marks. Once an examination using it opens, the item is locked; a correction is a new
  item.
* A **section** is one timed part of a paper (45-60 minutes) with its items.
* A **candidate** is a pupil registered for the examination, with an examination number and a
  PIN on the slip. Eligibility (year, age, documents) is checked at registration.
* An **attempt** is a candidate's sitting of one section, on the computer-based test (CBT) or on
  an OMR answer sheet. On the CBT the server keeps the deadline and submits at timeout; each
  candidate sees the items and options in their own order.
* A **response** is the answer to one item; theory answers are marked by an examiner.
* **Places** are the JSS 1 places a school offers through the examination. A **result** is a
  candidate's scores, rank and, once the State or the school approves the allocation, the place
  offered: it becomes an admission application at the receiving school.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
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

from syntegra.platform.db import Base, Hash32, Permanent, TenantScoped, Text_

S = "ent"
KINDS = ("ncee", "state_placement", "school_entrance")
EXAM_STATUSES = ("draft", "open", "sitting", "marking", "published", "placed")
AREAS = (
    "mathematics",
    "english",
    "basic_science",
    "social_studies",
    "quantitative",
    "verbal",
    "composition",
    "maths_workings",
)
THEORY_AREAS = ("composition", "maths_workings")
LEVELS = ("P4", "P5", "P6")
DOCUMENTS = ("birth_certificate", "age_declaration", "ca_records", "registration_slip")
CANDIDATE_STATUSES = ("registered", "sat", "absent", "withdrawn")
ATTEMPT_MODES = ("cbt", "omr")
OUTCOMES = ("qualified", "below_cut_off", "absent")
ROUTES = ("merit", "state", "catchment")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class EntranceExam(Base, TenantScoped, Permanent):
    """One sitting of an entrance examination. ``scope_node_id`` is the provider: the State's root
    for NCEE and the State placement examination, the school's own scope for its test."""

    __tablename__ = "entrance_exam"
    __audit_entity__ = "entrance_exam"
    __table_args__ = (
        UniqueConstraint("tenant_id", "scope_node_id", "kind", "year"),
        CheckConstraint(_in("kind", KINDS), name="kind"),
        CheckConstraint(_in("status", EXAM_STATUSES), name="status"),
        CheckConstraint("cut_off BETWEEN 0 AND 100", name="cut_off"),
        CheckConstraint("min_age BETWEEN 8 AND 14", name="min_age"),
        CheckConstraint("merit_share + state_share + catchment_share = 100", name="shares"),
        CheckConstraint(
            "registration_closes >= registration_opens AND exam_on >= registration_closes",
            name="dates",
        ),
        {"schema": S},
    )

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("org.institution.id"))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # the JSS 1 session
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    registration_opens: Mapped[date] = mapped_column(nullable=False)
    registration_closes: Mapped[date] = mapped_column(nullable=False)
    exam_on: Mapped[date] = mapped_column(nullable=False)
    venue: Mapped[str | None] = mapped_column(String(200))
    min_age: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    age_on: Mapped[date] = mapped_column(nullable=False)
    allow_primary5: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cut_off: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    interview: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    merit_share: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    state_share: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    catchment_share: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    proposed_by: Mapped[uuid.UUID | None]
    proposed_at: Mapped[datetime | None]
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[datetime | None]


class Item(Base, TenantScoped, Permanent):
    """A question in the provider's bank. Locked once an examination using it opens."""

    __tablename__ = "entrance_item"
    __audit_entity__ = "entrance_item"
    __table_args__ = (
        CheckConstraint(_in("area", AREAS), name="area"),
        CheckConstraint(_in("level", LEVELS), name="level"),
        CheckConstraint(_in("status", ("ready", "retired")), name="status"),
        CheckConstraint(
            "(answer_key IS NOT NULL AND max_marks = 1) OR (answer_key IS NULL AND max_marks > 1)",
            name="kind",
        ),
        Index(None, "tenant_id", "scope_node_id", "area", "status"),
        {"schema": S},
    )

    area: Mapped[str] = mapped_column(String(16), nullable=False)
    topic: Mapped[str] = mapped_column(String(40), nullable=False)
    level: Mapped[str] = mapped_column(String(2), nullable=False)
    stem: Mapped[str] = mapped_column(Text_(), nullable=False)
    options: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    answer_key: Mapped[int | None] = mapped_column(Integer)  # index into options; None: theory
    max_marks: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="ready")
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Section(Base, TenantScoped):
    """One timed part of a paper, with its items in canonical order."""

    __tablename__ = "entrance_section"
    __audit_entity__ = "entrance_section"
    __table_args__ = (
        UniqueConstraint("exam_id", "area"),
        CheckConstraint(_in("area", AREAS), name="area"),
        CheckConstraint("paper IN (1, 2)", name="paper"),
        CheckConstraint("minutes BETWEEN 15 AND 90", name="minutes"),
        CheckConstraint("weight BETWEEN 1 AND 5", name="weight"),
        {"schema": S},
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.entrance_exam.id"), nullable=False)
    paper: Mapped[int] = mapped_column(Integer, nullable=False)
    area: Mapped[str] = mapped_column(String(16), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    items: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)  # item ids


class Places(Base, TenantScoped):
    """The JSS 1 places a receiving school offers through the examination."""

    __tablename__ = "entrance_places"
    __audit_entity__ = "entrance_places"
    __table_args__ = (
        UniqueConstraint("exam_id", "institution_id"),
        CheckConstraint("places BETWEEN 1 AND 2000", name="places"),
        {"schema": S},
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.entrance_exam.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    places: Mapped[int] = mapped_column(Integer, nullable=False)


class Candidate(Base, TenantScoped, Permanent):
    """A registered pupil. ``scope_node_id`` is the school that registered them (their primary
    school, or the receiving school for its own test)."""

    __tablename__ = "entrance_candidate"
    __audit_entity__ = "entrance_candidate"
    __audit_exclude__ = frozenset(
        {"row_version", "updated_at", "pin_hash", "token_hash", "token_expires"}
    )
    __table_args__ = (
        UniqueConstraint("exam_id", "number"),
        UniqueConstraint("token_hash"),
        CheckConstraint(_in("status", CANDIDATE_STATUSES), name="status"),
        CheckConstraint("year_code IN ('P5','P6')", name="year_code"),
        CheckConstraint("sex IN ('F','M')", name="sex"),
        Index(None, "tenant_id", "exam_id", "status"),
        {"schema": S},
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.entrance_exam.id"), nullable=False)
    number: Mapped[str] = mapped_column(String(16), nullable=False)
    learner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.learner.id"))
    given_name: Mapped[str] = mapped_column(String(100), nullable=False)
    family_name: Mapped[str] = mapped_column(String(100), nullable=False)
    other_names: Mapped[str | None] = mapped_column(String(100))
    date_of_birth: Mapped[date] = mapped_column(nullable=False)
    sex: Mapped[str] = mapped_column(String(1), nullable=False)
    year_code: Mapped[str] = mapped_column(String(2), nullable=False)
    primary_school: Mapped[str] = mapped_column(String(200), nullable=False)
    state_of_origin: Mapped[str] = mapped_column(String(32), nullable=False)
    lga: Mapped[str] = mapped_column(String(64), nullable=False)  # where the family lives
    choices: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)  # school ids
    documents: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    guardian_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guardian_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    guardian_email: Mapped[str | None] = mapped_column(String(254))
    guardian_relationship: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="registered")
    registered_by: Mapped[uuid.UUID | None]
    pin_hash: Mapped[bytes] = mapped_column(Hash32(), nullable=False)
    pin_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_hash: Mapped[bytes | None] = mapped_column(Hash32())
    token_expires: Mapped[datetime | None]


class Attempt(Base, TenantScoped, Permanent):
    """A candidate's sitting of one section. ``order`` is the item order the candidate saw and
    ``option_order`` each item's options in display order (indexes into the canonical list)."""

    __tablename__ = "entrance_attempt"
    __audit_entity__ = "entrance_attempt"
    __table_args__ = (
        UniqueConstraint("candidate_id", "section_id"),
        CheckConstraint(_in("mode", ATTEMPT_MODES), name="mode"),
        {"schema": S},
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.entrance_candidate.id"), nullable=False
    )
    section_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.entrance_section.id"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(3), nullable=False)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    deadline: Mapped[datetime] = mapped_column(nullable=False)
    submitted_at: Mapped[datetime | None]
    auto_submitted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    order: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    option_order: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class Response(Base, TenantScoped, Permanent):
    """The answer to one item: a canonical option index, or theory text with its marks."""

    __tablename__ = "entrance_response"
    __audit_entity__ = "entrance_response"
    __table_args__ = (
        UniqueConstraint("attempt_id", "item_id"),
        CheckConstraint("marks IS NULL OR marks >= 0", name="marks"),
        {"schema": S},
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.entrance_attempt.id"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.entrance_item.id"), nullable=False)
    choice: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text_())
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    saved_at: Mapped[datetime] = mapped_column(nullable=False)
    marks: Mapped[int | None] = mapped_column(Integer)
    marked_by: Mapped[uuid.UUID | None]


class Result(Base, TenantScoped, Permanent):
    """A candidate's scores and, after selection, the place proposed and offered."""

    __tablename__ = "entrance_result"
    __audit_entity__ = "entrance_result"
    __table_args__ = (
        UniqueConstraint("candidate_id"),
        CheckConstraint(_in("outcome", OUTCOMES), name="outcome"),
        CheckConstraint(f"route IS NULL OR {_in('route', ROUTES)}", name="route"),
        CheckConstraint("total BETWEEN 0 AND 100", name="total"),
        Index(None, "tenant_id", "exam_id", "rank"),
        {"schema": S},
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.entrance_exam.id"), nullable=False)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.entrance_candidate.id"), nullable=False
    )
    sections: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    total: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    rank: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(14), nullable=False)
    placed_at: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("org.institution.id"))
    route: Mapped[str | None] = mapped_column(String(9))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("acad.admission_application.id")
    )
