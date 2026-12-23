"""engagement

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# People have read a published card, so its words stay as they were.
GUARD = """
    CREATE FUNCTION core.guard_feed_cards() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.state <> 'draft' AND
         (NEW.state = 'draft' OR
          (NEW.title, NEW.text, NEW.language, NEW.guide_id, NEW.question)
          IS DISTINCT FROM (OLD.title, OLD.text, OLD.language, OLD.guide_id, OLD.question))
      THEN
        RAISE EXCEPTION 'a published card cannot be changed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$
"""


def upgrade() -> None:
    op.create_table(
        "engagement_settings",
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("rewards", sa.Boolean(), nullable=False),
        sa.Column("leaderboard", sa.Boolean(), nullable=False),
        sa.Column("feed", sa.Boolean(), nullable=False),
        sa.Column("questions", sa.Boolean(), nullable=False),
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
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_engagement_settings")),
        schema="core",
    )
    op.create_table(
        "course_questions",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("user_ref", sa.String(length=36), nullable=False),
        sa.Column("text", sa.String(length=1000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("answer", sa.String(length=4000), nullable=False),
        sa.Column("answered_by_ref", sa.String(length=36), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "state <> 'shown' OR answer <> ''", name=op.f("ck_course_questions_shown_has_answer")
        ),
        sa.CheckConstraint(
            "state IN ('waiting', 'shown', 'hidden')", name=op.f("ck_course_questions_state")
        ),
        sa.CheckConstraint(
            "answered_by_ref IS NULL OR answered_by_ref <> user_ref",
            name=op.f("ck_course_questions_not_own"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_course_questions_tenant_id_course_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_course_questions_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_course_questions_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_course_questions")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_course_questions_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_course_questions_course",
        "course_questions",
        ["tenant_id", "course_id", "state"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "feed_cards",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("text", sa.String(length=600), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("guide_id", sa.Uuid(), nullable=True),
        sa.Column(
            "question", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
            "state IN ('draft', 'published', 'archived')", name=op.f("ck_feed_cards_state")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "guide_id"],
            ["core.guides.tenant_id", "core.guides.id"],
            name=op.f("fk_feed_cards_tenant_id_guide_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_feed_cards_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feed_cards")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_feed_cards_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_feed_cards_published",
        "feed_cards",
        ["tenant_id", "published_at"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "leaderboard_members",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_leaderboard_members_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_leaderboard_members_tenant_id")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_leaderboard_members")),
        schema="core",
    )
    op.create_table(
        "point_entries",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("ref", sa.Uuid(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('step', 'course', 'card')", name=op.f("ck_point_entries_kind")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_point_entries_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_point_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_point_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_point_entries_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "kind",
            "ref",
            name=op.f("uq_point_entries_tenant_id_user_id_kind_ref"),
        ),
        schema="core",
    )
    op.create_index(
        "ix_point_entries_day", "point_entries", ["tenant_id", "day"], unique=False, schema="core"
    )
    op.create_table(
        "feed_seen",
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("right", sa.Boolean(), nullable=True),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "card_id"],
            ["core.feed_cards.tenant_id", "core.feed_cards.id"],
            name=op.f("fk_feed_seen_tenant_id_card_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_feed_seen_tenant_id_user_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_feed_seen_tenant_id")
        ),
        sa.PrimaryKeyConstraint("card_id", "user_id", name=op.f("pk_feed_seen")),
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    protect("core.engagement_settings", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.leaderboard_members", app=rw, worker="SELECT")
    # The worker counts steps too, when a package reports late.
    protect("core.point_entries", app="SELECT, INSERT", worker="SELECT, INSERT")
    protect("core.feed_cards", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.feed_seen", app="SELECT, INSERT", worker="SELECT")
    protect("core.course_questions", app="SELECT, INSERT, UPDATE", worker="SELECT")
    op.execute(GUARD)
    op.execute(
        "CREATE TRIGGER guard_feed_cards BEFORE UPDATE ON core.feed_cards "
        "FOR EACH ROW EXECUTE FUNCTION core.guard_feed_cards()"
    )


def downgrade() -> None:
    op.drop_table("feed_seen", schema="core")
    op.drop_index("ix_point_entries_day", table_name="point_entries", schema="core")
    op.drop_table("point_entries", schema="core")
    op.drop_table("leaderboard_members", schema="core")
    op.drop_index("ix_feed_cards_published", table_name="feed_cards", schema="core")
    op.drop_table("feed_cards", schema="core")
    op.drop_index("ix_course_questions_course", table_name="course_questions", schema="core")
    op.drop_table("course_questions", schema="core")
    op.drop_table("engagement_settings", schema="core")
    op.execute("DROP FUNCTION core.guard_feed_cards()")
