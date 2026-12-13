"""Single sign-on: the public sign-in steps, and an organisation's own settings for it."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.config import get_settings
from app.core.errors import DomainError, NotFound, ValidationFailed
from app.core.security import Capability, issue_token
from app.models import Organisation, OrgKind, SsoConnection
from app.services import sso
from app.services.common import audit

router = APIRouter(tags=["sso"])


def _origin(request: Request) -> str:
    """The address the person's browser is using, even behind a proxy. ``SCK_PUBLIC_URL`` wins when
    it is set, because a rewrite can hide the original host from the API."""
    configured = get_settings().public_url.rstrip("/")
    if configured:
        return configured
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    if host.split(":")[0] in {"localhost", "127.0.0.1"}:
        proto = request.url.scheme
    return f"{proto}://{host}"


def _redirect_uri(request: Request) -> str:
    return f"{_origin(request)}/api/auth/sso/callback"


# --------------------------------------------------------------------------- public steps


@router.get("/auth/sso/{org}/status")
def status(org: str, db: DB) -> dict:
    o = db.get(Organisation, org)
    c = sso.connection(db, org)
    return {"enabled": bool(o and o.active and sso.is_ready(c)), "name": o.name if o else ""}


@router.get("/auth/sso/callback", include_in_schema=False)
def callback(
    request: Request, db: DB, code: str = "", state: str = "", error: str = ""
) -> RedirectResponse:
    def back(message: str) -> RedirectResponse:
        return RedirectResponse(f"/signin?sso_error={quote(message)}", status_code=303)

    if error or not code or not state:
        return back("Sign-in was cancelled or the provider reported a problem.")
    try:
        user, tenant = sso.complete(db, code, state)
        audit(
            db,
            actor=sso.principal_for(user),
            tenant_id=tenant,
            action="auth.sso_signin",
            entity_type="user",
            entity_id=user.id,
        )
        db.commit()
    except DomainError as exc:
        db.rollback()
        return back(exc.message)
    token = issue_token(sso.principal_for(user))
    return RedirectResponse(f"/sso/complete#token={token}", status_code=303)


@router.get("/auth/sso/{org}/start", include_in_schema=False)
def start(org: str, request: Request, db: DB) -> RedirectResponse:
    c = sso.connection(db, org)
    o = db.get(Organisation, org)
    if not (o and o.active and sso.is_ready(c)):
        raise NotFound("Single sign-on is not set up for this organisation")
    assert c is not None
    return RedirectResponse(sso.begin(c, _redirect_uri(request)), status_code=303)


# --------------------------------------------------------------------------- settings


class SsoIn(BaseModel):
    enabled: bool = False
    issuer: str = Field(default="", max_length=300)
    client_id: str = Field(default="", max_length=200)
    client_secret: str | None = Field(default=None, max_length=500)  # blank keeps the saved one
    email_domains: list[str] = Field(default_factory=list, max_length=20)
    default_role: str = "worker"
    default_work_role: str | None = Field(default=None, max_length=64)
    auto_provision: bool = True


def _view(c: SsoConnection | None, request: Request) -> dict:
    return {
        "enabled": bool(c and c.enabled),
        "issuer": c.issuer if c else "",
        "client_id": c.client_id if c else "",
        "has_secret": bool(c and c.client_secret_enc),
        "email_domains": c.email_domains if c else [],
        "default_role": c.default_role if c else "worker",
        "default_work_role": c.default_work_role if c else None,
        "auto_provision": c.auto_provision if c else True,
        "redirect_uri": _redirect_uri(request),
    }


manage = requires(Capability.USER_MANAGE)


def _client_org(db: DB, tenant_id: str) -> Organisation:
    org = db.get(Organisation, tenant_id)
    if org is None or org.kind != OrgKind.CLIENT:
        raise ValidationFailed("Single sign-on is set up for client organisations")
    return org


@router.get("/sso", dependencies=[manage])
def get_sso(request: Request, db: DB, principal: CurrentPrincipal) -> dict:
    _client_org(db, principal.tenant_id)
    return _view(sso.connection(db, principal.tenant_id), request)


@router.put("/sso", dependencies=[manage])
def put_sso(body: SsoIn, request: Request, db: DB, principal: CurrentPrincipal) -> dict:
    _client_org(db, principal.tenant_id)
    if body.default_role not in sso.CLIENT_ROLES:
        raise ValidationFailed(
            "New people can be given the worker, learning lead or client admin role"
        )
    if body.enabled and not (body.issuer.strip() and body.client_id.strip()):
        raise ValidationFailed("Enter the provider address and client ID before switching it on")
    if body.default_role == "worker" and body.enabled and not body.default_work_role:
        raise ValidationFailed("Choose the work role new people start with")
    c = sso.connection(db, principal.tenant_id)
    if c is None:
        c = SsoConnection(tenant_id=principal.tenant_id)
        db.add(c)
    if body.issuer.strip():
        sso._safe_url(body.issuer.strip())
    c.enabled = body.enabled
    c.issuer = body.issuer.strip().rstrip("/")
    c.client_id = body.client_id.strip()
    if body.client_secret:
        c.client_secret_enc = sso.seal(body.client_secret)
    c.email_domains = [d.strip().lower().lstrip("@") for d in body.email_domains if d.strip()]
    c.default_role = body.default_role
    c.default_work_role = body.default_work_role or None
    c.auto_provision = body.auto_provision
    sso.stamp(c)
    if body.enabled:
        sso.discover(c.issuer)  # refuse to switch on something that cannot work
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="sso.updated",
        entity_type="organisation",
        entity_id=principal.tenant_id,
        enabled=body.enabled,
    )
    db.commit()
    return _view(c, request)


@router.post("/sso/test", dependencies=[manage])
def test_sso(body: SsoIn, db: DB, principal: CurrentPrincipal) -> dict:
    """Check the provider answers and describes itself the way we expect."""
    _client_org(db, principal.tenant_id)
    if not body.issuer.strip():
        raise ValidationFailed("Enter the provider address first")
    sso._discovery_cache.pop(body.issuer.strip().rstrip("/"), None)
    doc = sso.discover(body.issuer.strip())
    return {
        "ok": True,
        "issuer": doc["issuer"],
        "authorization_endpoint": doc["authorization_endpoint"],
    }
