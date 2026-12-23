"""branding

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brandings",
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("accent_colour", sa.String(length=7), nullable=True),
        sa.Column("logo_upload_id", sa.Uuid(), nullable=True),
        sa.Column("sender_name", sa.String(length=80), nullable=False),
        sa.Column("words", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            ["tenant_id", "logo_upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_brandings_tenant_id_logo_upload_id"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_brandings")),
        schema="core",
    )
    protect("core.brandings", app="SELECT, INSERT, UPDATE", worker="SELECT")


def downgrade() -> None:
    op.drop_table("brandings", schema="core")
