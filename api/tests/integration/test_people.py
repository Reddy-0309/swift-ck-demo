from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import session_scope
from tests.conftest import assign, make_org, make_user


def new(login: str, *roles: str, **kw: object) -> dict[str, object]:
    return {"login_id": login, "display_name": "New Person", "roles": list(roles), **kw}


def test_create_list_search_and_edit(as_role, org) -> None:
    admin = as_role("client_admin")
    r = admin(
        "POST", "/api/users", json=new("E-1", "worker", department="Depot 100%", language="ta")
    )
    user = r.json()["user"]
    assert r.status_code == 201
    assert user["status"] == "invited"
    assert admin("POST", "/api/users", json=new("e-1", "worker")).json()["code"] == "login_taken"

    page = admin("GET", "/api/users", params={"search": "e-1"}).json()
    assert [u["login_id"] for u in page["items"]] == ["E-1"]
    assert admin("GET", "/api/users", params={"search": "%"}).json()["total"] == 0, "% is literal"

    url = f"/api/users/{user['id']}"
    r = admin("PATCH", url, json={"row_version": user["row_version"], "department": None})
    assert r.json()["department"] is None
    assert r.json()["display_name"] == "New Person", "fields left out are unchanged"
    r = admin("PATCH", url, json={"row_version": user["row_version"], "department": "Late"})
    assert (r.status_code, r.json()["code"]) == (409, "stale")


def test_bad_input_names_the_field_and_not_the_value(as_role) -> None:
    r = as_role("client_admin")("POST", "/api/users", json=new("x", "worker", email="not an email"))
    assert r.status_code == 422
    assert r.json()["fields"] == ["email"]
    assert "not an email" not in r.text


def test_unknown_fields_are_refused(as_role) -> None:
    r = as_role("client_admin")("POST", "/api/users", json=new("x", "worker", tenant_id="other"))
    assert r.status_code == 422


@pytest.mark.parametrize("role", ["admin", "project_manager", "instructional_designer", "analyst"])
def test_a_client_cannot_give_swift_roles(role, as_role) -> None:
    r = as_role("client_admin")("POST", "/api/users", json=new("x", role))
    assert r.json()["code"] == "role_not_allowed"


@pytest.mark.parametrize("role", ["sme", "bilingual_reviewer", "hazard_reviewer"])
def test_only_swift_gives_approval_roles(role, as_role, client, org) -> None:
    c = as_role("client_admin")
    assert c("POST", "/api/users", json=new("x", role)).json()["code"] == "governance_role"

    approver = make_user(org, role)
    for change in ({"roles": ["worker"]}, {"email": "mine@example.com"}):
        r = c("PATCH", f"/api/users/{approver.id}", json={"row_version": 1, **change})
        assert r.json()["code"] == "governance_role", "taking over an approver must fail"
    r = c("POST", f"/api/users/{approver.id}/reset", json={"clear_mfa": True})
    assert r.json()["code"] == "governance_role"

    swift, admin = client(), make_user("swift", "admin")
    assign(admin, org)
    swift.sign_in(admin)
    assert swift("POST", f"/api/orgs/{org}/enter").status_code == 200
    swift.org = org
    assert swift("POST", "/api/users", json=new("y", role)).status_code == 201


def test_nobody_changes_their_own_roles_or_status(as_role) -> None:
    c = as_role("client_admin")
    for change in ({"roles": ["client_admin", "manager"]}, {"status": "suspended"}):
        r = c("PATCH", f"/api/users/{c.user.id}", json={"row_version": 1, **change})
        assert r.json()["code"] == "self_change"


def test_the_last_administrator_stays(as_role, client, org) -> None:
    only = as_role("client_admin").user
    swift, admin = client(), make_user("swift", "admin")
    assign(admin, org)
    swift.sign_in(admin)
    swift("POST", f"/api/orgs/{org}/enter")
    swift.org = org
    for change in ({"roles": ["worker"]}, {"status": "suspended"}, {"status": "deactivated"}):
        r = swift("PATCH", f"/api/users/{only.id}", json={"row_version": 1, **change})
        assert (r.status_code, r.json()["code"]) == (409, "last_admin")
    make_user(org, "client_admin")
    r = swift("PATCH", f"/api/users/{only.id}", json={"row_version": 1, "status": "suspended"})
    assert r.status_code == 200


def test_people_under_18_cannot_be_activated(as_role, org) -> None:
    c = as_role("client_admin")
    r = c("POST", "/api/users", json=new("young", "worker", is_minor=True))
    assert r.status_code == 201
    assert r.json()["one_time_code"] is None
    user_id = r.json()["user"]["id"]
    r = c("PATCH", f"/api/users/{user_id}", json={"row_version": 1, "status": "active"})
    assert r.json()["code"] == "consent_required"
    assert c("POST", f"/api/users/{user_id}/reset", json={}).status_code == 409
    assert c("POST", "/api/users", json=new("y2", "manager", is_minor=True)).status_code == 422
    with pytest.raises(IntegrityError, match="minor_has_consent"), session_scope(org) as db:
        db.execute(
            text("UPDATE core.users SET status = 'active', password_hash = 'x' WHERE id = :i"),
            {"i": user_id},
        )


def test_reset_gives_a_code_and_can_clear_the_authenticator(as_role, client, org) -> None:
    c, user = as_role("client_admin"), make_user(org)
    code = c("POST", f"/api/users/{user.id}/reset", json={"clear_mfa": True}).json()[
        "one_time_code"
    ]
    body = {"org": org, "login": user.login, "code": code, "password": "brand-new-password-7"}
    assert client()("POST", "/api/auth/activate", json=body).status_code == 204
    assert client().sign_in(user, "brand-new-password-7").status_code == 200


# --------------------------------------------------------------------------- organisations


def test_one_tenant_cannot_reach_another_through_the_api(as_role) -> None:
    c, other = as_role("client_admin"), make_org()
    victim = make_user(other, email="v@example.com")
    assert c("GET", f"/api/users/{victim.id}").status_code == 404
    r = c("PATCH", f"/api/users/{victim.id}", json={"row_version": 1, "status": "suspended"})
    assert r.status_code == 404
    assert c("POST", f"/api/users/{victim.id}/reset", json={}).status_code == 404
    c.org = other
    for path in ("/api/me", "/api/users", "/api/org", "/api/audit"):
        assert c("GET", path).status_code == 404, "X-Org gives a client nothing"


def test_staff_need_an_assignment_and_entering_is_audited(client, org) -> None:
    c, staff = client(), make_user("swift", "sme")
    c.sign_in(staff)
    assert c("POST", f"/api/orgs/{org}/enter").status_code == 404
    assert c("POST", "/api/orgs/no-such-org/enter").status_code == 404
    c.org = org
    assert c("GET", "/api/org").json()["code"] == "organisation_changed"
    c.org = ""

    assign(staff, org)
    assert [o["id"] for o in c("GET", "/api/orgs").json()] == [org]
    assert c("POST", f"/api/orgs/{org}/enter").status_code == 200
    assert c("GET", "/api/me").json()["working_in"] == org, "a reloaded page returns to the client"
    c.org = org
    assert c("GET", "/api/org").json()["id"] == org
    entry = c("GET", "/api/audit").json()["items"][0]
    assert entry["action"] == "staff.entered"
    assert entry["actor_name"] is None, "the client sees a reference, not a Swift person's name"


def test_a_stale_tab_cannot_write_to_the_wrong_client(client) -> None:
    a, b = make_org(), make_org()
    c, admin = client(), make_user("swift", "admin")
    assign(admin, a, b)
    c.sign_in(admin)
    c("POST", f"/api/orgs/{a}/enter")
    c("POST", f"/api/orgs/{b}/enter")
    c.org = a
    r = c("POST", "/api/users", json=new("x", "worker"))
    assert (r.status_code, r.json()["code"]) == (409, "organisation_changed")


def test_removing_an_assignment_stops_access_at_once(client, org) -> None:
    c, staff, admin, boss = (
        client(),
        make_user("swift", "sme"),
        make_user("swift", "admin"),
        client(),
    )
    assign(staff, org)
    c.sign_in(staff)
    c("POST", f"/api/orgs/{org}/enter")
    c.org = org
    boss.sign_in(admin)
    assert boss("DELETE", f"/api/orgs/{org}/staff/{staff.id}").status_code == 204
    assert c("GET", "/api/org").status_code == 409
    c.org = ""
    assert c("POST", f"/api/orgs/{org}/enter").status_code == 404


def test_create_an_organisation_and_change_its_settings(client) -> None:
    c = client()
    c.sign_in(make_user("swift", "admin"))
    org = make_org()[:-1] + "zz"
    body = {"id": org, "name": "New Client"}
    assert c("POST", "/api/orgs", json=body).status_code == 201
    assert c("POST", "/api/orgs", json=body).json()["code"] == "org_taken"
    assert c("POST", "/api/orgs", json={"id": "Bad Code", "name": "x"}).status_code == 422
    assert c("POST", f"/api/orgs/{org}/enter").status_code == 200, "the creator is assigned"
    c.org = org
    r = c("PATCH", "/api/org", json={"row_version": 1, "brand_colour": "#FFD700"})
    assert r.json()["code"] == "low_contrast"
    r = c("PATCH", "/api/org", json={"row_version": 1, "mfa_roles": ["client_admin"]})
    assert r.json()["mfa_roles"] == ["client_admin"]
    r = c("PATCH", "/api/org", json={"row_version": 1, "name": "Stale"})
    assert r.json()["code"] == "stale"


def test_a_client_admin_can_change_the_colour_and_nothing_else(as_role) -> None:
    c = as_role("client_admin")
    assert (
        c("PATCH", "/api/org", json={"row_version": 1, "brand_colour": "#14532D"}).status_code
        == 200
    )
    r = c("PATCH", "/api/org", json={"row_version": 2, "mfa_roles": []})
    assert (r.status_code, r.json()["code"]) == (403, "missing_capability")


def test_swift_cannot_close_itself(client) -> None:
    c = client()
    c.sign_in(make_user("swift", "admin"))
    version = c("GET", "/api/org").json()["row_version"]
    r = c("PATCH", "/api/org", json={"row_version": version, "active": False})
    assert r.status_code == 409
