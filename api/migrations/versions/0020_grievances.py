"""grievances

Revision ID: 0020
Revises: 0019
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def _categories(names: str) -> None:
    for table in ("retention_settings", "purges"):
        op.drop_constraint(op.f(f"ck_{table}_category"), table, schema="core", type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_category"), table, f"category IN ({names})", schema="core"
        )


def upgrade() -> None:
    op.create_table(
        "grievance_officers",
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_grievance_officers")),
        schema="core",
    )
    op.create_table(
        "grievances",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("filed_by_ref", sa.String(length=36), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("topic", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledge_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_ref", sa.String(length=36), nullable=True),
        sa.Column("acknowledge_missed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolve_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("resolve_missed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("acknowledge_warned", sa.Integer(), nullable=True),
        sa.Column("resolve_warned", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(state = 'received') = (acknowledged_at IS NULL)"
            " AND (acknowledged_at IS NULL) = (acknowledged_by_ref IS NULL)",
            name=op.f("ck_grievances_acknowledged"),
        ),
        sa.CheckConstraint(
            "(state = 'resolved') = (resolved_at IS NOT NULL)"
            " AND (resolved_at IS NULL) = (resolved_by_ref IS NULL)"
            " AND (resolved_at IS NULL) = (outcome IS NULL)",
            name=op.f("ck_grievances_resolved"),
        ),
        sa.CheckConstraint(
            "outcome IN ('upheld', 'partly_upheld', 'not_upheld')",
            name=op.f("ck_grievances_outcome"),
        ),
        sa.CheckConstraint(
            "state IN ('received', 'acknowledged', 'waiting', 'resolved')",
            name=op.f("ck_grievances_state"),
        ),
        sa.CheckConstraint(
            "topic IN ('privacy', 'wrong_guidance', 'access', 'conduct', 'other')",
            name=op.f("ck_grievances_topic"),
        ),
        sa.CheckConstraint(
            "acknowledged_at IS NULL OR acknowledged_at <= acknowledge_by"
            " OR acknowledge_missed_at IS NOT NULL",
            name=op.f("ck_grievances_late_acknowledgement"),
        ),
        sa.CheckConstraint(
            "filed_by_ref IS NULL OR (acknowledged_by_ref IS DISTINCT FROM filed_by_ref"
            " AND resolved_by_ref IS DISTINCT FROM filed_by_ref)",
            name=op.f("ck_grievances_second_person"),
        ),
        sa.CheckConstraint(
            "resolved_at IS NULL OR resolved_at <= resolve_by OR resolve_missed_at IS NOT NULL",
            name=op.f("ck_grievances_late_resolution"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_grievances_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_grievances_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grievances")),
        sa.UniqueConstraint(
            "tenant_id", "code_hash", name=op.f("uq_grievances_tenant_id_code_hash")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_grievances_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_grievances_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "ix_grievances_running",
        "grievances",
        ["tenant_id", "received_at"],
        unique=False,
        schema="core",
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.create_index(
        "ix_grievances_user", "grievances", ["tenant_id", "user_id"], unique=False, schema="core"
    )
    op.create_table(
        "grievance_entries",
        sa.Column("grievance_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=True),
        sa.Column("by_name", sa.String(length=120), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('receipt', 'answer', 'reply', 'note')", name=op.f("ck_grievance_entries_kind")
        ),
        sa.CheckConstraint(
            "kind NOT IN ('answer', 'note') OR by_ref IS NOT NULL",
            name=op.f("ck_grievance_entries_named"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grievance_id"],
            ["core.grievances.tenant_id", "core.grievances.id"],
            name=op.f("fk_grievance_entries_tenant_id_grievance_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_grievance_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grievance_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_grievance_entries_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_grievance_entries_grievance",
        "grievance_entries",
        ["tenant_id", "grievance_id", "at"],
        unique=False,
        schema="core",
    )

    protect("core.grievances", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE, DELETE")
    protect("core.grievance_entries", app="SELECT, INSERT", worker="SELECT, DELETE")
    op.execute("GRANT UPDATE (text, by_name) ON core.grievance_entries TO swift_worker")
    protect("core.grievance_officers", app="SELECT, INSERT, UPDATE", worker="SELECT")
    _categories("'events', 'security', 'usage', 'people', 'complaints'")


def downgrade() -> None:
    for table in ("purges", "retention_settings"):
        op.execute(f"ALTER TABLE core.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DELETE FROM core.{table} WHERE category = 'complaints'")
        op.execute(f"ALTER TABLE core.{table} FORCE ROW LEVEL SECURITY")
    _categories("'events', 'security', 'usage', 'people'")
    op.drop_index("ix_grievance_entries_grievance", table_name="grievance_entries", schema="core")
    op.drop_table("grievance_entries", schema="core")
    op.drop_index("ix_grievances_user", table_name="grievances", schema="core")
    op.drop_index(
        "ix_grievances_running",
        table_name="grievances",
        schema="core",
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.drop_table("grievances", schema="core")
    op.drop_table("grievance_officers", schema="core")
