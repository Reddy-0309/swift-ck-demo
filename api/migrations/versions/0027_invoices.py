"""invoices

Revision ID: 0027
Revises: 0026
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.rls import protect

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

GUARDS = {
    # An invoice exists only for a checked order, and only credit and the files come later.
    "invoices": """
        IF TG_OP = 'INSERT' THEN
          IF NEW.credit_code IS NOT NULL OR NOT EXISTS (
            SELECT 1 FROM core.purchase_orders o
            WHERE o.tenant_id = NEW.tenant_id AND o.id = NEW.order_id
              AND o.state = 'verified') THEN
            RAISE EXCEPTION 'the order is not checked' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF to_jsonb(NEW) - later IS DISTINCT FROM to_jsonb(OLD) - later
          OR (OLD.file_key IS NOT NULL AND NEW.file_key IS DISTINCT FROM OLD.file_key)
          OR (OLD.credit_key IS NOT NULL AND NEW.credit_key IS DISTINCT FROM OLD.credit_key)
          OR (OLD.credit_code IS NOT NULL
              AND (NEW.credit_code, NEW.credited_on, NEW.credited_by_ref, NEW.credit_reason)
              IS DISTINCT FROM
              (OLD.credit_code, OLD.credited_on, OLD.credited_by_ref, OLD.credit_reason)) THEN
          RAISE EXCEPTION 'an invoice never changes' USING ERRCODE = 'check_violation';
        ELSIF OLD.credit_code IS NULL AND NEW.credit_code IS NOT NULL AND EXISTS (
          SELECT 1 FROM core.payments p
          WHERE p.tenant_id = NEW.tenant_id AND p.invoice_id = NEW.id AND p.void_at IS NULL) THEN
          RAISE EXCEPTION 'this invoice has payments' USING ERRCODE = 'check_violation';
        END IF;
    """,
    "payments": """
        IF TG_OP = 'INSERT' THEN
          SELECT i.total, i.credit_code IS NOT NULL INTO due, credited FROM core.invoices i
            WHERE i.tenant_id = NEW.tenant_id AND i.id = NEW.invoice_id;
          IF credited OR NEW.void_at IS NOT NULL OR (
            SELECT sum(p.amount + p.tds) FROM core.payments p
            WHERE p.tenant_id = NEW.tenant_id AND p.invoice_id = NEW.invoice_id
              AND p.void_at IS NULL) > due THEN
            RAISE EXCEPTION 'more than the invoice' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF OLD.void_at IS NOT NULL
          OR to_jsonb(NEW) - later IS DISTINCT FROM to_jsonb(OLD) - later THEN
          RAISE EXCEPTION 'a payment never changes' USING ERRCODE = 'check_violation';
        END IF;
    """,
    "billing_settings": """
        IF TG_OP = 'INSERT' THEN
          IF NEW.approved_at IS NOT NULL THEN
            RAISE EXCEPTION 'approve it later' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF OLD.approved_at IS NOT NULL THEN
          RAISE EXCEPTION 'an approved version never changes' USING ERRCODE = 'check_violation';
        ELSIF NEW.approved_at IS NOT NULL
          AND to_jsonb(NEW) - later IS DISTINCT FROM to_jsonb(OLD) - later THEN
          RAISE EXCEPTION 'approve what was written' USING ERRCODE = 'check_violation';
        END IF;
    """,
}
#: The columns that may change after the row is written.
LATER = {
    "invoices": "credit_code, credited_on, credited_by_ref, credit_reason",
    "payments": "void_at, void_by_ref, void_reason",
    "billing_settings": "approved_by_ref, approved_at",
}


def upgrade() -> None:
    op.create_table(
        "billing_profiles",
        sa.Column("legal_name", sa.String(length=200), nullable=False),
        sa.Column("address", sa.String(length=500), nullable=False),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("state", sa.String(length=2), nullable=False),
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
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_billing_profiles_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_profiles")),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_billing_profiles_tenant_id")),
        schema="core",
    )
    op.create_table(
        "billing_settings",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            name=op.f("ck_billing_settings_approved"),
        ),
        sa.CheckConstraint(
            "approved_by_ref <> author_ref", name=op.f("ck_billing_settings_second_person")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_billing_settings_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_settings")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_billing_settings_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "number", name=op.f("uq_billing_settings_tenant_id_number")
        ),
        schema="core",
    )
    op.create_table(
        "invoices",
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("quotation", sa.String(length=80), nullable=False),
        sa.Column("order_reference", sa.String(length=60), nullable=False),
        sa.Column("seller", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("buyer", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sac", sa.String(length=8), nullable=False),
        sa.Column("rate", sa.Integer(), nullable=False),
        sa.Column("taxable", sa.BigInteger(), nullable=False),
        sa.Column("cgst", sa.BigInteger(), nullable=False),
        sa.Column("sgst", sa.BigInteger(), nullable=False),
        sa.Column("igst", sa.BigInteger(), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("issued_by_ref", sa.String(length=36), nullable=False),
        sa.Column("credit_code", sa.String(length=16), nullable=True),
        sa.Column("credited_on", sa.Date(), nullable=True),
        sa.Column("credited_by_ref", sa.String(length=36), nullable=True),
        sa.Column("credit_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("file_key", sa.String(length=300), nullable=True),
        sa.Column("credit_key", sa.String(length=300), nullable=True),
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
            "(credit_code IS NULL) = (credited_on IS NULL)"
            " AND (credit_code IS NULL) = (credited_by_ref IS NULL)"
            " AND (credit_code IS NULL) = (credit_reason = '')",
            name=op.f("ck_invoices_credited"),
        ),
        sa.CheckConstraint(
            "(kind = 'amc') = (period_start IS NOT NULL)"
            " AND (period_start IS NULL) = (period_end IS NULL)",
            name=op.f("ck_invoices_period"),
        ),
        sa.CheckConstraint("kind IN ('milestone', 'amc')", name=op.f("ck_invoices_kind")),
        sa.CheckConstraint("igst = 0 OR cgst = 0", name=op.f("ck_invoices_one_tax")),
        sa.CheckConstraint("rate BETWEEN 0 AND 10000", name=op.f("ck_invoices_rate")),
        sa.CheckConstraint(
            "taxable > 0 AND cgst >= 0 AND sgst = cgst AND igst >= 0", name=op.f("ck_invoices_sums")
        ),
        sa.CheckConstraint("total = taxable + cgst + sgst + igst", name=op.f("ck_invoices_total")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["core.purchase_orders.tenant_id", "core.purchase_orders.id"],
            name=op.f("fk_invoices_tenant_id_order_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_invoices_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoices")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_invoices_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_invoices_issued", "invoices", ["tenant_id", "issued_on"], unique=False, schema="core"
    )
    op.create_index("uq_invoices_code", "invoices", ["code"], unique=True, schema="core")
    op.create_index(
        "uq_invoices_credit_code", "invoices", ["credit_code"], unique=True, schema="core"
    )
    op.create_index(
        "uq_invoices_step",
        "invoices",
        ["tenant_id", "order_id", "kind", "step"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("credit_code IS NULL"),
    )
    op.create_table(
        "payments",
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("tds", sa.BigInteger(), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=False),
        sa.Column("recorded_by_ref", sa.String(length=36), nullable=False),
        sa.Column("void_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_by_ref", sa.String(length=36), nullable=True),
        sa.Column("void_reason", sa.Text(), server_default="", nullable=False),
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
            "(void_at IS NULL) = (void_by_ref IS NULL) AND (void_at IS NULL) = (void_reason = '')",
            name=op.f("ck_payments_void"),
        ),
        sa.CheckConstraint(
            "amount >= 0 AND tds >= 0 AND amount + tds > 0", name=op.f("ck_payments_amount")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            ["core.invoices.tenant_id", "core.invoices.id"],
            name=op.f("fk_payments_tenant_id_invoice_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_payments_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_payments_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_payments_invoice", "payments", ["tenant_id", "invoice_id"], unique=False, schema="core"
    )
    op.create_index(
        "ix_payments_received",
        "payments",
        ["tenant_id", "received_on"],
        unique=False,
        schema="core",
    )
    for table in ("billing_settings", "billing_profiles", "invoices", "payments"):
        protect(f"core.{table}", app="SELECT, INSERT", worker="SELECT")
    kept = "updated_at, row_version"
    for table, later in LATER.items():
        op.execute(f"GRANT UPDATE ({later}, {kept}) ON core.{table} TO swift_app")
    op.execute("GRANT UPDATE (data, author_ref) ON core.billing_settings TO swift_app")
    op.execute(
        f"GRANT UPDATE (legal_name, address, gstin, state, {kept})"
        " ON core.billing_profiles TO swift_app"
    )
    op.execute(f"GRANT UPDATE (file_key, credit_key, {kept}) ON core.invoices TO swift_worker")
    for table, body in GUARDS.items():
        files = ", file_key, credit_key" if table == "invoices" else ""
        op.execute(
            f"CREATE FUNCTION core.guard_{table}() RETURNS trigger LANGUAGE plpgsql AS $$"
            f" DECLARE later text[] := '{{{LATER[table]}{files}, {kept}}}';"
            f" due bigint; credited boolean; BEGIN {body} RETURN NULL; END $$"
        )
        op.execute(
            f"CREATE TRIGGER guard AFTER INSERT OR UPDATE ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.guard_{table}()"
        )


def downgrade() -> None:
    op.drop_index("ix_payments_received", table_name="payments", schema="core")
    op.drop_index("ix_payments_invoice", table_name="payments", schema="core")
    op.drop_table("payments", schema="core")
    op.drop_index(
        "uq_invoices_step",
        table_name="invoices",
        schema="core",
        postgresql_where=sa.text("credit_code IS NULL"),
    )
    op.drop_index("uq_invoices_credit_code", table_name="invoices", schema="core")
    op.drop_index("uq_invoices_code", table_name="invoices", schema="core")
    op.drop_index("ix_invoices_issued", table_name="invoices", schema="core")
    op.drop_table("invoices", schema="core")
    op.drop_table("billing_settings", schema="core")
    op.drop_table("billing_profiles", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_{table}()")
