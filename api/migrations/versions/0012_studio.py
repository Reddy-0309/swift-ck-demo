"""studio

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

#: What a build is. Only its sharing may change once it is ready. The two version links are left
#: out, because deleting an old draft clears them; the hash still says what was looked at.
FROZEN = (
    "deliverable_id, stage_id, number, kind, status, sha256, note, internal_note, pages, scenes,"
    " upload_id, video_id, courseware_id, maker_refs, created_by_ref, created_at"
)
_NEW, _OLD = (", ".join(f"{r}.{c.strip()}" for c in FROZEN.split(",")) for r in ("NEW", "OLD"))
GUARD = f"""
CREATE FUNCTION core.guard_builds() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'processing' AND ROW({_NEW}) IS DISTINCT FROM ROW({_OLD}) THEN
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
        "projects",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("goal", sa.String(length=2000), nullable=False),
        sa.Column("audience", sa.String(length=1000), nullable=False),
        sa.Column("devices", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("languages", postgresql.ARRAY(sa.String(length=64)), nullable=False),
        sa.Column("tool", sa.String(length=32), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("launch_on", sa.Date(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("manager_ref", sa.String(length=36), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("workdays", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("day_starts", sa.Time(), nullable=False),
        sa.Column("day_ends", sa.Time(), nullable=False),
        sa.Column("holidays", postgresql.ARRAY(sa.Date()), nullable=False),
        sa.Column("retainer_hours", sa.Integer(), nullable=False),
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
            "state IN ('active', 'on_hold', 'closed')", name=op.f("ck_projects_state")
        ),
        sa.CheckConstraint(
            "cardinality(workdays) BETWEEN 1 AND 7 AND workdays <@ ARRAY[1,2,3,4,5,6,7]",
            name=op.f("ck_projects_workdays"),
        ),
        sa.CheckConstraint("day_ends > day_starts", name=op.f("ck_projects_hours")),
        sa.CheckConstraint("retainer_hours BETWEEN 0 AND 10000", name=op.f("ck_projects_retainer")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_projects_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_projects_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_projects_tenant_id_number")),
        schema="core",
    )
    op.create_table(
        "project_briefs",
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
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
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_project_briefs_tenant_id_project_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_briefs_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_briefs")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_project_briefs_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "project_stages",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("gate", sa.String(length=16), nullable=False),
        sa.Column("rounds", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "gate IN ('none', 'client', 'release')", name=op.f("ck_project_stages_gate")
        ),
        sa.CheckConstraint("days BETWEEN 0 AND 400", name=op.f("ck_project_stages_days")),
        sa.CheckConstraint("rounds BETWEEN 0 AND 20", name=op.f("ck_project_stages_rounds")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_project_stages_tenant_id_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_stages_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_stages")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_project_stages_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_project_stages_tenant_id_project_id_position"),
        ),
        schema="core",
    )
    op.create_table(
        "deliverables",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        sa.Column("guide_id", sa.Uuid(), nullable=True),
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
            "kind IN ('course', 'guide', 'video', 'document')", name=op.f("ck_deliverables_kind")
        ),
        sa.CheckConstraint(
            "course_id IS NULL OR guide_id IS NULL", name=op.f("ck_deliverables_one_result")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_deliverables_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_deliverables_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_deliverables_tenant_id_project_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "stage_id"],
            ["core.project_stages.tenant_id", "core.project_stages.id"],
            name=op.f("fk_deliverables_tenant_id_stage_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_deliverables_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deliverables")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_deliverables_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_deliverables_course",
        "deliverables",
        ["tenant_id", "course_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_deliverables_guide",
        "deliverables",
        ["tenant_id", "guide_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_deliverables_project",
        "deliverables",
        ["tenant_id", "project_id", "position"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "builds",
        sa.Column("deliverable_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=False),
        sa.Column("internal_note", sa.String(length=2000), nullable=False),
        sa.Column("pages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scenes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=True),
        sa.Column("video_id", sa.Uuid(), nullable=True),
        sa.Column("courseware_id", sa.Uuid(), nullable=True),
        sa.Column("course_version_id", sa.Uuid(), nullable=True),
        sa.Column("guide_version_id", sa.Uuid(), nullable=True),
        sa.Column("maker_refs", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("created_by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('storyboard', 'pdf', 'video', 'live', 'course', 'guide')",
            name=op.f("ck_builds_kind"),
        ),
        sa.CheckConstraint(
            "shared_at IS NULL OR status = 'ready'", name=op.f("ck_builds_shared_is_ready")
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'ready', 'failed')", name=op.f("ck_builds_status")
        ),
        sa.CheckConstraint("cardinality(maker_refs) > 0", name=op.f("ck_builds_makers")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_version_id"],
            ["core.course_versions.tenant_id", "core.course_versions.id"],
            name=op.f("fk_builds_tenant_id_course_version_id"),
            ondelete="SET NULL (course_version_id)",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "courseware_id"],
            ["core.courseware.tenant_id", "core.courseware.id"],
            name=op.f("fk_builds_tenant_id_courseware_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_builds_tenant_id_deliverable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_version_id"],
            ["core.guide_versions.tenant_id", "core.guide_versions.id"],
            name=op.f("fk_builds_tenant_id_guide_version_id"),
            ondelete="SET NULL (guide_version_id)",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "stage_id"],
            ["core.project_stages.tenant_id", "core.project_stages.id"],
            name=op.f("fk_builds_tenant_id_stage_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_builds_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "video_id"],
            ["core.videos.tenant_id", "core.videos.id"],
            name=op.f("fk_builds_tenant_id_video_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_builds_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_builds")),
        sa.UniqueConstraint(
            "tenant_id",
            "deliverable_id",
            "number",
            name=op.f("uq_builds_tenant_id_deliverable_id_number"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "id", "stage_id", "sha256", "maker_refs", name="uq_builds_signed"
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_builds_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "change_requests",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("deliverable_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.String(length=4000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("billing", sa.String(length=16), nullable=True),
        sa.Column("hours", sa.Numeric(precision=7, scale=2, asdecimal=False), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("asked_by_ref", sa.String(length=36), nullable=False),
        sa.Column("estimated_by_ref", sa.String(length=36), nullable=True),
        sa.Column("decided_by_ref", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
            "billing IN ('in_scope', 'billable', 'retainer')",
            name=op.f("ck_change_requests_billing"),
        ),
        sa.CheckConstraint(
            "state = 'asked' OR billing IS NOT NULL", name=op.f("ck_change_requests_estimated")
        ),
        sa.CheckConstraint(
            "state IN ('asked', 'estimated', 'approved', 'declined', 'started', 'done')",
            name=op.f("ck_change_requests_state"),
        ),
        sa.CheckConstraint(
            "state NOT IN ('approved', 'started', 'done') OR billing = 'in_scope'"
            " OR decided_by_ref IS NOT NULL",
            name=op.f("ck_change_requests_paid_work_is_approved"),
        ),
        sa.CheckConstraint(
            "decided_by_ref <> estimated_by_ref", name=op.f("ck_change_requests_not_self_approved")
        ),
        sa.CheckConstraint(
            "hours BETWEEN 0 AND 10000 AND days BETWEEN 0 AND 400",
            name=op.f("ck_change_requests_size"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_change_requests_tenant_id_deliverable_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_change_requests_tenant_id_project_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_change_requests_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_requests")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_change_requests_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "number", name=op.f("uq_change_requests_tenant_id_number")
        ),
        schema="core",
    )
    op.create_index(
        "ix_change_requests_project",
        "change_requests",
        ["tenant_id", "project_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "project_tasks",
        sa.Column("deliverable_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("owner_ref", sa.String(length=36), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_by_ref", sa.String(length=36), nullable=True),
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
            "(done_at IS NULL) = (done_by_ref IS NULL)", name=op.f("ck_project_tasks_done")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_project_tasks_tenant_id_deliverable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "stage_id"],
            ["core.project_stages.tenant_id", "core.project_stages.id"],
            name=op.f("fk_project_tasks_tenant_id_stage_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_tasks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_tasks")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_project_tasks_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_project_tasks_deliverable",
        "project_tasks",
        ["tenant_id", "deliverable_id", "stage_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_project_tasks_owner",
        "project_tasks",
        ["tenant_id", "owner_ref"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "project_events",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("deliverable_id", sa.Uuid(), nullable=True),
        sa.Column("change_id", sa.Uuid(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "change_id"],
            ["core.change_requests.tenant_id", "core.change_requests.id"],
            name=op.f("fk_project_events_tenant_id_change_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "deliverable_id"],
            ["core.deliverables.tenant_id", "core.deliverables.id"],
            name=op.f("fk_project_events_tenant_id_deliverable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["core.projects.tenant_id", "core.projects.id"],
            name=op.f("fk_project_events_tenant_id_project_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_project_events_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_events")),
        schema="core",
    )
    op.create_index(
        "ix_project_events_change",
        "project_events",
        ["tenant_id", "change_id", "at"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_project_events_project",
        "project_events",
        ["tenant_id", "project_id", "at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "release_checks",
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("evidence", sa.String(length=2000), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "state IN ('pass', 'fail', 'not_applicable')", name=op.f("ck_release_checks_state")
        ),
        sa.CheckConstraint("length(evidence) > 0", name=op.f("ck_release_checks_evidence")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_release_checks_tenant_id_build_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "evidence_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_release_checks_tenant_id_evidence_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_release_checks_tenant_id")
        ),
        sa.PrimaryKeyConstraint("build_id", "code", name=op.f("pk_release_checks")),
        schema="core",
    )
    op.create_table(
        "review_pins",
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("internal", sa.Boolean(), nullable=False),
        sa.Column("by_client", sa.Boolean(), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("anchor", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("owner_ref", sa.String(length=36), nullable=True),
        sa.Column("author_ref", sa.String(length=36), nullable=False),
        sa.Column("resolved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("verified_by_ref", sa.String(length=36), nullable=True),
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
            "category IN ('content', 'design', 'language', 'technical', 'accessibility')",
            name=op.f("ck_review_pins_category"),
        ),
        sa.CheckConstraint(
            "state IN ('open', 'resolved', 'verified')", name=op.f("ck_review_pins_state")
        ),
        sa.CheckConstraint(
            "NOT (internal AND by_client)", name=op.f("ck_review_pins_internal_is_ours")
        ),
        sa.CheckConstraint(
            "verified_by_ref <> resolved_by_ref", name=op.f("ck_review_pins_not_self_verified")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["core.builds.tenant_id", "core.builds.id"],
            name=op.f("fk_review_pins_tenant_id_build_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_review_pins_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_pins")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_review_pins_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_review_pins_build",
        "review_pins",
        ["tenant_id", "build_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "sign_offs",
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("build_hash", sa.String(length=64), nullable=False),
        sa.Column("maker_refs", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approved', 'changes')", name=op.f("ck_sign_offs_decision")
        ),
        sa.CheckConstraint("kind IN ('client', 'release')", name=op.f("ck_sign_offs_kind")),
        sa.CheckConstraint(
            "NOT (by_ref = ANY (maker_refs))", name=op.f("ck_sign_offs_not_own_work")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id", "stage_id", "build_hash", "maker_refs"],
            [
                "core.builds.tenant_id",
                "core.builds.id",
                "core.builds.stage_id",
                "core.builds.sha256",
                "core.builds.maker_refs",
            ],
            name="fk_sign_offs_build",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_sign_offs_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sign_offs")),
        schema="core",
    )
    op.create_index(
        "ix_sign_offs_build",
        "sign_offs",
        ["tenant_id", "build_id", "at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "review_replies",
        sa.Column("pin_id", sa.Uuid(), nullable=False),
        sa.Column("internal", sa.Boolean(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "pin_id"],
            ["core.review_pins.tenant_id", "core.review_pins.id"],
            name=op.f("fk_review_replies_tenant_id_pin_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_review_replies_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_replies")),
        schema="core",
    )
    op.create_index(
        "ix_review_replies_pin",
        "review_replies",
        ["tenant_id", "pin_id", "at"],
        unique=False,
        schema="core",
    )
    op.add_column(
        "course_versions",
        sa.Column(
            "editor_refs",
            postgresql.ARRAY(sa.String(length=36)),
            server_default="{}",
            nullable=False,
        ),
        schema="core",
    )

    op.execute(GUARD)
    op.execute(
        "CREATE TRIGGER guard BEFORE UPDATE ON core.builds"
        " FOR EACH ROW EXECUTE FUNCTION core.guard_builds()"
    )
    for table in ("projects", "deliverables", "change_requests"):
        protect(f"core.{table}", app="SELECT, INSERT, UPDATE", worker="SELECT")
    for table in ("project_briefs", "project_stages", "project_tasks"):
        protect(f"core.{table}", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT")
    protect("core.builds", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.review_pins", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.release_checks", app="SELECT, INSERT, UPDATE", worker="SELECT")
    # History and decisions are only ever added.
    for table in ("project_events", "sign_offs", "review_replies"):
        protect(f"core.{table}", app="SELECT, INSERT", worker="SELECT")


def downgrade() -> None:
    op.drop_column("course_versions", "editor_refs", schema="core")
    op.drop_index("ix_review_replies_pin", table_name="review_replies", schema="core")
    op.drop_table("review_replies", schema="core")
    op.drop_index("ix_sign_offs_build", table_name="sign_offs", schema="core")
    op.drop_table("sign_offs", schema="core")
    op.drop_index("ix_review_pins_build", table_name="review_pins", schema="core")
    op.drop_table("review_pins", schema="core")
    op.drop_table("release_checks", schema="core")
    op.drop_index("ix_project_events_project", table_name="project_events", schema="core")
    op.drop_index("ix_project_events_change", table_name="project_events", schema="core")
    op.drop_table("project_events", schema="core")
    op.drop_index("ix_project_tasks_owner", table_name="project_tasks", schema="core")
    op.drop_index("ix_project_tasks_deliverable", table_name="project_tasks", schema="core")
    op.drop_table("project_tasks", schema="core")
    op.drop_index("ix_change_requests_project", table_name="change_requests", schema="core")
    op.drop_table("change_requests", schema="core")
    op.drop_table("builds", schema="core")
    op.execute("DROP FUNCTION core.guard_builds()")
    op.drop_index("ix_deliverables_project", table_name="deliverables", schema="core")
    op.drop_index("ix_deliverables_guide", table_name="deliverables", schema="core")
    op.drop_index("ix_deliverables_course", table_name="deliverables", schema="core")
    op.drop_table("deliverables", schema="core")
    op.drop_table("project_stages", schema="core")
    op.drop_table("project_briefs", schema="core")
    op.drop_table("projects", schema="core")
