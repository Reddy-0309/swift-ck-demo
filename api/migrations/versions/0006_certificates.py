"""certificates

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# What a certificate says never changes, whoever asks. Removing the holder's name is allowed,
# because a person can ask to be forgotten.
GUARD = """
    CREATE FUNCTION core.guard_certificates() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'certificates are never deleted' USING ERRCODE = 'check_violation';
      END IF;
      IF (NEW.id, NEW.tenant_id, NEW.number, NEW.code, NEW.user_id, NEW.course_id,
          NEW.enrolment_id, NEW.title, NEW.language, NEW.issued_at, NEW.expires_on)
         IS DISTINCT FROM
         (OLD.id, OLD.tenant_id, OLD.number, OLD.code, OLD.user_id, OLD.course_id,
          OLD.enrolment_id, OLD.title, OLD.language, OLD.issued_at, OLD.expires_on)
         OR (NEW.holder <> OLD.holder AND NEW.holder <> '')
         OR (OLD.revoked_at IS NOT NULL AND
             (NEW.revoked_at, NEW.revoked_for) IS DISTINCT FROM (OLD.revoked_at, OLD.revoked_for))
      THEN
        RAISE EXCEPTION 'a certificate cannot be changed' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$
"""
SOURCES = "'self', 'staff', 'group', 'path', 'rule', 'import'"


def upgrade() -> None:
    op.create_table(
        "skills",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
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
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_skills_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_skills")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_skills_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_skills_tenant_id_name")),
        schema="core",
    )
    op.create_table(
        "certificate_rules",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("months", sa.Integer(), nullable=True),
        sa.Column("renew_days", sa.Integer(), nullable=False),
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
            "months IS NULL OR months BETWEEN 1 AND 120", name=op.f("ck_certificate_rules_months")
        ),
        sa.CheckConstraint(
            "renew_days BETWEEN 0 AND 365", name=op.f("ck_certificate_rules_renew_days")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_certificate_rules_tenant_id_course_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_certificate_rules_tenant_id")
        ),
        sa.PrimaryKeyConstraint("course_id", name=op.f("pk_certificate_rules")),
        schema="core",
    )
    op.create_table(
        "course_skills",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("level BETWEEN 1 AND 3", name=op.f("ck_course_skills_level")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_course_skills_tenant_id_course_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "skill_id"],
            ["core.skills.tenant_id", "core.skills.id"],
            name=op.f("fk_course_skills_tenant_id_skill_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_course_skills_tenant_id")
        ),
        sa.PrimaryKeyConstraint("course_id", "skill_id", name=op.f("pk_course_skills")),
        schema="core",
    )
    op.create_table(
        "role_skills",
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("work_role", sa.String(length=64), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("level BETWEEN 1 AND 3", name=op.f("ck_role_skills_level")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "skill_id"],
            ["core.skills.tenant_id", "core.skills.id"],
            name=op.f("fk_role_skills_tenant_id_skill_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_role_skills_tenant_id")
        ),
        sa.PrimaryKeyConstraint("skill_id", "work_role", name=op.f("pk_role_skills")),
        schema="core",
    )
    op.create_table(
        "certificates",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("enrolment_id", sa.Uuid(), nullable=False),
        sa.Column("holder", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_for", sa.String(length=32), nullable=True),
        sa.Column("revoked_by_ref", sa.String(length=36), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "revoked_for IS NULL OR revoked_for IN ('error', 'misconduct', 'course_faulty')",
            name=op.f("ck_certificates_reason"),
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoked_for IS NULL)", name=op.f("ck_certificates_revoked")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "course_id"],
            ["core.courses.tenant_id", "core.courses.id"],
            name=op.f("fk_certificates_tenant_id_course_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "enrolment_id"],
            ["core.enrolments.tenant_id", "core.enrolments.id"],
            name=op.f("fk_certificates_tenant_id_enrolment_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["core.users.tenant_id", "core.users.id"],
            name=op.f("fk_certificates_tenant_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_certificates_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_certificates")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_certificates_tenant_id_code")),
        sa.UniqueConstraint(
            "tenant_id", "enrolment_id", name=op.f("uq_certificates_tenant_id_enrolment_id")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_certificates_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_certificates_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "ix_certificates_expires",
        "certificates",
        ["tenant_id", "expires_on"],
        unique=False,
        schema="core",
    )
    op.create_index(
        "ix_certificates_user",
        "certificates",
        ["tenant_id", "user_id"],
        unique=False,
        schema="core",
    )
    op.add_column(
        "enrolments",
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        schema="core",
    )
    op.drop_constraint(
        op.f("uq_enrolments_tenant_id_user_id_course_id"),
        "enrolments",
        schema="core",
        type_="unique",
    )
    op.create_index(
        "uq_enrolments_current",
        "enrolments",
        ["tenant_id", "user_id", "course_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("replaced_at IS NULL"),
    )
    op.drop_constraint(op.f("ck_enrolments_source"), "enrolments", schema="core")
    op.create_check_constraint(
        op.f("ck_enrolments_source"),
        "enrolments",
        f"source IN ({SOURCES}, 'renewal')",
        schema="core",
    )
    rw = "SELECT, INSERT, UPDATE, DELETE"
    protect("core.certificate_rules", app=rw, worker="SELECT")
    # The worker finishes courses too, when a package reports late.
    protect("core.certificates", app="SELECT, INSERT, UPDATE", worker="SELECT, INSERT")
    protect("core.skills", app=rw, worker="SELECT")
    protect("core.course_skills", app=rw, worker="SELECT")
    protect("core.role_skills", app=rw, worker="SELECT")
    op.execute(GUARD)
    op.execute(
        "CREATE TRIGGER guard_certificates BEFORE UPDATE OR DELETE ON core.certificates "
        "FOR EACH ROW EXECUTE FUNCTION core.guard_certificates()"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_enrolments_source"), "enrolments", schema="core")
    # NOT VALID keeps rows that were written while the new source existed. If somebody has taken a
    # course twice, the unique constraint below stops this step instead of dropping their record.
    op.create_check_constraint(
        op.f("ck_enrolments_source"),
        "enrolments",
        f"source IN ({SOURCES})",
        schema="core",
        postgresql_not_valid=True,
    )
    op.drop_index(
        "uq_enrolments_current",
        table_name="enrolments",
        schema="core",
        postgresql_where=sa.text("replaced_at IS NULL"),
    )
    op.create_unique_constraint(
        op.f("uq_enrolments_tenant_id_user_id_course_id"),
        "enrolments",
        ["tenant_id", "user_id", "course_id"],
        schema="core",
        postgresql_nulls_not_distinct=False,
    )
    op.drop_column("enrolments", "replaced_at", schema="core")
    op.drop_index("ix_certificates_user", table_name="certificates", schema="core")
    op.drop_index("ix_certificates_expires", table_name="certificates", schema="core")
    op.drop_table("certificates", schema="core")
    op.drop_table("role_skills", schema="core")
    op.drop_table("course_skills", schema="core")
    op.drop_table("certificate_rules", schema="core")
    op.drop_table("skills", schema="core")
    op.execute("DROP FUNCTION core.guard_certificates()")
