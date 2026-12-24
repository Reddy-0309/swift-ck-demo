"""practice

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


GUARD_VERSIONS = """
CREATE FUNCTION core.guard_scenario_versions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'draft' THEN
      RAISE EXCEPTION 'a version starts as a draft' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NOT (OLD.state = NEW.state OR (OLD.state, NEW.state) IN (
      ('draft', 'in_review'), ('in_review', 'draft'), ('in_review', 'published'),
      ('published', 'superseded'), ('published', 'withdrawn'))) THEN
    RAISE EXCEPTION 'a version cannot go from % to %', OLD.state, NEW.state
      USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.state <> 'draft'
     AND (OLD.scenario_id, OLD.number, OLD.title, OLD.language, OLD.body, OLD.editor_refs)
         IS DISTINCT FROM
         (NEW.scenario_id, NEW.number, NEW.title, NEW.language, NEW.body, NEW.editor_refs) THEN
    RAISE EXCEPTION 'only a draft can be changed' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.state NOT IN ('draft', 'in_review')
     AND (OLD.cited, OLD.approved_by_ref, OLD.published_at)
         IS DISTINCT FROM (NEW.cited, NEW.approved_by_ref, NEW.published_at) THEN
    RAISE EXCEPTION 'an approval cannot be changed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$
"""
GUARD_ATTEMPTS = """
CREATE FUNCTION core.guard_scenario_attempts() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state <> 'open' THEN
    RAISE EXCEPTION 'this attempt is over' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "scenarios",
        sa.Column("code", sa.String(length=64), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scenarios_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scenarios")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_scenarios_tenant_id_code")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_scenarios_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "scenario_versions",
        sa.Column("scenario_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cited", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("editor_refs", postgresql.ARRAY(sa.String(length=36)), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("approved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
            "state IN ('draft', 'in_review', 'published', 'superseded', 'withdrawn')",
            name=op.f("ck_scenario_versions_state"),
        ),
        sa.CheckConstraint(
            "state NOT IN ('published', 'superseded', 'withdrawn')"
            " OR (approved_by_ref IS NOT NULL AND published_at IS NOT NULL)",
            name=op.f("ck_scenario_versions_published_is_approved"),
        ),
        sa.CheckConstraint(
            "approved_by_ref IS NULL OR NOT approved_by_ref = ANY (editor_refs)",
            name=op.f("ck_scenario_versions_four_eyes"),
        ),
        sa.CheckConstraint(
            "cardinality(editor_refs) > 0", name=op.f("ck_scenario_versions_has_author")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "scenario_id"],
            ["core.scenarios.tenant_id", "core.scenarios.id"],
            name=op.f("fk_scenario_versions_tenant_id_scenario_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scenario_versions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scenario_versions")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_scenario_versions_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "scenario_id",
            "number",
            name=op.f("uq_scenario_versions_tenant_id_scenario_id_number"),
        ),
        schema="core",
    )
    op.create_index(
        "uq_scenario_versions_live",
        "scenario_versions",
        ["tenant_id", "scenario_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state = 'published'"),
    )
    op.create_index(
        "uq_scenario_versions_open",
        "scenario_versions",
        ["tenant_id", "scenario_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'in_review')"),
    )
    op.create_table(
        "scenario_attempts",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("choices", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("hints", sa.Integer(), nullable=False),
        sa.Column("hinted", sa.Boolean(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "(state = 'finished') = (score IS NOT NULL AND passed IS NOT NULL)",
            name=op.f("ck_scenario_attempts_scored"),
        ),
        sa.CheckConstraint(
            "mode = 'assisted' OR hints = 0",
            name=op.f("ck_scenario_attempts_independent_has_no_hints"),
        ),
        sa.CheckConstraint(
            "mode IN ('assisted', 'independent')", name=op.f("ck_scenario_attempts_mode")
        ),
        sa.CheckConstraint(
            "state IN ('open', 'finished', 'ended')", name=op.f("ck_scenario_attempts_state")
        ),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_scenario_attempts_percent")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_scenario_attempts_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.scenario_versions.tenant_id", "core.scenario_versions.id"],
            name=op.f("fk_scenario_attempts_tenant_id_version_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scenario_attempts_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scenario_attempts")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_scenario_attempts_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_scenario_attempts_user",
        "scenario_attempts",
        ["tenant_id", "user_id", "started_at"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_scenario_attempts_version",
        "scenario_attempts",
        ["tenant_id", "version_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "uq_scenario_attempts_open",
        "scenario_attempts",
        ["tenant_id", "user_id", "version_id", "mode"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state = 'open'"),
    )
    op.create_table(
        "scenario_guides",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("guide_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_scenario_guides_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["core.scenario_versions.tenant_id", "core.scenario_versions.id"],
            name=op.f("fk_scenario_guides_tenant_id_version_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_scenario_guides_tenant_id")
        ),
        sa.PrimaryKeyConstraint("version_id", "guide_id", name=op.f("pk_scenario_guides")),
        schema="core",
    )
    op.create_index(
        "ix_scenario_guides_guide",
        "scenario_guides",
        ["tenant_id", "guide_id"],
        unique=False,
        schema="core",
    )

    op.execute(GUARD_VERSIONS)
    op.execute(
        "CREATE TRIGGER guard BEFORE INSERT OR UPDATE ON core.scenario_versions"
        " FOR EACH ROW EXECUTE FUNCTION core.guard_scenario_versions()"
    )
    op.execute(GUARD_ATTEMPTS)
    op.execute(
        "CREATE TRIGGER guard BEFORE UPDATE ON core.scenario_attempts"
        " FOR EACH ROW EXECUTE FUNCTION core.guard_scenario_attempts()"
    )
    protect("core.scenarios", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.scenario_versions", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.scenario_guides", app="SELECT, INSERT, DELETE", worker="SELECT")
    protect("core.scenario_attempts", app="SELECT, INSERT, UPDATE", worker="SELECT")


def downgrade() -> None:
    op.drop_index("ix_scenario_guides_guide", table_name="scenario_guides", schema="core")
    op.drop_table("scenario_guides", schema="core")
    op.drop_index(
        "uq_scenario_attempts_open",
        table_name="scenario_attempts",
        schema="core",
        postgresql_where=sa.text("state = 'open'"),
    )
    op.drop_index("ix_scenario_attempts_version", table_name="scenario_attempts", schema="core")
    op.drop_index("ix_scenario_attempts_user", table_name="scenario_attempts", schema="core")
    op.drop_table("scenario_attempts", schema="core")
    op.drop_index(
        "uq_scenario_versions_open",
        table_name="scenario_versions",
        schema="core",
        postgresql_where=sa.text("state IN ('draft', 'in_review')"),
    )
    op.drop_index(
        "uq_scenario_versions_live",
        table_name="scenario_versions",
        schema="core",
        postgresql_where=sa.text("state = 'published'"),
    )
    op.drop_table("scenario_versions", schema="core")
    op.drop_table("scenarios", schema="core")
    op.execute("DROP FUNCTION core.guard_scenario_attempts()")
    op.execute("DROP FUNCTION core.guard_scenario_versions()")
