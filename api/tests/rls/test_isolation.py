"""Invariants 1 to 7: one tenant can never read, change or point at another's rows."""

from __future__ import annotations

import re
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
_VERSION = (
    "(id, tenant_id, guide_id, number, state, title, language, risk, audience, task_ids,"
    " situation_codes, equipment_models, asset_ids, zone_ids, workflow_states, screen_ids,"
    " editor_refs, minor, round, hazard_check_required, row_version)"
)
_VALUES = "'draft', 'x', 'en', 'LOW'" + ", '{}'" * 8 + ", '{r}', false, 0, false, 1"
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
    "sources": "(id, tenant_id, document_key, revision, title, language, filename, media_type,"
    " object_key, sha256, size, status, findings, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 1, 'x', 'en', 'f', 'm', 'k', gen_random_uuid()::text, 1, 'ready',"
    " '[]', 'r')",
    "source_pages": "(tenant_id, source_id, number, text, position, lines, ocr) VALUES"
    " (:t, :source, 1, 'x', 0, '[]', false)",
    "extraction_runs": "(id, tenant_id, source_id, requested_engine, status, warnings,"
    " created_by_ref, created_at) VALUES (gen_random_uuid(), :t, :source, 'rules', 'queued',"
    " '[]', 'r', now())",
    "guides": "(id, tenant_id, key, source_changed, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, false, 'r')",
    "guide_versions": f"{_VERSION} VALUES (gen_random_uuid(), :t, :guide3, 1, {_VALUES})",
    "guide_blocks": "(tenant_id, version_id, key, position, type, text, origin) VALUES"
    " (:t, :version, gen_random_uuid(), 0, 'step', 'x', 'written')",
    "translations": "(id, tenant_id, version_id, language, revision, state, title, origin,"
    " translator_refs, round, hazard_check_required, row_version) VALUES (gen_random_uuid(), :t,"
    " :version, 'hi', 1, 'draft', '', 'person', '{r}', 0, true, 1)",
    "translation_blocks": "(tenant_id, translation_id, block_key, text) VALUES (:t, :translation,"
    " gen_random_uuid(), 'x')",
    "approvals": "(id, tenant_id, version_id, round, kind, decision, language, content_hash,"
    " hazard_hash, actor_ref, at) VALUES (gen_random_uuid(), :t, :reviewed, 1, 'sme', 'approved',"
    " 'en', 'h', 'h', 'someone-else', now())",
    "guide_comments": "(id, tenant_id, version_id, language, body, actor_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, :version, 'en', 'x', 'r', now())",
    "rights_records": "(id, tenant_id, title, holder, licence, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, 'x', 'x', 'x', 'r', 1)",
    "slide_templates": "(id, tenant_id, name, object_key, sha256, created_by_ref, created_at)"
    " VALUES (gen_random_uuid(), :t, 'x', 'k', gen_random_uuid()::text, 'r', now())",
    "media_assets": "(id, tenant_id, guide_id, version_id, plays_with_id, text_hash, language,"
    " kind, title, state, rights_id, labels, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, :guide, :version, :version, 'h', 'en', 'slides', 'x', 'building',"
    " :rights, '[]', 'r', 1)",
    "guide_dependents": "(id, tenant_id, guide_id, version_id, kind, ref, name, state, created_at)"
    " VALUES (gen_random_uuid(), :t, :guide, :version, 'course', 'x', 'x', 'active', now())",
    "search_texts": "(tenant_id, text_id, version_id, language, index_version, length)"
    " VALUES (:t, :version, :version, 'en', 1, 1)",
    "search_terms": "(tenant_id, text_id, term, sound, weight) VALUES (:t, :indexed, 'x', 'x', 1)",
    "knowledge_events": "(id, tenant_id, schema_version, event_name, actor, at, channel, context)"
    " VALUES (gen_random_uuid(), :t, '1.0', 'knowledge.viewed', 'a', now(), 'app', '{}')",
    "knowledge_needs": "(id, tenant_id, at, language, channel, reason, context)"
    " VALUES (gen_random_uuid(), :t, now(), 'en', 'app', 'NO_APPROVED_MATCH', '{}')",
    "host_apps": "(id, tenant_id, name, status, work_roles, created_by_ref, created_at,"
    " row_version) VALUES (gen_random_uuid(), :t, gen_random_uuid()::text, 'active', '{}', 'a',"
    " now(), 1)",
    "host_keys": "(id, tenant_id, host_app_id, key_hash, sealed_secret, created_at)"
    " VALUES (gen_random_uuid(), :t, :host, 'h', 's', now())",
    "host_claims": "(tenant_id, host_app_id, jti, expires_at) VALUES (:t, :host, 'j', now())",
    "packages": "(id, tenant_id, name, languages, key_id, object_key, sha256, size, issued_at,"
    " expires_at, created_by_ref) VALUES (gen_random_uuid(), :t, 'p', '{en}', 'k', 'o', 'h', 1,"
    " now(), now() + interval '1 day', 'a')",
    "package_items": "(tenant_id, package_id, version_id, text_id, language)"
    " VALUES (:t, :package, :version, :version, 'en')",
    "host_deployments": "(tenant_id, host_app_id, package_id, host_version, reported_at)"
    " VALUES (:t, :host, :package, '1', now())",
}
#: Rows that other rows point at: parameter name to table and how to make one.
PARENTS: dict[str, tuple[str, str]] = {
    "source": ("sources", ROWS["sources"]),
    "guide": ("guides", ROWS["guides"]),
    "guide2": ("guides", ROWS["guides"]),
    "guide3": ("guides", ROWS["guides"]),
    "version": ("guide_versions", ROWS["guide_versions"].replace(":guide3", ":guide")),
    "reviewed": ("guide_versions", ROWS["guide_versions"].replace(":guide3", ":guide2")),
    "translation": ("translations", ROWS["translations"].replace("'hi'", "'kn'")),
    "rights": ("rights_records", ROWS["rights_records"]),
    "host": ("host_apps", ROWS["host_apps"]),
    "package": ("packages", ROWS["packages"]),
}


def parents(tenant: str) -> dict[str, object]:
    ids: dict[str, object] = {"t": tenant, "u": make_user(tenant).id}
    with session_scope(tenant) as db:
        for name, (table, sql) in PARENTS.items():
            ids[name] = uuid.uuid4()
            own = f"INSERT INTO core.{table} {sql}".replace("gen_random_uuid()", ":own", 1)
            db.execute(text(own), {**ids, "own": ids[name]})
        # Shares its id with the translation it belongs to, as every indexed text does.
        ids["indexed"] = ids["translation"]
        db.execute(
            text(
                "INSERT INTO core.search_texts (tenant_id, text_id, version_id, translation_id,"
                " language, index_version, length)"
                " VALUES (:t, :translation, :version, :translation, 'kn', 1, 1)"
            ),
            ids,
        )
        db.execute(
            text(
                "UPDATE core.guide_versions SET state = 'in_review', round = 1,"
                " content_hash = 'h', hazard_hash = 'h' WHERE id = :reviewed"
            ),
            ids,
        )
    return ids


#: Tested on their own below, because their rows have special rules.
SPECIAL = {"organisations", "staff_assignments"}


@pytest.fixture
def two() -> tuple[str, str, uuid.UUID, uuid.UUID]:
    a, b = make_org(), make_org()
    return a, b, make_user(a).id, make_user(b).id


@pytest.fixture
def families() -> tuple[dict[str, object], dict[str, object]]:
    return parents(make_org()), parents(make_org())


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
    table: str, families: tuple[dict[str, object], dict[str, object]]
) -> None:
    ours, theirs = families
    a, b = ours["t"], theirs["t"]
    assert isinstance(a, str) and isinstance(b, str)
    insert = text(f"INSERT INTO core.{table} {ROWS[table]}")
    with session_scope(b) as db:
        db.execute(insert, theirs)
    count = text(f"SELECT count(*) FROM core.{table} WHERE tenant_id = :t")
    with session_scope(b) as db:
        before = db.scalar(count, {"t": b})
        assert before

    with session_scope(a) as db:
        assert db.scalar(count, {"t": b}) == 0
    with session_scope("") as db:
        assert db.scalar(text(f"SELECT count(*) FROM core.{table}")) == 0
    with pytest.raises(DBAPIError, match="row-level security"), session_scope(a) as db:
        db.execute(insert, theirs)

    # As the owner, which holds every privilege: forced policies still hide the rows.
    with psycopg.connect(url("swift_owner")) as c:
        c.execute("SELECT set_config('app.current_tenant', %s, true)", (a,))
        assert c.execute(f"DELETE FROM core.{table} WHERE tenant_id = %s", (b,)).rowcount == 0
        changed = c.execute(f"UPDATE core.{table} SET tenant_id = %s WHERE tenant_id = %s", (a, b))
        assert changed.rowcount == 0
    with session_scope(b) as db:
        assert db.scalar(count, {"t": b}) == before


POINTERS = [
    (table, name)
    for table, sql in ROWS.items()
    for name in ("u", "indexed", *PARENTS)
    if re.search(rf":{name}\b", sql)
]


@pytest.mark.parametrize(("table", "name"), POINTERS)
def test_a_row_cannot_point_at_another_tenants_row(
    table: str, name: str, families: tuple[dict[str, object], dict[str, object]]
) -> None:
    ours, theirs = families
    with pytest.raises(IntegrityError, match="foreign key"), session_scope(str(ours["t"])) as db:
        db.execute(text(f"INSERT INTO core.{table} {ROWS[table]}"), {**ours, name: theirs[name]})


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
