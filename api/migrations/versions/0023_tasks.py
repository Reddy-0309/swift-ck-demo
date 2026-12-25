"""tasks: reviewer, priority, state, progress, hours and alerts

Revision ID: 0023
Revises: 0022
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

# The rows that exist have no reviewer, so they meet every rule as they are.
COLUMNS = (
    sa.Column("reviewer_ref", sa.String(length=36), nullable=True),
    sa.Column("priority", sa.String(length=8), server_default="normal", nullable=False),
    sa.Column("state", sa.String(length=8), server_default="todo", nullable=False),
    sa.Column("progress", sa.Integer(), server_default="0", nullable=False),
    sa.Column("hours", sa.Numeric(precision=6, scale=2, asdecimal=False), nullable=True),
    sa.Column("starts_on", sa.Date(), nullable=True),
    sa.Column("alerted", sa.Integer(), server_default="0", nullable=False),
)
RULES = {
    "state": "state IN ('todo', 'doing', 'held', 'review', 'rework')",
    "priority": "priority IN ('low', 'normal', 'high', 'urgent')",
    "hours": "hours BETWEEN 0 AND 1000",
    "progress": "progress BETWEEN 0 AND 100",
    "dates": "starts_on <= due_on",
    "second_person": (
        "reviewer_ref IS NULL OR (owner_ref IS NOT NULL AND owner_ref <> reviewer_ref)"
    ),
    "reviewer_approved": (
        "done_by_ref IS NULL OR reviewer_ref IS NULL OR done_by_ref = reviewer_ref"
    ),
    "has_reviewer": "state NOT IN ('review', 'rework') OR reviewer_ref IS NOT NULL",
}


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column("project_tasks", column.copy(), schema="core")
    for name, rule in RULES.items():
        op.create_check_constraint(
            op.f(f"ck_project_tasks_{name}"), "project_tasks", rule, schema="core"
        )
    op.execute(
        "GRANT UPDATE (alerted, updated_at, row_version) ON core.project_tasks TO swift_worker"
    )


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (alerted, updated_at, row_version) ON core.project_tasks FROM swift_worker"
    )
    for name in RULES:
        op.drop_constraint(
            op.f(f"ck_project_tasks_{name}"), "project_tasks", schema="core", type_="check"
        )
    for column in COLUMNS:
        op.drop_column("project_tasks", column.name, schema="core")
