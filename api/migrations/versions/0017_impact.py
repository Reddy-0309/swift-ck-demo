"""impact

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "checklists",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_checklists_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_checklists_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklists")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_checklists_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "kpis",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("better", sa.String(length=8), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("better IN ('up', 'down')", name=op.f("ck_kpis_better")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_kpis_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_kpis_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kpis")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_kpis_tenant_id_code")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_kpis_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "surveys",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("open", sa.Boolean(), nullable=False),
        sa.Column("questions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_surveys_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_surveys_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_surveys")),
        sa.UniqueConstraint("tenant_id", "course_id", name=op.f("uq_surveys_tenant_id_course_id")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_surveys_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "kpi_values",
        sa.Column("kpi_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "value NOT IN ('NaN', 'Infinity', '-Infinity')", name=op.f("ck_kpi_values_a_number")
        ),
        sa.CheckConstraint(
            "extract(day FROM month) = 1", name=op.f("ck_kpi_values_first_of_month")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "kpi_id"],
            ["core.kpis.tenant_id", "core.kpis.id"],
            name=op.f("fk_kpi_values_tenant_id_kpi_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_kpi_values_tenant_id")
        ),
        sa.PrimaryKeyConstraint("kpi_id", "month", name=op.f("pk_kpi_values")),
        schema="core",
    )
    op.create_table(
        "observations",
        sa.Column("checklist_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject_ref", sa.String(length=36), nullable=False),
        sa.Column("observer_ref", sa.String(length=36), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("observer_ref <> subject_ref", name=op.f("ck_observations_not_oneself")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "checklist_id"],
            ["core.checklists.tenant_id", "core.checklists.id"],
            name=op.f("fk_observations_tenant_id_checklist_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_observations_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_observations_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observations")),
        schema="core",
    )
    op.create_index(
        "ix_observations_checklist",
        "observations",
        ["tenant_id", "checklist_id", "day"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_observations_user",
        "observations",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "survey_answers",
        sa.Column("survey_id", sa.Uuid(), nullable=False),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("released_on", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "survey_id"],
            ["core.surveys.tenant_id", "core.surveys.id"],
            name=op.f("fk_survey_answers_tenant_id_survey_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_survey_answers_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_survey_answers")),
        schema="core",
    )
    op.create_index(
        "ix_survey_answers_released",
        "survey_answers",
        ["tenant_id", "survey_id", "released_on"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "survey_receipts",
        sa.Column("survey_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "survey_id"],
            ["core.surveys.tenant_id", "core.surveys.id"],
            name=op.f("fk_survey_receipts_tenant_id_survey_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_survey_receipts_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_survey_receipts_tenant_id")
        ),
        sa.PrimaryKeyConstraint("survey_id", "user_id", name=op.f("pk_survey_receipts")),
        schema="core",
    )
    op.create_table(
        "nudges",
        sa.Column("enrolment_id", sa.Uuid(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "enrolment_id"],
            ["core.enrolments.tenant_id", "core.enrolments.id"],
            name=op.f("fk_nudges_tenant_id_enrolment_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_nudges_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nudges")),
        schema="core",
    )
    op.create_index(
        "ix_nudges_enrolment",
        "nudges",
        ["tenant_id", "enrolment_id", sa.literal_column("at DESC")],
        unique=False,
        schema="core",
    )

    protect("core.surveys", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.survey_answers", app="SELECT, INSERT, UPDATE (released_on)", worker="SELECT")
    protect("core.survey_receipts", app="SELECT, INSERT", worker="SELECT")
    protect("core.checklists", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.observations", app="SELECT, INSERT", worker="SELECT")
    protect("core.kpis", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.kpi_values", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.nudges", app="SELECT, INSERT", worker="SELECT")


def downgrade() -> None:
    op.drop_index("ix_nudges_enrolment", table_name="nudges", schema="core")
    op.drop_table("nudges", schema="core")
    op.drop_table("survey_receipts", schema="core")
    op.drop_index("ix_survey_answers_released", table_name="survey_answers", schema="core")
    op.drop_table("survey_answers", schema="core")
    op.drop_index("ix_observations_user", table_name="observations", schema="core")
    op.drop_index("ix_observations_checklist", table_name="observations", schema="core")
    op.drop_table("observations", schema="core")
    op.drop_table("kpi_values", schema="core")
    op.drop_table("surveys", schema="core")
    op.drop_table("kpis", schema="core")
    op.drop_table("checklists", schema="core")
