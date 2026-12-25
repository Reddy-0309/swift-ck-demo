"""quotations and orders

Revision ID: 0025
Revises: 0024
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

GUARDS = {
    # From the moment it is sent, only the answer can be added, and only once.
    "quotations": """
        IF TG_OP = 'DELETE' THEN
          IF OLD.state <> 'draft' THEN
            RAISE EXCEPTION 'a sent quotation stays' USING ERRCODE = 'check_violation';
          END IF;
          RETURN OLD;
        END IF;
        IF OLD.state = 'draft' THEN
          IF NEW.state NOT IN ('draft', 'sent') THEN
            RAISE EXCEPTION 'send it first' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF OLD.state <> 'sent' OR NEW.state = 'draft'
          OR to_jsonb(NEW) - answer IS DISTINCT FROM to_jsonb(OLD) - answer THEN
          RAISE EXCEPTION 'a sent quotation never changes' USING ERRCODE = 'check_violation';
        END IF;
    """,
    "purchase_orders": """
        IF TG_OP = 'INSERT' THEN
          IF NEW.state = 'placed' AND NOT EXISTS (
            SELECT 1 FROM core.quotations q
            WHERE q.tenant_id = NEW.tenant_id AND q.id = NEW.quotation_id
              AND q.state = 'accepted') THEN
            RAISE EXCEPTION 'the quotation is not accepted' USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.state = 'verified' THEN
            RAISE EXCEPTION 'an order starts unchecked' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF OLD.state <> 'placed' THEN
          RAISE EXCEPTION 'a checked order never changes' USING ERRCODE = 'check_violation';
        ELSIF NEW.state = 'verified' AND NOT EXISTS (
          SELECT 1 FROM core.quotations q
          WHERE q.tenant_id = NEW.tenant_id AND q.id = NEW.quotation_id
            AND q.total = NEW.amount
            AND NEW.checked_by_ref NOT IN (q.author_ref, q.sent_by_ref)) THEN
          RAISE EXCEPTION 'this order does not match, or this person offered it'
            USING ERRCODE = 'check_violation';
        END IF;
    """,
}
WHEN = {"quotations": "BEFORE UPDATE OR DELETE", "purchase_orders": "AFTER INSERT OR UPDATE"}
ANSWER = "state,decided_by_ref,decided_by_name,decided_at,reason,updated_at,row_version"


def upgrade() -> None:
    op.create_table(
        "quotations",
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("milestones", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("payment_days", sa.Integer(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("warranty_days", sa.Integer(), nullable=False),
        sa.Column("amc_rate", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("author_ref", sa.String(length=36), nullable=False),
        sa.Column("sent_by_ref", sa.String(length=36), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("decided_by_ref", sa.String(length=36), nullable=True),
        sa.Column("decided_by_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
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
            "(state = 'draft') = (number IS NULL) AND (state = 'draft') = (sha256 IS NULL)"
            " AND (state = 'draft') = (sent_by_ref IS NULL)",
            name=op.f("ck_quotations_sent"),
        ),
        sa.CheckConstraint(
            "(state IN ('accepted', 'declined', 'withdrawn')) = (decided_at IS NOT NULL)",
            name=op.f("ck_quotations_decided"),
        ),
        sa.CheckConstraint(
            "state IN ('draft', 'sent', 'accepted', 'declined', 'withdrawn')",
            name=op.f("ck_quotations_state"),
        ),
        sa.CheckConstraint("amc_rate BETWEEN 0 AND 10000", name=op.f("ck_quotations_amc_rate")),
        sa.CheckConstraint(
            "payment_days BETWEEN 0 AND 180", name=op.f("ck_quotations_payment_days")
        ),
        sa.CheckConstraint("total >= 0", name=op.f("ck_quotations_total")),
        sa.CheckConstraint(
            "warranty_days BETWEEN 0 AND 3650", name=op.f("ck_quotations_warranty_days")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_quotations_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotations")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_quotations_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_quotations_tenant_id_number")),
        schema="core",
    )
    op.create_table(
        "purchase_orders",
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=False),
        sa.Column("ordered_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("placed_by_ref", sa.String(length=36), nullable=False),
        sa.Column("checked_by_ref", sa.String(length=36), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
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
            "(state = 'placed') = (checked_by_ref IS NULL)"
            " AND (state = 'placed') = (checked_at IS NULL)",
            name=op.f("ck_purchase_orders_checked"),
        ),
        sa.CheckConstraint(
            "state <> 'returned' OR reason <> ''", name=op.f("ck_purchase_orders_returned")
        ),
        sa.CheckConstraint(
            "state IN ('placed', 'verified', 'returned')", name=op.f("ck_purchase_orders_state")
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_purchase_orders_amount")),
        sa.CheckConstraint(
            "checked_by_ref <> placed_by_ref", name=op.f("ck_purchase_orders_second_person")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "quotation_id"],
            ["core.quotations.tenant_id", "core.quotations.id"],
            name=op.f("fk_purchase_orders_tenant_id_quotation_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "upload_id"],
            ["core.uploads.tenant_id", "core.uploads.id"],
            name=op.f("fk_purchase_orders_tenant_id_upload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_purchase_orders_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_orders")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_purchase_orders_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "uq_purchase_orders_quotation",
        "purchase_orders",
        ["tenant_id", "quotation_id"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state <> 'returned'"),
    )
    op.create_index(
        "uq_purchase_orders_reference",
        "purchase_orders",
        ["tenant_id", "reference"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("state <> 'returned'"),
    )
    protect("core.quotations", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT")
    protect("core.purchase_orders", app="SELECT, INSERT", worker="SELECT")
    op.execute(
        "GRANT UPDATE (state, checked_by_ref, checked_at, reason, updated_at, row_version)"
        " ON core.purchase_orders TO swift_app"
    )
    for table, body in GUARDS.items():
        op.execute(
            f"CREATE FUNCTION core.guard_{table}() RETURNS trigger LANGUAGE plpgsql AS $$"
            f" DECLARE answer text[] := '{{{ANSWER}}}'; BEGIN {body} RETURN NEW; END $$"
        )
        op.execute(
            f"CREATE TRIGGER guard {WHEN[table]} ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.guard_{table}()"
        )


def downgrade() -> None:
    op.drop_index(
        "uq_purchase_orders_reference",
        table_name="purchase_orders",
        schema="core",
        postgresql_where=sa.text("state <> 'returned'"),
    )
    op.drop_index(
        "uq_purchase_orders_quotation",
        table_name="purchase_orders",
        schema="core",
        postgresql_where=sa.text("state <> 'returned'"),
    )
    op.drop_table("purchase_orders", schema="core")
    op.drop_table("quotations", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_{table}()")
