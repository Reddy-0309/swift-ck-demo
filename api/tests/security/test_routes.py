"""Every route says who may call it, and every role is tried on every route."""

from __future__ import annotations

import uuid

import pytest
from fastapi.routing import APIRoute

from app.api.deps import Public, Requires, SignedIn
from app.core.capabilities import ALLOWED_ROLES, ROLE_CAPS, Cap, capabilities
from app.main import ROUTERS
from tests.conftest import Client, make_org, make_user

ROUTES = [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]
IDS = [f"{next(iter(r.methods))} {r.path}" for r in ROUTES]
#: A route may be public only if it is listed here too.
PUBLIC = {
    "/api/auth/login",
    "/api/auth/mfa/verify",
    "/api/auth/mfa/enrol/begin",
    "/api/auth/mfa/enrol/confirm",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/auth/forgot",
    "/api/auth/activate",
    "/api/health/live",
    "/api/health/ready",
}


def markers(route: APIRoute) -> list[Requires | Public | SignedIn]:
    return [
        d.dependency
        for d in route.dependencies
        if isinstance(d.dependency, Requires | Public | SignedIn)
    ]


def test_the_scan_sees_every_route(app) -> None:
    served = {(m, p) for p, ops in app.openapi()["paths"].items() for m in ops}
    assert served == {(next(iter(r.methods)).lower(), r.path) for r in ROUTES}


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_each_route_declares_who_may_call_it(route: APIRoute) -> None:
    found = markers(route)
    assert len(found) == 1, "declare exactly one of needs(...), signed_in or public(...)"
    marker = found[0]
    assert isinstance(marker, Public) == (route.path in PUBLIC)
    if isinstance(marker, Public):
        assert len(marker.reason) > 5
    if isinstance(marker, Requires):
        assert marker.caps
        assert all(isinstance(c, Cap) for c in marker.caps)


def call(c: Client, route: APIRoute):  # type: ignore[no-untyped-def]
    path = route.path.replace("{org_id}", "no-such-org")
    for name in ("user_id", "session_id", "upload_id"):
        path = path.replace(f"{{{name}}}", str(uuid.uuid4()))
    return c(next(iter(route.methods)), path, json={})


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_only_public_routes_work_without_signing_in(route: APIRoute, client) -> None:
    r = call(client(), route)
    if route.path not in PUBLIC:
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
