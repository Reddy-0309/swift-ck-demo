"""lost_refresh

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A constant default, so PostgreSQL does not rewrite the table. Open sessions keep the old rule
    # until their next refresh.
    op.add_column(
        "user_sessions",
        sa.Column("delivered", sa.Boolean(), server_default="true", nullable=False),
        schema="core",
    )


def downgrade() -> None:
    op.drop_column("user_sessions", "delivered", schema="core")
