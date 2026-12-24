"""Every route says who may call it, and every role is tried on every route."""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.routing import APIRoute

from app.api.deps import ByHost, ByScim, Public, Requires, SignedIn
from app.core.capabilities import ALLOWED_ROLES, ROLE_CAPS, Cap, capabilities
from app.main import ROUTERS
from tests.conftest import Client, make_org, make_user

ROUTES = [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]
IDS = [f"{next(iter(r.methods))} {r.path}" for r in ROUTES]
#: A route may be public only if it is listed here too.
PUBLIC = {
    "/api/verify/{code}",
    "/api/lti/{org}/login",
    "/api/lti/{org}/launch",
    "/api/lti/{org}/select",
    "/api/lti/{org}/keys",
    "/api/lti/finish",
    "/api/portal/{org}",
    "/api/portal-at",
    "/api/sso/start",
    "/api/sso/callback",
    "/api/sso/finish",
    "/api/auth/login",
    "/api/auth/mfa/verify",
    "/api/auth/mfa/enrol/begin",
    "/api/auth/mfa/enrol/confirm",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/auth/forgot",
    "/api/complaints",
    "/api/complaints/officer",
    "/api/complaints/reply",
    "/api/complaints/status",
    "/api/auth/activate",
    "/api/health/live",
    "/api/health/ready",
    "/api/package-keys",
}
#: Called by client applications with their own key. No person's sign-in opens them.
HOSTS = {"/api/host/knowledge", "/api/host/deployments"}
#: Called by a client's directory with its own token.
DIRECTORY = "/api/scim/v2/"


def markers(route: APIRoute) -> list[Requires | Public | SignedIn | ByHost | ByScim]:
    return [
        d.dependency
        for d in route.dependencies
        if isinstance(d.dependency, Requires | Public | SignedIn | ByHost | ByScim)
    ]


def test_the_scan_sees_every_route(app) -> None:
    served = {(m, p) for p, ops in app.openapi()["paths"].items() for m in ops}
    assert served == {(next(iter(r.methods)).lower(), r.path) for r in ROUTES}


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_each_route_declares_who_may_call_it(route: APIRoute) -> None:
    found = markers(route)
    assert len(found) == 1, (
        "declare exactly one of needs(...), signed_in, by_host, by_scim or public"
    )
    marker = found[0]
    assert isinstance(marker, Public) == (route.path in PUBLIC)
    assert isinstance(marker, ByHost) == (route.path in HOSTS)
    assert isinstance(marker, ByScim) == route.path.startswith(DIRECTORY)
    if isinstance(marker, Public):
        assert len(marker.reason) > 5
    if isinstance(marker, Requires):
        assert marker.caps
        assert all(isinstance(c, Cap) for c in marker.caps)


def call(c: Client, route: APIRoute):  # type: ignore[no-untyped-def]
    path = route.path.replace("{org_id}", "no-such-org")
    path = re.sub(r"\{\w+_id\}", lambda _: str(uuid.uuid4()), path).replace("{key}", "none")
    return c(next(iter(route.methods)), path, json={})


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_only_public_routes_work_without_signing_in(route: APIRoute, client) -> None:
    r = call(client(), route)
    if route.path.startswith(DIRECTORY):
        assert (r.status_code, r.json()["status"]) == (401, "401")
    elif route.path not in PUBLIC:
        assert (r.status_code, r.json()["code"]) == (401, "unauthenticated")


@pytest.fixture(scope="module")
def people(app):  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    org, out = make_org(), {}
    for role in ROLE_CAPS:
        tenant = org if role in ALLOWED_ROLES["client"] else "swift"
        c = Client(TestClient(app, base_url="https://app.test"))
        c.sign_in(make_user(tenant, role))
        assert c.token
        out[role] = c
    return out


@pytest.mark.parametrize("role", ROLE_CAPS)
def test_role_by_route_matrix(role: str, people) -> None:
    held = capabilities([role])
    for route in ROUTES:
        marker = markers(route)[0]
        if not isinstance(marker, Requires):
            continue
        r = call(people[role], route)
        refused = r.status_code == 403 and r.json()["code"] == "missing_capability"
        assert refused == (not held & set(marker.caps)), f"{role} on {route.path}: {r.text}"


@pytest.mark.parametrize(
    "route", [r for r in ROUTES if r.path in HOSTS or r.path.startswith(DIRECTORY)], ids=str
)
def test_no_persons_sign_in_opens_a_host_route(route: APIRoute, people) -> None:  # type: ignore[no-untyped-def]
    for person in people.values():
        assert call(person, route).status_code == 401


def test_schema_names_are_unique() -> None:
    """Two schemas with one name change the names in the generated client of both."""
    from app.main import describe

    assert [n for n in describe()["components"]["schemas"] if "__" in n] == []
