"""offline

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "offline_phones",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_offline_phones_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_offline_phones_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offline_phones")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_offline_phones_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_offline_phones_user",
        "offline_phones",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "offline_copies",
        sa.Column("phone_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "phone_id"],
            ["core.offline_phones.tenant_id", "core.offline_phones.id"],
            name=op.f("fk_offline_copies_tenant_id_phone_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_offline_copies_tenant_id_version_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_offline_copies_tenant_id")
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "phone_id", "version_id", name=op.f("pk_offline_copies")
        ),
        schema="core",
    )
    op.create_index(
        "ix_offline_copies_version",
        "offline_copies",
        ["tenant_id", "version_id"],
        unique=False,
        schema="core",
    )
    protect("core.offline_phones", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT, DELETE")
    protect("core.offline_copies", app="SELECT, INSERT, DELETE", worker="SELECT, DELETE")


def downgrade() -> None:
    op.drop_index("ix_offline_copies_version", table_name="offline_copies", schema="core")
    op.drop_table("offline_copies", schema="core")
    op.drop_index("ix_offline_phones_user", table_name="offline_phones", schema="core")
    op.drop_table("offline_phones", schema="core")
