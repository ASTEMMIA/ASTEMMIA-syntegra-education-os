"""The learning management system (ADR-048): courses, learning resources, rubrics and their
criteria, assignments, versioned submissions, the gradebook and LMS events, in lms. Additive only.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-06 14:12:50.654771
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

import syntegra.platform.db

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rubric",
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_rubric_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubric")),
        schema="lms",
    )
    op.create_index(
        op.f("ix_rubric_tenant_id_institution_id"),
        "rubric",
        ["tenant_id", "institution_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "rubric_criterion",
        sa.Column("rubric_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("levels", sa.JSON(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["rubric_id"], ["lms.rubric.id"], name=op.f("fk_rubric_criterion_rubric_id_rubric")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubric_criterion")),
        sa.UniqueConstraint(
            "rubric_id", "position", name=op.f("uq_rubric_criterion_rubric_id_position")
        ),
        schema="lms",
    )
    op.create_table(
        "course",
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("offering_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint("status IN ('active','archived')", name=op.f("ck_course_status")),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_course_institution_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["offering_id"], ["acad.offering.id"], name=op.f("fk_course_offering_id_offering")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_course")),
        sa.UniqueConstraint(
            "tenant_id", "offering_id", name=op.f("uq_course_tenant_id_offering_id")
        ),
        schema="lms",
    )
    op.create_index(
        op.f("ix_course_tenant_id_institution_id"),
        "course",
        ["tenant_id", "institution_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "assignment",
        sa.Column("course_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "instructions",
            sa.String(length=4000).with_variant(mysql.TEXT(), "mysql"),
            nullable=False,
        ),
        sa.Column("due_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("late_policy", sa.String(length=8), nullable=False),
        sa.Column("max_score", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("rubric_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("term_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("component", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("set_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("set_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "late_policy IN ('accept','refuse')", name=op.f("ck_assignment_late_policy")
        ),
        sa.CheckConstraint("status IN ('draft','set','closed')", name=op.f("ck_assignment_status")),
        sa.CheckConstraint(
            "component IS NULL OR term_id IS NOT NULL", name=op.f("ck_assignment_component_term")
        ),
        sa.CheckConstraint("max_score > 0", name=op.f("ck_assignment_max_score")),
        sa.ForeignKeyConstraint(
            ["course_id"], ["lms.course.id"], name=op.f("fk_assignment_course_id_course")
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"], ["lms.rubric.id"], name=op.f("fk_assignment_rubric_id_rubric")
        ),
        sa.ForeignKeyConstraint(
            ["term_id"],
            ["acad.academic_period.id"],
            name=op.f("fk_assignment_term_id_academic_period"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignment")),
        schema="lms",
    )
    op.create_index(
        op.f("ix_assignment_tenant_id_course_id"),
        "assignment",
        ["tenant_id", "course_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "learning_resource",
        sa.Column("course_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=True),
        sa.Column("mime", sa.String(length=100), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("blob_key", sa.String(length=255), nullable=True),
        sa.Column("scan_status", sa.String(length=8), nullable=True),
        sa.Column("published", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "(kind = 'document' AND blob_key IS NOT NULL AND url IS NULL) OR (kind <> 'document' AND url IS NOT NULL AND blob_key IS NULL)",
            name=op.f("ck_learning_resource_target"),
        ),
        sa.CheckConstraint(
            "kind IN ('document','link','video')", name=op.f("ck_learning_resource_kind")
        ),
        sa.CheckConstraint(
            "scan_status IS NULL OR scan_status IN ('clean','pending','infected')",
            name=op.f("ck_learning_resource_scan"),
        ),
        sa.ForeignKeyConstraint(
            ["course_id"], ["lms.course.id"], name=op.f("fk_learning_resource_course_id_course")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_resource")),
        schema="lms",
    )
    op.create_index(
        op.f("ix_learning_resource_scan_status"),
        "learning_resource",
        ["scan_status"],
        unique=False,
        schema="lms",
    )
    op.create_index(
        op.f("ix_learning_resource_tenant_id_course_id"),
        "learning_resource",
        ["tenant_id", "course_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "lms_event",
        sa.Column("assignment_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "kind IN ('set','closed','submitted','resubmit','graded','released','posted')",
            name=op.f("ck_lms_event_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["lms.assignment.id"],
            name=op.f("fk_lms_event_assignment_id_assignment"),
        ),
        sa.ForeignKeyConstraint(
            ["learner_id"], ["acad.learner.id"], name=op.f("fk_lms_event_learner_id_learner")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lms_event")),
        schema="lms",
    )
    op.create_index(
        op.f("ix_lms_event_tenant_id_assignment_id"),
        "lms_event",
        ["tenant_id", "assignment_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "submission",
        sa.Column("assignment_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("submitted_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("submitted_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column(
            "text", sa.String(length=4000).with_variant(mysql.TEXT(), "mysql"), nullable=True
        ),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("scan_pending", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint(
            "status IN ('submitted','late','resubmit','graded')", name=op.f("ck_submission_status")
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["lms.assignment.id"],
            name=op.f("fk_submission_assignment_id_assignment"),
        ),
        sa.ForeignKeyConstraint(
            ["learner_id"], ["acad.learner.id"], name=op.f("fk_submission_learner_id_learner")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission")),
        sa.UniqueConstraint(
            "assignment_id",
            "learner_id",
            "version_no",
            name=op.f("uq_submission_assignment_id_learner_id_version_no"),
        ),
        schema="lms",
    )
    op.create_index(
        op.f("ix_submission_scan_pending"),
        "submission",
        ["scan_pending"],
        unique=False,
        schema="lms",
    )
    op.create_index(
        op.f("ix_submission_tenant_id_learner_id"),
        "submission",
        ["tenant_id", "learner_id"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "grade",
        sa.Column("assignment_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("submission_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("score", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("rubric_scores", sa.JSON(), nullable=False),
        sa.Column("feedback", sa.String(length=2000), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("graded_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("graded_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("released_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("posted_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("posted_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("tenant_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("scope_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("created_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("created_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("updated_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("source_system", sa.String(length=64), nullable=True),
        sa.Column("source_ref", sa.String(length=128), nullable=True),
        sa.Column("id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.CheckConstraint("status IN ('draft','released')", name=op.f("ck_grade_status")),
        sa.CheckConstraint("score >= 0", name=op.f("ck_grade_score")),
        sa.ForeignKeyConstraint(
            ["assignment_id"], ["lms.assignment.id"], name=op.f("fk_grade_assignment_id_assignment")
        ),
        sa.ForeignKeyConstraint(
            ["learner_id"], ["acad.learner.id"], name=op.f("fk_grade_learner_id_learner")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["lms.submission.id"], name=op.f("fk_grade_submission_id_submission")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grade")),
        sa.UniqueConstraint(
            "assignment_id", "learner_id", name=op.f("uq_grade_assignment_id_learner_id")
        ),
        schema="lms",
    )
    op.create_index(
        op.f("ix_grade_tenant_id_learner_id"),
        "grade",
        ["tenant_id", "learner_id"],
        unique=False,
        schema="lms",
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_grade_tenant_id_learner_id"), table_name="grade", schema="lms")
    op.drop_table("grade", schema="lms")
    op.drop_index(op.f("ix_submission_tenant_id_learner_id"), table_name="submission", schema="lms")
    op.drop_index(op.f("ix_submission_scan_pending"), table_name="submission", schema="lms")
    op.drop_table("submission", schema="lms")
    op.drop_index(
        op.f("ix_lms_event_tenant_id_assignment_id"), table_name="lms_event", schema="lms"
    )
    op.drop_table("lms_event", schema="lms")
    op.drop_index(
        op.f("ix_learning_resource_tenant_id_course_id"),
        table_name="learning_resource",
        schema="lms",
    )
    op.drop_index(
        op.f("ix_learning_resource_scan_status"), table_name="learning_resource", schema="lms"
    )
    op.drop_table("learning_resource", schema="lms")
    op.drop_index(op.f("ix_assignment_tenant_id_course_id"), table_name="assignment", schema="lms")
    op.drop_table("assignment", schema="lms")
    op.drop_index(op.f("ix_course_tenant_id_institution_id"), table_name="course", schema="lms")
    op.drop_table("course", schema="lms")
    op.drop_table("rubric_criterion", schema="lms")
    op.drop_index(op.f("ix_rubric_tenant_id_institution_id"), table_name="rubric", schema="lms")
    op.drop_table("rubric", schema="lms")
