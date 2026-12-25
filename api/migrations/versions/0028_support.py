"""maintenance and tickets

Revision ID: 0028
Revises: 0027
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

GUARDS = {
    "care_contracts": """
        IF TG_OP = 'INSERT' THEN
          IF NOT EXISTS (SELECT 1 FROM core.purchase_orders o
            WHERE o.tenant_id = NEW.tenant_id AND o.id = NEW.order_id
              AND o.state = 'verified') THEN
            RAISE EXCEPTION 'the order is not checked' USING ERRCODE = 'check_violation';
          END IF;
        ELSIF NEW.order_id <> OLD.order_id
          OR ((NEW.delivered_on, NEW.warranty_until)
              IS DISTINCT FROM (OLD.delivered_on, OLD.warranty_until)
            AND EXISTS (SELECT 1 FROM core.care_years y
              WHERE y.tenant_id = NEW.tenant_id AND y.contract_id = NEW.id)) THEN
          RAISE EXCEPTION 'maintenance was ordered after this date'
            USING ERRCODE = 'check_violation';
        END IF;
    """,
    # Years follow each other, after the warranty. What was ordered never changes.
    "care_years": """
        IF TG_OP = 'UPDATE' THEN
          RAISE EXCEPTION 'an ordered year never changes' USING ERRCODE = 'check_violation';
        ELSIF NOT EXISTS (SELECT 1 FROM core.care_contracts c
            WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.contract_id
              AND c.warranty_until < NEW.starts_on)
          OR (NEW.number > 1 AND NOT EXISTS (SELECT 1 FROM core.care_years y
            WHERE y.tenant_id = NEW.tenant_id AND y.contract_id = NEW.contract_id
              AND y.number = NEW.number - 1 AND y.ends_on < NEW.starts_on)) THEN
          RAISE EXCEPTION 'this year starts too early' USING ERRCODE = 'check_violation';
        END IF;
    """,
    "tickets": """
        IF TG_OP = 'UPDATE' AND (OLD.state = 'moved'
          OR (NEW.number, NEW.contract_id, NEW.title, NEW.body, NEW.asked_kind,
              NEW.raised_by_ref, NEW.raised_on)
            IS DISTINCT FROM (OLD.number, OLD.contract_id, OLD.title, OLD.body, OLD.asked_kind,
              OLD.raised_by_ref, OLD.raised_on)) THEN
          RAISE EXCEPTION 'what was raised stays' USING ERRCODE = 'check_violation';
        ELSIF NEW.year_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM core.care_years y
            WHERE y.tenant_id = NEW.tenant_id AND y.id = NEW.year_id
              AND y.contract_id = NEW.contract_id
              AND NEW.raised_on BETWEEN y.starts_on AND y.ends_on) THEN
          RAISE EXCEPTION 'another year' USING ERRCODE = 'check_violation';
        END IF;
    """,
}
#: What may change after the row was written.
LATER = {
    "care_contracts": "delivered_on, warranty_until, reminded_days",
    "tickets": "kind, state, cover, year_id, hours, checked_by_ref, checked_at, solved_at,"
    " change_id",
}


def upgrade() -> None:
    op.create_table(
        "care_contracts",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("delivered_on", sa.Date(), nullable=False),
        sa.Column("warranty_until", sa.Date(), nullable=False),
        sa.Column("recorded_by_ref", sa.String(length=36), nullable=False),
        sa.Column("reminded_days", sa.Integer(), nullable=True),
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
            "warranty_until >= delivered_on", name=op.f("ck_care_contracts_warranty")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["core.purchase_orders.tenant_id", "core.purchase_orders.id"],
            name=op.f("fk_care_contracts_tenant_id_order_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_care_contracts_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_contracts")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_care_contracts_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "order_id", name=op.f("uq_care_contracts_tenant_id_order_id")
        ),
        schema="core",
    )
    op.create_table(
        "care_years",
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("hours", sa.Integer(), nullable=False),
        sa.Column("ordered_by_ref", sa.String(length=36), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_care_years_amount")),
        sa.CheckConstraint("ends_on > starts_on", name=op.f("ck_care_years_period")),
        sa.CheckConstraint("hours BETWEEN 0 AND 2000", name=op.f("ck_care_years_hours")),
        sa.CheckConstraint("number >= 1", name=op.f("ck_care_years_number")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["core.care_contracts.tenant_id", "core.care_contracts.id"],
            name=op.f("fk_care_years_tenant_id_contract_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_care_years_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_years")),
        sa.UniqueConstraint(
            "tenant_id",
            "contract_id",
            "number",
            name=op.f("uq_care_years_tenant_id_contract_id_number"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_care_years_tenant_id_id")),
        schema="core",
    )
    op.create_table(
        "tickets",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("asked_kind", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("raised_by_ref", sa.String(length=36), nullable=False),
        sa.Column("raised_on", sa.Date(), nullable=False),
        sa.Column("cover", sa.String(length=16), nullable=True),
        sa.Column("year_id", sa.Uuid(), nullable=True),
        sa.Column("hours", sa.Numeric(precision=7, scale=2, asdecimal=False), nullable=False),
        sa.Column("checked_by_ref", sa.String(length=36), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("solved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("change_id", sa.Uuid(), nullable=True),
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
            "(cover IS NULL) = (checked_at IS NULL)"
            " AND (cover IS NULL) = (checked_by_ref IS NULL)"
            " AND (cover IS NOT NULL OR state IN ('new', 'waiting'))",
            name=op.f("ck_tickets_checked"),
        ),
        sa.CheckConstraint(
            "(state = 'moved') = (change_id IS NOT NULL)", name=op.f("ck_tickets_moved")
        ),
        sa.CheckConstraint(
            "(state = 'solved') = (solved_at IS NOT NULL)", name=op.f("ck_tickets_solved")
        ),
        sa.CheckConstraint(
            "(year_id IS NOT NULL) = (cover IS NOT DISTINCT FROM 'maintenance')",
            name=op.f("ck_tickets_year"),
        ),
        sa.CheckConstraint(
            "asked_kind IN ('danger', 'fault', 'question', 'change')",
            name=op.f("ck_tickets_asked_kind"),
        ),
        sa.CheckConstraint(
            "change_id IS NULL OR cover = 'outside'", name=op.f("ck_tickets_billable")
        ),
        sa.CheckConstraint(
            "contract_id IS NOT NULL OR asked_kind = 'danger'", name=op.f("ck_tickets_contract")
        ),
        sa.CheckConstraint(
            "cover IN ('danger', 'warranty', 'maintenance', 'outside')",
            name=op.f("ck_tickets_cover"),
        ),
        sa.CheckConstraint(
            "kind IN ('danger', 'fault', 'question', 'change')", name=op.f("ck_tickets_kind")
        ),
        sa.CheckConstraint(
            "state IN ('new', 'open', 'waiting', 'solved', 'moved')", name=op.f("ck_tickets_state")
        ),
        sa.CheckConstraint("hours BETWEEN 0 AND 2000", name=op.f("ck_tickets_hours")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "change_id"],
            ["core.change_requests.tenant_id", "core.change_requests.id"],
            name=op.f("fk_tickets_tenant_id_change_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["core.care_contracts.tenant_id", "core.care_contracts.id"],
            name=op.f("fk_tickets_tenant_id_contract_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "year_id"],
            ["core.care_years.tenant_id", "core.care_years.id"],
            name=op.f("fk_tickets_tenant_id_year_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_tickets_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tickets")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_tickets_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_tickets_tenant_id_number")),
        schema="core",
    )
    op.create_index(
        "ix_tickets_year",
        "tickets",
        ["tenant_id", "year_id"],
        unique=False,
        schema="core",
        postgresql_where=sa.text("hours > 0"),
    )
    op.create_table(
        "ticket_entries",
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("by_ref", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint(
            "kind IN ('message', 'note', 'checked', 'solved', 'moved', 'reopened')",
            name=op.f("ck_ticket_entries_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "ticket_id"],
            ["core.tickets.tenant_id", "core.tickets.id"],
            name=op.f("fk_ticket_entries_tenant_id_ticket_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_ticket_entries_tenant_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticket_entries")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_ticket_entries_tenant_id_id")),
        schema="core",
    )
    op.create_index(
        "ix_ticket_entries_ticket",
        "ticket_entries",
        ["tenant_id", "ticket_id", "at"],
        unique=False,
        schema="core",
    )
    op.add_column(
        "quotations",
        sa.Column("amc_hours", sa.Integer(), server_default="0", nullable=False),
        schema="core",
    )
    op.create_check_constraint(
        op.f("ck_quotations_amc_hours"), "quotations", "amc_hours BETWEEN 0 AND 2000", schema="core"
    )
    for table in ("care_contracts", "care_years", "tickets", "ticket_entries"):
        protect(f"core.{table}", app="SELECT, INSERT", worker="SELECT")
    for table, later in LATER.items():
        op.execute(f"GRANT UPDATE ({later}, updated_at, row_version) ON core.{table} TO swift_app")
    op.execute(
        "GRANT UPDATE (reminded_days, updated_at, row_version) ON core.care_contracts"
        " TO swift_worker"
    )
    for table, body in GUARDS.items():
        op.execute(
            f"CREATE FUNCTION core.guard_{table}() RETURNS trigger LANGUAGE plpgsql AS $$"
            f" BEGIN {body} RETURN NULL; END $$"
        )
        op.execute(
            f"CREATE TRIGGER guard AFTER INSERT OR UPDATE ON core.{table}"
            f" FOR EACH ROW EXECUTE FUNCTION core.guard_{table}()"
        )


def downgrade() -> None:
    op.drop_column("quotations", "amc_hours", schema="core")
    op.drop_index("ix_ticket_entries_ticket", table_name="ticket_entries", schema="core")
    op.drop_table("ticket_entries", schema="core")
    op.drop_index(
        "ix_tickets_year",
        table_name="tickets",
        schema="core",
        postgresql_where=sa.text("hours > 0"),
    )
    op.drop_table("tickets", schema="core")
    op.drop_table("care_years", schema="core")
    op.drop_table("care_contracts", schema="core")
    for table in GUARDS:
        op.execute(f"DROP FUNCTION core.guard_{table}()")
