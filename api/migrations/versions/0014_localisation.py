"""localisation

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "glossary_terms",
        sa.Column("source_language", sa.String(length=8), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("term", sa.String(length=200), nullable=False),
        sa.Column("translation", sa.String(length=200), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("locked_by_ref", sa.String(length=36), nullable=True),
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
            "NOT locked OR locked_by_ref IS NOT NULL",
            name=op.f("ck_glossary_terms_locked_by_someone"),
        ),
        sa.CheckConstraint(
            "locked_by_ref IS DISTINCT FROM created_by_ref",
            name=op.f("ck_glossary_terms_not_self_locked"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_glossary_terms_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_glossary_terms")),
        sa.UniqueConstraint(
            "tenant_id",
            "source_language",
            "language",
            "term",
            name=op.f("uq_glossary_terms_tenant_id_source_language_language_term"),
        ),
        schema="core",
    )
    op.create_table(
        "string_tables",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("source_language", sa.String(length=8), nullable=False),
        sa.Column("languages", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        sa.Column("video_id", sa.Uuid(), nullable=True),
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
            "(kind = 'course') = (course_id IS NOT NULL)"
            " AND (kind = 'captions') = (video_id IS NOT NULL)",
            name=op.f("ck_string_tables_source"),
        ),
        sa.CheckConstraint(
            "kind IN ('course', 'captions', 'manual')", name=op.f("ck_string_tables_kind")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_string_tables_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "video_id"],
            ["core.videos.tenant_id", "core.videos.id"],
            name=op.f("fk_string_tables_tenant_id_video_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_string_tables_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_string_tables")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_string_tables_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "culture_checks",
        sa.Column("table_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "state <> 'issue' OR note <> ''", name=op.f("ck_culture_checks_issue_is_described")
        ),
        sa.CheckConstraint("state IN ('ok', 'issue')", name=op.f("ck_culture_checks_state")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["core.string_tables.tenant_id", "core.string_tables.id"],
            name=op.f("fk_culture_checks_tenant_id_table_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_culture_checks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("table_id", "language", "code", name=op.f("pk_culture_checks")),
        schema="core",
    )
    op.create_table(
        "string_entries",
        sa.Column("table_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("context", sa.String(length=300), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("hazard", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["core.string_tables.tenant_id", "core.string_tables.id"],
            name=op.f("fk_string_entries_tenant_id_table_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_string_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_string_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_string_entries_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "table_id",
            "key",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_string_entries_tenant_id_table_id_key"),
        ),
        schema="core",
    )
    op.create_table(
        "table_outputs",
        sa.Column("table_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("step_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bank_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_table_outputs_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["core.string_tables.tenant_id", "core.string_tables.id"],
            name=op.f("fk_table_outputs_tenant_id_table_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_table_outputs_tenant_id")
        ),
        sa.PrimaryKeyConstraint("table_id", "language", name=op.f("pk_table_outputs")),
        schema="core",
    )
    op.create_table(
        "string_translations",
        sa.Column("entry_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=False),
        sa.Column("translator_refs", postgresql.ARRAY(sa.String(length=36)), nullable=False),
        sa.Column("reviewed_by_ref", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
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
            "state <> 'approved' OR (reviewed_by_ref IS NOT NULL"
            " AND NOT (reviewed_by_ref = ANY (translator_refs)))",
            name=op.f("ck_string_translations_not_self_approved"),
        ),
        sa.CheckConstraint(
            "state IN ('in_progress', 'in_review', 'approved', 'outdated')",
            name=op.f("ck_string_translations_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "entry_id"],
            ["core.string_entries.tenant_id", "core.string_entries.id"],
            name=op.f("fk_string_translations_tenant_id_entry_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_string_translations_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_string_translations")),
        sa.UniqueConstraint(
            "tenant_id",
            "entry_id",
            "language",
            name=op.f("uq_string_translations_tenant_id_entry_id_language"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_string_translations_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "voice_items",
        sa.Column("translation_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("voice", sa.String(length=200), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=True),
        sa.Column("heard", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=False),
        sa.Column("recorded_by_ref", sa.String(length=36), nullable=True),
        sa.Column("checked_by_ref", sa.String(length=36), nullable=True),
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
            "(state = 'queued') = (upload_id IS NULL)"
            " AND (upload_id IS NULL) = (recorded_by_ref IS NULL)",
            name=op.f("ck_voice_items_recorded"),
        ),
        sa.CheckConstraint(
            "state <> 'checked' OR (checked_by_ref IS NOT NULL"
            " AND checked_by_ref <> recorded_by_ref)",
            name=op.f("ck_voice_items_not_self_checked"),
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'recorded', 'checked', 'rejected')",
            name=op.f("ck_voice_items_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "translation_id"],
            ["core.string_translations.tenant_id", "core.string_translations.id"],
            name=op.f("fk_voice_items_tenant_id_translation_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_voice_items_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_voice_items_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_voice_items")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_voice_items_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_voice_items_translation",
        "voice_items",
        ["tenant_id", "translation_id"],
        unique=False,
        schema="core",
    )

    protect("core.glossary_terms", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT")
    protect("core.string_tables", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.string_entries", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT")
    protect("core.string_translations", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.table_outputs", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.culture_checks", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.voice_items", app="SELECT, INSERT, UPDATE", worker="SELECT")


def downgrade() -> None:
    op.drop_index("ix_voice_items_translation", table_name="voice_items", schema="core")
    op.drop_table("voice_items", schema="core")
    op.drop_table("string_translations", schema="core")
    op.drop_table("table_outputs", schema="core")
    op.drop_table("string_entries", schema="core")
    op.drop_table("culture_checks", schema="core")
    op.drop_table("string_tables", schema="core")
    op.drop_table("glossary_terms", schema="core")
