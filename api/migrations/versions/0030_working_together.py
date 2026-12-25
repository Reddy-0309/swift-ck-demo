"""working together

Revision ID: 0030
Revises: 0029
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

_PROJECT_OF = """(SELECT d.project_id FROM core.project_tasks t JOIN core.deliverables d
  ON d.tenant_id = t.tenant_id AND d.id = t.deliverable_id
  WHERE t.tenant_id = {row}.tenant_id AND t.id = {row}.{column})"""

GUARDS = {
    # Within one project, and never in a circle.
    "task_links": (
        "INSERT",
        f"""
        BEGIN
          IF {_PROJECT_OF.format(row="NEW", column="task_id")}
              IS DISTINCT FROM {_PROJECT_OF.format(row="NEW", column="needs_id")}
            OR EXISTS (
              WITH RECURSIVE before AS (
                SELECT NEW.needs_id AS id
                UNION
                SELECT l.needs_id FROM core.task_links l JOIN before b ON l.task_id = b.id
                  WHERE l.tenant_id = NEW.tenant_id)
              SELECT 1 FROM before WHERE id = NEW.task_id) THEN
            RAISE EXCEPTION 'these tasks cannot wait like this' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
    # What the client has read stays as it is.
    "project_meetings": (
        "UPDATE",
        """
        BEGIN
          IF OLD.shared_at IS NOT NULL THEN
            RAISE EXCEPTION 'the client has these notes' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
    "lessons": (
        "UPDATE",
        """
        BEGIN
          IF OLD.shared_at IS NOT NULL THEN
            RAISE EXCEPTION 'the lesson was copied' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
    "shared_lessons": (
        "UPDATE",
        """
        BEGIN
          IF OLD.withdrawn_at IS NOT NULL THEN
            RAISE EXCEPTION 'the lesson is withdrawn' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
    # Closed hours never change, and a task belongs to the project of its hours.
    "time_entries": (
        "INSERT OR UPDATE OR DELETE",
        f"""
        DECLARE
          closed date;
        BEGIN
          SELECT p.hours_closed_on INTO closed FROM core.projects p
            WHERE p.tenant_id = COALESCE(NEW.tenant_id, OLD.tenant_id)
              AND p.id = COALESCE(NEW.project_id, OLD.project_id);
          IF OLD.day <= closed OR NEW.day <= closed THEN
            RAISE EXCEPTION 'these hours are closed' USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.task_id IS NOT NULL
            AND {_PROJECT_OF.format(row="NEW", column="task_id")}
              IS DISTINCT FROM NEW.project_id THEN
            RAISE EXCEPTION 'another project' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
    # A task from a meeting belongs to the project of that meeting.
    "project_tasks": (
        "INSERT OR UPDATE OF meeting_id, deliverable_id",
        f"""
        BEGIN
          IF NEW.meeting_id IS NOT NULL
            AND (SELECT m.project_id FROM core.project_meetings m
                WHERE m.tenant_id = NEW.tenant_id AND m.id = NEW.meeting_id)
              IS DISTINCT FROM {_PROJECT_OF.format(row="NEW", column="id")} THEN
            RAISE EXCEPTION 'another project' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NULL;
        END
        """,
    ),
}
#: What the application may do. Messages, files and links have no UPDATE at all.
GRANTS = {
    "project_messages": "SELECT, INSERT",
    "project_meetings": "SELECT, INSERT",
    "task_links": "SELECT, INSERT, DELETE",
    "task_files": "SELECT, INSERT, DELETE",
    "time_entries": "SELECT, INSERT, DELETE",
    "lessons": "SELECT, INSERT, DELETE",
    "shared_lessons": "SELECT, INSERT",
}
LATER = {
    "project_meetings": "title, held_on, present, notes, shared_at, shared_by_ref, updated_at,"
    " row_version",
    "time_entries": "day, hours, task_id, note, updated_at, row_version",
    "lessons": "title, happened, advice, shared_at, shared_by_ref, updated_at, row_version",
    "shared_lessons": "withdrawn_at, withdrawn_by_ref",
}


def upgrade() -> None:
    op.create_table(
        "shared_lessons",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("happened", sa.Text(), nullable=False),
        sa.Column("advice", sa.Text(), nullable=False),
        sa.Column("written_by_ref", sa.String(length=36), nullable=False),
        sa.Column("checked_by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(withdrawn_at IS NULL) = (withdrawn_by_ref IS NULL)",
            name=op.f("ck_shared_lessons_withdrawn"),
        ),
        sa.CheckConstraint(
            "written_by_ref <> checked_by_ref", name=op.f("ck_shared_lessons_second_person")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_shared_lessons_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shared_lessons")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_shared_lessons_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "lessons",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("happened", sa.Text(), nullable=False),
        sa.Column("advice", sa.Text(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shared_by_ref", sa.String(length=36), nullable=True),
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
            "(shared_at IS NULL) = (shared_by_ref IS NULL)", name=op.f("ck_lessons_shared")
        ),
        sa.CheckConstraint("shared_by_ref <> by_ref", name=op.f("ck_lessons_second_person")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_lessons_tenant_id_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_lessons_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lessons")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_lessons_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_lessons_project", "lessons", ["tenant_id", "project_id"], unique=False, schema="core"
    )
    op.create_table(
        "project_meetings",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("held_on", sa.Date(), nullable=False),
        sa.Column("present", sa.String(length=1000), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shared_by_ref", sa.String(length=36), nullable=True),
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
            "(shared_at IS NULL) = (shared_by_ref IS NULL)", name=op.f("ck_project_meetings_shared")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_project_meetings_tenant_id_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_meetings_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_meetings")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_project_meetings_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_project_meetings_project",
        "project_meetings",
        ["tenant_id", "project_id", "held_on"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "project_messages",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("audience", sa.String(length=8), nullable=False),
        sa.Column("from_client", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("told_refs", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "audience = 'client' OR (NOT from_client)",
            name=op.f("ck_project_messages_client_writes_to_both_sides"),
        ),
        sa.CheckConstraint(
            "audience = 'team' OR cardinality(told_refs) = 0",
            name=op.f("ck_project_messages_team_names_stay_inside"),
        ),
        sa.CheckConstraint(
            "audience IN ('team', 'client')", name=op.f("ck_project_messages_audience")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_project_messages_tenant_id_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_messages_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_messages")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_project_messages_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_project_messages_project",
        "project_messages",
        ["tenant_id", "project_id", "audience", "at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "task_files",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["core.project_tasks.tenant_id", "core.project_tasks.id"],
            name=op.f("fk_task_files_tenant_id_task_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_task_files_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_task_files_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_files")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_task_files_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "task_id",
            "upload_id",
            name=op.f("uq_task_files_tenant_id_task_id_upload_id"),
        ),
        schema="core",
    )
    op.create_table(
        "task_links",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("needs_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("task_id <> needs_id", name=op.f("ck_task_links_not_itself")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "needs_id"],
            ["core.project_tasks.tenant_id", "core.project_tasks.id"],
            name=op.f("fk_task_links_tenant_id_needs_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["core.project_tasks.tenant_id", "core.project_tasks.id"],
            name=op.f("fk_task_links_tenant_id_task_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_task_links_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_links")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_task_links_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "task_id",
            "needs_id",
            name=op.f("uq_task_links_tenant_id_task_id_needs_id"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_task_links_needs", "task_links", ["tenant_id", "needs_id"], unique=False, schema="core"
    )
    op.create_table(
        "time_entries",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("hours", sa.Numeric(precision=4, scale=2, asdecimal=False), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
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
        sa.CheckConstraint("hours > 0 AND hours <= 24", name=op.f("ck_time_entries_hours")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_time_entries_tenant_id_project_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["core.project_tasks.tenant_id", "core.project_tasks.id"],
            name=op.f("fk_time_entries_tenant_id_task_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_time_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_time_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_time_entries_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_time_entries_person",
        "time_entries",
        ["tenant_id", "by_ref", "day"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_time_entries_project",
        "time_entries",
        ["tenant_id", "project_id", "day"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_time_entries_task",
        "time_entries",
        ["tenant_id", "task_id"],
        unique=False,
        schema="core",
    )
    op.add_column("project_tasks", sa.Column("meeting_id", sa.Uuid(), nullable=True), schema="core")
    op.create_foreign_key(
        op.f("fk_project_tasks_tenant_id_meeting_id"),
        "project_tasks",
        "project_meetings",
        ["tenant_id", "meeting_id"],
        ["tenant_id", "id"],
        source_schema="core",
        referent_schema="core",
        ondelete="SET NULL (meeting_id)",
    )
    op.add_column("projects", sa.Column("hours_closed_on", sa.Date(), nullable=True), schema="core")
    op.create_index(
        "ix_project_tasks_meeting", "project_tasks", ["tenant_id", "meeting_id"], schema="core"
    )
    for table, app in GRANTS.items():
        protect(f"core.{table}", app=app, worker="SELECT")
    for table, later in LATER.items():
        op.execute(f"GRANT UPDATE ({later}) ON core.{table} TO swift_app")
    for table, (when, body) in GUARDS.items():
        name = f"guard_together_{table}"
        op.execute(
            f"CREATE FUNCTION core.{name}() RETURNS trigger LANGUAGE plpgsql AS $$ {body} $$"
        )
        op.execute(
            f"CREATE TRIGGER together AFTER {when} ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.{name}()"
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER together ON core.project_tasks")
    op.drop_index("ix_project_tasks_meeting", table_name="project_tasks", schema="core")
    op.drop_column("projects", "hours_closed_on", schema="core")
    op.drop_constraint(
        op.f("fk_project_tasks_tenant_id_meeting_id"),
        "project_tasks",
        schema="core",
        type_="foreignkey",
    )
    op.drop_column("project_tasks", "meeting_id", schema="core")
    op.drop_index("ix_time_entries_task", table_name="time_entries", schema="core")
    op.drop_index("ix_time_entries_project", table_name="time_entries", schema="core")
    op.drop_index("ix_time_entries_person", table_name="time_entries", schema="core")
    op.drop_table("time_entries", schema="core")
    op.drop_index("ix_task_links_needs", table_name="task_links", schema="core")
    op.drop_table("task_links", schema="core")
    op.drop_table("task_files", schema="core")
    op.drop_index("ix_project_messages_project", table_name="project_messages", schema="core")
    op.drop_table("project_messages", schema="core")
    op.drop_index("ix_project_meetings_project", table_name="project_meetings", schema="core")
    op.drop_table("project_meetings", schema="core")
    op.drop_index("ix_lessons_project", table_name="lessons", schema="core")
    op.drop_table("lessons", schema="core")
    op.drop_table("shared_lessons", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_together_{table}()")
