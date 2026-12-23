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
