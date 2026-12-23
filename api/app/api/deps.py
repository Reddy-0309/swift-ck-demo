from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends, Request

from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import TenantSession, session_scope
from app.core.errors import Forbidden, Unauthenticated
from app.core.principal import Principal
from app.core.security import read_access
from app.services import auth


def client_ip(request: Request) -> str:
    """The nearest address our own proxies did not add. Clients can write the rest."""
    hops = get_settings().trusted_proxy_hops
    chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops and len(chain) >= hops:
        return chain[-hops]
    return request.client.host if request.client else "unknown"


def require_origin(request: Request) -> None:
    """Cookie routes only: the content origin is the same site, so SameSite is not enough."""
    if request.headers.get("origin") not in get_settings().origins:
        raise Forbidden("This request came from an unexpected address", code="bad_origin")


def principal(request: Request) -> Principal:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    claims = read_access(token) if scheme.lower() == "bearer" else None
    if claims is None:
        raise Unauthenticated("Sign in to continue")
    who = auth.authenticate(claims, request.headers.get("x-org"))
    request.state.tenant_id = who.tenant_id
    return who


CurrentUser = Annotated[Principal, Depends(principal)]


def _acting(who: CurrentUser) -> Iterator[TenantSession]:
    with session_scope(who.tenant_id) as db:
        yield db


def _home(who: CurrentUser) -> Iterator[TenantSession]:
    with session_scope(who.home_tenant) as db:
        yield db


# "function" scope commits before the response is sent, so a failed commit is never reported
# as done.
#: The organisation the request works in.
DB = Annotated[TenantSession, Depends(_acting, scope="function")]
#: The signed-in person's own organisation: their account, sessions and assignments.
HomeDB = Annotated[TenantSession, Depends(_home, scope="function")]


class Requires:
    """Declares the capability a route needs. Any one of several is enough."""

    def __init__(self, *caps: Cap, home_only: bool = False) -> None:
        self.caps, self.home_only = caps, home_only

    def __call__(self, who: CurrentUser) -> None:
        who.require(*self.caps)
        if self.home_only and not who.is_home:
            raise Forbidden("Return to your own organisation first", code="home_only")


class Public:
    """Declares that a route needs no sign-in, with the reason. The route scan test reads it."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def __call__(self) -> None:
        return None


class SignedIn:
    """Any signed-in person, acting on their own account."""

    def __call__(self, who: CurrentUser) -> None:
        return None


def needs(*caps: Cap, home_only: bool = False) -> list[Any]:
    return [Depends(Requires(*caps, home_only=home_only))]


def public(reason: str) -> list[Any]:
    return [Depends(Public(reason))]


signed_in: list[Any] = [Depends(SignedIn())]
Marker = Requires | Public | SignedIn
