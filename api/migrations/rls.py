"""Row-level security for a new tenant table. Every migration that adds one calls ``protect``."""

from __future__ import annotations

from alembic import op

CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')"


def protect(table: str, *, app: str, worker: str, column: str = "tenant_id") -> None:
    """``app`` and ``worker`` are the privileges for each runtime role, e.g. "SELECT, INSERT"."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING ({column} = {CURRENT}) WITH CHECK ({column} = {CURRENT})"
    )
    op.execute(f"GRANT {app} ON {table} TO swift_app")
    op.execute(f"GRANT {worker} ON {table} TO swift_worker")
