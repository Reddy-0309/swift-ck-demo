"""P6.6: figures across clients, metering that adds up, limits, warnings and statements."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest

from app.adapters import llm
from app.adapters.storage import content_storage, private_storage
from app.core.config import get_settings
from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.jobs import tasks
from app.repositories import usage as store
from app.services import usage
from tests.conftest import Client, make_org, make_user, url
from tests.integration.test_impact import execute
from tests.integration.test_privacy import new_admin
from tests.school import School
from tests.studio import sql
from tests.team import audit_of, code, ok


def month() -> str:
    return f"{utcnow():%Y-%m}"


def at_home(school: School, *roles: str, clients: tuple[str, ...] = ()) -> Client:
    """Swift staff in their own organisation, with access to these clients."""
    c = school.client()
    user = make_user("swift", *roles)
    for client in clients:
        execute(
            "INSERT INTO core.staff_assignments (tenant_id, user_id, client_id, created_at)"
            " VALUES ('swift', %s, %s, now())", str(user.id), client,
        )  # fmt: skip
    assert c.sign_in(user).status_code == 200
    return c


def lines(statement: Any, client: str) -> dict[str, Any]:
    [found] = [c for c in statement["clients"] if c["tenant_id"] == client]
    return {x["meter"]: x for x in found["lines"]}


def meter(org: str, name: str, amount: float, day: date | None = None) -> None:
    with session_scope(org, worker_engine()) as db:
        store.add(db, day or utcnow().date(), name, amount)


# ---------------------------------------------------------------------------- the database user


def test_the_console_reads_views_and_nothing_else(school) -> None:
    with psycopg.connect(url("swift_portfolio"), autocommit=True) as c:
        tables = [
            r[0]
            for r in sql(
                "SELECT format('%%I.%%I', schemaname, tablename) FROM pg_tables"
                " WHERE schemaname IN ('core', 'public') AND %s", True,
            )
        ]  # fmt: skip
        assert len(tables) > 80
        for table in tables:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(f"SELECT 1 FROM {table} LIMIT 1")
        assert c.execute(
            "SELECT count(*) FROM portfolio.clients WHERE tenant_id = %s", (school.org,)
        ).fetchone() == (1,)
        for change in ("DELETE FROM portfolio.included", "CREATE TABLE portfolio.x (y int)"):
            with pytest.raises(psycopg.Error):
                c.execute(change)


def test_the_views_can_show_nobody(school) -> None:
    """Every column the views may read, and every column they show."""
    readable = sql(
        "SELECT table_name, column_name FROM information_schema.column_privileges"
        " WHERE grantee = 'swift_definer' AND table_schema = 'core' AND table_name <> %s",
        "organisations",
    )
    personal = {
        "display_name", "login_id", "email", "employee_id", "name", "text", "body", "title",
        "note", "actor_ref", "sealed_message", "filename",
    }  # fmt: skip
    assert readable and not {c for _, c in readable} & personal
    school.learner(display_name="Visible Learner", login_id="visible.learner")
    with psycopg.connect(url("swift_portfolio")) as c:
        for view in ("clients", "usage_months", "included"):
            rows = c.execute(f"SELECT * FROM portfolio.{view}").fetchall()
            assert "isible" not in str(rows)


def test_only_the_console_and_its_owner_can_use_the_views(school) -> None:
    for role in ("swift_app", "swift_worker", "swift_content"):
        with (
            psycopg.connect(url(role)) as c,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            c.execute("SELECT * FROM portfolio.clients")


# ---------------------------------------------------------------------------- figures


def test_training_figures_need_five_people_and_leave_out_minors(school) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    course = school.live()
    school.enrol(course, *(school.learner() for _ in range(4)))
    [row] = ok(pm("GET", "/api/portfolio"))
    assert row["finished_percent"] is None and row["overdue_percent"] is None
    school.enrol(course, school.learner())
    execute(
        "UPDATE core.enrolments SET due_on = '2020-01-01' WHERE id = (SELECT id FROM"
        " core.enrolments WHERE tenant_id = %s LIMIT 1)", school.org,
    )  # fmt: skip
    [row] = ok(pm("GET", "/api/portfolio"))
    assert (row["finished_percent"], row["overdue_percent"]) == (0, 20)
    assert row["courses_live"] == 1
    execute(
        "UPDATE core.users SET is_minor = true, status = 'deactivated' WHERE id = (SELECT user_id"
        " FROM core.enrolments WHERE tenant_id = %s LIMIT 1)", school.org,
    )  # fmt: skip
    [row] = ok(pm("GET", "/api/portfolio"))
    assert row["finished_percent"] is None


def test_staff_see_only_the_clients_they_may_open(school) -> None:
    other = make_org()
    pm = at_home(school, "project_manager", clients=(school.org,))
    assert [r["tenant_id"] for r in ok(pm("GET", "/api/portfolio"))] == [school.org]
    found = ok(pm("GET", "/api/portfolio/usage", params={"month": month()}))
    assert [c["tenant_id"] for c in found["clients"]] == [school.org]
    ask = {"month": month(), "kind": "csv", "client": other}
    assert pm("POST", "/api/portfolio/statement", json=ask).status_code == 404
    admin = at_home(school, "admin")
    assert {school.org, other} <= {r["tenant_id"] for r in ok(admin("GET", "/api/portfolio"))}


def test_only_swift_at_home_may_look(school) -> None:
    client_admin = new_admin(school)
    away = school.staff(("admin",))
    analyst = at_home(school, "analyst", clients=(school.org,))
    assert client_admin("GET", "/api/portfolio").status_code == 403
    assert code(away("GET", "/api/portfolio")) == (403, "home_only")
    assert analyst("GET", "/api/portfolio").status_code == 200
    assert analyst("GET", "/api/portfolio/usage", params={"month": month()}).status_code == 403


# ---------------------------------------------------------------------------- metering


def test_seats_languages_and_storage_are_what_they_claim(school) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    school.live()
    for _ in range(3):
        school.learner()
    gone = make_user(school.org, "worker")
    execute("UPDATE core.users SET status = 'deactivated' WHERE id = %s", str(gone.id))
    sizes = {private_storage: 1_500_000, content_storage: 2_500_000}
    before = usage.stored_bytes(school.org)
    for bucket, size in sizes.items():
        bucket().put(f"{school.org}/measure/{uuid.uuid4()}", b"x" * size, "text/plain")
        bucket().put(f"{school.org}-x/measure", b"x" * 1000, "text/plain")  # another tenant's
    with session_scope(school.org, worker_engine()) as db:
        usage.measure(db, utcnow())
    [(active,)] = sql(
        "SELECT count(*) FROM core.users WHERE tenant_id = %s AND status = 'active'", school.org
    )
    used = lines(ok(pm("GET", "/api/portfolio/usage", params={"month": month()})), school.org)
    assert used["seats"]["quantity"] == active
    assert used["languages"]["quantity"] == 1
    with session_scope(school.org) as db:
        _, top = store.month(db, *usage.bounds(utcnow().date()))["storage_gb"]
    assert round(top * 1e9) == before + 4_000_000


def test_the_month_shows_the_highest_day_and_adds_up_the_rest(school) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    for day, seats, minutes in ((1, 10, 5.5), (2, 14, 0.25), (3, 12, 4)):
        with session_scope(school.org, worker_engine()) as db:
            store.peak(db, date(2026, 2, day), "seats", seats)
            store.peak(db, date(2026, 2, day), "seats", seats - 3)
            store.add(db, date(2026, 2, day), "video_minutes", minutes)
    meter(school.org, "video_minutes", 100, date(2026, 1, 31))
    meter(school.org, "video_minutes", 100, date(2026, 3, 1))
    made = ok(pm("GET", "/api/portfolio/usage", params={"month": "2026-02"}))
    used = lines(made, school.org)
    assert used["seats"]["quantity"] == 14
    assert used["video_minutes"]["quantity"] == 9.75
    assert (made["first_day"], made["last_day"]) == ("2026-02-01", "2026-02-28")
    assert made["preliminary"] is False
    [(total,)] = sql(
        "SELECT sum(amount) FROM core.usage_days WHERE tenant_id = %s AND meter = 'video_minutes'"
        " AND day BETWEEN '2026-02-01' AND '2026-02-28'", school.org,
    )  # fmt: skip
    assert total == used["video_minutes"]["quantity"]


def test_ai_use_is_counted_in_the_models_own_tokens(school, monkeypatch) -> None:
    replies = [
        {"message": {"content": "{}"}, "prompt_eval_count": 1200, "eval_count": 300},
        {"message": {"content": "{}"}, "eval_count": 100},  # the prompt came from its cache
    ]
    monkeypatch.setattr(get_settings(), "llm_url", "http://model")
    monkeypatch.setattr(get_settings(), "llm_model", "m")

    def post(address: str, **_: Any) -> httpx.Response:
        return httpx.Response(200, json=replies.pop(0), request=httpx.Request("POST", address))

    monkeypatch.setattr(llm.httpx, "post", post)
    with llm.counted() as used:
        llm.ask("s" * 100, "d" * 300, {})
        llm.ask("s" * 100, "d" * 300, {})
    assert used.tokens == 1200 + 300 + 100 + 100
    with session_scope(school.org, worker_engine()) as db:
        usage.ai(db, used.tokens)
        usage.ai(db, 0)
    with session_scope(school.org) as db:
        assert store.month(db, *usage.bounds(utcnow().date()))["ai_credits"][0] == 1.7


def test_hours_come_from_agreed_change_requests_in_the_projects_month(studio) -> None:
    pm = at_home(studio, "project_manager", clients=(studio.org,))
    project = studio.project()
    execute("UPDATE core.projects SET retainer_hours = 10 WHERE id = %s", project["id"])
    for n, (state, billing, hours, decided) in enumerate((
        ("approved", "retainer", 4, "2026-01-31T20:00:00+00:00"),  # 1 February in Kolkata
        ("done", "retainer", 2.5, "2026-02-10T08:00:00+00:00"),
        ("done", "billable", 7, "2026-02-10T08:00:00+00:00"),
        ("estimated", "billable", 50, None),
        ("done", "in_scope", 9, "2026-02-10T08:00:00+00:00"),
        ("done", "billable", 3, "2026-02-28T19:00:00+00:00"),  # 1 March in Kolkata
    )):  # fmt: skip
        execute(
            "INSERT INTO core.change_requests (id, tenant_id, number, project_id, title, body,"
            " state, billing, hours, days, asked_by_ref, estimated_by_ref, decided_by_ref,"
            " decided_at, row_version) VALUES (gen_random_uuid(), %s, %s, %s, 'x', 'x', %s, %s,"
            " %s, 0, 'a', 'b', %s, %s, 1)",
            studio.org, 900 + n, project["id"], state, billing, hours, "c" if decided else None,
            decided,
        )  # fmt: skip
    made = ok(pm("GET", "/api/portfolio/usage", params={"month": "2026-02"}))
    used = lines(made, studio.org)
    assert (used["retainer_hours"]["quantity"], used["retainer_hours"]["included"]) == (6.5, 10)
    assert used["billable_hours"]["quantity"] == 7
    assert used["retainer_hours"]["row_version"] is None, "set in the project"


# ---------------------------------------------------------------------------- limits


def test_each_threshold_warns_once_a_month(school) -> None:
    admin = at_home(school, "admin")
    address = f"{uuid.uuid4().hex}@swift.example"
    make_user("swift", "project_manager", email=address)
    body = {"client": school.org, "meter": "video_minutes", "included": 100, "row_version": 0}
    ok(admin("PUT", "/api/portfolio/limits", json=body), 204)
    now = datetime(2026, 5, 20, 12, tzinfo=UTC)

    def sent() -> int:
        rows = sql(
            "SELECT sealed_message FROM core.mail_messages WHERE tenant_id = 'swift'"
            " AND template = %s", "usage",
        )  # fmt: skip
        from app.core.security import unseal

        return sum(unseal(r[0]).startswith(address) for r in rows)

    def run(when: datetime = now) -> list[dict[str, Any]]:
        with session_scope(school.org, worker_engine()) as db:
            usage.warn(db, when)
        return audit_of(school.org, "usage.warned")

    for add, levels in ((79.9, []), (0.2, [80]), (10, [80]), (9.9, [80, 100]), (500, [80, 100])):
        meter(school.org, "video_minutes", add, now.date())
        assert [d["level"] for d in run()] == levels
        assert sent() == len(levels)
    meter(school.org, "video_minutes", 100, date(2026, 6, 1))
    assert [d["level"] for d in run(now + timedelta(days=20))] == [80, 100, 100]


def test_a_limit_never_stops_work_and_shows_what_is_extra(school) -> None:
    admin = at_home(school, "admin")
    body = {"client": school.org, "meter": "seats", "included": 1, "row_version": 0}
    ok(admin("PUT", "/api/portfolio/limits", json=body), 204)
    assert code(admin("PUT", "/api/portfolio/limits", json=body)) == (409, "stale")
    for _ in range(3):
        school.learner()
    with session_scope(school.org, worker_engine()) as db:
        usage.measure(db, utcnow())
    used = lines(ok(admin("GET", "/api/portfolio/usage", params={"month": month()})), school.org)
    seats = used["seats"]
    assert seats["level"] == 100 and seats["extra"] == seats["quantity"] - 1
    ok(admin("PUT", "/api/portfolio/limits",
             json={**body, "included": None, "row_version": 1}), 204)  # fmt: skip
    used = lines(ok(admin("GET", "/api/portfolio/usage", params={"month": month()})), school.org)
    assert used["seats"]["included"] is None and used["seats"]["level"] == 0
    pm = at_home(school, "project_manager", clients=(school.org,))
    assert pm("PUT", "/api/portfolio/limits", json=body).status_code == 403


def test_the_worker_measures_every_organisation(school) -> None:
    tasks.metering(0)
    days = sql("SELECT meter FROM core.usage_days WHERE tenant_id = %s ORDER BY meter", school.org)
    assert [d[0] for d in days] == ["languages", "seats", "storage_gb"]


# ---------------------------------------------------------------------------- statements


def test_both_files_hold_the_same_numbers(school) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    execute("UPDATE core.organisations SET name = '=cmd()' WHERE id = %s", school.org)
    meter(school.org, "video_minutes", 12.345)
    meter(school.org, "seats", 3)
    ask = {"month": month(), "client": school.org}
    as_json = pm("POST", "/api/portfolio/statement", json={**ask, "kind": "json"})
    as_csv = pm("POST", "/api/portfolio/statement", json={**ask, "kind": "csv"})
    name = f"usage-{school.org}-{month()}"
    assert f'filename="{name}.json"' in as_json.headers["content-disposition"]
    assert as_csv.headers["content-type"].startswith("text/csv")
    made = as_json.json()
    assert made["format"] == "swift-usage-1" and made["preliminary"] is True
    table = list(csv.DictReader(io.StringIO(as_csv.text.removeprefix("\ufeff"))))
    assert {r["name"] for r in table} == {"'=cmd()"}, "a formula stays text"
    assert {r["meter"]: float(r["quantity"]) for r in table} == {
        m: x["quantity"] for m, x in lines(made, school.org).items()
    }
    assert lines(made, school.org)["video_minutes"]["quantity"] == 12.35


def test_a_month_that_has_not_started_is_refused(school) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    ahead = {"month": "2099-01", "kind": "csv"}
    assert code(pm("POST", "/api/portfolio/statement", json=ahead)) == (422, "month_ahead")
    assert pm("GET", "/api/portfolio/usage", params={"month": "2026-13"}).status_code == 422


def test_without_its_database_user_the_console_says_so(school, monkeypatch) -> None:
    pm = at_home(school, "project_manager", clients=(school.org,))
    monkeypatch.setattr("app.services.portfolio.portfolio_engine", lambda: None)
    assert code(pm("GET", "/api/portfolio")) == (503, "portfolio_off")
