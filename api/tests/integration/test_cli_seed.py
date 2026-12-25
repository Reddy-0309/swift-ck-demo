from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import text

from app import cli
from app.core.config import get_settings
from app.core.db import session_scope
from app.seed import demo
from app.services.impact import periods, reports
from tests.conftest import DB, ROOT, SUPER, Made, alembic, make_org, prepare_database, url
from tests.team import run_jobs


def test_create_tenant_and_admin_then_sign_in(client, capsys) -> None:
    org = make_org()[:-1] + "yy"
    assert cli.main(["create-tenant", org, "From the CLI"]) == 0
    assert cli.main(["create-tenant", org, "Again"]) == 1
    assert cli.main(["create-admin", org, "boss", "The Boss"]) == 0
    code = capsys.readouterr().out.split("shown once): ")[1].strip()
    body = {"org": org, "login": "boss", "code": code, "password": "a-very-good-password"}
    assert client()("POST", "/api/auth/activate", json=body).status_code == 204
    assert cli.main(["audit-verify", "--org", org]) == 0
    assert "ok" in capsys.readouterr().out


def test_generated_secrets_are_accepted(capsys, monkeypatch) -> None:
    assert cli.main(["gen-secrets"]) == 0
    lines = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert len(lines) == 4
    for name, value in lines.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        assert cli.main(["check-config"]) == 0
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_seed_twice_changes_nothing_the_second_time(client) -> None:
    first = demo.run("demo-password-for-tests")
    assert first.created == len(demo.SWIFT_STAFF) + len(demo.ORGS) * len(demo.CLIENT_STAFF)
    count = text("SELECT count(*) FROM core.users")

    def totals() -> list[object]:
        out = []
        for org in ("swift", *demo.ORGS):
            with session_scope(org) as db:
                out.append(db.scalar(count))
        return out

    assert first.guides > 0
    before = totals()
    second = demo.run("a-different-password")
    assert (second.created, second.guides, second.password, second.totp_secrets) == (0, 0, None, {})
    assert totals() == before
    assert (first.courses, second.courses) == (3, 0)
    assert (first.projects, second.projects) == (1, 0)
    for org in ("logistics", "retail"):
        with session_scope(org) as db:
            live = text("SELECT count(*) FROM core.scenario_versions WHERE state = 'published'")
            assert db.scalar(live) == 1
    with session_scope("logistics") as db:  # the reports have a past to show
        course = db.scalar(text("SELECT id FROM core.courses WHERE code = 'DL-DAMAGE'"))
        now, *earlier = [reports.course(db, course, q) for q in periods.offered(db)[:3]]
        assert sum(r.completed or 0 for r in (now, *earlier)) >= 20
        assert any(r.gain.people for r in (now, *earlier))
    assert demo.finish(wait_seconds=0) is False  # nothing is ready before the worker ran
    run_jobs("logistics")
    assert demo.finish(wait_seconds=0) is demo.finish(wait_seconds=0) is True

    c = client()
    admin = Made(None, "swift", "admin", first.totp_secrets["admin"])  # type: ignore[arg-type]
    c.sign_in(admin, "demo-password-for-tests")
    assert {o["id"] for o in c("GET", "/api/orgs").json() if o["assigned"]} == set(demo.ORGS)


def test_a_demo_from_before_phase_7_gets_the_new_parts() -> None:
    """The public demo was filled when a project had no tasks, tests or messages of the seed."""
    name = f"{DB}_old_demo"
    prepare_database(name)
    alembic(name, "upgrade", "head")
    script = """
from app.seed import demo, studio
new = {part: getattr(studio, part) for part in ("_tasks", "_application", "_together")}
for part in new:
    setattr(studio, part, lambda *_: None)
counts = [demo.run("demo-password-for-tests").projects]
for part, load in new.items():
    setattr(studio, part, load)
counts += [demo.run("demo-password-for-tests").projects for _ in range(2)]
assert counts == [1, 1, 0], counts
"""
    roles = {"": "swift_app", "WORKER_": "swift_worker", "PORTFOLIO_": "swift_portfolio"}
    env = {f"SCK_{part}DATABASE_URL": url(role, name) for part, role in roles.items()}
    run = [sys.executable, "-c", script]
    done = subprocess.run(
        run, cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    with psycopg.connect(f"{SUPER}/{name}") as c:
        for table in ("project_messages", "task_links", "time_entries", "lessons", "test_runs"):
            assert c.execute(f"SELECT count(*) FROM core.{table}").fetchall() != [(0,)], table
    with psycopg.connect(f"{SUPER}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def test_seed_refuses_in_production(monkeypatch, capsys) -> None:
    production = get_settings().model_copy(update={"environment": "production"})
    monkeypatch.setattr(demo, "get_settings", lambda: production)
    monkeypatch.setattr(cli, "get_settings", lambda: production)
    with pytest.raises(RuntimeError, match="production"):
        demo.run("x")
    assert cli.main(["seed-demo"]) == 2
    assert "Refused" in capsys.readouterr().err


def test_demo_guides_never_claim_a_native_review(client) -> None:
    demo.run("demo-password-for-tests")
    with session_scope("logistics") as db:
        states = dict(
            db.execute(text("SELECT state, count(*) FROM core.guide_versions GROUP BY state")).all()
        )
        assert states["published"] == 6 and states["draft"] >= 1
        rows = db.execute(text("SELECT DISTINCT origin, state FROM core.translations")).all()
        assert set(rows) == {("sample", "draft"), ("sample", "bilingual_review")}
        strings = db.execute(text("SELECT DISTINCT state FROM core.string_translations")).all()
        assert set(strings) == {("in_review",)}
        # Nor does the demo project pretend that a client signed anything.
        assert db.scalar(text("SELECT count(*) FROM core.sign_offs")) == 0
        # The new revision of the document is waiting to be compared with the guide in use.
        assert db.scalar(text("SELECT count(*) FROM core.guides WHERE source_changed")) >= 1


def test_demo_hosts_get_their_own_keys_and_packages(client, tmp_path, monkeypatch) -> None:
    sys.path.insert(0, str(Path(__file__).parents[3] / "hosts" / "shared"))
    from swift_package import PackageError, open_package

    monkeypatch.setenv("SCK_DEMO_HOSTS_DIR", str(tmp_path))
    demo.run("Demo-password-1")
    files = {p.relative_to(tmp_path).as_posix(): p for p in tmp_path.rglob("*") if p.is_file()}
    names = ("credentials.json", "current.zip", "expired.zip", "trusted-keys.json")
    assert set(files) == {f"{h}/{n}" for h in ("bank", "portal") for n in names}
    assert {p.stat().st_mode & 0o777 for p in files.values()} == {0o600}
    before = {k: p.read_bytes() for k, p in files.items()}
    demo.run("Demo-password-1")
    assert {k: p.read_bytes() for k, p in files.items()} == before

    keys = json.loads(before["bank/trusted-keys.json"])
    assert len(open_package(before["bank/current.zip"], keys, "bank").guides) == 2
    with pytest.raises(PackageError) as caught:
        open_package(before["bank/expired.zip"], keys, "bank")
    assert caught.value.code == "expired"

    files["bank/credentials.json"].unlink()  # lost, so the host gets a new key
    demo.run("Demo-password-1")
    assert files["bank/credentials.json"].read_bytes() != before["bank/credentials.json"]
