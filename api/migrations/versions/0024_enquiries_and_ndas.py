"""enquiries and ndas

Revision ID: 0024
Revises: 0023
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

CATEGORIES = "'events', 'security', 'usage', 'people', 'complaints'"
GUARDS = {
    # An approved wording is what people signed, so it stays as it is.
    "nda_templates": """
        IF TG_OP = 'UPDATE' AND OLD.approved_at IS NOT NULL THEN
          RAISE EXCEPTION 'an approved wording never changes' USING ERRCODE = 'check_violation';
        END IF;
    """,
    # The runtime role cannot touch the words at all: it holds UPDATE on five other columns only.
    "ndas": """
        IF TG_OP = 'INSERT' THEN
          IF NEW.state = 'signed' THEN
            RAISE EXCEPTION 'an agreement starts unsigned' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF OLD.state <> 'sent' THEN
          RAISE EXCEPTION 'a closed agreement never changes' USING ERRCODE = 'check_violation';
        ELSIF NEW.state = 'signed' AND (
          SELECT count(*) FROM core.nda_signatures s
          WHERE s.tenant_id = NEW.tenant_id AND s.nda_id = NEW.id) <> 2 THEN
          RAISE EXCEPTION 'both sides have to sign' USING ERRCODE = 'check_violation';
        END IF;
    """,
    "nda_signatures": """
        IF NOT EXISTS (
          SELECT 1 FROM core.ndas n
          WHERE n.tenant_id = NEW.tenant_id AND n.id = NEW.nda_id AND n.state = 'sent'
            AND n.sha256 = NEW.sha256 AND n.sent_by_ref <> NEW.by_ref) THEN
          RAISE EXCEPTION 'these words cannot be signed by this person'
            USING ERRCODE = 'check_violation';
        END IF;
    """,
}


def _categories(values: str, *, valid: bool) -> None:
    """Both tables hold a handful of rows for each organisation, so the check is quick."""
    for table in ("retention_settings", "purges"):
        name = f"ck_{table}_category"
        op.execute(f"ALTER TABLE core.{table} DROP CONSTRAINT {name}")
        op.execute(
            f"ALTER TABLE core.{table} ADD CONSTRAINT {name} CHECK (category IN ({values}))"
            + ("" if valid else " NOT VALID")
        )


def upgrade() -> None:
    op.create_table(
        "enquiries",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("contact_name", sa.String(length=120), nullable=False),
        sa.Column("contact_email", sa.String(length=254), nullable=True),
        sa.Column("contact_phone", sa.String(length=40), nullable=False),
        sa.Column("need", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("owner_ref", sa.String(length=36), nullable=False),
        sa.Column("client_id", sa.String(length=63), nullable=True),
        sa.Column("proposed_by_ref", sa.String(length=36), nullable=True),
        sa.Column("decided_by_ref", sa.String(length=36), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("lost_reason", sa.String(length=16), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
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
            "(state = 'lost') = (lost_reason IS NOT NULL)", name=op.f("ck_enquiries_lost")
        ),
        sa.CheckConstraint(
            "(state IN ('client', 'lost')) = (closed_at IS NOT NULL)",
            name=op.f("ck_enquiries_closed"),
        ),
        sa.CheckConstraint(
            "lost_reason IN ('price', 'timing', 'competitor', 'no_answer', 'not_a_fit',"
            " 'duplicate', 'other')",
            name=op.f("ck_enquiries_lost_reason"),
        ),
        sa.CheckConstraint(
            "source IN ('website', 'referral', 'event', 'call', 'tender', 'existing', 'other')",
            name=op.f("ck_enquiries_source"),
        ),
        sa.CheckConstraint(
            "state <> 'client' OR decided_by_ref IS NOT NULL", name=op.f("ck_enquiries_decided")
        ),
        sa.CheckConstraint(
            "state IN ('open', 'proposed', 'client', 'lost')", name=op.f("ck_enquiries_state")
        ),
        sa.CheckConstraint(
            "state NOT IN ('proposed', 'client')"
            " OR (proposed_by_ref IS NOT NULL AND client_id IS NOT NULL)",
            name=op.f("ck_enquiries_proposed"),
        ),
        sa.CheckConstraint(
            "decided_by_ref <> proposed_by_ref", name=op.f("ck_enquiries_second_person")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_enquiries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_enquiries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_enquiries_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_enquiries_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "ix_enquiries_state",
        "enquiries",
        ["tenant_id", "state", sa.literal_column("created_at DESC")],
        unique=False,
        schema="core",
    )
    op.create_table(
        "nda_templates",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_ref", sa.String(length=36), nullable=False),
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
            "(approved_by_ref IS NULL) = (approved_at IS NULL)",
            name=op.f("ck_nda_templates_approved"),
        ),
        sa.CheckConstraint(
            "approved_by_ref <> author_ref", name=op.f("ck_nda_templates_second_person")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_nda_templates_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nda_templates")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_nda_templates_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_nda_templates_tenant_id_number")),
        schema="core",
    )
    op.create_table(
        "ndas",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("template_number", sa.Integer(), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("sent_by_ref", sa.String(length=36), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_ref", sa.String(length=36), nullable=True),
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
            "(state = 'cancelled') = (cancelled_by_ref IS NOT NULL)", name=op.f("ck_ndas_cancelled")
        ),
        sa.CheckConstraint(
            "(state = 'signed') = (signed_at IS NOT NULL)", name=op.f("ck_ndas_signed")
        ),
        sa.CheckConstraint("state IN ('sent', 'signed', 'cancelled')", name=op.f("ck_ndas_state")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_ndas_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ndas")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_ndas_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_ndas_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "uq_ndas_open",
        "ndas",
        ["tenant_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state = 'sent'"),
    )
    op.create_table(
        "nda_signatures",
        sa.Column("nda_id", sa.Uuid(), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("job_title", sa.String(length=120), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("side IN ('swift', 'client')", name=op.f("ck_nda_signatures_side")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "nda_id"],
            ["core.ndas.tenant_id", "core.ndas.id"],
            name=op.f("fk_nda_signatures_tenant_id_nda_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_nda_signatures_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nda_signatures")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_nda_signatures_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "nda_id", "side", name=op.f("uq_nda_signatures_tenant_id_nda_id_side")
        ),
        schema="core",
    )
    op.add_column(
        "users", sa.Column("mfa_due_at", sa.DateTime(timezone=True), nullable=True), schema="core"
    )
    _categories(f"{CATEGORIES}, 'enquiries'", valid=True)
    protect("core.enquiries", app="SELECT, INSERT, UPDATE", worker="SELECT, DELETE")
    protect("core.nda_templates", app="SELECT, INSERT, UPDATE", worker="SELECT")
    protect("core.ndas", app="SELECT, INSERT", worker="SELECT")
    protect("core.nda_signatures", app="SELECT, INSERT", worker="SELECT")
    op.execute(
        "GRANT UPDATE (state, signed_at, cancelled_by_ref, updated_at, row_version)"
        " ON core.ndas TO swift_app"
    )
    for table, body in GUARDS.items():
        # After the row, so that row-level security and the foreign key speak first.
        when = "AFTER" if table == "nda_signatures" else "BEFORE"
        op.execute(
            f"CREATE FUNCTION core.guard_{table}() RETURNS trigger LANGUAGE plpgsql AS $$"
            f" BEGIN {body} RETURN NEW; END $$"
        )
        op.execute(
            f"CREATE TRIGGER guard {when} INSERT OR UPDATE ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.guard_{table}()"
        )


def downgrade() -> None:
    # Row-level security hides rows from the owner too, so old "enquiries" periods are not checked.
    _categories(CATEGORIES, valid=False)
    op.drop_column("users", "mfa_due_at", schema="core")
    op.drop_table("nda_signatures", schema="core")
    op.drop_index(
        "uq_ndas_open", table_name="ndas", schema="core", postgresql_where=sa.text("state = 'sent'")
    )
    op.drop_table("ndas", schema="core")
    op.drop_table("nda_templates", schema="core")
    op.drop_index("ix_enquiries_state", table_name="enquiries", schema="core")
    op.drop_table("enquiries", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_{table}()")
