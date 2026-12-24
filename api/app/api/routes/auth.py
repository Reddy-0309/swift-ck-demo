from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response

from app.api.deps import client_ip, public, require_origin
from app.core.db import session_scope
from app.core.errors import Unauthenticated
from app.core.security import utcnow
from app.schemas import identity as s
from app.services import auth, limits, sso

router = APIRouter(prefix="/api/auth", tags=["auth"])
COOKIE = "__Host-swift_refresh"
Refresh = Annotated[str | None, Cookie(alias=COOKIE)]


def agent(request: Request) -> str:
    return request.headers.get("user-agent", "")


def _set_cookie(response: Response, issued: auth.Issued) -> None:
    if issued.refresh_token and issued.refresh_expires:
        response.set_cookie(
            COOKIE,
            issued.refresh_token,
            max_age=int((issued.refresh_expires - utcnow()).total_seconds()),
            httponly=True,
            secure=True,
            samesite="lax",
            path="/",
        )


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")


def _token(response: Response, issued: auth.Issued) -> s.TokenOut:
    _set_cookie(response, issued)
    return s.TokenOut(
        access_token=issued.access_token,
        expires_in=issued.expires_in,
        recovery_codes=issued.recovery_codes,
    )


def sign_in_out(response: Response, result: auth.Issued | auth.NextStep) -> s.SignInOut:
    if isinstance(result, auth.NextStep):
        return s.SignInOut.model_validate({"step": result.step, "challenge": result.challenge})
    return s.SignInOut(step="done", token=_token(response, result))


@router.post("/login", dependencies=[*public("Signing in"), Depends(require_origin)])
def login(body: s.SignIn, request: Request, response: Response) -> s.SignInOut:
    limits.hit(limits.SIGN_IN_IP, client_ip(request))
    sso.at_home(request.headers["origin"], body.org)
    with limits.wrong(limits.SIGN_IN_WRONG, client_ip(request)), session_scope(body.org) as db:
        result = auth.sign_in(
            db, body.login, body.password.get_secret_value(), user_agent=agent(request)
        )
    return sign_in_out(response, result)


@router.post(
    "/mfa/verify", dependencies=[*public("Second step of signing in"), Depends(require_origin)]
)
def mfa_verify(body: s.ChallengeCode, request: Request, response: Response) -> s.TokenOut:
    limits.hit(limits.SIGN_IN_IP, client_ip(request))
    tenant, user_id, _ = auth.challenge_tenant("verify", body.challenge)
    with limits.wrong(limits.SIGN_IN_WRONG, client_ip(request)), session_scope(tenant) as db:
        issued = auth.verify_mfa(db, user_id, body.code, user_agent=agent(request))
    return _token(response, issued)


@router.post("/mfa/enrol/begin", dependencies=public("The signed challenge proves the first step"))
def mfa_begin(body: s.Challenge, request: Request) -> s.EnrolOut:
    limits.hit(limits.CODE_IP, client_ip(request))
    tenant, user_id, _ = auth.challenge_tenant("enrol", body.challenge)
    with session_scope(tenant) as db:
        secret, url = auth.begin_enrolment(db, user_id)
    return s.EnrolOut(secret=secret, otpauth_url=url)


@router.post(
    "/mfa/enrol/confirm",
    dependencies=[*public("The signed challenge proves the first step"), Depends(require_origin)],
)
def mfa_confirm(body: s.ChallengeCode, request: Request, response: Response) -> s.TokenOut:
    limits.hit(limits.CODE_IP, client_ip(request))
    tenant, user_id, session_id = auth.challenge_tenant("enrol", body.challenge)
    with session_scope(tenant) as db:
        issued = auth.confirm_enrolment(
            db, user_id, body.code, session_id, user_agent=agent(request)
        )
    return _token(response, issued)


@router.post("/refresh", dependencies=[*public("Uses the refresh cookie"), Depends(require_origin)])
def refresh(request: Request, response: Response, cookie: Refresh = None) -> s.TokenOut:
    limits.hit(limits.REFRESH_IP, client_ip(request))
    parsed = auth.split_refresh(cookie or "")
    if parsed is None:
        raise Unauthenticated("Sign in to continue")
    tenant, session_id, secret = parsed
    with session_scope(tenant) as db:
        issued = auth.refresh(db, session_id, secret)
    return _token(response, issued)


@router.post(
    "/logout",
    status_code=204,
    dependencies=[*public("Works even when the access token has expired"), Depends(require_origin)],
)
def logout(response: Response, cookie: Refresh = None) -> None:
    if parsed := auth.split_refresh(cookie or ""):
        with session_scope(parsed[0]) as db:
            auth.sign_out(db, parsed[1], parsed[2])
    _clear_cookie(response)


@router.post("/forgot", status_code=202, dependencies=public("The person cannot sign in"))
def forgot(body: s.Forgot, request: Request) -> None:
    limits.hit(limits.CODE_IP, client_ip(request))
    limits.hit(limits.FORGOT_LOGIN, f"{body.org}/{body.login.lower()}")
    with session_scope(body.org) as db:
        auth.forgot_password(db, body.login)


@router.post("/activate", status_code=204, dependencies=public("The one-time code is the proof"))
def activate(body: s.Activate, request: Request) -> None:
    limits.hit(limits.CODE_IP, client_ip(request))
    with session_scope(body.org) as db:
        auth.activate(db, body.login, body.code, body.password.get_secret_value())
