"""foundation

Revision ID: 0001
Revises: procrastinate_0043
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0001"
# The queue library ships its own revisions. Ours continue from its last one, which keeps one
# history and one head. When an upgrade of the library adds revisions, merge them the same way.
down_revision = "procrastinate_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS core")
    op.execute(
        "GRANT USAGE ON SCHEMA core TO swift_app, swift_worker, swift_content, swift_definer"
    )
    op.create_table(
        "login_throttles",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_login_throttles")),
        schema="core",
    )
    op.create_index(
        op.f("ix_login_throttles_last_failure_at"),
        "login_throttles",
        ["last_failure_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "organisations",
        sa.Column("id", sa.String(length=63), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("default_language", sa.String(length=8), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("brand_colour", sa.String(length=7), nullable=False),
        sa.Column("mfa_roles", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("single_session", sa.Boolean(), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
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
            "(kind = 'swift') = (id = 'swift')", name=op.f("ck_organisations_one_swift")
        ),
        sa.CheckConstraint(
            "id ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name=op.f("ck_organisations_id_format")
        ),
        sa.CheckConstraint("kind IN ('swift', 'client')", name=op.f("ck_organisations_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organisations")),
        schema="core",
    )
    op.create_table(
        "rate_limit_buckets",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("slot", sa.BigInteger(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", "slot", name=op.f("pk_rate_limit_buckets")),
        schema="core",
    )
    op.create_index(
        op.f("ix_rate_limit_buckets_expires_at"),
        "rate_limit_buckets",
        ["expires_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_worker_heartbeats")),
        schema="core",
    )
    op.create_table(
        "audit_entries",
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_ref", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("prev_hash", sa.String(length=64), nullable=False),
        sa.Column("entry_hash", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_audit_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", "seq", name=op.f("pk_audit_entries")),
        schema="core",
    )
    op.create_index(
        "ix_audit_entries_action",
        "audit_entries",
        ["tenant_id", "action", "seq"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_audit_entries_entity",
        "audit_entries",
        ["tenant_id", "entity_type", "entity_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "audit_heads",
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("entry_hash", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_audit_heads_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_audit_heads")),
        schema="core",
    )
    op.create_table(
        "counters",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_counters_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", "name", name=op.f("pk_counters")),
        schema="core",
    )
    op.create_table(
        "mail_messages",
        sa.Column("template", sa.String(length=64), nullable=False),
        sa.Column("sealed_message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_mail_messages_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mail_messages")),
        schema="core",
    )
    op.create_index(
        "ix_mail_messages_created",
        "mail_messages",
        ["tenant_id", "created_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "users",
        sa.Column("actor_ref", sa.Uuid(), nullable=False),
        sa.Column("login_id", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("roles", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_minor", sa.Boolean(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("work_role", sa.String(length=64), nullable=True),
        sa.Column("department", sa.String(length=120), nullable=True),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("hired_on", sa.Date(), nullable=True),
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
            "NOT (is_minor AND status = 'active')", name=op.f("ck_users_minor_not_active")
        ),
        sa.CheckConstraint(
            "status <> 'active' OR password_hash IS NOT NULL",
            name=op.f("ck_users_active_has_password"),
        ),
        sa.CheckConstraint(
            "status IN ('invited', 'active', 'suspended', 'deactivated')",
            name=op.f("ck_users_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_users_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("tenant_id", "actor_ref", name=op.f("uq_users_tenant_id_actor_ref")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_users_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "uq_users_login",
        "users",
        ["tenant_id", sa.literal_column("lower(login_id)")],
        unique=True,
        schema="core",
    )
    op.create_table(
        "one_time_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_one_time_codes_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_one_time_codes_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_one_time_codes")),
        schema="core",
    )
    op.create_index(
        "ix_one_time_codes_user",
        "one_time_codes",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "recovery_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_recovery_codes_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_recovery_codes_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recovery_codes")),
        schema="core",
    )
    op.create_index(
        "ix_recovery_codes_user",
        "recovery_codes",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "staff_assignments",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.String(length=63), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("tenant_id = 'swift'", name=op.f("ck_staff_assignments_swift_only")),
        sa.CheckConstraint("client_id <> tenant_id", name=op.f("ck_staff_assignments_not_self")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_staff_assignments_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_staff_assignments_tenant_id")
        ),
        sa.PrimaryKeyConstraint("user_id", "client_id", name=op.f("pk_staff_assignments")),
        schema="core",
    )
    op.create_table(
        "totp_devices",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("sealed_secret", sa.String(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_step", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_totp_devices_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_totp_devices_tenant_id")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_totp_devices")),
        schema="core",
    )
    op.create_table(
        "uploads",
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("multipart_id", sa.Text(), nullable=False),
        sa.Column("quarantine_key", sa.String(length=255), nullable=False),
        sa.Column("object_key", sa.String(length=255), nullable=True),
        sa.Column("media_type", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "created_by"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_uploads_tenant_id_created_by"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_uploads_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_uploads_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_uploads_status",
        "uploads",
        ["tenant_id", "status", "created_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "user_languages",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_user_languages_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_user_languages_tenant_id")
        ),
        sa.PrimaryKeyConstraint("user_id", "language", name=op.f("pk_user_languages")),
        schema="core",
    )
    op.create_table(
        "user_sessions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("refresh_hash", sa.String(length=64), nullable=False),
        sa.Column("previous_hash", sa.String(length=64), nullable=True),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("authenticated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mfa", sa.Boolean(), nullable=False),
        sa.Column("user_agent", sa.String(length=300), nullable=False),
        sa.Column("active_org", sa.String(length=63), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_user_sessions_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_user_sessions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_sessions")),
        schema="core",
    )
    op.create_index(
        "ix_user_sessions_user",
        "user_sessions",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    protect("core.organisations", app="SELECT, INSERT, UPDATE", worker="SELECT", column="id")
    protect("core.users", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.user_languages", app=rw, worker="SELECT")
    protect("core.user_sessions", app="SELECT, INSERT, UPDATE", worker="SELECT, DELETE")
    protect("core.one_time_codes", app="SELECT, INSERT, UPDATE", worker="SELECT, DELETE")
    protect("core.totp_devices", app=rw, worker="SELECT")
    protect("core.recovery_codes", app=rw, worker="SELECT")
    protect("core.staff_assignments", app=rw, worker="SELECT")
    protect("core.audit_heads", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT, UPDATE")
    # Nobody at runtime can change or remove an audit entry.
    protect("core.audit_entries", app="SELECT, INSERT", worker="SELECT, INSERT")
    protect("core.counters", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT, UPDATE")
    protect("core.uploads", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE, DELETE")
    protect("core.mail_messages", app="SELECT, INSERT", worker="SELECT, INSERT, UPDATE, DELETE")

    for table in ("rate_limit_buckets", "login_throttles", "worker_heartbeats"):
        op.execute(f"GRANT {rw} ON core.{table} TO swift_app, swift_worker")

    # Queue: the API adds jobs inside its own transaction; only the worker runs them.
    op.execute("GRANT USAGE ON SCHEMA public TO swift_app, swift_worker")
    op.execute("GRANT SELECT, INSERT ON public.procrastinate_jobs TO swift_app")
    op.execute("GRANT SELECT, INSERT ON public.procrastinate_events TO swift_app")
    op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO swift_app, swift_worker")
    for table in ("jobs", "events", "periodic_defers", "workers"):
        op.execute(f"GRANT {rw} ON public.procrastinate_{table} TO swift_worker")
    op.execute("GRANT SELECT ON public.alembic_version TO swift_app, swift_worker")

    # Two narrow cross-tenant reads. Their owner has its own policy; no role bypasses RLS.
    op.execute("GRANT SELECT ON core.organisations TO swift_definer")
    op.execute(
        "CREATE POLICY definer_read ON core.organisations FOR SELECT TO swift_definer USING (true)"
    )
    op.execute("GRANT CREATE ON SCHEMA core TO swift_definer")
    op.execute(
        """
        CREATE FUNCTION core.org_directory(ids text[])
        RETURNS TABLE (id text, kind text, name text, region text, active boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
          SELECT o.id::text, o.kind::text, o.name::text, o.region::text, o.active
          FROM core.organisations o WHERE ids IS NULL OR o.id = ANY (ids) ORDER BY o.name
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION core.tenant_ids() RETURNS SETOF text
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
          SELECT o.id::text FROM core.organisations o ORDER BY o.id
        $$
        """
    )
    for signature, grantee in (
        ("core.org_directory(text[])", "swift_app"),
        ("core.tenant_ids()", "swift_worker"),
    ):
        op.execute(f"ALTER FUNCTION {signature} OWNER TO swift_definer")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {grantee}")
    op.execute("REVOKE CREATE ON SCHEMA core FROM swift_definer")


def downgrade() -> None:
    op.execute("DROP SCHEMA core CASCADE")
