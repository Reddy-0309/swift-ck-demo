"""reports

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("quarter", sa.String(length=7), nullable=False),
        sa.Column("scheduled", sa.Boolean(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("object_key", sa.String(length=300), nullable=True),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("quarter ~ '^[0-9]{4}-Q[1-4]$'", name=op.f("ck_reports_quarter")),
        sa.CheckConstraint(
            "(object_key IS NULL) = (finished_at IS NULL)", name=op.f("ck_reports_finished")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_reports_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reports")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_reports_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_reports_created",
        "reports",
        ["tenant_id", sa.literal_column("created_at DESC")],
        unique=False,
        schema="core",
    )
    op.create_index(
        "uq_reports_scheduled",
        "reports",
        ["tenant_id", "quarter"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("scheduled"),
    )
    op.create_table(
        "report_readers",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_report_readers_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_report_readers_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", "user_id", name=op.f("pk_report_readers")),
        schema="core",
    )

    protect("core.reports", app="SELECT, INSERT", worker="SELECT, INSERT, UPDATE")
    protect("core.report_readers", app="SELECT, INSERT, DELETE", worker="SELECT")


def downgrade() -> None:
    op.drop_table("report_readers", schema="core")
    op.drop_index(
        "uq_reports_scheduled",
        table_name="reports",
        schema="core",
        postgresql_where=sa.text("scheduled"),
    )
    op.drop_index("ix_reports_created", table_name="reports", schema="core")
    op.drop_table("reports", schema="core")
