"""sessions

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "training_sessions",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("step_key", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("place", sa.String(length=300), nullable=False),
        sa.Column("meeting_url", sa.String(length=1000), nullable=True),
        sa.Column("instructor_id", sa.Uuid(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sealed_secret", sa.Text(), nullable=False),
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
            "capacity BETWEEN 1 AND 1000", name=op.f("ck_training_sessions_capacity")
        ),
        sa.CheckConstraint(
            "ends_at > starts_at", name=op.f("ck_training_sessions_ends_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_training_sessions_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "instructor_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_training_sessions_tenant_id_instructor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_training_sessions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_sessions")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_training_sessions_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_training_sessions_start",
        "training_sessions",
        ["tenant_id", "starts_at"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_training_sessions_step",
        "training_sessions",
        ["tenant_id", "course_id", "step_key", "starts_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "session_bookings",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=True),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("marked_by_ref", sa.String(length=36), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("comment", sa.String(length=2000), nullable=False),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "state IN ('booked', 'waiting', 'cancelled')", name=op.f("ck_session_bookings_state")
        ),
        sa.CheckConstraint(
            "(attended IS NULL) = (marked_at IS NULL)", name=op.f("ck_session_bookings_marked")
        ),
        sa.CheckConstraint(
            "rating IS NULL OR rating BETWEEN 1 AND 5", name=op.f("ck_session_bookings_rating")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "session_id"],
            ["core.training_sessions.tenant_id", "core.training_sessions.id"],
            name=op.f("fk_session_bookings_tenant_id_session_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_session_bookings_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_session_bookings_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_bookings")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_session_bookings_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "session_id",
            "user_id",
            name=op.f("uq_session_bookings_tenant_id_session_id_user_id"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_session_bookings_user",
        "session_bookings",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.drop_constraint(op.f("ck_course_steps_kind"), "course_steps", schema="core")
    op.create_check_constraint(
        op.f("ck_course_steps_kind"),
        "course_steps",
        "kind IN ('lesson', 'quiz', 'video', 'package', 'link', 'assignment', 'session')",
        schema="core",
    )
    protect("core.training_sessions", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.session_bookings", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_course_steps_kind"), "course_steps", schema="core")
    # NOT VALID keeps rows that were written while the new kind existed.
    op.create_check_constraint(
        op.f("ck_course_steps_kind"),
        "course_steps",
        "kind IN ('lesson', 'quiz', 'video', 'package', 'link', 'assignment')",
        schema="core",
        postgresql_not_valid=True,
    )
    op.drop_index("ix_session_bookings_user", table_name="session_bookings", schema="core")
    op.drop_table("session_bookings", schema="core")
    op.drop_index("ix_training_sessions_step", table_name="training_sessions", schema="core")
    op.drop_index("ix_training_sessions_start", table_name="training_sessions", schema="core")
    op.drop_table("training_sessions", schema="core")
