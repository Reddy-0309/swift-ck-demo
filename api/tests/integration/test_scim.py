"""P4.10: the client's directory creates, changes and ends accounts and keeps groups."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.adapters import outbound
from app.core.db import session_scope
from app.models import ScimToken, User
from app.services import oidc
from tests.conftest import Client, make_org, make_user
from tests.provider import Provider
from tests.team import audit_of, ok

BASE = "/api/scim/v2"
USER = "urn:ietf:params:scim:schemas:core:2.0:User"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"


class Directory:
    def __init__(self, client: Any, org: str) -> None:
        self.admin: Client = client()
        self.admin.sign_in(make_user(org, "client_admin"))
        self.call: Client = client()
        self.call.token = ok(self.admin("POST", "/api/connections/scim-token"), 201)["token"]

    def __call__(self, method: str, path: str, body: Any = None, **kw: Any) -> Any:
        kind = {"Content-Type": "application/scim+json"}
        import json

        data = {"content": json.dumps(body), "headers": kind} if body is not None else {}
        return self.call(method, BASE + path, **data, **kw)

    def person(self, login: str = "", **more: Any) -> dict[str, Any]:
        login = login or f"p{uuid.uuid4().hex[:8]}@example.com"
        body = {"schemas": [USER], "userName": login, "externalId": f"x-{login}", **more}
        out: dict[str, Any] = ok(self("POST", "/Users", body), 201)
        return out

    def patch(self, path: str, *ops: tuple[str, str | None, Any]) -> Any:
        listed = [
            {"op": op, **({"path": p} if p else {}), **({} if v is None else {"value": v})}
            for op, p, v in ops
        ]
        return self("PATCH", path, {"schemas": [], "Operations": listed})


@pytest.fixture
def scim(client, org) -> Directory:  # type: ignore[no-untyped-def]
    return Directory(client, org)


def kind(r: Any) -> tuple[int, str | None]:
    assert r.headers["content-type"].startswith("application/scim+json")
    body = r.json()
    assert body["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert body["status"] == str(r.status_code)
    return r.status_code, body.get("scimType")


def test_a_person_from_the_directory(scim, org) -> None:
    made = scim.person(
        "Asha@Example.com",
        name={"givenName": "Asha", "familyName": "Rani"},
        emails=[{"value": "asha@example.com", "primary": True, "type": "work"}],
        roles=[{"value": "admin"}],
        password="ignored",
        **{ENTERPRISE: {"department": "Night shift"}},
    )
    assert (made["displayName"], made["active"]) == ("Asha Rani", True)
    assert made["meta"]["location"].endswith(f"/Users/{made['id']}")
    with session_scope(org) as db:
        user = db.get_one(User, uuid.UUID(made["id"]))
        assert (user.roles, user.origin, user.status) == (["worker"], "scim", "active")
        assert (user.department, user.password_hash) == ("Night shift", None)
    assert audit_of(org, "user.created")[-1]["source"] == "scim"
    for text in ('userName eq "asha@example.com"', 'externalId eq "x-Asha@Example.com"',
                 'emails[type eq "work"].value eq "ASHA@example.com"'):  # fmt: skip
        found = ok(scim("GET", "/Users", params={"filter": text}))
        assert (found["totalResults"], found["Resources"][0]["id"]) == (1, made["id"])
    r = scim("POST", "/Users", {"userName": "ASHA@example.com"})
    assert kind(r) == (409, "uniqueness")


def test_ending_an_account_ends_its_sessions_at_once(scim, org, client) -> None:
    user = make_user(org)
    c = client()
    c.sign_in(user)
    assert c("GET", "/api/me").status_code == 200
    # The form that Entra ID sends: a word in place of true or false.
    ok(scim.patch(f"/Users/{user.id}", ("Replace", "active", "False")))
    assert c("GET", "/api/me").status_code == 401
    assert c("POST", "/api/auth/refresh").status_code == 401
    assert c.sign_in(user).status_code == 401
    ok(scim.patch(f"/Users/{user.id}", ("replace", None, {"active": True})))
    assert c.sign_in(user).status_code == 200
    assert scim("DELETE", f"/Users/{user.id}").status_code == 204
    assert c("GET", "/api/me").status_code == 401
    assert kind(scim("GET", f"/Users/{user.id}"))[0] == 404


def test_the_same_name_later_is_a_new_person(scim, org) -> None:
    old = scim.person("asha@example.com")
    assert scim("DELETE", f"/Users/{old['id']}").status_code == 204
    new = scim.person("asha@example.com")
    assert new["id"] != old["id"]
    listed = ok(scim("GET", "/Users"))["Resources"]
    assert old["id"] not in [u["id"] for u in listed]


def test_the_directory_cannot_take_over_or_lock_out_an_administrator(scim, org) -> None:
    me = ok(scim.admin("GET", "/api/me"))["id"]
    r = scim.patch(f"/Users/{me}", ("replace", "emails", [{"value": "evil@example.com"}]))
    assert kind(r)[0] == 403
    r = scim.patch(f"/Users/{me}", ("replace", "userName", "evil"))
    assert kind(r)[0] == 403
    r = scim.patch(f"/Users/{me}", ("replace", "active", False))
    assert kind(r)[0] == 409
    assert scim.admin("GET", "/api/me").status_code == 200


def test_what_an_administrator_suspended_stays_suspended(scim, org) -> None:
    user = make_user(org, status="suspended")
    assert kind(scim.patch(f"/Users/{user.id}", ("replace", "active", True)))[0] == 409


def test_a_refused_change_leaves_nothing_behind(scim, org) -> None:
    user = make_user(org, status="suspended", display_name="Before")
    body = {"userName": user.login, "displayName": "After", "active": True}
    assert kind(scim("PUT", f"/Users/{user.id}", body))[0] == 409
    assert ok(scim("GET", f"/Users/{user.id}"))["displayName"] == "Before"
    r = scim("POST", "/Groups", {"displayName": "x", "members": [{"value": str(uuid.uuid4())}]})
    assert kind(r)[0] == 400
    assert ok(scim("GET", "/Groups"))["totalResults"] == 0
    assert kind(scim("POST", "/Groups", {"members": "x"})) == (400, "invalidSyntax")


def test_somebody_under_18_is_not_opened(scim, org) -> None:
    user = make_user(org, status="deactivated", is_minor=True)
    assert kind(scim.patch(f"/Users/{user.id}", ("replace", "active", True)))[0] == 403


def test_changes(scim, org) -> None:
    made = scim.person("a@example.com", name={"givenName": "Asha", "familyName": "Rani"})
    path = f"/Users/{made['id']}"
    out = ok(
        scim.patch(
            path,
            ("replace", "name.familyName", "Kumar"),
            ("add", "title", "driver"),
            ("add", "nickName", "x"),
            ("replace", None, {f"{ENTERPRISE}:department": "Y"}),
        )
    )
    assert (out["displayName"], out["title"]) == ("Asha Kumar", "driver")
    assert out[ENTERPRISE] == {"department": "Y"}
    out = ok(scim.patch(path, ("remove", "title", None)))
    assert "title" not in out
    out = ok(scim("PUT", path, {"userName": "b@example.com", "displayName": "B"}))
    assert (out["userName"], out["displayName"], out["emails"]) == ("b@example.com", "B", [])
    other = scim.person()
    assert kind(scim("PUT", path, {"userName": other["userName"]})) == (409, "uniqueness")
    for bad in ({"userName": ""}, {"userName": "x", "active": "maybe"}, {}):
        assert kind(scim("PUT", path, bad)) == (400, "invalidValue")
    r = scim("PUT", path, {"userName": "b", "emails": [{"value": "no address"}]})
    assert kind(r) == (400, "invalidValue")


def test_pages_and_filters(scim) -> None:
    for _ in range(3):
        scim.person()
    first = ok(scim("GET", "/Users", params={"startIndex": 1, "count": 2}))
    rest = ok(scim("GET", "/Users", params={"startIndex": 3, "count": 2}))
    assert (first["totalResults"], first["itemsPerPage"]) == (4, 2)
    ids = [u["id"] for u in first["Resources"] + rest["Resources"]]
    assert len(set(ids)) == 4
    assert ok(scim("GET", "/Users", params={"count": 0}))["Resources"] == []
    r = scim("GET", "/Users", params={"filter": 'userName sw "a"'})
    assert kind(r) == (400, "invalidFilter")


def test_groups(scim, org) -> None:
    a, b = scim.person()["id"], scim.person()["id"]
    body = {"displayName": "Drivers", "externalId": "g1", "members": [{"value": a}]}
    group = ok(scim("POST", "/Groups", body), 201)
    path = f"/Groups/{group['id']}"
    ok(scim.patch(path, ("add", "members", [{"value": b}])))
    ok(scim.patch(path, ("remove", f'members[value eq "{a}"]', None)))
    now = ok(scim("GET", path))
    assert [m["value"] for m in now["members"]] == [b]
    ok(scim.patch(path, ("replace", None, {"displayName": "Night drivers"})))
    found = ok(scim("GET", "/Groups", params={"filter": 'displayName eq "night drivers"'}))
    assert found["totalResults"] == 1
    r = scim.patch(path, ("add", "members", [{"value": str(uuid.uuid4())}]))
    assert kind(r) == (400, "invalidValue")

    # Staff see the group. Its members are the directory's business, its teachers are theirs.
    teacher = make_user(org, "instructor")
    [seen] = ok(scim.admin("GET", "/api/groups"))
    assert seen["kept"] is True
    body = {"name": seen["name"], "member_ids": [a], "row_version": seen["row_version"]}
    r = scim.admin("PUT", f"/api/groups/{seen['id']}", json=body)
    assert r.json()["code"] == "kept_by_directory"
    body |= {"member_ids": [b], "teacher_ids": [str(teacher.id)]}
    ok(scim.admin("PUT", f"/api/groups/{seen['id']}", json=body))
    ok(scim.patch(path, ("replace", "members", [{"value": a}])))
    [seen] = ok(scim.admin("GET", "/api/groups"))
    assert (seen["member_ids"], seen["teacher_ids"]) == ([a], [str(teacher.id)])
    assert scim.admin("DELETE", f"/api/groups/{seen['id']}").status_code == 409
    # A group that staff made is not the directory's.
    own = ok(scim.admin("POST", "/api/groups", json={"name": "Ours"}), 201)["id"]
    assert kind(scim("GET", f"/Groups/{own}"))[0] == 404
    assert kind(scim("POST", "/Groups", {"displayName": "Ours"})) == (409, "uniqueness")
    assert scim("DELETE", path).status_code == 204


def test_the_token_is_stored_hashed_and_a_new_one_ends_the_old(scim, org) -> None:
    old = scim.call.token
    with session_scope(org) as db:
        assert old.rsplit(".", 1)[1] not in str(db.query(ScimToken).one().__dict__)
    scim.call.token = ok(scim.admin("POST", "/api/connections/scim-token"), 201)["token"]
    assert ok(scim("GET", "/Users"))["totalResults"] == 1
    new, scim.call.token = scim.call.token, old
    assert kind(scim("GET", "/Users"))[0] == 401
    scim.call.token = new
    ok(scim.admin("DELETE", "/api/connections/scim-token"), 204)
    assert kind(scim("GET", "/Users"))[0] == 401


def test_a_token_reaches_its_own_organisation_only(scim, client) -> None:
    other = make_org()
    theirs = make_user(other)
    assert kind(scim("GET", f"/Users/{theirs.id}"))[0] == 404
    assert kind(scim.patch(f"/Users/{theirs.id}", ("replace", "active", False)))[0] == 404
    r = scim("POST", "/Groups", {"displayName": "x", "members": [{"value": str(theirs.id)}]})
    assert kind(r) == (400, "invalidValue")
    parts = scim.call.token.split(".")
    scim.call.token = ".".join([f"sck_scim_{other}", *parts[1:]])
    assert kind(scim("GET", "/Users"))[0] == 401


def test_the_service_describes_itself(scim) -> None:
    about = ok(scim("GET", "/ServiceProviderConfig"))
    assert about["patch"]["supported"] and not about["bulk"]["supported"]
    assert ok(scim("GET", "/ResourceTypes"))["totalResults"] == 2
    assert ok(scim("GET", "/Schemas"))["totalResults"] == 3


def test_first_sign_in_finds_the_account_by_the_providers_own_id(
    scim, org, client, monkeypatch
) -> None:
    from tests.integration.test_sso import SETTINGS, enter, finish

    idp = Provider()
    monkeypatch.setattr(outbound, "fetch", idp.fetch)
    oidc.forget()
    body = {**SETTINGS, "create_accounts": False}
    ok(scim.admin("PUT", "/api/connections/sso", json=body), 204)
    made = scim.person("asha@example.com", externalId="object-7")
    assert enter(client(), idp, org) == "problem=account_unknown"  # the same address is not enough
    idp.claims = {"oid": "object-7"}
    c = client()
    assert enter(c, idp, org) == "result=sign_in"
    finish(c)
    assert ok(c("GET", "/api/me"))["id"] == made["id"]
    # An id that the directory writes on somebody else's account opens nothing.
    admin = ok(scim.admin("GET", "/api/me"))["id"]
    ok(scim.patch(f"/Users/{admin}", ("replace", "externalId", "object-8")))
    idp.claims = {"oid": "object-8", "sub": "s-2"}
    assert enter(client(), idp, org) == "problem=account_unknown"
    oidc.forget()
