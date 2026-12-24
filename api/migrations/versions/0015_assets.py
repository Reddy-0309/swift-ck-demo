"""assets

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("rights_id", sa.Uuid(), nullable=False),
        sa.Column("kit_id", sa.Uuid(), nullable=True),
        sa.Column("upload_id", sa.Uuid(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("alt_text", sa.String(length=500), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=False),
        sa.Column("colours", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind <> 'brand_kit' OR (upload_id IS NULL AND kit_id IS NULL)",
            name=op.f("ck_assets_kit_is_a_folder"),
        ),
        sa.CheckConstraint(
            "kind IN ('brand_kit', 'template', 'character', 'image', 'icon', 'audio',"
            " 'music', 'video', 'font', 'document')",
            name=op.f("ck_assets_kind"),
        ),
        sa.CheckConstraint(
            "(upload_id IS NULL) = (sha256 IS NULL)", name=op.f("ck_assets_file_has_hash")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "kit_id"],
            ["core.assets.tenant_id", "core.assets.id"],
            name=op.f("fk_assets_tenant_id_kit_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "rights_id"],
            ["core.rights_records.tenant_id", "core.rights_records.id"],
            name=op.f("fk_assets_tenant_id_rights_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_assets_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_assets_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assets")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_assets_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "sha256", name=op.f("uq_assets_tenant_id_sha256")),
        schema="core",
    )
    op.create_index(
        "ix_assets_rights", "assets", ["tenant_id", "rights_id"], unique=False, schema="core"
    )
    op.create_table(
        "asset_uses",
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("video_id", sa.Uuid(), nullable=True),
        sa.Column("courseware_id", sa.Uuid(), nullable=True),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(video_id IS NULL) <> (courseware_id IS NULL)", name=op.f("ck_asset_uses_one_target")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["core.assets.tenant_id", "core.assets.id"],
            name=op.f("fk_asset_uses_tenant_id_asset_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "courseware_id"],
            ["core.courseware.tenant_id", "core.courseware.id"],
            name=op.f("fk_asset_uses_tenant_id_courseware_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "video_id"],
            ["core.videos.tenant_id", "core.videos.id"],
            name=op.f("fk_asset_uses_tenant_id_video_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_asset_uses_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_uses")),
        sa.UniqueConstraint(
            "tenant_id",
            "asset_id",
            "courseware_id",
            name=op.f("uq_asset_uses_tenant_id_asset_id_courseware_id"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "asset_id",
            "video_id",
            name=op.f("uq_asset_uses_tenant_id_asset_id_video_id"),
        ),
        schema="core",
    )
    op.add_column(
        "courseware_files", sa.Column("sha256", sa.String(length=64), nullable=True), schema="core"
    )
    op.create_index(
        "ix_courseware_files_sha256",
        "courseware_files",
        ["tenant_id", "sha256"],
        unique=False,
        schema="core",
    )
    op.add_column(
        "rights_records",
        sa.Column("kind", sa.String(length=16), server_default="licence", nullable=False),
        schema="core",
    )
    op.add_column(
        "rights_records", sa.Column("alerted_days", sa.Integer(), nullable=True), schema="core"
    )
    op.add_column("voice_items", sa.Column("rights_id", sa.Uuid(), nullable=True), schema="core")
    op.create_foreign_key(
        op.f("fk_voice_items_tenant_id_rights_id"),
        "voice_items",
        "rights_records",
        ["tenant_id", "rights_id"],
        ["tenant_id", "id"],
        source_schema="core",
        referent_schema="core",
    )

    op.create_check_constraint(
        op.f("ck_rights_records_kind"),
        "rights_records",
        "kind IN ('licence', 'voice_release', 'own_work')",
        schema="core",
    )
    op.execute(
        "GRANT UPDATE (alerted_days, updated_at, row_version) ON"
        " core.rights_records TO swift_worker"
    )

    protect("core.assets", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.asset_uses", app="SELECT, INSERT, DELETE", worker="SELECT")


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (alerted_days, updated_at, row_version) ON"
        " core.rights_records FROM swift_worker"
    )
    op.drop_constraint(
        op.f("ck_rights_records_kind"), "rights_records", schema="core", type_="check"
    )
    op.drop_constraint(
        op.f("fk_voice_items_tenant_id_rights_id"), "voice_items", schema="core", type_="foreignkey"
    )
    op.drop_column("voice_items", "rights_id", schema="core")
    op.drop_column("rights_records", "alerted_days", schema="core")
    op.drop_column("rights_records", "kind", schema="core")
    op.drop_index("ix_courseware_files_sha256", table_name="courseware_files", schema="core")
    op.drop_column("courseware_files", "sha256", schema="core")
    op.drop_table("asset_uses", schema="core")
    op.drop_index("ix_assets_rights", table_name="assets", schema="core")
    op.drop_table("assets", schema="core")
