"""Learner registration tables (acad schema, CEDA §4 Learner 360, §5 admissions and enrolment,
ADR-029)."""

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
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from syntegra.core.clock import utcnow
from syntegra.core.ids import uuid7
from syntegra.platform.db import Base, BigInt, Evidential, TenantScoped

S = "acad"


class Learner(Base, TenantScoped):
    """One learner master record for life (1:1 with a person). Its scope follows the current
    enrolment, so the school a learner attends sees them and the bodies above see them all."""

    __tablename__ = "learner"
    __audit_entity__ = "learner"
    __table_args__ = (
        UniqueConstraint("tenant_id", "person_id"),
        UniqueConstraint("tenant_id", "learner_number"),
        CheckConstraint("status IN ('enrolled','not_enrolled','completed')", name="status"),
        {"schema": S},
    )

    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mdm.person.id"), nullable=False)
    learner_number: Mapped[str] = mapped_column(String(20), nullable=False)  # LRN-NNNN-NNNN-CC
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="not_enrolled")
    first_enrolled_on: Mapped[date | None]


class LearnerGuardian(Base, TenantScoped):
    __tablename__ = "learner_guardian"
    __audit_entity__ = "learner_guardian"
    __table_args__ = (
        UniqueConstraint("tenant_id", "learner_id", "guardian_person_id"),
        CheckConstraint(
            "relationship IN ('mother','father','guardian','grandparent','sibling','aunt_uncle',"
            "'foster_carer','sponsor','self','other')",
            name="relationship",
        ),
        CheckConstraint("contact_priority BETWEEN 1 AND 9", name="priority"),
        Index(None, "tenant_id", "guardian_person_id"),
        {"schema": S},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    guardian_person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mdm.person.id"), nullable=False
    )
    relationship: Mapped[str] = mapped_column(String(14), nullable=False)
    parental_responsibility: Mapped[bool] = mapped_column(nullable=False, default=True)
    contact_priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lives_with: Mapped[bool] = mapped_column(nullable=False, default=True)
    court_order_flag: Mapped[bool] = mapped_column(nullable=False, default=False)
    valid_from: Mapped[date] = mapped_column(nullable=False)
    valid_to: Mapped[date | None]


class AdmissionApplication(Base, TenantScoped):
    """Application → review → assessment → decision → offer → acceptance → enrolment (CEDA §17).
    Held at the school; the applicant becomes a person and a learner only on enrolment, so
    applications that go nowhere leave no master records behind."""

    __tablename__ = "admission_application"
    __audit_entity__ = "admission_application"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference"),
        CheckConstraint(
            "status IN ('submitted','under_review','assessment','offered','waitlisted',"
            "'rejected','accepted','declined','enrolled','withdrawn','expired')",
            name="status",
        ),
        CheckConstraint("channel IN ('school','online','transfer','entrance')", name="channel"),
        CheckConstraint(
            "assessment_score IS NULL OR assessment_score BETWEEN 0 AND 100", name="score"
        ),
        Index(None, "tenant_id", "institution_id", "status"),
        {"schema": S},
    )

    reference: Mapped[str] = mapped_column(String(20), nullable=False)  # ADM-2026-000001
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="submitted")
    channel: Mapped[str] = mapped_column(String(8), nullable=False, default="school")
    given_name: Mapped[str] = mapped_column(String(100), nullable=False)
    family_name: Mapped[str] = mapped_column(String(100), nullable=False)
    other_names: Mapped[str | None] = mapped_column(String(150))
    date_of_birth: Mapped[date] = mapped_column(nullable=False)
    sex: Mapped[str] = mapped_column(String(1), nullable=False)
    previous_school: Mapped[str | None] = mapped_column(String(200))
    guardian_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guardian_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    guardian_email: Mapped[str | None] = mapped_column(String(254))
    guardian_relationship: Mapped[str] = mapped_column(String(14), nullable=False)
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mdm.person.id"))
    assessment_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    assessment_note: Mapped[str | None] = mapped_column(String(500))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    offer_expires_on: Mapped[date | None]
    due_by: Mapped[date] = mapped_column(nullable=False)  # decision SLA (10 working days)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    enrolment_id: Mapped[uuid.UUID | None]
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class Enrolment(Base, TenantScoped):
    """A learner at an institution in a session, in a year. One active enrolment per learner:
    ``active_key`` holds the learner id while active and is unique (CEDA §6)."""

    __tablename__ = "enrolment"
    __audit_entity__ = "enrolment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "active_key"),
        CheckConstraint(
            "status IN ('active','completed','transferred_out','withdrawn','graduated')",
            name="status",
        ),
        CheckConstraint("mode IN ('full_time','part_time','distance')", name="mode"),
        CheckConstraint(
            "source IN ('admission','direct','import','transfer','promotion')", name="source"
        ),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="dates"),
        Index(None, "tenant_id", "learner_id"),
        Index(None, "tenant_id", "institution_id", "session_id", "status"),
        {"schema": S},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="full_time")
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    admission_number: Mapped[str | None] = mapped_column(String(30))  # the school's own number
    valid_from: Mapped[date] = mapped_column(nullable=False)
    valid_to: Mapped[date | None]
    exit_reason: Mapped[str | None] = mapped_column(String(255))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("acad.admission_application.id")
    )
    previous_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.enrolment.id"))
    age_override: Mapped[str | None] = mapped_column(String(255))  # why an out-of-band age
    active_key: Mapped[str | None] = mapped_column(String(36))


class ClassMembership(Base, TenantScoped):
    """Which class a learner sits in, over time (moving arms is a new row)."""

    __tablename__ = "class_membership"
    __audit_entity__ = "class_membership"
    __table_args__ = (
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="dates"),
        Index(None, "tenant_id", "class_group_id"),
        Index(None, "tenant_id", "enrolment_id"),
        {"schema": S},
    )

    enrolment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.enrolment.id"), nullable=False)
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    class_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.class_group.id"), nullable=False
    )
    valid_from: Mapped[date] = mapped_column(nullable=False)
    valid_to: Mapped[date | None]


class SubjectRegistration(Base, TenantScoped):
    """Electives a senior secondary student takes, or courses a tertiary student registers."""

    __tablename__ = "subject_registration"
    __audit_entity__ = "subject_registration"
    __table_args__ = (
        UniqueConstraint("tenant_id", "enrolment_id", "offering_id"),
        CheckConstraint("status IN ('registered','dropped')", name="status"),
        Index(None, "tenant_id", "offering_id"),
        {"schema": S},
    )

    enrolment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.enrolment.id"), nullable=False)
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.offering.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="registered")


class LearnerTransfer(Base, TenantScoped):
    """Request → receiving school accepts → enrolled there (CEDA §17). Held at the sending
    school; the receiving school sees transfers addressed to it."""

    __tablename__ = "learner_transfer"
    __audit_entity__ = "learner_transfer"
    __table_args__ = (
        CheckConstraint("status IN ('requested','accepted','declined','cancelled')", name="status"),
        Index(None, "tenant_id", "to_institution_id", "status"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    from_enrolment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.enrolment.id"), nullable=False
    )
    from_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    to_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    effective_on: Mapped[date] = mapped_column(nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    # What the receiving school should know (ADR-039): support, strengths, unfinished work.
    handover_note: Mapped[str | None] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="requested")
    requested_by: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(255))
    new_enrolment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.enrolment.id"))


class LearnerTransferRecord(Base, Evidential):
    """The learner's record at the sending school, sealed when the receiving school accepts the
    transfer (ADR-039): enrolments, attendance by term, published report cards, subjects,
    external examinations and the handover note, with a hash of the content. Never edited."""

    __tablename__ = "learner_transfer_record"
    __table_args__ = (
        UniqueConstraint("transfer_id"),
        Index(None, "tenant_id", "learner_id"),
        {"schema": S},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    transfer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.learner_transfer.id"), nullable=False
    )
    learner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("acad.learner.id"), nullable=False)
    from_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    to_institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    compiled_by: Mapped[uuid.UUID | None]
    compiled_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


# --------------------------------------------------------------------------- admissions pipeline
# Enquiry → visit → application → interview → offer → acceptance → enrolment (ADR-062). Every
# row sits at the school's scope node, so the tenant and scope filter keeps one school's
# families out of another's reach.

SOURCE_KINDS = ("advert", "referral", "website", "social", "event", "agent", "press", "other")
ENQUIRY_CHANNELS = ("phone", "walk_in", "email", "website", "event", "referral", "other")
ENQUIRY_STATUSES = ("new", "contacted", "visit_booked", "visited", "applied", "closed")
EVENT_KINDS = ("open_day", "tour", "taster_day", "information_evening", "meeting")
EVENT_STATUSES = ("scheduled", "held", "cancelled")
VISIT_KINDS = ("event", "tour", "meeting")
VISIT_STATUSES = ("booked", "attended", "no_show", "cancelled")
INTERVIEW_KINDS = ("interview", "assessment")
INTERVIEW_STATUSES = ("scheduled", "completed", "no_show", "cancelled")
TEMPLATE_KINDS = (
    "acknowledgement",
    "prospectus",
    "invitation",
    "interview",
    "offer",
    "waitlist",
    "regret",
    "custom",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ",".join(f"'{v}'" for v in values) + ")"


class AdmissionSource(Base, TenantScoped):
    """Where families heard of the school (a campaign, a referral, the website), with what it
    cost, so marketing can be judged by the places it filled."""

    __tablename__ = "admission_source"
    __audit_entity__ = "admission_source"
    __table_args__ = (
        UniqueConstraint("institution_id", "name"),
        CheckConstraint(_in("kind", SOURCE_KINDS), name="kind"),
        CheckConstraint("cost_minor >= 0", name="cost"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    cost_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)  # kobo
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AdmissionEnquiry(Base, TenantScoped):
    """A family's first contact. Held at the school; it becomes an application (never a person
    or learner) when the family applies, so enquiries that go nowhere leave no master records."""

    __tablename__ = "admission_enquiry"
    __audit_entity__ = "admission_enquiry"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference"),
        CheckConstraint(_in("channel", ENQUIRY_CHANNELS), name="channel"),
        CheckConstraint(_in("status", ENQUIRY_STATUSES), name="status"),
        CheckConstraint(
            "prospectus_method IS NULL OR prospectus_method IN ('email','post','in_person')",
            name="prospectus",
        ),
        Index(None, "tenant_id", "institution_id", "status"),
        Index(None, "institution_id", "created_at"),
        {"schema": S},
    )

    reference: Mapped[str] = mapped_column(String(20), nullable=False)  # ENQ-2026-000001
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.academic_period.id"))
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    channel: Mapped[str] = mapped_column(String(8), nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.admission_source.id"))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="new")
    child_given_name: Mapped[str] = mapped_column(String(100), nullable=False)
    child_family_name: Mapped[str] = mapped_column(String(100), nullable=False)
    child_date_of_birth: Mapped[date | None]
    child_sex: Mapped[str | None] = mapped_column(String(1))
    guardian_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guardian_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    guardian_email: Mapped[str | None] = mapped_column(String(254))
    notes: Mapped[str | None] = mapped_column(String(1000))
    follow_up_on: Mapped[date | None]
    assigned_to: Mapped[uuid.UUID | None]
    prospectus_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    prospectus_sent_on: Mapped[date | None]
    prospectus_method: Mapped[str | None] = mapped_column(String(9))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("acad.admission_application.id")
    )
    closed_reason: Mapped[str | None] = mapped_column(String(255))
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class AdmissionEvent(Base, TenantScoped):
    """An open day, tour, taster day, information evening or meeting families book onto."""

    __tablename__ = "admission_event"
    __audit_entity__ = "admission_event"
    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind"),
        CheckConstraint(_in("status", EVENT_STATUSES), name="status"),
        CheckConstraint("capacity BETWEEN 1 AND 5000", name="capacity"),
        CheckConstraint("ends_at > starts_at", name="times"),
        Index(None, "institution_id", "starts_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="scheduled")
    notes: Mapped[str | None] = mapped_column(String(1000))


class AdmissionVisit(Base, TenantScoped):
    """A family's place at an event, or a private tour or meeting, and whether they came."""

    __tablename__ = "admission_visit"
    __audit_entity__ = "admission_visit"
    __table_args__ = (
        CheckConstraint(_in("kind", VISIT_KINDS), name="kind"),
        CheckConstraint(_in("status", VISIT_STATUSES), name="status"),
        CheckConstraint("party_size BETWEEN 1 AND 10", name="party"),
        CheckConstraint("(kind = 'event') = (event_id IS NOT NULL)", name="event"),
        Index(None, "enquiry_id"),
        Index(None, "event_id", "status"),
        Index(None, "institution_id", "scheduled_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    enquiry_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_enquiry.id"), nullable=False
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.admission_event.id"))
    kind: Mapped[str] = mapped_column(String(6), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(nullable=False)
    party_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    host_user_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="booked")
    outcome: Mapped[str | None] = mapped_column(String(500))


class AdmissionInterview(Base, TenantScoped):
    """An interview or assessment of an applicant: when, where, by whom, and the outcome."""

    __tablename__ = "admission_interview"
    __audit_entity__ = "admission_interview"
    __table_args__ = (
        CheckConstraint(_in("kind", INTERVIEW_KINDS), name="kind"),
        CheckConstraint(_in("status", INTERVIEW_STATUSES), name="status"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score"),
        Index(None, "application_id"),
        Index(None, "institution_id", "scheduled_at"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_application.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    interviewer_user_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="scheduled")
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    outcome: Mapped[str | None] = mapped_column(String(500))


class AdmissionPlace(Base, TenantScoped):
    """How many places a school has in a year group for a session (its planned admission
    number). Offers stop when every place is committed; families go on the waiting list."""

    __tablename__ = "admission_place"
    __audit_entity__ = "admission_place"
    __table_args__ = (
        UniqueConstraint("institution_id", "session_id", "year_code"),
        CheckConstraint("places BETWEEN 0 AND 5000", name="places"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    year_code: Mapped[str] = mapped_column(String(8), nullable=False)
    places: Mapped[int] = mapped_column(Integer, nullable=False)


class AdmissionCriterion(Base, TenantScoped):
    """A published waiting-list criterion (a sibling at the school, lives in the catchment) and
    the points it carries."""

    __tablename__ = "admission_criterion"
    __audit_entity__ = "admission_criterion"
    __table_args__ = (
        UniqueConstraint("institution_id", "code"),
        CheckConstraint("points BETWEEN 0 AND 100", name="points"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AdmissionApplicationCriterion(Base, TenantScoped):
    """A criterion an applicant meets, with the evidence the school saw."""

    __tablename__ = "admission_application_criterion"
    __audit_entity__ = "admission_application_criterion"
    __table_args__ = (UniqueConstraint("application_id", "criterion_id"), {"schema": S})

    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_application.id"), nullable=False
    )
    criterion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_criterion.id"), nullable=False
    )
    evidence: Mapped[str] = mapped_column(String(255), nullable=False)


class AdmissionTemplate(Base, TenantScoped):
    """A standard letter or email with merge fields ({{child_first_name}}), checked against the
    published list when saved."""

    __tablename__ = "admission_template"
    __audit_entity__ = "admission_template"
    __table_args__ = (
        UniqueConstraint("institution_id", "name"),
        CheckConstraint(_in("kind", TEMPLATE_KINDS), name="kind"),
        Index(None, "institution_id", "kind", "active"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AdmissionLetter(Base, TenantScoped):
    """A letter or email sent to a family from a template, as it was sent."""

    __tablename__ = "admission_letter"
    __audit_entity__ = "admission_letter"
    __table_args__ = (
        CheckConstraint("channel IN ('email','print')", name="channel"),
        CheckConstraint("enquiry_id IS NOT NULL OR application_id IS NOT NULL", name="about"),
        Index(None, "enquiry_id"),
        Index(None, "application_id"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_template.id"), nullable=False
    )
    enquiry_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acad.admission_enquiry.id"))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("acad.admission_application.id")
    )
    channel: Mapped[str] = mapped_column(String(5), nullable=False)
    to_address: Mapped[str | None] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(nullable=False, default=utcnow)


# --------------------------------------------------------------------------- the applicant portal
# Families apply online (ADR-064): an applicant account by emailed code, drafts saved and
# resumed, a form set per intake, documents and a passport photo, the fee, then an ordinary
# ADR-029 application the school reviews. Accounts and sessions belong to the tenant; everything
# about one application sits at its school's scope node.


class ApplicantAccount(Base, TenantScoped):
    """A parent or applicant who applies online. Not a staff or parent account: it reaches only
    its own online applications."""

    __tablename__ = "applicant_account"
    __audit_entity__ = "applicant_account"
    __table_args__ = (UniqueConstraint("tenant_id", "email"), {"schema": S})

    email: Mapped[str] = mapped_column(String(254), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    last_sign_in_at: Mapped[datetime | None]


class ApplicantCode(Base, TenantScoped):
    """A one-time sign-in code, kept only as a hash, ten minutes, five tries."""

    __tablename__ = "applicant_code"
    __audit_entity__ = "applicant_code"
    __table_args__ = (Index(None, "account_id", "expires_at"), {"schema": S})

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.applicant_account.id"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_at: Mapped[datetime | None]


class ApplicantSession(Base, TenantScoped):
    """A signed-in applicant: an opaque token, kept only as a hash, for eight hours."""

    __tablename__ = "applicant_session"
    __audit_entity__ = "applicant_session"
    __table_args__ = (UniqueConstraint("token_hash"), {"schema": S})

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.applicant_account.id"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None]


class AdmissionIntake(Base, TenantScoped):
    """An intake a school opens for online applications: the session, the years, the dates, the
    fee, and the form's optional sections and the school's own questions."""

    __tablename__ = "admission_intake"
    __audit_entity__ = "admission_intake"
    __table_args__ = (
        CheckConstraint("status IN ('draft','open','closed')", name="status"),
        CheckConstraint("closes_on >= opens_on", name="dates"),
        CheckConstraint("fee_minor >= 0", name="fee"),
        Index(None, "institution_id", "status"),
        {"schema": S},
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.academic_period.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    year_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    opens_on: Mapped[date] = mapped_column(nullable=False)
    closes_on: Mapped[date] = mapped_column(nullable=False)
    fee_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(6), nullable=False, default="draft")
    # {"sections": {"medical": true, "send": true, "previous_school": true,
    #   "second_guardian": true}, "documents": ["birth_certificate", "report"],
    #   "questions": [{"key": "q1", "label": "...", "required": false}]}
    form: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    welcome: Mapped[str | None] = mapped_column(String(2000))


class IntakeSlot(Base, TenantScoped):
    """An interview or entrance-test time an applicant can book."""

    __tablename__ = "intake_slot"
    __audit_entity__ = "intake_slot"
    __table_args__ = (
        CheckConstraint("kind IN ('interview','assessment')", name="kind"),
        CheckConstraint("capacity BETWEEN 1 AND 500", name="capacity"),
        Index(None, "intake_id", "starts_at"),
        {"schema": S},
    )

    intake_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_intake.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)


class OnlineApplication(Base, TenantScoped):
    """One family's application through the portal: the draft as they fill it in, then the
    ADR-029 application it became on submission."""

    __tablename__ = "online_application"
    __audit_entity__ = "online_application"
    __table_args__ = (
        CheckConstraint("status IN ('draft','submitted','withdrawn')", name="status"),
        Index(None, "account_id"),
        Index(None, "intake_id", "status"),
        {"schema": S},
    )

    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.applicant_account.id"), nullable=False
    )
    intake_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.admission_intake.id"), nullable=False
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("org.institution.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    draft: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    consent_at: Mapped[datetime | None]
    fee_minor: Mapped[int] = mapped_column(BigInt, nullable=False, default=0)
    payment_ref: Mapped[str | None] = mapped_column(String(40))
    fee_paid_at: Mapped[datetime | None]
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("acad.admission_application.id")
    )
    submitted_at: Mapped[datetime | None]


class ApplicantDocument(Base, TenantScoped):
    """A document a family uploaded: sniffed, capped, scanned, stored under a server-made key."""

    __tablename__ = "applicant_document"
    __audit_entity__ = "applicant_document"
    __table_args__ = (
        CheckConstraint("kind IN ('birth_certificate','report','other')", name="kind"),
        CheckConstraint("scan_status IN ('clean','pending','infected')", name="scan_status"),
        Index(None, "online_application_id"),
        {"schema": S},
    )

    online_application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("acad.online_application.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(18), nullable=False)
    filename: Mapped[str] = mapped_column(String(120), nullable=False)
    mime: Mapped[str] = mapped_column(String(40), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    blob_key: Mapped[str] = mapped_column(String(200), nullable=False)
    scan_status: Mapped[str] = mapped_column(String(8), nullable=False)
    deleted_at: Mapped[datetime | None]
