"""Invariants 1 to 7: one tenant can never read, change or point at another's rows."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core import audit
from app.core.db import app_engine, new_session, session_scope, tenant_scope, worker_engine
from app.models import RLS_EXEMPT_TABLES, Base
from tests.conftest import DB, SUPER, make_org, make_user, url

pytestmark = pytest.mark.rls
RUNTIME = ("swift_app", "swift_worker", "swift_content", "swift_portfolio", "swift_definer")
#: One valid row for every tenant table. A new table must be added here to pass.
ROWS: dict[str, str] = {
    "users": "(id, tenant_id, actor_ref, login_id, display_name, roles, status, is_minor, language,"
    " row_version) VALUES (gen_random_uuid(), :t, gen_random_uuid(), gen_random_uuid()::text, 'n',"
    " '{worker}', 'invited', false, 'en', 1)",
    "user_languages": "(tenant_id, user_id, language) VALUES (:t, :u, 'kn')",
    "user_sessions": "(id, tenant_id, user_id, refresh_hash, rotated_at, created_at, last_seen_at,"
    " expires_at, authenticated_at, mfa, user_agent) VALUES (gen_random_uuid(), :t, :u, 'h', now(),"
    " now(), now(), now(), now(), false, '')",
    "one_time_codes": "(id, tenant_id, user_id, purpose, code_hash, created_at, expires_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'reset', 'h', now(), now())",
    "totp_devices": "(tenant_id, user_id, sealed_secret, last_step) VALUES (:t, :u, 's', 0)",
    "recovery_codes": "(id, tenant_id, user_id, code_hash) VALUES (gen_random_uuid(), :t, :u, 'h')",
    "audit_heads": "(tenant_id, seq, entry_hash) VALUES (:t, 0, 'h')",
    "audit_entries": "(tenant_id, seq, at, action, entity_type, entity_id, details, prev_hash,"
    " entry_hash) VALUES (:t, 1, now(), 'a', 'e', 'i', '{}', 'p', 'h')",
    "counters": "(tenant_id, name, value) VALUES (:t, 'c', 1)",
    "uploads": "(id, tenant_id, created_by, created_by_ref, kind, filename, size, sha256, status,"
    " multipart_id, quarantine_key, created_at) VALUES (gen_random_uuid(), :t, :u, 'r', 'image',"
    " 'f', 1, 'h', 'pending', 'm', 'k', now())",
    "mail_messages": "(id, tenant_id, template, status, created_at) VALUES (gen_random_uuid(), :t,"
    " 'invite', 'queued', now())",
}
#: Tested on their own below, because their rows have special rules.
SPECIAL = {"organisations", "staff_assignments"}


@pytest.fixture
def two() -> tuple[str, str, uuid.UUID, uuid.UUID]:
    a, b = make_org(), make_org()
    return a, b, make_user(a).id, make_user(b).id


def test_the_catalogue_has_no_unprotected_table() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        tables = c.execute(
            "SELECT n.nspname || '.' || c.relname, c.relrowsecurity, c.relforcerowsecurity, c.oid "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'p') "
            "AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchall()
        assert len(tables) > 10
        for name, enabled, forced, oid in tables:
            if name in RLS_EXEMPT_TABLES:
                continue
            assert enabled and forced, f"{name} must ENABLE and FORCE row-level security"
            column = "id" if name == "core.organisations" else "tenant_id"
            policies = c.execute(
                "SELECT polname, pg_get_expr(polqual, polrelid), "
                "pg_get_expr(polwithcheck, polrelid), polroles::regrole[]::text, polcmd "
                "FROM pg_policy WHERE polrelid = %s",
                (oid,),
            ).fetchall()
            ordinary = [p for p in policies if p[3] != "{swift_definer}"]
            assert len(ordinary) == 1, f"{name} needs exactly one tenant policy"
            _, using, check, _, command = ordinary[0]
            assert command == b"*" or command == "*"
            for expression in (using, check):
                assert expression and column in expression and "app.current_tenant" in expression
            for p in policies:
                if p not in ordinary:
                    assert p[4] in (b"r", "r"), f"{name}: the definer role may only read"
            nullable = c.execute(
                "SELECT attnotnull FROM pg_attribute WHERE attrelid = %s AND attname = %s",
                (oid, column),
            ).fetchone()
            assert nullable == (True,), f"{name}.{column} must be NOT NULL"


def test_every_model_table_has_a_leak_test() -> None:
    tables = {t.name for t in Base.metadata.tables.values()}
    exempt = {n.split(".")[1] for n in RLS_EXEMPT_TABLES}
    assert tables - exempt == set(ROWS) | SPECIAL


def test_runtime_roles_are_weak() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        for role in RUNTIME:
            flags = c.execute(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles "
                "WHERE rolname = %s",
                (role,),
            ).fetchone()
            assert flags == (False, False, False, False), role
            owned = c.execute(
                "SELECT count(*) FROM pg_class WHERE relkind IN ('r','p') "
                "AND relowner = %s::regrole",
                (role,),
            ).fetchone()
            assert owned == (0,), f"{role} must not own tables"


def test_foreign_keys_between_tenant_tables_include_the_tenant() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        keys = c.execute(
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE contype = 'f' AND connamespace = 'core'::regnamespace"
        ).fetchall()
    assert keys
    for table, definition in keys:
        if "organisations(id)" in definition:  # there the id is the tenant
            assert definition.startswith("FOREIGN KEY (tenant_id) "), (table, definition)
        else:
            assert definition.startswith("FOREIGN KEY (tenant_id, "), (table, definition)


@pytest.mark.parametrize("table", ROWS)
def test_rows_are_invisible_and_untouchable(
    table: str, two: tuple[str, str, uuid.UUID, uuid.UUID]
) -> None:
    a, b, _, user_b = two
    insert = text(f"INSERT INTO core.{table} {ROWS[table]}")
    with session_scope(b) as db:
        db.execute(insert, {"t": b, "u": user_b})
    count = text(f"SELECT count(*) FROM core.{table} WHERE tenant_id = :t")
    with session_scope(b) as db:
        before = db.scalar(count, {"t": b})
        assert before

    with session_scope(a) as db:
        assert db.scalar(count, {"t": b}) == 0
    with session_scope("") as db:
        assert db.scalar(text(f"SELECT count(*) FROM core.{table}")) == 0
    with pytest.raises(DBAPIError, match="row-level security"), session_scope(a) as db:
        db.execute(insert, {"t": b, "u": user_b})

    # As the owner, which holds every privilege: forced policies still hide the rows.
    with psycopg.connect(url("swift_owner")) as c:
        c.execute("SELECT set_config('app.current_tenant', %s, true)", (a,))
        assert c.execute(f"DELETE FROM core.{table} WHERE tenant_id = %s", (b,)).rowcount == 0
        changed = c.execute(f"UPDATE core.{table} SET tenant_id = %s WHERE tenant_id = %s", (a, b))
        assert changed.rowcount == 0
    with session_scope(b) as db:
        assert db.scalar(count, {"t": b}) == before


@pytest.mark.parametrize("table", [t for t, sql in ROWS.items() if ":u" in sql])
def test_a_row_cannot_point_at_another_tenants_user(
    table: str, two: tuple[str, str, uuid.UUID, uuid.UUID]
) -> None:
    a, _, _, user_b = two
    with pytest.raises(IntegrityError, match="foreign key"), session_scope(a) as db:
        db.execute(text(f"INSERT INTO core.{table} {ROWS[table]}"), {"t": a, "u": user_b})


def test_a_row_cannot_move_to_another_tenant(two: tuple[str, str, uuid.UUID, uuid.UUID]) -> None:
    a, b, user_a, _ = two
    with pytest.raises(DBAPIError, match="row-level security"), session_scope(a) as db:
        db.execute(
            text("UPDATE core.users SET tenant_id = :b WHERE id = :u"), {"b": b, "u": user_a}
        )


def test_organisations(two: tuple[str, str, uuid.UUID, uuid.UUID]) -> None:
    a, b, *_ = two
    with session_scope(a) as db:
        assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
        done = db.execute(text("UPDATE core.organisations SET name = 'x' WHERE id = :b"), {"b": b})
        assert done.rowcount == 0  # type: ignore[attr-defined]


def test_staff_assignments_stay_in_the_swift_tenant(
    two: tuple[str, str, uuid.UUID, uuid.UUID],
) -> None:
    a, b, user_a, _ = two
    with pytest.raises(IntegrityError, match="swift_only"), session_scope(a) as db:
        db.execute(
            text("INSERT INTO core.staff_assignments VALUES (:u, :b, now(), :a)"),
            {"u": user_a, "b": b, "a": a},
        )


def test_the_tenant_is_cleared_on_pooled_connections() -> None:
    a = make_org()
    engine = app_engine()
    engine.dispose()
    setting = text("SELECT current_setting('app.current_tenant', true)")
    with session_scope(a) as db:
        assert db.scalar(setting) == a
    with engine.connect() as c:
        assert not c.scalar(setting)
    with pytest.raises(RuntimeError), session_scope(a):
        raise RuntimeError
    with engine.connect() as c:
        assert not c.scalar(setting)
        assert c.scalar(text("SELECT count(*) FROM core.users")) == 0


def test_the_tenant_returns_after_a_commit_or_rollback_inside_a_session() -> None:
    a = make_org()
    db = new_session(a)
    try:
        for end in (db.commit, db.rollback):
            assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
            end()
        assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
    finally:
        db.close()


def test_tenant_scope_restores_the_first_tenant() -> None:
    a, b = make_org(), make_org()
    ids = text("SELECT id FROM core.organisations")
    with session_scope(a) as db:
        with tenant_scope(db, b):
            assert db.scalars(ids).all() == [b]
        assert db.scalars(ids).all() == [a]


@pytest.mark.parametrize("tenant", ["'; DROP TABLE core.users; --", "SWIFT", "a b", "x" * 80])
def test_an_impossible_tenant_sees_nothing(tenant: str) -> None:
    with session_scope(tenant) as db:
        assert db.scalar(text("SELECT count(*) FROM core.organisations")) == 0


@pytest.mark.parametrize("engine", [app_engine, worker_engine])
def test_runtime_roles_cannot_change_the_audit_trail(engine) -> None:  # type: ignore[no-untyped-def]
    a = make_org()
    with session_scope(a, engine()) as db:
        audit.record(
            db, "org.updated", entity_type="organisation", entity_id=a, actor_ref=None, fields=["x"]
        )
    for statement in (
        "UPDATE core.audit_entries SET action = 'x'",
        "DELETE FROM core.audit_entries",
        "TRUNCATE core.audit_entries",
        "ALTER TABLE core.audit_entries DISABLE ROW LEVEL SECURITY",
    ):
        with (
            pytest.raises(DBAPIError, match=r"permission denied|must be owner"),
            session_scope(a, engine()) as db,
        ):
            db.execute(text(statement))


def test_definer_functions_are_not_open_to_everyone() -> None:
    with pytest.raises(DBAPIError, match="permission denied"), session_scope("") as db:
        db.scalars(text("SELECT core.tenant_ids()")).all()
    with (
        pytest.raises(DBAPIError, match="permission denied"),
        session_scope("", worker_engine()) as db,
    ):
        db.execute(text("SELECT * FROM core.org_directory(NULL)")).all()
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        loose = c.execute(
            "SELECT proname FROM pg_proc WHERE prosecdef AND pronamespace = 'core'::regnamespace "
            "AND (proconfig IS NULL OR NOT proconfig::text LIKE '%%search_path=pg_catalog%%')"
        ).fetchall()
    assert not loose
