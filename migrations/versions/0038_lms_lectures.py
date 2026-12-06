"""Lecture delivery from the classroom to online (ADR-050): lectures and lecture attendance, in
lms. Additive only.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-06 16:34:56.419868
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lecture",
        sa.Column("course_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("delivery", sa.String(length=9), nullable=False),
        sa.Column("starts_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("ends_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("room", sa.String(length=120), nullable=True),
        sa.Column("provider", sa.String(length=8), nullable=True),
        sa.Column("join_url", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("started_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("ended_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("recording_url", sa.String(length=500), nullable=True),
        sa.Column("cancel_reason", sa.String(length=500), nullable=True),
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
            "(delivery = 'classroom' AND join_url IS NULL) OR (delivery <> 'classroom' AND join_url IS NOT NULL AND provider IS NOT NULL)",
            name=op.f("ck_lecture_online"),
        ),
        sa.CheckConstraint(
            "delivery IN ('classroom','online','hybrid')", name=op.f("ck_lecture_delivery")
        ),
        sa.CheckConstraint(
            "provider IS NULL OR provider IN ('platform','zoom','teams','meet','other')",
            name=op.f("ck_lecture_provider"),
        ),
        sa.CheckConstraint(
            "status IN ('scheduled','live','ended','cancelled')", name=op.f("ck_lecture_status")
        ),
        sa.CheckConstraint("ends_at > starts_at", name=op.f("ck_lecture_times")),
        sa.ForeignKeyConstraint(
            ["course_id"], ["lms.course.id"], name=op.f("fk_lecture_course_id_course")
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["org.institution.id"],
            name=op.f("fk_lecture_institution_id_institution"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lecture")),
        schema="lms",
    )
    op.create_index(
        op.f("ix_lecture_tenant_id_course_id_starts_at"),
        "lecture",
        ["tenant_id", "course_id", "starts_at"],
        unique=False,
        schema="lms",
    )
    op.create_index(
        op.f("ix_lecture_tenant_id_institution_id_starts_at"),
        "lecture",
        ["tenant_id", "institution_id", "starts_at"],
        unique=False,
        schema="lms",
    )
    op.create_table(
        "lecture_attendance",
        sa.Column("lecture_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("learner_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("mode", sa.String(length=7), nullable=False),
        sa.Column("joined_at", syntegra.platform.db.UTCDateTime(), nullable=False),
        sa.Column("left_at", syntegra.platform.db.UTCDateTime(), nullable=True),
        sa.Column("recorded_by", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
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
        sa.CheckConstraint("mode IN ('in_room','online')", name=op.f("ck_lecture_attendance_mode")),
        sa.ForeignKeyConstraint(
            ["learner_id"],
            ["acad.learner.id"],
            name=op.f("fk_lecture_attendance_learner_id_learner"),
        ),
        sa.ForeignKeyConstraint(
            ["lecture_id"],
            ["lms.lecture.id"],
            name=op.f("fk_lecture_attendance_lecture_id_lecture"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lecture_attendance")),
        sa.UniqueConstraint(
            "lecture_id", "learner_id", name=op.f("uq_lecture_attendance_lecture_id_learner_id")
        ),
        schema="lms",
    )
    op.create_index(
        op.f("ix_lecture_attendance_tenant_id_learner_id"),
        "lecture_attendance",
        ["tenant_id", "learner_id"],
        unique=False,
        schema="lms",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_lecture_attendance_tenant_id_learner_id"),
        table_name="lecture_attendance",
        schema="lms",
    )
    op.drop_table("lecture_attendance", schema="lms")
    op.drop_index(
        op.f("ix_lecture_tenant_id_institution_id_starts_at"), table_name="lecture", schema="lms"
    )
    op.drop_index(
        op.f("ix_lecture_tenant_id_course_id_starts_at"), table_name="lecture", schema="lms"
    )
    op.drop_table("lecture", schema="lms")
