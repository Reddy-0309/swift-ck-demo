from __future__ import annotations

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
