from __future__ import annotations

import uuid

import psycopg

from tests.conftest import DB, SUPER, alembic, prepare_database


def test_up_down_up_and_models_agree() -> None:
    name = f"{DB}_migrations"
    prepare_database(name)
    alembic(name, "upgrade", "head")
    assert "No new upgrade operations" in alembic(name, "check")
    alembic(name, "downgrade", "procrastinate_0043")
    alembic(name, "upgrade", "head")
    with psycopg.connect(f"{SUPER}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def test_guides_come_and_go_beside_existing_data() -> None:
    """Upgrade a database that is already in use, then take the last step back."""
    name = f"{DB}_migrations_used"
    prepare_database(name)
    alembic(name, "upgrade", "0001")
    with psycopg.connect(f"{SUPER}/{name}") as c:
        c.execute(
            "INSERT INTO core.organisations (id, kind, name, region, timezone, default_language,"
            " active, brand_colour, mfa_roles, single_session, synthetic) VALUES ('acme',"
            " 'client', 'Acme', 'ap-south-1', 'UTC', 'en', true, '#000000', '{}', false, false)"
        )
    alembic(name, "upgrade", "head")
    alembic(name, "downgrade", "0001")
    with psycopg.connect(f"{SUPER}/{name}") as c:
        assert c.execute("SELECT id FROM core.organisations").fetchall() == [("acme",)]
        left = c.execute(
            "SELECT proname FROM pg_proc WHERE pronamespace = 'core'::regnamespace"
            " AND proname LIKE 'guard_%'"
        ).fetchall()
        assert not left
    alembic(name, "upgrade", "head")
    with psycopg.connect(f"{SUPER}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def test_the_privacy_step_keeps_people_and_what_they_agreed_to() -> None:
    name, person = f"{DB}_migrations_people", (
        "INSERT INTO core.users (id, tenant_id, actor_ref, login_id, display_name, password_hash,"
        " roles, status, language, is_minor, row_version, created_at, updated_at)"
        " VALUES (%s, 'acme', gen_random_uuid(), %s, %s, 'x', '{worker}', %s, 'en', %s, 1,"
        " '2020-01-01', '2021-02-03')"
    )  # fmt: skip
    on, gone, child = (uuid.uuid4() for _ in range(3))
    prepare_database(name)
    alembic(name, "upgrade", "0018")
    with psycopg.connect(f"{SUPER}/{name}") as c:
        c.execute(
            "INSERT INTO core.organisations (id, kind, name, region, timezone, default_language,"
            " active, brand_colour, mfa_roles, single_session, synthetic) VALUES ('acme',"
            " 'client', 'Acme', 'ap-south-1', 'UTC', 'en', true, '#000000', '{}', false, false)"
        )
        c.execute(person, (on, "on", "On", "active", False))
        c.execute(person, (gone, "gone", "Gone", "deactivated", False))
        c.execute(person, (child, "child", "Child", "invited", True))
        c.execute(
            "INSERT INTO core.leaderboard_members (tenant_id, user_id, joined_at)"
            " VALUES ('acme', %s, '2022-01-01')", (on,),
        )  # fmt: skip
    alembic(name, "upgrade", "head")
    with psycopg.connect(f"{SUPER}/{name}") as c:
        closed = c.execute("SELECT id, closed_at::date::text FROM core.users ORDER BY login_id")
        assert closed.fetchall() == [(child, None), (gone, "2021-02-03"), (on, None)]
        consents = c.execute("SELECT user_id, purpose, given_at::date::text FROM core.consents")
        assert consents.fetchall() == [(on, "leaderboard", "2022-01-01")]
        c.execute(
            "UPDATE core.users SET status = 'erased', login_id = 'erased-1', display_name = '',"
            " password_hash = NULL, roles = '{}' WHERE id = %s", (gone,),
        )  # fmt: skip
    alembic(name, "downgrade", "0018")
    with psycopg.connect(f"{SUPER}/{name}") as c:
        left = c.execute("SELECT id, status FROM core.users ORDER BY login_id").fetchall()
        assert left == [(child, "invited"), (gone, "deactivated"), (on, "active")]
    with psycopg.connect(f"{SUPER}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
