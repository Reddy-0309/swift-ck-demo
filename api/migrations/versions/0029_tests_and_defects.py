"""tests and defects

Revision ID: 0029
Revises: 0028
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

#: The last kind of each is new.
KINDS = {
    "deliverables": ("course", "guide", "video", "document", "application"),
    "builds": ("storyboard", "pdf", "video", "live", "course", "guide", "app"),
}
#: As in 0012, with the address and the version of an application.
FROZEN = (
    "deliverable_id, stage_id, number, kind, status, sha256, note, internal_note, pages, scenes,"
    " upload_id, video_id, courseware_id, maker_refs, created_by_ref, created_at, address, version"
)
GUARDS = {
    "test_cases": """
        BEGIN
          IF TG_OP = 'UPDATE' AND (
            (NEW.deliverable_id, NEW.number) IS DISTINCT FROM (OLD.deliverable_id, OLD.number)
            OR ((NEW.title, NEW.steps, NEW.expected)
                IS DISTINCT FROM (OLD.title, OLD.steps, OLD.expected)
              AND NEW.revision <= OLD.revision)) THEN
            RAISE EXCEPTION 'new words are a new revision' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
    """,
    # Nobody tests a build that they made, and a finished run stays as it is.
    "test_runs": """
        BEGIN
          IF (TG_OP = 'UPDATE' AND OLD.finished_at IS NOT NULL)
            OR NOT EXISTS (SELECT 1 FROM core.builds b
              WHERE b.tenant_id = NEW.tenant_id AND b.id = NEW.build_id
                AND b.status = 'ready' AND NOT (NEW.by_ref = ANY (b.maker_refs))) THEN
            RAISE EXCEPTION 'this run is not possible' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
    """,
    "test_results": """
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM core.test_runs r
              JOIN core.builds b ON b.tenant_id = r.tenant_id AND b.id = r.build_id
              JOIN core.test_cases c
                ON c.tenant_id = r.tenant_id AND c.deliverable_id = b.deliverable_id
              WHERE r.tenant_id = NEW.tenant_id AND r.id = NEW.run_id AND c.id = NEW.case_id
                AND r.finished_at IS NULL
                AND (NEW.defect_id IS NULL OR EXISTS (SELECT 1 FROM core.defects d
                  WHERE d.tenant_id = NEW.tenant_id AND d.id = NEW.defect_id
                    AND d.deliverable_id = b.deliverable_id))) THEN
            RAISE EXCEPTION 'this result is not possible' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
    """,
    # Closed only by somebody who made neither the fix nor the build that was looked at.
    "defects": """
        DECLARE
          seen core.builds; closed core.builds;
        BEGIN
          SELECT * INTO seen FROM core.builds b
            WHERE b.tenant_id = NEW.tenant_id AND b.id = NEW.seen_build_id;
          IF seen.deliverable_id IS DISTINCT FROM NEW.deliverable_id
            OR (TG_OP = 'INSERT' AND (NEW.state <> 'open' OR NEW.build_id <> NEW.seen_build_id))
            OR (NEW.task_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM core.project_tasks t
              WHERE t.tenant_id = NEW.tenant_id AND t.id = NEW.task_id
                AND t.deliverable_id = NEW.deliverable_id)) THEN
            RAISE EXCEPTION 'another deliverable' USING ERRCODE = 'check_violation';
          END IF;
          IF TG_OP = 'UPDATE' AND NEW.state = 'closed' AND OLD.state <> 'closed' THEN
            SELECT * INTO closed FROM core.builds b
              WHERE b.tenant_id = NEW.tenant_id AND b.id = NEW.closed_build_id;
            IF closed.deliverable_id IS DISTINCT FROM NEW.deliverable_id
              OR NEW.closed_by_ref = ANY (closed.maker_refs)
              OR (NEW.closed_as = 'retested'
                AND (OLD.state <> 'fixed' OR closed.number <= seen.number)) THEN
              RAISE EXCEPTION 'nobody may close it like this' USING ERRCODE = 'check_violation';
            END IF;
          END IF;
          RETURN NULL;
        END
    """,
}
#: What may change after the row was written.
LATER = {
    "test_cases": "title, steps, expected, revision, retired_at, updated_at, row_version",
    "test_runs": "finished_at",
    "test_results": "revision, title, steps, expected, outcome, note, defect_id, at",
    "defects": "seen_build_id, severity, state, fixed_by_ref, closed_as, closed_by_ref,"
    " closed_build_id, task_id, updated_at, row_version",
}


def _list(kinds: tuple[str, ...]) -> str:
    return ", ".join(f"'{k}'" for k in kinds)


def _guard_builds(frozen: str) -> str:
    new, old = (", ".join(f"{r}.{c.strip()}" for c in frozen.split(",")) for r in ("NEW", "OLD"))
    return f"""
CREATE OR REPLACE FUNCTION core.guard_builds() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'processing' AND ROW({new}) IS DISTINCT FROM ROW({old}) THEN
    RAISE EXCEPTION 'a finished build cannot be changed' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.sha256 <> NEW.sha256 OR OLD.maker_refs <> NEW.maker_refs THEN
    RAISE EXCEPTION 'a build keeps its hash and makers' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.shared_at IS NOT NULL AND NEW.shared_at IS DISTINCT FROM OLD.shared_at THEN
    RAISE EXCEPTION 'a shared build stays shared' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "test_cases",
        sa.Column("deliverable_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("steps", sa.Text(), nullable=False),
        sa.Column("expected", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("number >= 1 AND revision >= 1", name=op.f("ck_test_cases_numbers")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_test_cases_tenant_id_deliverable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_test_cases_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_cases")),
        sa.UniqueConstraint(
            "tenant_id",
            "deliverable_id",
            "number",
            name=op.f("uq_test_cases_tenant_id_deliverable_id_number"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_test_cases_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "defects",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("deliverable_id", sa.Uuid(), nullable=False),
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("seen_build_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("reported_by_ref", sa.String(length=36), nullable=False),
        sa.Column("fixed_by_ref", sa.String(length=36), nullable=True),
        sa.Column("closed_as", sa.String(length=16), nullable=True),
        sa.Column("closed_by_ref", sa.String(length=36), nullable=True),
        sa.Column("closed_build_id", sa.Uuid(), nullable=True),
        sa.Column("task_id", sa.Uuid(), nullable=True),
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
            "(state <> 'fixed' OR fixed_by_ref IS NOT NULL)"
            " AND (state <> 'open' OR fixed_by_ref IS NULL)"
            " AND (closed_as IS DISTINCT FROM 'retested' OR fixed_by_ref IS NOT NULL)",
            name=op.f("ck_defects_fixed"),
        ),
        sa.CheckConstraint(
            "(state = 'closed') = (closed_as IS NOT NULL)"
            " AND (closed_as IS NULL) = (closed_by_ref IS NULL)"
            " AND (closed_as IS NULL) = (closed_build_id IS NULL)",
            name=op.f("ck_defects_closed"),
        ),
        sa.CheckConstraint(
            "closed_as IN ('retested', 'not_a_defect')", name=op.f("ck_defects_closed_as")
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'major', 'minor', 'trivial')",
            name=op.f("ck_defects_severity"),
        ),
        sa.CheckConstraint("state IN ('open', 'fixed', 'closed')", name=op.f("ck_defects_state")),
        sa.CheckConstraint("closed_by_ref <> fixed_by_ref", name=op.f("ck_defects_second_person")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_defects_tenant_id_build_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "closed_build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_defects_tenant_id_closed_build_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_defects_tenant_id_deliverable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "seen_build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_defects_tenant_id_seen_build_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["core.project_tasks.tenant_id", "core.project_tasks.id"],
            name=op.f("fk_defects_tenant_id_task_id"),
            ondelete="SET NULL (task_id)",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_defects_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_defects")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_defects_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_defects_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "ix_defects_deliverable",
        "defects",
        ["tenant_id", "deliverable_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "test_runs",
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("device", sa.String(length=200), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("finished_at >= started_at", name=op.f("ck_test_runs_period")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_test_runs_tenant_id_build_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_test_runs_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_runs")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_test_runs_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_test_runs_build", "test_runs", ["tenant_id", "build_id"], unique=False, schema="core"
    )
    op.create_index(
        "uq_test_runs_open",
        "test_runs",
        ["tenant_id", "build_id", "by_ref"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("finished_at IS NULL"),
    )
    op.create_table(
        "defect_entries",
        sa.Column("defect_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("build_id", sa.Uuid(), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=True),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('reported', 'fixed', 'retested', 'seen_again', 'not_a_defect',"
            " 'reopened', 'severity', 'task', 'note')",
            name=op.f("ck_defect_entries_kind"),
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'major', 'minor', 'trivial')",
            name=op.f("ck_defect_entries_severity"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_defect_entries_tenant_id_build_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "defect_id"],
            ["core.defects.tenant_id", "core.defects.id"],
            name=op.f("fk_defect_entries_tenant_id_defect_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_defect_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_defect_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_defect_entries_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_defect_entries_defect",
        "defect_entries",
        ["tenant_id", "defect_id", "at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "defect_pictures",
        sa.Column("defect_id", sa.Uuid(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "defect_id"],
            ["core.defects.tenant_id", "core.defects.id"],
            name=op.f("fk_defect_pictures_tenant_id_defect_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_defect_pictures_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_defect_pictures_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_defect_pictures")),
        sa.UniqueConstraint(
            "tenant_id",
            "defect_id",
            "upload_id",
            name=op.f("uq_defect_pictures_tenant_id_defect_id_upload_id"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_defect_pictures_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "test_results",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("steps", sa.Text(), nullable=False),
        sa.Column("expected", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("defect_id", sa.Uuid(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(outcome = 'failed') = (defect_id IS NOT NULL)",
            name=op.f("ck_test_results_has_defect"),
        ),
        sa.CheckConstraint(
            "outcome = 'passed' OR note <> ''", name=op.f("ck_test_results_explained")
        ),
        sa.CheckConstraint(
            "outcome IN ('passed', 'failed', 'blocked')", name=op.f("ck_test_results_outcome")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["core.test_cases.tenant_id", "core.test_cases.id"],
            name=op.f("fk_test_results_tenant_id_case_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "defect_id"],
            ["core.defects.tenant_id", "core.defects.id"],
            name=op.f("fk_test_results_tenant_id_defect_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["core.test_runs.tenant_id", "core.test_runs.id"],
            name=op.f("fk_test_results_tenant_id_run_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_test_results_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_results")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_test_results_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "run_id", "case_id", name=op.f("uq_test_results_tenant_id_run_id_case_id")
        ),
        schema="core",
    )
    op.add_column(
        "builds", sa.Column("address", sa.String(length=500), nullable=True), schema="core"
    )
    op.add_column(
        "builds", sa.Column("version", sa.String(length=60), nullable=True), schema="core"
    )
    op.create_unique_constraint(
        op.f("uq_builds_tenant_id_deliverable_id_version"),
        "builds",
        ["tenant_id", "deliverable_id", "version"],
        schema="core",
    )
    op.create_check_constraint(
        op.f("ck_builds_app"),
        "builds",
        "(kind = 'app') = (address IS NOT NULL) AND (kind = 'app') = (version IS NOT NULL)",
        schema="core",
    )
    op.create_check_constraint(
        op.f("ck_builds_address"), "builds", "address LIKE 'https://%'", schema="core"
    )
    # The new kinds of deliverable and build, and what a finished build never changes.
    for table, kinds in KINDS.items():
        op.drop_constraint(op.f(f"ck_{table}_kind"), table, schema="core")
        op.create_check_constraint(
            op.f(f"ck_{table}_kind"), table, f"kind IN ({_list(kinds)})", schema="core"
        )
    op.execute(_guard_builds(FROZEN))
    protect("core.test_cases", app="SELECT, INSERT", worker="SELECT")
    protect("core.test_runs", app="SELECT, INSERT", worker="SELECT")
    protect("core.test_results", app="SELECT, INSERT", worker="SELECT")
    protect("core.defects", app="SELECT, INSERT", worker="SELECT")
    protect("core.defect_pictures", app="SELECT, INSERT", worker="SELECT")
    protect("core.defect_entries", app="SELECT, INSERT", worker="SELECT")
    for table, later in LATER.items():
        op.execute(f"GRANT UPDATE ({later}) ON core.{table} TO swift_app")
    for table, body in GUARDS.items():
        op.execute(
            f"CREATE FUNCTION core.guard_{table}() RETURNS trigger LANGUAGE plpgsql AS $$ {body} $$"
        )
        op.execute(
            f"CREATE TRIGGER guard AFTER INSERT OR UPDATE ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.guard_{table}()"
        )


def downgrade() -> None:
    op.execute(_guard_builds(FROZEN.replace(", address, version", "")))
    for table, kinds in KINDS.items():
        op.drop_constraint(op.f(f"ck_{table}_kind"), table, schema="core")
        op.create_check_constraint(
            op.f(f"ck_{table}_kind"), table, f"kind IN ({_list(kinds[:-1])})", schema="core"
        )
    op.drop_constraint(
        op.f("uq_builds_tenant_id_deliverable_id_version"), "builds", schema="core", type_="unique"
    )
    op.drop_column("builds", "version", schema="core")
    op.drop_column("builds", "address", schema="core")
    op.drop_table("test_results", schema="core")
    op.drop_table("defect_pictures", schema="core")
    op.drop_index("ix_defect_entries_defect", table_name="defect_entries", schema="core")
    op.drop_table("defect_entries", schema="core")
    op.drop_index(
        "uq_test_runs_open",
        table_name="test_runs",
        schema="core",
        postgresql_where=sa.text("finished_at IS NULL"),
    )
    op.drop_index("ix_test_runs_build", table_name="test_runs", schema="core")
    op.drop_table("test_runs", schema="core")
    op.drop_index("ix_defects_deliverable", table_name="defects", schema="core")
    op.drop_table("defects", schema="core")
    op.drop_table("test_cases", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_{table}()")
