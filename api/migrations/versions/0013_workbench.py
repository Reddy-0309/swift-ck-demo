"""workbench

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversions",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("deliverable_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("requested_engine", sa.String(length=16), nullable=False),
        sa.Column("engine", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=True),
        sa.Column("input_hash", sa.String(length=64), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("exported", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("exported_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status <> 'exported' OR exported_at IS NOT NULL", name=op.f("ck_conversions_exported")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'ready', 'failed', 'exported')",
            name=op.f("ck_conversions_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_conversions_tenant_id_deliverable_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_conversions_tenant_id_source_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_conversions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversions")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_conversions_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_conversions_deliverable",
        "conversions",
        ["tenant_id", "deliverable_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "conversion_items",
        sa.Column("conversion_id", sa.Uuid(), nullable=False),
        sa.Column("module_id", sa.Uuid(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("span_start", sa.Integer(), nullable=True),
        sa.Column("span_end", sa.Integer(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("decided_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "kind IN ('objective', 'gap', 'module', 'scene', 'question')",
            name=op.f("ck_conversion_items_kind"),
        ),
        sa.CheckConstraint(
            "state <> 'accepted' OR (page IS NOT NULL AND excerpt IS NOT NULL AND excerpt <> '')",
            name=op.f("ck_conversion_items_accepted_is_cited"),
        ),
        sa.CheckConstraint(
            "state = 'proposed' OR decided_by_ref IS NOT NULL",
            name=op.f("ck_conversion_items_decided"),
        ),
        sa.CheckConstraint(
            "state IN ('proposed', 'accepted', 'rejected')", name=op.f("ck_conversion_items_state")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "conversion_id"],
            ["core.conversions.tenant_id", "core.conversions.id"],
            name=op.f("fk_conversion_items_tenant_id_conversion_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "module_id"],
            ["core.conversion_items.tenant_id", "core.conversion_items.id"],
            name=op.f("fk_conversion_items_tenant_id_module_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_conversion_items_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversion_items")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_conversion_items_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_conversion_items_order",
        "conversion_items",
        ["tenant_id", "conversion_id", "position"],
        unique=False,
        schema="core",
    )

    protect("core.conversions", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.conversion_items", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT")


def downgrade() -> None:
    op.drop_index("ix_conversion_items_order", table_name="conversion_items", schema="core")
    op.drop_table("conversion_items", schema="core")
    op.drop_index("ix_conversions_deliverable", table_name="conversions", schema="core")
    op.drop_table("conversions", schema="core")
