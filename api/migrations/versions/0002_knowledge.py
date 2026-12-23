"""knowledge

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


# The service checks these rules first and gives a useful message. The database repeats the ones
# that must hold even if the service has a bug or somebody writes SQL by hand.
VERSION_CONTENT = (
    "title, language, risk, escalation_route, audience, task_ids, situation_codes, "
    "equipment_models, asset_ids, zone_ids, workflow_states, screen_ids, source_id, section, "
    "run_id, based_on_id, editor_refs, minor, content_hash, hazard_hash, hazard_check_required, "
    "round, number, guide_id"
)
TRANSLATION_CONTENT = (
    "version_id, language, revision, title, escalation_route, origin, translator_refs, "
    "content_hash, hazard_hash, hazard_check_required, round"
)


def _row(alias: str, columns: str) -> str:
    return "(" + ", ".join(f"{alias}.{c.strip()}" for c in columns.split(",")) + ")"


FUNCTIONS = (
    f"""
    CREATE FUNCTION core.guard_guide_versions() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'draft' THEN
          RAISE EXCEPTION 'a version starts as a draft' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END IF;
      IF TG_OP = 'DELETE' THEN
        IF OLD.state <> 'draft' OR OLD.round > 0 THEN
          RAISE EXCEPTION 'only an unsubmitted draft can be deleted'
            USING ERRCODE = 'check_violation';
        END IF;
        RETURN OLD;
      END IF;
      IF OLD.state <> 'draft'
         AND {_row("OLD", VERSION_CONTENT)} IS DISTINCT FROM {_row("NEW", VERSION_CONTENT)} THEN
        RAISE EXCEPTION 'a % version cannot be changed', OLD.state
          USING ERRCODE = 'check_violation';
      END IF;
      IF NOT OLD.editor_refs <@ NEW.editor_refs THEN
        RAISE EXCEPTION 'an author cannot be taken off a version'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.published_at IS NOT NULL
         AND (OLD.published_at, OLD.published_by_ref, OLD.effective_from)
             IS DISTINCT FROM (NEW.published_at, NEW.published_by_ref, NEW.effective_from) THEN
        RAISE EXCEPTION 'the publishing record cannot be changed'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.state <> NEW.state AND NOT (OLD.state, NEW.state) IN (
           ('draft', 'in_review'), ('in_review', 'draft'), ('in_review', 'published'),
           ('published', 'superseded'), ('published', 'withdrawn'), ('published', 'suspended'),
           ('suspended', 'published'), ('suspended', 'withdrawn'),
           ('suspended', 'superseded'), ('superseded', 'withdrawn')) THEN
        RAISE EXCEPTION 'a version cannot go from % to %', OLD.state, NEW.state
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.state = 'in_review' AND OLD.state = 'draft' AND NEW.risk = 'LOW' AND EXISTS (
           SELECT 1 FROM core.guide_blocks b
           WHERE b.tenant_id = NEW.tenant_id AND b.version_id = NEW.id
             AND b.type IN ('warning', 'prohibition', 'escalation')) THEN
        RAISE EXCEPTION 'hazard text cannot be LOW risk' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.state = 'published' AND OLD.state = 'in_review' THEN
        IF NEW.published_by_ref IS NULL OR NEW.published_at IS NULL
           OR NEW.effective_from IS NULL OR NEW.published_by_ref = ANY (NEW.editor_refs) THEN
          RAISE EXCEPTION 'someone who did not edit the version must publish it'
            USING ERRCODE = 'check_violation';
        END IF;
        IF (SELECT count(DISTINCT a.kind) FROM core.approvals a
            WHERE a.tenant_id = NEW.tenant_id AND a.version_id = NEW.id
              AND a.translation_id IS NULL AND a.round = NEW.round
              AND a.decision = 'approved' AND a.content_hash = NEW.content_hash
              AND (a.kind = 'sme' OR (a.kind = 'hazard'
                   AND (NEW.risk = 'HIGH' OR NEW.hazard_check_required))))
           < (CASE WHEN NEW.risk = 'HIGH' OR NEW.hazard_check_required THEN 2 ELSE 1 END) THEN
          RAISE EXCEPTION 'the version does not have every approval it needs'
            USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$
    """,
    """
    CREATE FUNCTION core.guard_guide_blocks() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      parent text;
      wanted uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.version_id ELSE NEW.version_id END;
    BEGIN
      IF TG_OP = 'UPDATE' AND OLD.version_id <> NEW.version_id THEN
        RAISE EXCEPTION 'a block cannot move to another version'
          USING ERRCODE = 'check_violation';
      END IF;
      SELECT state INTO parent FROM core.guide_versions WHERE id = wanted FOR SHARE;
      IF parent IS NULL AND TG_OP = 'DELETE' THEN
        RETURN OLD;  -- the draft itself is being deleted
      END IF;
      IF parent IS NOT NULL AND parent <> 'draft' THEN
        RAISE EXCEPTION 'the blocks of a % version cannot be changed', parent
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END $$
    """,
    f"""
    CREATE FUNCTION core.guard_translations() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      source core.guide_versions;
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'draft' THEN
          RAISE EXCEPTION 'a translation starts as a draft' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END IF;
      IF TG_OP = 'DELETE' THEN
        IF OLD.state <> 'draft' OR OLD.round > 0 THEN
          RAISE EXCEPTION 'only an unsubmitted draft can be deleted'
            USING ERRCODE = 'check_violation';
        END IF;
        RETURN OLD;
      END IF;
      IF OLD.state <> 'draft' AND {_row("OLD", TRANSLATION_CONTENT)}
         IS DISTINCT FROM {_row("NEW", TRANSLATION_CONTENT)} THEN
        RAISE EXCEPTION 'a translation in state % cannot be changed', OLD.state
          USING ERRCODE = 'check_violation';
      END IF;
      IF NOT OLD.translator_refs <@ NEW.translator_refs THEN
        RAISE EXCEPTION 'a translator cannot be taken off a translation'
          USING ERRCODE = 'check_violation';
      END IF;
      IF OLD.state <> NEW.state AND NOT (OLD.state, NEW.state) IN (
           ('draft', 'bilingual_review'), ('bilingual_review', 'draft'),
           ('bilingual_review', 'hazard_check'), ('bilingual_review', 'approved'),
           ('hazard_check', 'draft'), ('hazard_check', 'approved'),
           ('draft', 'withdrawn'), ('bilingual_review', 'withdrawn'),
           ('hazard_check', 'withdrawn'), ('approved', 'withdrawn')) THEN
        RAISE EXCEPTION 'a translation cannot go from % to %', OLD.state, NEW.state
          USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.state = 'approved' AND OLD.state <> 'approved' THEN
        SELECT * INTO source FROM core.guide_versions WHERE id = NEW.version_id;
        IF source.state IS NULL OR source.state NOT IN ('in_review', 'published') THEN
          RAISE EXCEPTION 'the source version is not final' USING ERRCODE = 'check_violation';
        END IF;
        IF (SELECT count(DISTINCT a.kind) FROM core.approvals a
            WHERE a.tenant_id = NEW.tenant_id AND a.translation_id = NEW.id
              AND a.round = NEW.round AND a.decision = 'approved'
              AND a.content_hash = NEW.content_hash
              AND (a.kind = 'bilingual' OR (a.kind = 'hazard'
                   AND (source.risk = 'HIGH' OR NEW.hazard_check_required))))
           < (CASE WHEN source.risk = 'HIGH' OR NEW.hazard_check_required THEN 2 ELSE 1 END) THEN
          RAISE EXCEPTION 'the translation does not have every approval it needs'
            USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$
    """,
    """
    CREATE FUNCTION core.guard_translation_blocks() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      parent text;
      wanted uuid :=
        CASE WHEN TG_OP = 'DELETE' THEN OLD.translation_id ELSE NEW.translation_id END;
    BEGIN
      IF TG_OP = 'UPDATE' AND OLD.translation_id <> NEW.translation_id THEN
        RAISE EXCEPTION 'a block cannot move to another translation'
          USING ERRCODE = 'check_violation';
      END IF;
      SELECT state INTO parent FROM core.translations WHERE id = wanted FOR SHARE;
      IF parent IS NULL AND TG_OP = 'DELETE' THEN
        RETURN OLD;
      END IF;
      IF parent IS NOT NULL AND parent <> 'draft' THEN
        RAISE EXCEPTION 'the text of a translation in state % cannot be changed', parent
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END $$
    """,
    """
    CREATE FUNCTION core.guard_approvals() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      version core.guide_versions;
      translation core.translations;
    BEGIN
      IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a decision cannot be changed or removed'
          USING ERRCODE = 'check_violation';
      END IF;
      SELECT * INTO version FROM core.guide_versions WHERE id = NEW.version_id FOR SHARE;
      IF version.id IS NULL THEN
        RETURN NEW;  -- the foreign key refuses it with a clearer message
      END IF;
      IF NEW.translation_id IS NULL THEN
        IF version.state <> 'in_review' OR NEW.round <> version.round
           OR NEW.content_hash <> version.content_hash
           OR NEW.hazard_hash <> version.hazard_hash THEN
          RAISE EXCEPTION 'the decision is not about the text in review'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.actor_ref = ANY (version.editor_refs) THEN
          RAISE EXCEPTION 'no one approves their own work' USING ERRCODE = 'check_violation';
        END IF;
      ELSE
        SELECT * INTO translation FROM core.translations WHERE id = NEW.translation_id FOR SHARE;
        IF translation.id IS NULL THEN
          RETURN NEW;
        END IF;
        IF translation.version_id <> NEW.version_id
           OR translation.state <> (CASE NEW.kind
                WHEN 'bilingual' THEN 'bilingual_review' ELSE 'hazard_check' END)
           OR NEW.round <> translation.round OR NEW.language <> translation.language
           OR NEW.content_hash <> translation.content_hash
           OR NEW.hazard_hash <> translation.hazard_hash THEN
          RAISE EXCEPTION 'the decision is not about the text in review'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.actor_ref = ANY (translation.translator_refs)
           OR (NEW.kind = 'hazard' AND NEW.actor_ref = ANY (version.editor_refs)) THEN
          RAISE EXCEPTION 'no one approves their own work' USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      IF EXISTS (SELECT 1 FROM core.approvals a
                 WHERE a.tenant_id = NEW.tenant_id AND a.version_id = NEW.version_id
                   AND a.translation_id IS NOT DISTINCT FROM NEW.translation_id
                   AND a.round = NEW.round AND a.kind <> NEW.kind
                   AND a.actor_ref = NEW.actor_ref) THEN
        RAISE EXCEPTION 'one person cannot decide in two roles'
          USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$
    """,
)
ALL = "INSERT OR UPDATE OR DELETE"
TRIGGERS = (
    ("guard_guide_versions", "guide_versions", ALL),
    ("guard_guide_blocks", "guide_blocks", ALL),
    ("guard_translations", "translations", ALL),
    ("guard_translation_blocks", "translation_blocks", ALL),
    ("guard_approvals", "approvals", ALL),
)


def upgrade() -> None:
    op.create_table(
        "guides",
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("source_changed", sa.Boolean(), nullable=False),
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
        sa.CheckConstraint(
            "key ~ '^[a-z0-9][a-z0-9.-]{0,119}$'", name=op.f("ck_guides_key_format")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_guides_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guides")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_guides_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "key", name=op.f("uq_guides_tenant_id_key")),
        schema="core",
    )
    op.create_table(
        "rights_records",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("holder", sa.String(length=200), nullable=False),
        sa.Column("licence", sa.String(length=500), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_rights_records_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rights_records")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_rights_records_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "slide_templates",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("object_key", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_slide_templates_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_slide_templates")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_slide_templates_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "sha256", name=op.f("uq_slide_templates_tenant_id_sha256")
        ),
        schema="core",
    )
    op.create_table(
        "sources",
        sa.Column("document_key", sa.String(length=64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("object_key", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("superseded_by", sa.Uuid(), nullable=True),
        sa.Column("findings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.CheckConstraint(
            "status IN ('processing', 'ready', 'failed')", name=op.f("ck_sources_status")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "superseded_by"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_sources_tenant_id_superseded_by"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_sources_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
        sa.UniqueConstraint(
            "tenant_id",
            "document_key",
            "revision",
            name=op.f("uq_sources_tenant_id_document_key_revision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_sources_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "sha256", name=op.f("uq_sources_tenant_id_sha256")),
        schema="core",
    )
    op.create_table(
        "extraction_runs",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("requested_engine", sa.String(length=16), nullable=False),
        sa.Column("engine", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=True),
        sa.Column("input_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'done', 'failed')", name=op.f("ck_extraction_runs_status")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_extraction_runs_tenant_id_source_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_extraction_runs_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extraction_runs")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_extraction_runs_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_extraction_runs_source",
        "extraction_runs",
        ["tenant_id", "source_id", "created_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "source_pages",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ocr", sa.Boolean(), nullable=False),
        sa.Column("confidence", sa.Integer(), nullable=True),
        sa.Column("image_key", sa.String(length=255), nullable=True),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_source_pages_tenant_id_source_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_source_pages_tenant_id")
        ),
        sa.PrimaryKeyConstraint("source_id", "number", name=op.f("pk_source_pages")),
        schema="core",
    )
    op.create_table(
        "guide_versions",
        sa.Column("guide_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("risk", sa.String(length=8), nullable=False),
        sa.Column("escalation_route", sa.String(length=300), nullable=True),
        sa.Column("audience", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("task_ids", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("situation_codes", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("equipment_models", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("asset_ids", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("zone_ids", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("workflow_states", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("screen_ids", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("section", sa.String(length=300), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("based_on_id", sa.Uuid(), nullable=True),
        sa.Column("editor_refs", postgresql.ARRAY(sa.String(length=36)), nullable=False),
        sa.Column("minor", sa.Boolean(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("hazard_check_required", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("hazard_hash", sa.String(length=64), nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_ref", sa.String(length=36), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.String(length=500), nullable=True),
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
            "risk IN ('LOW', 'MEDIUM', 'HIGH')", name=op.f("ck_guide_versions_risk")
        ),
        sa.CheckConstraint(
            "state = 'draft' OR content_hash IS NOT NULL",
            name=op.f("ck_guide_versions_frozen_has_hash"),
        ),
        sa.CheckConstraint(
            "state IN ('draft', 'in_review', 'published', 'superseded', 'withdrawn', 'suspended')",
            name=op.f("ck_guide_versions_state"),
        ),
        sa.CheckConstraint(
            "state NOT IN ('withdrawn', 'suspended') OR stop_reason IS NOT NULL",
            name=op.f("ck_guide_versions_stop_has_reason"),
        ),
        sa.CheckConstraint(
            "cardinality(editor_refs) > 0", name=op.f("ck_guide_versions_has_author")
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_guide_versions_effective_order"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "based_on_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_guide_versions_tenant_id_based_on_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_guide_versions_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["core.extraction_runs.tenant_id", "core.extraction_runs.id"],
            name=op.f("fk_guide_versions_tenant_id_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_guide_versions_tenant_id_source_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_guide_versions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guide_versions")),
        sa.UniqueConstraint(
            "tenant_id",
            "guide_id",
            "number",
            name=op.f("uq_guide_versions_tenant_id_guide_id_number"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_guide_versions_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_guide_versions_state",
        "guide_versions",
        ["tenant_id", "state"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "uq_guide_versions_open",
        "guide_versions",
        ["tenant_id", "guide_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'in_review')"),
    )
    op.create_table(
        "guide_blocks",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("doubt", sa.String(length=300), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("span_start", sa.Integer(), nullable=True),
        sa.Column("span_end", sa.Integer(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("uncited_reason", sa.String(length=300), nullable=True),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "origin IN ('extracted', 'edited', 'written')", name=op.f("ck_guide_blocks_origin")
        ),
        sa.CheckConstraint(
            "type IN ('step', 'warning', 'prohibition', 'condition', 'exception', "
            "'escalation', 'note')",
            name=op.f("ck_guide_blocks_type"),
        ),
        sa.CheckConstraint(
            "(source_id IS NULL) = (page IS NULL) AND (page IS NULL) = (excerpt IS NULL)",
            name=op.f("ck_guide_blocks_citation_complete"),
        ),
        sa.CheckConstraint("length(btrim(text)) > 0", name=op.f("ck_guide_blocks_has_text")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["core.sources.tenant_id", "core.sources.id"],
            name=op.f("fk_guide_blocks_tenant_id_source_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_guide_blocks_tenant_id_version_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_guide_blocks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("version_id", "key", name=op.f("pk_guide_blocks")),
        sa.UniqueConstraint(
            "tenant_id",
            "version_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_guide_blocks_tenant_id_version_id_position"),
        ),
        schema="core",
    )
    op.create_table(
        "guide_comments",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("block_key", sa.Uuid(), nullable=True),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("body", sa.String(length=2000), nullable=False),
        sa.Column("actor_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("length(btrim(body)) > 0", name=op.f("ck_guide_comments_has_text")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_guide_comments_tenant_id_version_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_guide_comments_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guide_comments")),
        schema="core",
    )
    op.create_index(
        "ix_guide_comments_version",
        "guide_comments",
        ["tenant_id", "version_id", "created_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "guide_dependents",
        sa.Column("guide_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("ref", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('course', 'package', 'host')", name=op.f("ck_guide_dependents_kind")
        ),
        sa.CheckConstraint(
            "state IN ('active', 'withdrawn_content')", name=op.f("ck_guide_dependents_state")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_guide_dependents_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_guide_dependents_tenant_id_version_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_guide_dependents_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guide_dependents")),
        sa.UniqueConstraint(
            "tenant_id",
            "guide_id",
            "kind",
            "ref",
            name=op.f("uq_guide_dependents_tenant_id_guide_id_kind_ref"),
        ),
        schema="core",
    )
    op.create_table(
        "translations",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("escalation_route", sa.String(length=300), nullable=True),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("translator_refs", postgresql.ARRAY(sa.String(length=36)), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("hazard_check_required", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("hazard_hash", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.String(length=500), nullable=True),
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
            "origin IN ('person', 'copied', 'sample')", name=op.f("ck_translations_origin")
        ),
        sa.CheckConstraint(
            "state <> 'withdrawn' OR stop_reason IS NOT NULL",
            name=op.f("ck_translations_stop_has_reason"),
        ),
        sa.CheckConstraint(
            "state = 'draft' OR content_hash IS NOT NULL",
            name=op.f("ck_translations_frozen_has_hash"),
        ),
        sa.CheckConstraint(
            "state IN ('draft', 'bilingual_review', 'hazard_check', 'approved', 'withdrawn')",
            name=op.f("ck_translations_state"),
        ),
        sa.CheckConstraint(
            "cardinality(translator_refs) > 0", name=op.f("ck_translations_has_translator")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_translations_tenant_id_version_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_translations_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_translations")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_translations_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "version_id",
            "language",
            "revision",
            name=op.f("uq_translations_tenant_id_version_id_language_revision"),
        ),
        schema="core",
    )
    op.create_index(
        "uq_translations_approved",
        "translations",
        ["tenant_id", "version_id", "language"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state = 'approved'"),
    )
    op.create_index(
        "uq_translations_open",
        "translations",
        ["tenant_id", "version_id", "language"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'bilingual_review', 'hazard_check')"),
    )
    op.create_table(
        "approvals",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("translation_id", sa.Uuid(), nullable=True),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("hazard_hash", sa.String(length=64), nullable=False),
        sa.Column("actor_ref", sa.String(length=36), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(kind = 'sme' AND translation_id IS NULL) OR kind = 'hazard' OR (kind = "
            "'bilingual' AND translation_id IS NOT NULL)",
            name=op.f("ck_approvals_kind_fits"),
        ),
        sa.CheckConstraint(
            "decision = 'approved' OR length(btrim(note)) > 0",
            name=op.f("ck_approvals_return_has_reason"),
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'returned')", name=op.f("ck_approvals_decision")
        ),
        sa.CheckConstraint(
            "kind IN ('sme', 'bilingual', 'hazard')", name=op.f("ck_approvals_kind")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "translation_id"],
            ["core.translations.tenant_id", "core.translations.id"],
            name=op.f("fk_approvals_tenant_id_translation_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_approvals_tenant_id_version_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_approvals_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
        schema="core",
    )
    op.create_index(
        "ix_approvals_version",
        "approvals",
        ["tenant_id", "version_id", "translation_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "uq_approvals_one_per_kind",
        "approvals",
        [
            "tenant_id",
            "version_id",
            sa.literal_column("coalesce(translation_id, version_id)"),
            "round",
            "kind",
        ],
        unique=True,
        schema="core",
    )
    op.create_table(
        "media_assets",
        sa.Column("guide_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("translation_id", sa.Uuid(), nullable=True),
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("plays_with_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("rights_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("object_key", sa.String(length=255), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("media_type", sa.String(length=100), nullable=True),
        sa.Column("labels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("checked_by_ref", sa.String(length=36), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind IN ('slides', 'audio', 'diagram')", name=op.f("ck_media_assets_kind")
        ),
        sa.CheckConstraint(
            "state IN ('building', 'failed', 'draft', 'approved', 'minor_revision_pending', "
            "'stale', 'withdrawn')",
            name=op.f("ck_media_assets_state"),
        ),
        sa.CheckConstraint(
            "state NOT IN ('approved', 'minor_revision_pending') OR (approved_by_ref IS NOT "
            "NULL AND object_key IS NOT NULL AND (kind <> 'audio' OR checked_by_ref IS NOT "
            "NULL))",
            name=op.f("ck_media_assets_approved_is_complete"),
        ),
        sa.CheckConstraint(
            "approved_by_ref <> created_by_ref", name=op.f("ck_media_assets_not_self_approved")
        ),
        sa.CheckConstraint(
            "checked_by_ref <> created_by_ref", name=op.f("ck_media_assets_not_self_checked")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_media_assets_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "plays_with_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_media_assets_tenant_id_plays_with_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "rights_id"],
            ["core.rights_records.tenant_id", "core.rights_records.id"],
            name=op.f("fk_media_assets_tenant_id_rights_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["core.slide_templates.tenant_id", "core.slide_templates.id"],
            name=op.f("fk_media_assets_tenant_id_template_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "translation_id"],
            ["core.translations.tenant_id", "core.translations.id"],
            name=op.f("fk_media_assets_tenant_id_translation_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_media_assets_tenant_id_version_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_media_assets_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_assets")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_media_assets_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_media_assets_guide",
        "media_assets",
        ["tenant_id", "guide_id", "language", "state"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "translation_blocks",
        sa.Column("translation_id", sa.Uuid(), nullable=False),
        sa.Column("block_key", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "translation_id"],
            ["core.translations.tenant_id", "core.translations.id"],
            name=op.f("fk_translation_blocks_tenant_id_translation_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_translation_blocks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("translation_id", "block_key", name=op.f("pk_translation_blocks")),
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    ro = "SELECT"
    protect("core.sources", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.source_pages", app="SELECT, INSERT", worker=rw)
    protect("core.extraction_runs", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.guides", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT, UPDATE")
    protect("core.guide_versions", app=rw, worker="SELECT, INSERT, UPDATE")
    protect("core.guide_blocks", app=rw, worker="SELECT, INSERT")
    protect("core.translations", app=rw, worker="SELECT, INSERT")
    protect("core.translation_blocks", app=rw, worker="SELECT, INSERT")
    # Nobody at runtime can change or remove a decision.
    protect("core.approvals", app="SELECT, INSERT", worker=ro)
    protect("core.guide_comments", app="SELECT, INSERT, UPDATE", worker=ro)
    protect("core.rights_records", app="SELECT, INSERT, UPDATE", worker=ro)
    protect("core.slide_templates", app="SELECT, INSERT", worker=ro)
    protect("core.media_assets", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.guide_dependents", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT, UPDATE")
    for statement in FUNCTIONS:
        op.execute(statement)
    for name, table, events in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {events} ON core.{table} "
            f"FOR EACH ROW EXECUTE FUNCTION core.{name}()"
        )


def downgrade() -> None:
    op.drop_table("translation_blocks", schema="core")
    op.drop_index("ix_media_assets_guide", table_name="media_assets", schema="core")
    op.drop_table("media_assets", schema="core")
    op.drop_index("uq_approvals_one_per_kind", table_name="approvals", schema="core")
    op.drop_index("ix_approvals_version", table_name="approvals", schema="core")
    op.drop_table("approvals", schema="core")
    op.drop_index(
        "uq_translations_open",
        table_name="translations",
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'bilingual_review', 'hazard_check')"),
    )
    op.drop_index(
        "uq_translations_approved",
        table_name="translations",
        schema="core",
        postgresql_where=sa.text("state = 'approved'"),
    )
    op.drop_table("translations", schema="core")
    op.drop_table("guide_dependents", schema="core")
    op.drop_index("ix_guide_comments_version", table_name="guide_comments", schema="core")
    op.drop_table("guide_comments", schema="core")
    op.drop_table("guide_blocks", schema="core")
    op.drop_index(
        "uq_guide_versions_open",
        table_name="guide_versions",
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'in_review')"),
    )
    op.drop_index("ix_guide_versions_state", table_name="guide_versions", schema="core")
    op.drop_table("guide_versions", schema="core")
    op.drop_table("source_pages", schema="core")
    op.drop_index("ix_extraction_runs_source", table_name="extraction_runs", schema="core")
    op.drop_table("extraction_runs", schema="core")
    op.drop_table("sources", schema="core")
    op.drop_table("slide_templates", schema="core")
    op.drop_table("rights_records", schema="core")
    op.drop_table("guides", schema="core")
    for name, _, _ in TRIGGERS:
        op.execute(f"DROP FUNCTION core.{name}() CASCADE")
