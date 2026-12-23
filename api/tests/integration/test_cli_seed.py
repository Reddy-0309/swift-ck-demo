from __future__ import annotations

import pytest
from sqlalchemy import text

from app import cli
from app.core.config import get_settings
from app.core.db import session_scope
from app.seed import demo
from tests.conftest import Made, make_org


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

    c = client()
    admin = Made(None, "swift", "admin", first.totp_secrets["admin"])  # type: ignore[arg-type]
    c.sign_in(admin, "demo-password-for-tests")
    assert {o["id"] for o in c("GET", "/api/orgs").json() if o["assigned"]} == set(demo.ORGS)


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
        assert states["published"] == 4 and states["draft"] >= 1
        rows = db.execute(text("SELECT DISTINCT origin, state FROM core.translations")).all()
        assert set(rows) == {("sample", "draft"), ("sample", "bilingual_review")}
        # The new revision of the document is waiting to be compared with the guide in use.
        assert db.scalar(text("SELECT count(*) FROM core.guides WHERE source_changed")) >= 1
