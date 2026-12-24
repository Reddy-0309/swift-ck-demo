"""sign_in_and_directory

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sso_connections",
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("issuer", sa.String(length=500), nullable=False),
        sa.Column("client_id", sa.String(length=200), nullable=False),
        sa.Column("sealed_secret", sa.String(), nullable=True),
        sa.Column("domains", postgresql.ARRAY(sa.String(length=253)), nullable=False),
        sa.Column("create_accounts", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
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
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_sso_connections")),
        schema="core",
    )
    op.create_table(
        "scim_tokens",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scim_tokens_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scim_tokens")),
        schema="core",
    )
    op.create_index(
        "uq_scim_tokens_live",
        "scim_tokens",
        ["tenant_id"],
        unique=True,
        schema="core",
        postgresql_where="revoked_at IS NULL",
    )
    op.create_table(
        "external_identities",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("issuer", sa.String(length=500), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("kind IN ('sso', 'lti')", name=op.f("ck_external_identities_kind")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_external_identities_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_external_identities_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_identities")),
        sa.UniqueConstraint(
            "tenant_id",
            "kind",
            "issuer",
            "subject",
            name=op.f("uq_external_identities_tenant_id_kind_issuer_subject"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_external_identities_user",
        "external_identities",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "scim_groups",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["core.groups.tenant_id", "core.groups.id"],
            name=op.f("fk_scim_groups_tenant_id_group_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scim_groups_tenant_id")
        ),
        sa.PrimaryKeyConstraint("group_id", name=op.f("pk_scim_groups")),
        schema="core",
    )
    op.create_table(
        "scim_users",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("given_name", sa.String(length=120), nullable=False),
        sa.Column("family_name", sa.String(length=120), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_scim_users_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scim_users_tenant_id")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_scim_users")),
        schema="core",
    )
    op.create_index(
        "ix_scim_users_external",
        "scim_users",
        ["tenant_id", "external_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "sign_in_attempts",
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=300), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("browser_hash", sa.String(length=64), nullable=False),
        sa.Column("nonce", sa.String(length=64), nullable=False),
        sa.Column("sealed_verifier", sa.String(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("proved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("kind IN ('sso', 'lti')", name=op.f("ck_sign_in_attempts_kind")),
        sa.CheckConstraint(
            "purpose IN ('sign_in', 'link', 'confirm')", name=op.f("ck_sign_in_attempts_purpose")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_sign_in_attempts_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_sign_in_attempts_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sign_in_attempts")),
        schema="core",
    )
    op.create_index(
        "ix_sign_in_attempts_expires",
        "sign_in_attempts",
        ["tenant_id", "expires_at"],
        unique=False,
        schema="core",
    )
    op.add_column(
        "users",
        sa.Column("origin", sa.String(length=8), server_default="console", nullable=False),
        schema="core",
    )
    # People from other systems can have no password here.
    op.drop_constraint(op.f("ck_users_active_has_password"), "users", schema="core")
    op.create_check_constraint(
        op.f("ck_users_active_has_password"),
        "users",
        "status <> 'active' OR password_hash IS NOT NULL OR origin <> 'console'",
        schema="core",
    )
    op.create_check_constraint(
        op.f("ck_users_origin"),
        "users",
        "origin IN ('console', 'sso', 'scim', 'lti')",
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    # The worker never signs anybody in.
    protect("core.sso_connections", app="SELECT, INSERT, UPDATE", worker="SELECT (tenant_id)")
    protect("core.external_identities", app="SELECT, INSERT, DELETE", worker="SELECT")
    protect(
        "core.sign_in_attempts",
        app="SELECT, INSERT, UPDATE",
        worker="SELECT (tenant_id, expires_at), DELETE",
    )
    protect("core.scim_tokens", app="SELECT, INSERT, UPDATE", worker="SELECT (tenant_id)")
    protect("core.scim_users", app=rw, worker="SELECT")
    protect("core.scim_groups", app=rw, worker="SELECT")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_origin"), "users", schema="core")
    op.drop_constraint(op.f("ck_users_active_has_password"), "users", schema="core")
    # NOT VALID keeps the people who came from other systems. They cannot sign in at this version.
    op.create_check_constraint(
        op.f("ck_users_active_has_password"),
        "users",
        "status <> 'active' OR password_hash IS NOT NULL",
        schema="core",
        postgresql_not_valid=True,
    )
    op.drop_column("users", "origin", schema="core")
    op.drop_index("ix_sign_in_attempts_expires", table_name="sign_in_attempts", schema="core")
    op.drop_table("sign_in_attempts", schema="core")
    op.drop_index("ix_scim_users_external", table_name="scim_users", schema="core")
    op.drop_table("scim_users", schema="core")
    op.drop_table("scim_groups", schema="core")
    op.drop_index("ix_external_identities_user", table_name="external_identities", schema="core")
    op.drop_table("external_identities", schema="core")
    op.drop_index(
        "uq_scim_tokens_live",
        table_name="scim_tokens",
        schema="core",
        postgresql_where="revoked_at IS NULL",
    )
    op.drop_table("scim_tokens", schema="core")
    op.drop_table("sso_connections", schema="core")
