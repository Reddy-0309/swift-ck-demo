"""portfolio

Revision ID: 0021
Revises: 0020
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from migrations.rls import protect

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


READS = {
    "users": "tenant_id, id, status, is_minor",
    "guide_versions": "tenant_id, id, state",
    "translations": "tenant_id, state",
    "course_versions": "tenant_id, state",
    "enrolments": "tenant_id, user_id, due_on, completed_at, removed_at, replaced_at",
    "projects": "tenant_id, id, state, timezone, retainer_hours",
    "deliverables": "tenant_id, project_id, due_at, finished_at",
    "change_requests": "tenant_id, project_id, state, billing, hours, decided_at",
    "grievances": "tenant_id, resolved_at, acknowledge_missed_at, resolve_missed_at",
    "privacy_requests": "tenant_id, state, answer_by",
    "usage_days": "tenant_id, day, meter, amount",
    "usage_limits": "tenant_id, meter, included, row_version",
}

VIEWS = {
    # One row for each client. Training figures need five people, and leave out minors.
    "clients": """
        SELECT o.id AS tenant_id, o.name, o.active, o.synthetic,
          (SELECT count(*) FROM core.guide_versions v
            WHERE v.tenant_id = o.id AND v.state = 'published') AS guides_live,
          (SELECT count(*) FROM core.course_versions v
            WHERE v.tenant_id = o.id AND v.state = 'published') AS courses_live,
          (SELECT count(*) FROM core.guide_versions v
            WHERE v.tenant_id = o.id AND v.state = 'in_review')
          + (SELECT count(*) FROM core.translations t
              WHERE t.tenant_id = o.id AND t.state IN ('bilingual_review', 'hazard_check'))
            AS reviews_waiting,
          CASE WHEN l.people >= 5 THEN round(100.0 * l.finished / l.all_of_them)::int END
            AS finished_percent,
          CASE WHEN l.people >= 5 THEN round(100.0 * l.overdue / l.all_of_them)::int END
            AS overdue_percent,
          (SELECT count(*) FROM core.projects p
            WHERE p.tenant_id = o.id AND p.state = 'active') AS projects_active,
          (SELECT count(*) FROM core.deliverables d
            JOIN core.projects p ON p.tenant_id = d.tenant_id AND p.id = d.project_id
            WHERE d.tenant_id = o.id AND p.state = 'active'
              AND d.finished_at IS NULL AND d.due_at < now()) AS deliverables_late,
          (SELECT count(*) FROM core.grievances g
            WHERE g.tenant_id = o.id AND g.resolved_at IS NULL) AS complaints_open,
          (SELECT count(*) FROM core.grievances g
            WHERE g.tenant_id = o.id AND g.resolved_at IS NULL
              AND (g.acknowledge_missed_at IS NOT NULL OR g.resolve_missed_at IS NOT NULL))
            AS complaints_late,
          (SELECT count(*) FROM core.privacy_requests r
            WHERE r.tenant_id = o.id AND r.state IN ('open', 'approved')) AS privacy_open,
          (SELECT count(*) FROM core.privacy_requests r
            WHERE r.tenant_id = o.id AND r.state IN ('open', 'approved')
              AND r.answer_by < (now() AT TIME ZONE 'UTC')::date) AS privacy_late
        FROM core.organisations o
        CROSS JOIN LATERAL (
          SELECT count(DISTINCT e.user_id) AS people, count(*) AS all_of_them,
            count(e.completed_at) AS finished,
            count(*) FILTER (WHERE e.completed_at IS NULL
              AND e.due_on < (now() AT TIME ZONE o.timezone)::date) AS overdue
          FROM core.enrolments e
          JOIN core.users u ON u.tenant_id = e.tenant_id AND u.id = e.user_id
          WHERE e.tenant_id = o.id AND e.removed_at IS NULL AND e.replaced_at IS NULL
            AND u.status = 'active' AND NOT u.is_minor
        ) l
        WHERE o.kind = 'client'
    """,
    # Metered days are in UTC. Hours belong to the month in which the client agreed, by the
    # project's own clock.
    "usage_months": """
        SELECT tenant_id, date_trunc('month', day)::date AS month, meter::text AS meter,
          CASE WHEN meter IN ('seats', 'storage_gb', 'languages') THEN max(amount)
            ELSE sum(amount) END AS amount
        FROM core.usage_days GROUP BY 1, 2, 3
        UNION ALL
        SELECT c.tenant_id, date_trunc('month', c.decided_at AT TIME ZONE p.timezone)::date,
          c.billing || '_hours', sum(c.hours)::double precision
        FROM core.change_requests c
        JOIN core.projects p ON p.tenant_id = c.tenant_id AND p.id = c.project_id
        WHERE c.billing IN ('retainer', 'billable') AND c.state IN ('approved', 'started', 'done')
        GROUP BY 1, 2, 3
    """,
    "included": """
        SELECT tenant_id, meter::text AS meter, included, row_version FROM core.usage_limits
        UNION ALL
        SELECT tenant_id, 'retainer_hours', sum(retainer_hours)::double precision, 0
        FROM core.projects WHERE state = 'active' AND retainer_hours > 0 GROUP BY 1
    """,
}


def upgrade() -> None:
    op.create_table(
        "usage_alerts",
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("meter", sa.String(length=32), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.CheckConstraint("level IN (80, 100)", name=op.f("ck_usage_alerts_level")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_usage_alerts_tenant_id")
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "month", "meter", "level", name=op.f("pk_usage_alerts")
        ),
        schema="core",
    )
    op.create_table(
        "usage_limits",
        sa.Column("meter", sa.String(length=32), nullable=False),
        sa.Column("included", sa.Double(), nullable=False),
        sa.Column("tenant_id", sa.String(length=63), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "meter IN ('seats', 'storage_gb', 'languages', 'video_minutes', 'ai_credits')",
            name=op.f("ck_usage_limits_meter"),
        ),
        sa.CheckConstraint(
            "included > 0 AND included < 1e9", name=op.f("ck_usage_limits_included")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["core.organisations.id"], name=op.f("fk_usage_limits_tenant_id")
        ),
        sa.PrimaryKeyConstraint("tenant_id", "meter", name=op.f("pk_usage_limits")),
        schema="core",
    )

    protect("core.usage_limits", app="SELECT, INSERT, UPDATE, DELETE", worker="SELECT")
    protect("core.usage_alerts", app="SELECT", worker="SELECT, INSERT")
    op.execute("GRANT INSERT, UPDATE ON core.usage_days TO swift_worker")

    # The console's user reads these views only. They belong to swift_definer, which may read the
    # columns listed here and no others: there is no name, address or text among them.
    for table, columns in READS.items():
        op.execute(f"GRANT SELECT ({columns}) ON core.{table} TO swift_definer")
        op.execute(
            f"CREATE POLICY definer_read ON core.{table} FOR SELECT TO swift_definer USING (true)"
        )
    op.execute("CREATE SCHEMA portfolio")
    op.execute("GRANT USAGE, CREATE ON SCHEMA portfolio TO swift_definer")
    op.execute("GRANT USAGE ON SCHEMA portfolio TO swift_portfolio")
    for name, query in VIEWS.items():
        op.execute(f"CREATE VIEW portfolio.{name} AS {query}")
        op.execute(f"ALTER VIEW portfolio.{name} OWNER TO swift_definer")
        op.execute(f"GRANT SELECT ON portfolio.{name} TO swift_portfolio")
    op.execute("REVOKE CREATE ON SCHEMA portfolio FROM swift_definer")


def downgrade() -> None:
    op.execute("REVOKE INSERT, UPDATE ON core.usage_days FROM swift_worker")
    op.execute("DROP SCHEMA portfolio CASCADE")
    for table, columns in READS.items():
        op.execute(f"DROP POLICY definer_read ON core.{table}")
        op.execute(f"REVOKE SELECT ({columns}) ON core.{table} FROM swift_definer")
    op.drop_table("usage_limits", schema="core")
    op.drop_table("usage_alerts", schema="core")
