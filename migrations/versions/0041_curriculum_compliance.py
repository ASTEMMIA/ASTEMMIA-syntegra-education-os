"""Curriculum compliance (ADR-052): compliance runs, class results, gaps and roll-ups in acad.
Expand-first and additive only: a (tenant_id, id) unique key on academic_period, class_group,
subject and institution, so every foreign key of the new tables carries the tenant.

Revision ID: 0041
Revises: 0039
Create Date: 2026-12-11 20:49:55.519091
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import syntegra.platform.db

revision: str = "0041"
down_revision: str | None = "0039"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Expand: the parents of the new tenant-carrying foreign keys get a (tenant_id, id) key first.
    op.create_unique_constraint(
        op.f("uq_academic_period_tenant_id_id"),
        "academic_period",
        ["tenant_id", "id"],
        schema="acad",
    )
    op.create_unique_constraint(
        op.f("uq_class_group_tenant_id_id"), "class_group", ["tenant_id", "id"], schema="acad"
    )
    op.create_unique_constraint(
        op.f("uq_subject_tenant_id_id"), "subject", ["tenant_id", "id"], schema="acad"
    )
    op.create_unique_constraint(
        op.f("uq_institution_tenant_id_id"), "institution", ["tenant_id", "id"], schema="org"
    )
    op.create_table(
        "compliance_run",
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=9), nullable=False),
        sa.Column("by_user", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("institutions", sa.Integer(), nullable=False),
        sa.Column("classes", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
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
            "kind IN ('on_demand','scheduled')", name=op.f("ck_compliance_run_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_run")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_compliance_run_tenant_id_id")),
        schema="acad",
    )
    op.create_index(
        op.f("ix_compliance_run_tenant_id_scope_node_id_created_at"),
        "compliance_run",
        ["tenant_id", "scope_node_id", "created_at"],
        unique=False,
        schema="acad",
    )
    op.create_table(
        "compliance_rollup",
        sa.Column("run_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("parent_node_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("institutions", sa.Integer(), nullable=False),
        sa.Column("classes", sa.Integer(), nullable=False),
        sa.Column("demo_classes", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("due", sa.Integer(), nullable=False),
        sa.Column("taught_due", sa.Integer(), nullable=False),
        sa.Column("required", sa.Integer(), nullable=False),
        sa.Column("offered_required", sa.Integer(), nullable=False),
        sa.Column("to_assess", sa.Integer(), nullable=False),
        sa.Column("assessed", sa.Integer(), nullable=False),
        sa.Column("high", sa.Integer(), nullable=False),
        sa.Column("medium", sa.Integer(), nullable=False),
        sa.Column("low", sa.Integer(), nullable=False),
        sa.Column("off_track", sa.Integer(), nullable=False),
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
            "status IN ('on_track','at_risk','off_track')", name=op.f("ck_compliance_rollup_status")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "institution_id"],
            ["org.institution.tenant_id", "org.institution.id"],
            name=op.f("fk_compliance_rollup_tenant_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["acad.compliance_run.tenant_id", "acad.compliance_run.id"],
            name=op.f("fk_compliance_rollup_tenant_id_compliance_run"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_rollup")),
        sa.UniqueConstraint(
            "tenant_id",
            "run_id",
            "scope_node_id",
            name=op.f("uq_compliance_rollup_tenant_id_run_id_scope_node_id"),
        ),
        schema="acad",
    )
    op.create_index(
        op.f("ix_compliance_rollup_tenant_id_scope_node_id_created_at"),
        "compliance_rollup",
        ["tenant_id", "scope_node_id", "created_at"],
        unique=False,
        schema="acad",
    )
    op.create_table(
        "compliance_class",
        sa.Column("run_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("institution_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("class_group_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("term_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("class_name", sa.String(length=60), nullable=False),
        sa.Column("year_code", sa.String(length=8), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("week_now", sa.Integer(), nullable=True),
        sa.Column("weeks", sa.Integer(), nullable=False),
        sa.Column("required", sa.Integer(), nullable=False),
        sa.Column("offered_required", sa.Integer(), nullable=False),
        sa.Column("due", sa.Integer(), nullable=False),
        sa.Column("taught_due", sa.Integer(), nullable=False),
        sa.Column("to_assess", sa.Integer(), nullable=False),
        sa.Column("assessed", sa.Integer(), nullable=False),
        sa.Column("lessons", sa.Integer(), nullable=False),
        sa.Column("lessons_due", sa.Integer(), nullable=False),
        sa.Column("high", sa.Integer(), nullable=False),
        sa.Column("medium", sa.Integer(), nullable=False),
        sa.Column("low", sa.Integer(), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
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
            "status IN ('on_track','at_risk','off_track')", name=op.f("ck_compliance_class_status")
        ),
        sa.CheckConstraint(
            "score IS NULL OR score BETWEEN 0 AND 100", name=op.f("ck_compliance_class_score")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "class_group_id"],
            ["acad.class_group.tenant_id", "acad.class_group.id"],
            name=op.f("fk_compliance_class_tenant_id_class_group"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "institution_id"],
            ["org.institution.tenant_id", "org.institution.id"],
            name=op.f("fk_compliance_class_tenant_id_institution"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["acad.compliance_run.tenant_id", "acad.compliance_run.id"],
            name=op.f("fk_compliance_class_tenant_id_compliance_run"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "term_id"],
            ["acad.academic_period.tenant_id", "acad.academic_period.id"],
            name=op.f("fk_compliance_class_tenant_id_academic_period"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_class")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_compliance_class_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "run_id",
            "class_group_id",
            name=op.f("uq_compliance_class_tenant_id_run_id_class_group_id"),
        ),
        schema="acad",
    )
    op.create_index(
        op.f("ix_compliance_class_tenant_id_class_group_id"),
        "compliance_class",
        ["tenant_id", "class_group_id"],
        unique=False,
        schema="acad",
    )
    op.create_index(
        op.f("ix_compliance_class_tenant_id_institution_id"),
        "compliance_class",
        ["tenant_id", "institution_id"],
        unique=False,
        schema="acad",
    )
    op.create_table(
        "compliance_gap",
        sa.Column("class_result_id", syntegra.platform.db.UUIDBinary(length=16), nullable=False),
        sa.Column("subject_id", syntegra.platform.db.UUIDBinary(length=16), nullable=True),
        sa.Column("subject", sa.String(length=150), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("severity", sa.String(length=6), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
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
            "severity IN ('high','medium','low')", name=op.f("ck_compliance_gap_severity")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "class_result_id"],
            ["acad.compliance_class.tenant_id", "acad.compliance_class.id"],
            name=op.f("fk_compliance_gap_tenant_id_compliance_class"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "subject_id"],
            ["acad.subject.tenant_id", "acad.subject.id"],
            name=op.f("fk_compliance_gap_tenant_id_subject"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_gap")),
        schema="acad",
    )
    op.create_index(
        op.f("ix_compliance_gap_tenant_id_class_result_id"),
        "compliance_gap",
        ["tenant_id", "class_result_id"],
        unique=False,
        schema="acad",
    )


def downgrade() -> None:
    # The tables go with their indexes; then the parents' keys.
    op.drop_table("compliance_gap", schema="acad")
    op.drop_table("compliance_class", schema="acad")
    op.drop_table("compliance_rollup", schema="acad")
    op.drop_table("compliance_run", schema="acad")
    op.drop_constraint(
        op.f("uq_institution_tenant_id_id"), "institution", schema="org", type_="unique"
    )
    op.drop_constraint(op.f("uq_subject_tenant_id_id"), "subject", schema="acad", type_="unique")
    op.drop_constraint(
        op.f("uq_class_group_tenant_id_id"), "class_group", schema="acad", type_="unique"
    )
    op.drop_constraint(
        op.f("uq_academic_period_tenant_id_id"), "academic_period", schema="acad", type_="unique"
    )
