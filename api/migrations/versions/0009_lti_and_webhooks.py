"""lti_and_webhooks

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SOURCES = "'self', 'staff', 'group', 'path', 'rule', 'import', 'renewal'"


def upgrade() -> None:
    op.create_table(
        "lti_platforms",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("issuer", sa.String(length=500), nullable=False),
        sa.Column("client_id", sa.String(length=200), nullable=False),
        sa.Column("auth_url", sa.String(length=500), nullable=False),
        sa.Column("token_url", sa.String(length=500), nullable=False),
        sa.Column("keys_url", sa.String(length=500), nullable=False),
        sa.Column("deployments", postgresql.ARRAY(sa.String(length=255)), nullable=False),
        sa.Column("staff_role", sa.String(length=32), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("sealed_key", sa.String(), nullable=False),
        sa.Column("public_key", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.CheckConstraint(
            "staff_role IN ('instructor', 'learning_lead')",
            name=op.f("ck_lti_platforms_staff_role"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_lti_platforms_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lti_platforms")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_lti_platforms_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "issuer",
            "client_id",
            name=op.f("uq_lti_platforms_tenant_id_issuer_client_id"),
        ),
        schema="core",
    )
    op.create_table(
        "webhooks",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("style", sa.String(length=32), nullable=False),
        sa.Column("events", postgresql.ARRAY(sa.String(length=40)), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("sealed_secret", sa.String(), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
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
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_webhooks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhooks")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_webhooks_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "lti_rosters",
        sa.Column("platform_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("members_url", sa.String(length=1000), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("found", sa.Integer(), nullable=False),
        sa.Column("added", sa.Integer(), nullable=False),
        sa.Column("problem", sa.String(length=40), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_lti_rosters_tenant_id_course_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "platform_id"],
            ["core.lti_platforms.tenant_id", "core.lti_platforms.id"],
            name=op.f("fk_lti_rosters_tenant_id_platform_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_lti_rosters_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lti_rosters")),
        sa.UniqueConstraint(
            "tenant_id",
            "platform_id",
            "context_id",
            "course_id",
            name=op.f("uq_lti_rosters_tenant_id_platform_id_context_id_course_id"),
        ),
        schema="core",
    )
    op.create_table(
        "webhook_deliveries",
        sa.Column("webhook_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.String(length=40), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("problem", sa.String(length=40), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gave_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "webhook_id"],
            ["core.webhooks.tenant_id", "core.webhooks.id"],
            name=op.f("fk_webhook_deliveries_tenant_id_webhook_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_webhook_deliveries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhook_deliveries")),
        schema="core",
    )
    op.create_index(
        "ix_webhook_deliveries_webhook",
        "webhook_deliveries",
        ["tenant_id", "webhook_id", "created_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "lti_grades",
        sa.Column("enrolment_id", sa.Uuid(), nullable=False),
        sa.Column("platform_id", sa.Uuid(), nullable=False),
        sa.Column("line_item", sa.String(length=1000), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.String(length=40), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "enrolment_id"],
            ["core.enrolments.tenant_id", "core.enrolments.id"],
            name=op.f("fk_lti_grades_tenant_id_enrolment_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "platform_id"],
            ["core.lti_platforms.tenant_id", "core.lti_platforms.id"],
            name=op.f("fk_lti_grades_tenant_id_platform_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_lti_grades_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lti_grades")),
        sa.UniqueConstraint(
            "tenant_id",
            "enrolment_id",
            "line_item",
            name=op.f("uq_lti_grades_tenant_id_enrolment_id_line_item"),
        ),
        schema="core",
    )
    op.add_column(
        "sign_in_attempts",
        sa.Column(
            "detail", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        schema="core",
    )
    op.drop_constraint(op.f("ck_enrolments_source"), "enrolments", schema="core")
    op.create_check_constraint(
        op.f("ck_enrolments_source"),
        "enrolments",
        f"source IN ({SOURCES}, 'lti')",
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    protect("core.lti_platforms", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.lti_grades", app="SELECT, INSERT", worker="SELECT, UPDATE")
    protect("core.lti_rosters", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.webhooks", app=rw, worker="SELECT")
    protect("core.webhook_deliveries", app="SELECT, INSERT, UPDATE", worker=rw)
    # The worker reads the people of a class and opens accounts for them.
    op.execute("GRANT INSERT ON core.users, core.external_identities TO swift_worker")


def downgrade() -> None:
    op.execute("REVOKE INSERT ON core.users, core.external_identities FROM swift_worker")
    op.drop_constraint(op.f("ck_enrolments_source"), "enrolments", schema="core")
    op.create_check_constraint(
        op.f("ck_enrolments_source"),
        "enrolments",
        f"source IN ({SOURCES})",
        schema="core",
        postgresql_not_valid=True,
    )
    op.drop_column("sign_in_attempts", "detail", schema="core")
    op.drop_table("lti_grades", schema="core")
    op.drop_index("ix_webhook_deliveries_webhook", table_name="webhook_deliveries", schema="core")
    op.drop_table("webhook_deliveries", schema="core")
    op.drop_table("lti_rosters", schema="core")
    op.drop_table("webhooks", schema="core")
    op.drop_table("lti_platforms", schema="core")
