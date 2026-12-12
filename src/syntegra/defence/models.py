"""Army education tables (ADR-049, ADR-051): the military school profile (org); the Army's
service personnel, posting orders, NAEC courses and NACOE programmes (org); wards of personnel,
posting transfers and NACOE students (acad); fee concessions (fin)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.defence.domain import (
    BOARDING,
    EMPHASES,
    GENDERS,
    PROVIDERS,
    SCHOOL_TYPES,
    VERIFICATION,
)
from syntegra.defence.rules import (
    CONCESSION_BASES,
    CONCESSION_STATUSES,
    COURSE_FOR,
    COURSE_RESULTS,
    EVENT_ENTITIES,
    INTAKE_STATUSES,
    NACOE_LEVELS,
    POSTING_STATUSES,
    RULE_STATUSES,
    SERVICE_STATUSES,
    SITTING_STATUSES,
    STUDENT_STATUSES,
    WARD_RELATIONSHIPS,
    WARD_STATUSES,
)
from syntegra.platform.db import Base, BigInt, Evidential, Permanent, TenantScoped

S = "org"


def _in(column: str, values: tuple[str, ...] | list[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class MilitarySchool(Base, TenantScoped, Permanent):
    """What makes an institution one of the Army's: its kind (Command Children School, Command
    Secondary School, college of education…), who provides it, the barracks or cantonment it
    serves, the state and local government area it is in, and its boarding arrangements.
    ``scope_node_id`` is the institution's."""

    __tablename__ = "military_school"
    __audit_entity__ = "military_school"
    __table_args__ = (
        UniqueConstraint("tenant_id", "institution_id"),
        CheckConstraint(_in("school_type", list(SCHOOL_TYPES)), name="school_type"),
        CheckConstraint(_in("provider", PROVIDERS), name="provider"),
        CheckConstraint(_in("boarding", BOARDING), name="boarding"),
        CheckConstraint(_in("gender", GENDERS), name="gender"),
        CheckConstraint(_in("emphasis", EMPHASES), name="emphasis"),
        CheckConstraint(_in("verification", VERIFICATION), name="verification"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    school_type: Mapped[str] = mapped_column(String(8), nullable=False)
    provider: Mapped[str] = mapped_column(String(8), nullable=False, default="army")
    formation: Mapped[str] = mapped_column(String(80), nullable=False)
    barracks: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    lga: Mapped[str] = mapped_column(String(80), nullable=False)
    boarding: Mapped[str] = mapped_column(String(16), nullable=False, default="day")
    gender: Mapped[str] = mapped_column(String(6), nullable=False, default="mixed")
    emphasis: Mapped[str] = mapped_column(String(10), nullable=False, default="general")
    model_school: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification: Mapped[str] = mapped_column(
        String(12), nullable=False, default="confirmed", server_default="confirmed"
    )
    verification_note: Mapped[str | None] = mapped_column(String(500))
    sources: Mapped[str | None] = mapped_column(Text)  # one URL per line


# --------------------------------------------------------------------------- ADR-051


class ServicePerson(Base, TenantScoped, Permanent):
    """A member of the Army, serving or not: the sponsor of a ward, or a student on an NAEC
    course. ``person_id`` links the parent or guardian record where there is one, so a parent
    sees their own wards. ``scope_node_id`` is the body that keeps the record."""

    __tablename__ = "service_person"
    __audit_entity__ = "service_person"
    __table_args__ = (
        UniqueConstraint("tenant_id", "army_number"),
        CheckConstraint(_in("service_status", SERVICE_STATUSES), name="service_status"),
        CheckConstraint(_in("rank_group", ("officers", "soldiers")), name="rank_group"),
        Index(None, "tenant_id", "person_id"),
        {"schema": S},
    )

    army_number: Mapped[str] = mapped_column(String(20), nullable=False)
    rank_code: Mapped[str] = mapped_column(String(12), nullable=False)
    rank_group: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    unit: Mapped[str] = mapped_column(String(120), nullable=False)
    formation: Mapped[str] = mapped_column(String(80), nullable=False)
    service_status: Mapped[str] = mapped_column(String(10), nullable=False, default="serving")
    killed_in_service: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mdm.person.id"))
    demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ArmyWard(Base, TenantScoped, Permanent):
    """A learner who is the child, ward or dependant of a member of the Army. Recorded by the
    school or the Army, verified by an Education Corps officer who did not record it.
    ``scope_node_id`` follows the learner's school."""

    __tablename__ = "army_ward"
    __audit_entity__ = "army_ward"
    __table_args__ = (
        UniqueConstraint("tenant_id", "learner_id", "sponsor_id"),
        CheckConstraint(_in("relationship", WARD_RELATIONSHIPS), name="relationship"),
        CheckConstraint(_in("status", WARD_STATUSES), name="status"),
        Index(None, "tenant_id", "sponsor_id"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": "acad"},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    sponsor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.service_person.id"), nullable=False
    )
    relationship: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="pending")
    recorded_by: Mapped[uuid.UUID | None]
    verified_by: Mapped[uuid.UUID | None]
    verified_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(500))


class ConcessionRule(Base, TenantScoped, Permanent):
    """A fee concession the Directorate of Command Schools Services sets for wards, by the
    sponsor's service status (or for children of personnel killed in service): a percentage of
    the charges it covers, or a fixed amount a period. Active once a second officer approves."""

    __tablename__ = "army_concession_rule"
    __audit_entity__ = "army_concession_rule"
    __table_args__ = (
        CheckConstraint(_in("basis", CONCESSION_BASES), name="basis"),
        CheckConstraint(_in("status", RULE_STATUSES), name="status"),
        CheckConstraint("(percent_bp IS NULL) <> (amount_minor IS NULL)", name="percent_or_amount"),
        CheckConstraint(_in("verification", VERIFICATION), name="verification"),
        {"schema": "fin"},
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    basis: Mapped[str] = mapped_column(String(18), nullable=False)
    percent_bp: Mapped[int | None] = mapped_column(Integer)
    amount_minor: Mapped[int | None] = mapped_column(BigInt)
    charges: Mapped[list[str] | None] = mapped_column(JSON)  # None: every charge
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="proposed")
    verification: Mapped[str] = mapped_column(String(12), nullable=False, default="confirmed")
    proposed_by: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[datetime | None]


class Concession(Base, TenantScoped, Permanent):
    """A rule applied to one verified ward: proposed, then approved by a second officer, when
    it becomes the learner's funding award in the fees module (``award_id``), so billing runs
    price it by the fees module's own rules."""

    __tablename__ = "army_concession"
    __audit_entity__ = "army_concession"
    __table_args__ = (
        CheckConstraint(_in("status", CONCESSION_STATUSES), name="status"),
        Index(None, "tenant_id", "ward_id"),
        Index(None, "tenant_id", "rule_id"),
        Index(None, "tenant_id", "award_id"),
        {"schema": "fin"},
    )

    ward_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.army_ward.id"), nullable=False)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("fin.army_concession_rule.id"), nullable=False
    )
    starts_on: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="proposed")
    proposed_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(500))
    award_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fin.funding_award.id"))


class PostingOrder(Base, TenantScoped, Permanent):
    """A sponsor's posting to another formation, from the posting order."""

    __tablename__ = "posting_order"
    __audit_entity__ = "posting_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_ref", "sponsor_id"),
        CheckConstraint(_in("status", POSTING_STATUSES), name="status"),
        Index(None, "tenant_id", "sponsor_id"),
        {"schema": S},
    )

    sponsor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.service_person.id"), nullable=False
    )
    order_ref: Mapped[str] = mapped_column(String(60), nullable=False)
    from_formation: Mapped[str] = mapped_column(String(80), nullable=False)
    from_unit: Mapped[str] = mapped_column(String(120), nullable=False)
    to_formation: Mapped[str] = mapped_column(String(80), nullable=False)
    to_unit: Mapped[str] = mapped_column(String(120), nullable=False)
    to_state: Mapped[str | None] = mapped_column(String(30))
    effective_on: Mapped[date] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="recorded")


class PostingTransfer(Base, TenantScoped, Permanent):
    """A ward's transfer started from a posting order: the transfer itself is the learners
    module's own (``transfer_id``), so it is accepted or declined there."""

    __tablename__ = "posting_transfer"
    __audit_entity__ = "posting_transfer"
    __table_args__ = (
        UniqueConstraint("tenant_id", "transfer_id"),
        Index(None, "tenant_id", "posting_id"),
        Index(None, "tenant_id", "ward_id"),
        Index(None, "tenant_id", "to_institution_id"),
        {"schema": "acad"},
    )

    posting_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.posting_order.id"), nullable=False
    )
    ward_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.army_ward.id"), nullable=False)
    transfer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.learner_transfer.id"), nullable=False
    )
    to_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )


class NaecCourse(Base, TenantScoped, Permanent):
    """A course the Nigerian Army Education Corps runs, in its catalogue."""

    __tablename__ = "naec_course"
    __audit_entity__ = "naec_course"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code"),
        CheckConstraint(_in("course_for", COURSE_FOR), name="course_for"),
        CheckConstraint("pass_mark BETWEEN 0 AND 100", name="pass_mark"),
        CheckConstraint(_in("verification", VERIFICATION), name="verification"),
        {"schema": S},
    )

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(12), nullable=False)
    course_for: Mapped[str] = mapped_column(String(8), nullable=False)
    weeks: Mapped[int] = mapped_column(Integer, nullable=False)
    pass_mark: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    verification: Mapped[str] = mapped_column(String(12), nullable=False, default="to_confirm")
    note: Mapped[str | None] = mapped_column(String(500))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class NaecSitting(Base, TenantScoped, Permanent):
    """One running of a course at a school or college of the Corps."""

    __tablename__ = "naec_sitting"
    __audit_entity__ = "naec_sitting"
    __table_args__ = (
        UniqueConstraint("tenant_id", "course_id", "name"),
        CheckConstraint(_in("status", SITTING_STATUSES), name="status"),
        Index(None, "tenant_id", "institution_id"),
        {"schema": S},
    )

    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.naec_course.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(40), nullable=False)  # e.g. 2027/1
    starts_on: Mapped[date] = mapped_column(nullable=False)
    ends_on: Mapped[date] = mapped_column(nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")


class NaecEnrolment(Base, TenantScoped, Permanent):
    """A member of the Army on a sitting, and their result: their personnel course record."""

    __tablename__ = "naec_enrolment"
    __audit_entity__ = "naec_enrolment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sitting_id", "person_id"),
        CheckConstraint(_in("result", COURSE_RESULTS), name="result"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score"),
        Index(None, "tenant_id", "person_id"),
        {"schema": S},
    )

    sitting_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.naec_sitting.id"), nullable=False
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.service_person.id"), nullable=False
    )
    result: Mapped[str] = mapped_column(String(9), nullable=False, default="enrolled")
    score: Mapped[int | None] = mapped_column(Integer)
    remarks: Mapped[str | None] = mapped_column(String(255))
    recorded_by: Mapped[uuid.UUID | None]
    recorded_at: Mapped[datetime | None]


class NacoeProgramme(Base, TenantScoped, Permanent):
    """A programme of the Nigerian Army College of Education: an NCE, or a degree run in
    affiliation with a university, at one of the existing tertiary levels."""

    __tablename__ = "nacoe_programme"
    __audit_entity__ = "nacoe_programme"
    __table_args__ = (
        UniqueConstraint("tenant_id", "institution_id", "code"),
        CheckConstraint(_in("level", NACOE_LEVELS), name="level"),
        CheckConstraint(_in("verification", VERIFICATION), name="verification"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    award: Mapped[str] = mapped_column(String(20), nullable=False)
    level: Mapped[str] = mapped_column(String(6), nullable=False)
    years: Mapped[int] = mapped_column(Integer, nullable=False)
    affiliate: Mapped[str | None] = mapped_column(String(160))
    verification: Mapped[str] = mapped_column(String(12), nullable=False, default="to_confirm")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class NacoeIntake(Base, TenantScoped, Permanent):
    """A programme's intake for one session, with its quota."""

    __tablename__ = "nacoe_intake"
    __audit_entity__ = "nacoe_intake"
    __table_args__ = (
        UniqueConstraint("tenant_id", "programme_id", "session_id"),
        CheckConstraint(_in("status", INTAKE_STATUSES), name="status"),
        Index(None, "tenant_id", "session_id"),
        {"schema": S},
    )

    programme_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{S}.nacoe_programme.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    quota: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="open")


class NacoeStudent(Base, TenantScoped, Permanent):
    """A student admitted to a programme: the learner and their enrolment at the entry year
    (NCE 1 or 100 Level), with a matriculation number; a serving member of the Army studying
    there is linked to their service record."""

    __tablename__ = "nacoe_student"
    __audit_entity__ = "nacoe_student"
    __table_args__ = (
        UniqueConstraint("tenant_id", "matric_number"),
        UniqueConstraint("tenant_id", "enrolment_id"),
        CheckConstraint(_in("status", STUDENT_STATUSES), name="status"),
        Index(None, "tenant_id", "intake_id"),
        Index(None, "tenant_id", "learner_id"),
        Index(None, "tenant_id", "service_person_id"),
        {"schema": "acad"},
    )

    intake_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{S}.nacoe_intake.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    enrolment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.enrolment.id"), nullable=False)
    matric_number: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="admitted")
    service_person_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(f"{S}.service_person.id")
    )


class ArmyEvent(Base, TenantScoped, Evidential):
    """The audit trail of Army C, as people read it: who recorded, verified, proposed,
    approved, rejected, posted or enrolled what, and when. Never edited."""

    __tablename__ = "army_event"
    __audit_entity__ = "army_event"
    __table_args__ = (
        CheckConstraint(_in("entity", EVENT_ENTITIES), name="entity"),
        Index(None, "tenant_id", "entity", "entity_id"),
        {"schema": S},
    )

    entity: Mapped[str] = mapped_column(String(10), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    at: Mapped[datetime] = mapped_column(nullable=False)
    by: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(String(500))
