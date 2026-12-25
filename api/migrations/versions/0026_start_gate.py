"""start gate

Revision ID: 0026
Revises: 0025
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

GUARD = """
CREATE FUNCTION core.guard_projects_start() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' AND NOT NEW.gated OR TG_OP = 'UPDATE' AND NEW.gated <> OLD.gated THEN
    RAISE EXCEPTION 'a new project always has the start gate' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.order_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM core.purchase_orders o
    WHERE o.tenant_id = NEW.tenant_id AND o.id = NEW.order_id AND o.state = 'verified') THEN
    RAISE EXCEPTION 'this order is not checked' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.waived_at IS NOT NULL
    AND (NEW.waived_at, NEW.waived_by_ref, NEW.waived_reason)
      IS DISTINCT FROM (OLD.waived_at, OLD.waived_by_ref, OLD.waived_reason) THEN
    RAISE EXCEPTION 'an exception to the start gate stays' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    # Projects that are there already are not stopped. Every later one has the gate.
    op.add_column(
        "projects",
        sa.Column("gated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        schema="core",
    )
    op.alter_column("projects", "gated", server_default=sa.text("true"), schema="core")
    op.add_column("projects", sa.Column("order_id", sa.Uuid(), nullable=True), schema="core")
    op.add_column(
        "projects", sa.Column("waived_by_ref", sa.String(length=36), nullable=True), schema="core"
    )
    op.add_column(
        "projects", sa.Column("waived_at", sa.DateTime(timezone=True), nullable=True), schema="core"
    )
    op.add_column(
        "projects",
        sa.Column("waived_reason", sa.String(length=2000), server_default="", nullable=False),
        schema="core",
    )
    op.create_foreign_key(
        op.f("fk_projects_tenant_id_order_id"),
        "projects",
        "purchase_orders",
        ["tenant_id", "order_id"],
        ["tenant_id", "id"],
        source_schema="core",
        referent_schema="core",
    )
    op.create_check_constraint(
        op.f("ck_projects_waived"), "projects",
        "(waived_at IS NULL) = (waived_by_ref IS NULL)"
        " AND (waived_at IS NULL) = (waived_reason = '')",
        schema="core",
    )  # fmt: skip
    op.execute(GUARD)
    op.execute(
        "CREATE TRIGGER guard_start AFTER INSERT OR UPDATE ON core.projects"
        " FOR EACH ROW EXECUTE FUNCTION core.guard_projects_start()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER guard_start ON core.projects")
    op.execute("DROP FUNCTION core.guard_projects_start()")
    op.drop_constraint(op.f("ck_projects_waived"), "projects", schema="core", type_="check")
    op.drop_constraint(
        op.f("fk_projects_tenant_id_order_id"), "projects", schema="core", type_="foreignkey"
    )
    op.drop_column("projects", "waived_reason", schema="core")
    op.drop_column("projects", "waived_at", schema="core")
    op.drop_column("projects", "waived_by_ref", schema="core")
    op.drop_column("projects", "order_id", schema="core")
    op.drop_column("projects", "gated", schema="core")
