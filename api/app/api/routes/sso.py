"""Single sign-on and the client's directory: settings, the trip to the provider, and back."""

from __future__ import annotations

import uuid
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse

from app.api.deps import (
    DB,
    CurrentUser,
    HomeDB,
    client_ip,
    needs,
    public,
    require_origin,
    signed_in,
)
from app.api.routes.auth import agent, sign_in_out
from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import DomainError
from app.schemas import external as e
from app.schemas import identity as s
from app.services import auth, limits, scim, sso

router = APIRouter(prefix="/api", tags=["sso"])
COOKIE = "__Host-swift_sso"
Held = Annotated[str | None, Cookie(alias=COOKIE)]
ADMIN = needs(Cap.SSO_MANAGE)


def _hold(response: Response, value: str) -> None:
    response.set_cookie(
        COOKIE, value, max_age=600, httponly=True, secure=True, samesite="lax", path="/"
    )


def _drop(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")


# ---------------------------------------------------------------------------- settings


@router.get("/connections", dependencies=ADMIN)
def settings(db: DB) -> e.DirectoryOut:
    return sso.shown(db)


@router.put("/connections/sso", status_code=204, dependencies=ADMIN)
def save(body: e.SsoIn, who: CurrentUser) -> None:
    auth.require_recent(who)
    sso.check_provider(body.issuer)
    with session_scope(who.tenant_id) as db:
        sso.save(db, who, body)


@router.post("/connections/scim-token", status_code=201, dependencies=ADMIN)
def new_token(who: CurrentUser, db: DB) -> e.ScimTokenOut:
    return e.ScimTokenOut(token=scim.new_token(db, who))


@router.delete("/connections/scim-token", status_code=204, dependencies=ADMIN)
def end_token(who: CurrentUser, db: DB) -> None:
    scim.end_token(db, who)


# ---------------------------------------------------------------------------- signing in


@router.post("/sso/start", dependencies=[*public("Signing in"), Depends(require_origin)])
def start(body: e.SsoStart, request: Request, response: Response) -> e.GoTo:
    limits.hit(limits.SSO_IP, client_ip(request))
    sso.at_home(request.headers["origin"], body.org)
    url, cookie = sso.start(body.org, request.headers["origin"])
    _hold(response, cookie)
    return e.GoTo(url=url)


@router.get(
    "/sso/callback",
    status_code=303,
    response_class=RedirectResponse,
    dependencies=public("The provider sends the browser here; state and cookie are the proof"),
)
def callback(
    request: Request,
    cookie: Held = None,
    state: Annotated[str, Query(max_length=300)] = "",
    code: Annotated[str, Query(max_length=4000)] = "",
    iss: Annotated[str | None, Query(max_length=500)] = None,
) -> RedirectResponse:
    """Always goes back to the app. The address holds a word for what went wrong, never a token."""
    origin = get_settings().app_origin
    try:
        limits.hit(limits.SSO_IP, client_ip(request))
        origin, purpose = sso.returned(state=state, code=code, issuer=iss, cookie=cookie or "")
        page = f"/sso?{urlencode({'result': purpose})}"
    except DomainError as exc:
        origin = sso.origin_of(state)
        page = f"/sso?{urlencode({'problem': exc.code})}"
    return RedirectResponse(origin + page, 303)


@router.post("/sso/finish", dependencies=[*public("Uses the cookie"), Depends(require_origin)])
def finish(request: Request, response: Response, cookie: Held = None) -> s.SignInOut:
    limits.hit(limits.SIGN_IN_IP, client_ip(request))
    result = sso.finish(cookie or "", user_agent=agent(request))
    _drop(response)
    return sign_in_out(response, result)


# ---------------------------------------------------------------------------- own account


@router.post("/me/sso", dependencies=[*signed_in, Depends(require_origin)])
def own_start(body: e.SsoOwn, who: CurrentUser, request: Request, response: Response) -> e.GoTo:
    limits.hit(limits.SSO_IP, client_ip(request))
    url, cookie = sso.start(
        who.home_tenant, request.headers["origin"], purpose=body.purpose, who=who
    )
    _hold(response, cookie)
    return e.GoTo(url=url)


@router.get("/me/sso", dependencies=signed_in)
def own(who: CurrentUser, db: HomeDB) -> list[e.IdentityOut]:
    return sso.own(db, who)


@router.delete("/me/sso/{identity_id}", status_code=204, dependencies=signed_in)
def unlink(identity_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    sso.unlink(db, who, identity_id)
