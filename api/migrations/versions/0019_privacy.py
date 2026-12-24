"""Requests about personal data, consent, legal holds and retention.

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


#: What the worker deletes or empties when a person is erased.
DELETES = (
    "user_languages", "one_time_codes", "recovery_codes", "totp_devices", "external_identities",
    "scim_users", "sign_in_attempts", "staff_assignments", "group_members", "path_members",
    "leaderboard_members", "report_readers", "survey_receipts", "point_entries", "feed_seen",
    "course_questions",
)  # fmt: skip
BY_ENROLMENT = ("lti_grades", "nudges", "reminders")
EMPTIES = {
    "submissions": "text, feedback, upload_id",
    "observations": "note",
    "certificates": "holder",
    "package_states": "values",
}


def _every_tenant(statement: str) -> None:
    """The owner of the tables is held by row-level security too, so each tenant is set in turn."""
    op.execute(
        f"""
        DO $$ DECLARE tid text; BEGIN
          FOR tid IN SELECT core.tenant_ids() LOOP
            PERFORM set_config('app.current_tenant', tid, true);
            {statement};
          END LOOP;
          PERFORM set_config('app.current_tenant', '', true);
        END $$
        """
    )


def upgrade() -> None:
    op.create_table(
        "consent_notices",
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_consent_notices_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consent_notices")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_consent_notices_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "version", name=op.f("uq_consent_notices_tenant_id_version")
        ),
        schema="core",
    )
    op.create_table(
        "purges",
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("years", sa.Integer(), nullable=False),
        sa.Column("before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("planned_by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by_ref", sa.String(length=36), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "category IN ('events', 'security', 'usage', 'people')", name=op.f("ck_purges_category")
        ),
        sa.CheckConstraint(
            "approved_by_ref IS NULL OR approved_by_ref <> planned_by_ref",
            name=op.f("ck_purges_second_person"),
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR approved_by_ref IS NOT NULL",
            name=op.f("ck_purges_was_approved"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_purges_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purges")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_purges_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_purges_category",
        "purges",
        ["tenant_id", "category", sa.literal_column("created_at DESC")],
        unique=False,
        schema="core",
    )
    op.create_table(
        "retention_settings",
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("years", sa.Integer(), nullable=False),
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
            "category IN ('events', 'security', 'usage', 'people')",
            name=op.f("ck_retention_settings_category"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_retention_settings_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", "category", name=op.f("pk_retention_settings")),
        schema="core",
    )
    op.create_table(
        "consents",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("notice_id", sa.Uuid(), nullable=True),
        sa.Column("method", sa.String(length=16), nullable=True),
        sa.Column("evidence", sa.String(length=200), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "method IS NULL OR"
            " method IN ('signed_form', 'in_person', 'video_call', 'government_id')",
            name=op.f("ck_consents_method"),
        ),
        sa.CheckConstraint(
            "purpose <> 'parental' OR (notice_id IS NOT NULL AND method IS NOT NULL)",
            name=op.f("ck_consents_parental_is_verified"),
        ),
        sa.CheckConstraint(
            "purpose IN ('parental', 'leaderboard')", name=op.f("ck_consents_purpose")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "notice_id"],
            ["core.consent_notices.tenant_id", "core.consent_notices.id"],
            name=op.f("fk_consents_tenant_id_notice_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_consents_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_consents_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consents")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_consents_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_consents_user", "consents", ["tenant_id", "user_id"], unique=False, schema="core"
    )
    op.create_index(
        "uq_consents_open",
        "consents",
        ["tenant_id", "user_id", "purpose"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("withdrawn_at IS NULL"),
    )
    op.create_table(
        "legal_holds",
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lifted_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "(lifted_at IS NULL) = (lifted_by_ref IS NULL)", name=op.f("ck_legal_holds_lifted")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_legal_holds_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_legal_holds_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_holds")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_legal_holds_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_legal_holds_open",
        "legal_holds",
        ["tenant_id"],
        unique=False,
        schema="core",
        postgresql_where=sa.text("lifted_at IS NULL"),
    )
    op.create_table(
        "privacy_requests",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject_ref", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("asked_by_ref", sa.String(length=36), nullable=False),
        sa.Column("answer_by", sa.Date(), nullable=False),
        sa.Column("decided_by_ref", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("object_key", sa.String(length=300), nullable=True),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind <> 'erasure' OR decided_by_ref IS NULL"
            " OR (decided_by_ref <> asked_by_ref AND decided_by_ref <> subject_ref)",
            name=op.f("ck_privacy_requests_second_person"),
        ),
        sa.CheckConstraint(
            "kind <> 'erasure' OR state NOT IN ('approved', 'done') OR decided_by_ref IS NOT NULL",
            name=op.f("ck_privacy_requests_erasure_was_decided"),
        ),
        sa.CheckConstraint(
            "kind IN ('access', 'correction', 'erasure')", name=op.f("ck_privacy_requests_kind")
        ),
        sa.CheckConstraint(
            "state <> 'refused' OR reason <> ''",
            name=op.f("ck_privacy_requests_refusal_has_reason"),
        ),
        sa.CheckConstraint(
            "state IN ('open', 'approved', 'refused', 'withdrawn', 'done')",
            name=op.f("ck_privacy_requests_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_privacy_requests_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_privacy_requests_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_privacy_requests")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_privacy_requests_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_privacy_requests_user",
        "privacy_requests",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "uq_privacy_requests_running",
        "privacy_requests",
        ["tenant_id", "user_id", "kind"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state IN ('open', 'approved')"),
    )
    op.add_column("users", sa.Column("consent_id", sa.Uuid(), nullable=True), schema="core")
    op.add_column(
        "users", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True), schema="core"
    )
    op.create_foreign_key(
        "fk_users_consent",
        "users",
        "consents",
        ["tenant_id", "consent_id"],
        ["tenant_id", "id"],
        source_schema="core",
        referent_schema="core",
        use_alter=True,
    )

    # The new name says what holds now. NOT NULL and the other checks are unchanged.
    op.drop_constraint(op.f("ck_users_minor_not_active"), "users", schema="core", type_="check")
    op.drop_constraint(op.f("ck_users_status"), "users", schema="core", type_="check")
    op.create_check_constraint(
        op.f("ck_users_status"), "users",
        "status IN ('invited', 'active', 'suspended', 'deactivated', 'erased')", schema="core",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_users_minor_has_consent"), "users",
        "NOT (is_minor AND status = 'active' AND consent_id IS NULL)", schema="core",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_users_erased_is_empty"), "users",
        "status <> 'erased' OR (email IS NULL AND password_hash IS NULL AND display_name = '')",
        schema="core",
    )  # fmt: skip

    protect("core.consent_notices", app="SELECT, INSERT", worker="SELECT")
    protect("core.consents", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.legal_holds", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.privacy_requests", app="SELECT, INSERT, UPDATE", worker="SELECT, UPDATE")
    protect("core.retention_settings", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.purges", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT, UPDATE")
    for table in DELETES:
        op.execute(f"GRANT SELECT (tenant_id, user_id), DELETE ON core.{table} TO swift_worker")
    for table in BY_ENROLMENT:
        op.execute(
            f"GRANT SELECT (tenant_id, enrolment_id), DELETE ON core.{table} TO swift_worker"
        )
    for table, columns in EMPTIES.items():
        op.execute(f"GRANT UPDATE ({columns}) ON core.{table} TO swift_worker")
    op.execute("GRANT SELECT, DELETE ON core.usage_days, core.mail_messages TO swift_worker")

    op.execute("GRANT EXECUTE ON FUNCTION core.tenant_ids() TO swift_owner")
    _every_tenant("UPDATE core.users SET closed_at = updated_at WHERE status = 'deactivated'")
    _every_tenant(
        "INSERT INTO core.consents (id, tenant_id, user_id, purpose, evidence, by_ref, given_at)"
        " SELECT gen_random_uuid(), m.tenant_id, m.user_id, 'leaderboard', '',"
        " u.actor_ref::text, m.joined_at FROM core.leaderboard_members m"
        " JOIN core.users u ON u.tenant_id = m.tenant_id AND u.id = m.user_id"
    )


def downgrade() -> None:
    for table in DELETES:
        op.execute(f"REVOKE DELETE ON core.{table} FROM swift_worker")
    for table in BY_ENROLMENT:
        op.execute(f"REVOKE DELETE ON core.{table} FROM swift_worker")
    for table, columns in EMPTIES.items():
        op.execute(f"REVOKE UPDATE ({columns}) ON core.{table} FROM swift_worker")
    for name in ("erased_is_empty", "minor_has_consent", "status"):
        op.drop_constraint(op.f(f"ck_users_{name}"), "users", schema="core", type_="check")
    # Older code knows neither state. An erased person stays closed.
    _every_tenant(
        "UPDATE core.users SET status = CASE WHEN status = 'erased' THEN 'deactivated'"
        " ELSE 'suspended' END WHERE status = 'erased' OR (is_minor AND status = 'active')"
    )
    op.create_check_constraint(
        op.f("ck_users_status"), "users",
        "status IN ('invited', 'active', 'suspended', 'deactivated')", schema="core",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_users_minor_not_active"),
        "users",
        "NOT (is_minor AND status = 'active')",
        schema="core",
    )
    op.drop_constraint("fk_users_consent", "users", schema="core", type_="foreignkey")
    op.drop_column("users", "closed_at", schema="core")
    op.drop_column("users", "consent_id", schema="core")
    op.drop_index(
        "uq_privacy_requests_running",
        table_name="privacy_requests",
        schema="core",
        postgresql_where=sa.text("state IN ('open', 'approved')"),
    )
    op.drop_index("ix_privacy_requests_user", table_name="privacy_requests", schema="core")
    op.drop_table("privacy_requests", schema="core")
    op.drop_index(
        "ix_legal_holds_open",
        table_name="legal_holds",
        schema="core",
        postgresql_where=sa.text("lifted_at IS NULL"),
    )
    op.drop_table("legal_holds", schema="core")
    op.drop_index(
        "uq_consents_open",
        table_name="consents",
        schema="core",
        postgresql_where=sa.text("withdrawn_at IS NULL"),
    )
    op.drop_index("ix_consents_user", table_name="consents", schema="core")
    op.drop_table("consents", schema="core")
    op.drop_table("retention_settings", schema="core")
    op.drop_index("ix_purges_category", table_name="purges", schema="core")
    op.drop_table("purges", schema="core")
    op.drop_table("consent_notices", schema="core")
