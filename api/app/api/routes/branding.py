"""A client's own look: public for the sign-in page, and settings for its administrators."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.deps import DB, CurrentUser, client_ip, needs, public, signed_in
from app.core.capabilities import Cap
from app.core.db import session_scope
from app.schemas import branding as b
from app.services import branding

router = APIRouter(prefix="/api", tags=["branding"])


@router.get("/portal/{org}", dependencies=public("The look of a client's sign-in page"))
def portal(org: str, request: Request) -> b.PortalOut:
    return branding.public(org, client_ip(request))


@router.get("/portal", dependencies=signed_in)
def own_portal(db: DB) -> b.PortalOut:
    return branding.shown(db)


@router.get("/branding", dependencies=needs(Cap.BRANDING_MANAGE))
def branding_settings(db: DB) -> b.BrandingOut:
    return branding.settings(db)


@router.put("/branding", dependencies=needs(Cap.BRANDING_MANAGE))
def save_branding(body: b.BrandingIn, who: CurrentUser) -> b.BrandingOut:
    with session_scope(who.tenant_id) as db:
        branding.save(db, who, body)
    with session_scope(who.tenant_id) as db:
        return branding.settings(db)
