"""P7.4: a project stays in its first stage until the client signed the NDA and ordered."""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from tests.conftest import DB, SUPER, Client, make_org, make_user
from tests.integration.test_lifecycle import admin as admin
from tests.integration.test_lifecycle import both_sides, run, session, signing, wording
from tests.integration.test_lifecycle import sales as sales
from tests.integration.test_quotations import Deal
from tests.studio import Studio
from tests.team import audit_of, code, ok

__all__ = ["admin", "sales", "wording"]


@pytest.fixture
def studio(client) -> Studio:  # type: ignore[no-untyped-def]
    return Studio(client)


def ready(studio: Studio, project: dict[str, Any]) -> dict[str, Any]:
    """Nothing but the start gate holds the first deliverable."""
    run("UPDATE core.project_stages SET gate = 'none' WHERE project_id = %s AND position = 0",
        project["id"])  # fmt: skip
    studio.do_tasks(studio.item(project))
    return studio.item(project)


def go_on(studio: Studio, project: dict[str, Any]) -> Any:
    item = studio.item(project)
    body = {"stage_id": project["stages"][1]["id"], "row_version": item["row_version"]}
    return studio.pm("POST", f"/api/deliverables/{item['id']}/move", json=body)


def checked_order(client: Any, org: str) -> str:
    deal = Deal(client, org)
    order = str(ok(deal.order(deal.accepted()), 201)["id"])
    ok(deal.check(order), 204)
    return order


def link(studio: Studio, project: dict[str, Any], order: str) -> Any:
    body = {"order_id": order, "row_version": studio.look(project["id"])["row_version"]}
    return studio.pm("PUT", f"/api/projects/{project['id']}/order", json=body)


def waiver(client: Any, studio: Studio) -> Client:
    return session(client, make_user("swift", "admin"), studio.org)


def test_work_goes_on_only_with_a_signed_nda_and_a_checked_order(client, studio, wording) -> None:
    project = studio.project(held=True)
    item = ready(studio, project)
    assert item["blockers"] == ["nda_missing", "order_missing"]
    assert code(go_on(studio, project)) == (409, "nda_missing")

    seller, director, theirs = both_sides(client, studio.org)
    party = {"legal_name": "Acme Pvt Ltd", "address": "1 Hill Road, Mysuru"}
    nda = ok(seller("POST", "/api/ndas", json=party), 201)["id"]
    ok(theirs("POST", f"/api/ndas/{nda}/sign", json=signing(theirs, nda)), 204)
    # One signature is not an agreement.
    assert code(go_on(studio, project)) == (409, "nda_missing")
    ok(director("POST", f"/api/ndas/{nda}/sign", json=signing(director, nda)), 204)
    assert code(go_on(studio, project)) == (409, "order_missing")

    order = checked_order(client, studio.org)
    [choice] = ok(studio.pm("GET", "/api/project-orders"))
    # A project manager sees which order, not its price.
    assert choice == {
        "id": order, "reference": "PO/77", "quotation": f"{studio.org.upper()}-Q0001",
        "title": "Forklift course",
    }  # fmt: skip
    ok(link(studio, project, order), 204)
    start = studio.look(project["id"])["start"]
    assert (start["missing"], start["order"]) == ([], choice)
    ok(go_on(studio, project), 204)
    assert audit_of(studio.org, "project.order_linked") == [{"order": order}]


def test_only_a_checked_order_of_this_client_counts(client, studio) -> None:
    project = studio.project(held=True)
    deal = Deal(client, studio.org)
    waiting = ok(deal.order(deal.accepted()), 201)["id"]
    foreign = checked_order(client, make_org())
    for order in (waiting, foreign):
        assert code(link(studio, project, order)) == (422, "order_not_checked")
    with pytest.raises(psycopg.errors.CheckViolation, match="not checked"):
        run("UPDATE core.projects SET order_id = %s WHERE id = %s", waiting, project["id"])
    with pytest.raises(psycopg.errors.ForeignKeyViolation), psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("ALTER TABLE core.projects DISABLE TRIGGER guard_start")
        c.execute("UPDATE core.projects SET order_id = %s WHERE id = %s", (foreign, project["id"]))


def test_an_admin_may_let_it_start_and_leaves_a_reason(client, studio) -> None:
    project = studio.project(held=True)
    ready(studio, project)
    path = f"/api/projects/{project['id']}/waive-start"
    body = {"reason": "Order promised for Monday", "row_version": 1}
    assert code(studio.pm("POST", path, json=body)) == (403, "missing_capability")
    admin = waiver(client, studio)
    seen = ok(admin("GET", f"/api/projects/{project['id']}"))
    assert seen["start"]["may_waive"] and not project["start"]["may_waive"]
    body["row_version"] = seen["row_version"]
    assert admin("POST", path, json={**body, "reason": ""}).status_code == 422
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 hour'"
        " WHERE user_id = %s", admin.user.id)  # type: ignore[attr-defined]  # fmt: skip
    assert code(admin("POST", path, json=body)) == (403, "reauthentication_required")
    run("UPDATE core.user_sessions SET authenticated_at = now() WHERE user_id = %s",
        admin.user.id)  # type: ignore[attr-defined]  # fmt: skip
    ok(admin("POST", path, json=body), 204)
    start = studio.look(project["id"])["start"]
    assert (start["missing"], start["waived_reason"]) == ([], body["reason"])
    ok(go_on(studio, project), 204)
    # The reason is in the project's history. The audit trail holds no free text.
    history = ok(studio.pm("GET", f"/api/projects/{project['id']}/history"))
    assert body["reason"] in {e["note"] for e in history}
    [entry] = audit_of(studio.org, "project.start_waived")
    assert entry == {"missing": ["nda_missing", "order_missing"]}
    body["row_version"] = studio.look(project["id"])["row_version"]
    assert code(admin("POST", path, json=body)) == (409, "start_open")
    with pytest.raises(psycopg.errors.CheckViolation, match="stays"):
        run("UPDATE core.projects SET waived_reason = 'x' WHERE id = %s", project["id"])


def test_moving_the_stages_around_is_no_way_out(studio) -> None:
    project = studio.project(held=True)
    first, second, *rest = [
        {k: x[k] for k in ("id", "title", "days", "gate", "rounds")} for x in project["stages"]
    ]
    body = {"stages": [second, first, *rest], "row_version": project["row_version"]}
    path = f"/api/projects/{project['id']}/stages"
    assert code(studio.pm("PUT", path, json=body)) == (409, "start_closed")
    body["stages"] = [first, *rest[:1], second, *rest[1:]]
    ok(studio.pm("PUT", path, json=body), 204)


def test_a_project_from_before_the_rule_is_not_stopped(studio) -> None:
    project = studio.project(held=True)
    with pytest.raises(psycopg.errors.CheckViolation, match="always has"):
        run("UPDATE core.projects SET gated = false WHERE id = %s", project["id"])
    with psycopg.connect(f"{SUPER}/{DB}") as c:  # what migration 0026 left behind
        c.execute("SET session_replication_role = replica")
        c.execute("UPDATE core.projects SET gated = false WHERE id = %s", (project["id"],))
    ready(studio, project)
    assert not studio.look(project["id"])["start"]["needed"]
    ok(go_on(studio, project), 204)


def test_the_start_of_another_clients_project_is_out_of_reach(client, studio) -> None:
    project = studio.project(held=True)
    other = Studio(client)
    order = {"order_id": project["id"], "row_version": 1}
    path = f"/api/projects/{project['id']}"
    assert other.pm("PUT", f"{path}/order", json=order).status_code == 404
    reason = {"reason": "Not mine", "row_version": 1}
    assert waiver(client, other)("POST", f"{path}/waive-start", json=reason).status_code == 404
    assert ok(other.pm("GET", "/api/project-orders")) == []
