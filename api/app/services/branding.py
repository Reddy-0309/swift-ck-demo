"""White label: logo, colours, sender name and the words of the portal, for one client."""

from __future__ import annotations

from email.utils import parseaddr

from app.adapters.storage import private_storage
from app.core import audit
from app.core.config import SUPPORTED_LANGUAGES, get_settings
from app.core.db import TENANT_ID, TenantSession, session_scope
from app.core.errors import Conflict, Invalid
from app.core.principal import Principal
from app.models import Branding, Organisation
from app.repositories import branding as store
from app.repositories import identity, ops
from app.schemas import branding as b
from app.services import limits, orgs, sso, uploads

DEFAULT = "#1F4E79"
MAX_LOGO = 1024 * 1024
#: Shown in a page that is open for a while.
LOGO_TTL = 3600


def _portal(db: TenantSession, org: Organisation, row: Branding | None) -> b.PortalOut:
    logo = ops.upload(db, row.logo_upload_id) if row and row.logo_upload_id else None
    url = None
    if logo and logo.status == "ready" and logo.object_key:
        url = private_storage().presign_view(logo.object_key, logo.media_type or "", LOGO_TTL)
    return b.PortalOut(
        known=True, name=org.name, default_language=org.default_language,
        brand_colour=org.brand_colour,
        accent_colour=(row.accent_colour if row else None) or org.brand_colour,
        logo_url=url, words=row.words if row else {}, sso=sso.offered(db),
    )  # fmt: skip


def public(org_id: str, ip: str) -> b.PortalOut:
    """For the sign-in page, before anybody has signed in."""
    limits.hit(limits.PORTAL_IP, ip)
    if TENANT_ID.match(org_id):
        with session_scope(org_id) as db:
            org = identity.organisation(db)
            if org and org.active:
                return _portal(db, org, store.get(db))
    return b.PortalOut(
        known=False, name="", default_language="en", brand_colour=DEFAULT, accent_colour=DEFAULT,
        logo_url=None, words={}, sso=False,
    )  # fmt: skip


def at(origin: str, ip: str) -> b.PortalHere:
    """The browser says which address it opened. Any answer is one that ``public`` also gives."""
    org = get_settings().portal_org(origin)
    return b.PortalHere(org=org, portal=public(org, ip) if org else None)


def shown(db: TenantSession) -> b.PortalOut:
    return _portal(db, orgs.current(db), store.get(db))


def settings(db: TenantSession) -> b.BrandingOut:
    org, row = orgs.current(db), store.get(db)
    s = get_settings()
    return b.BrandingOut(
        **_portal(db, org, row).model_dump(),
        logo_upload_id=row.logo_upload_id if row else None,
        sender_name=row.sender_name if row else "",
        sender_address=parseaddr(s.smtp_from)[1],
        portal_url=s.portal_origin(org.id) if s.portal_domain else None,
        row_version=row.row_version if row else 0,
    )


def save(db: TenantSession, who: Principal, body: b.BrandingIn) -> None:
    org = identity.organisation(db, lock=True)
    assert org is not None
    row = store.get(db, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    orgs.check_colour(body.brand_colour)
    if body.accent_colour:
        orgs.check_colour(body.accent_colour)
    if set(body.words) - set(SUPPORTED_LANGUAGES):
        raise Invalid("Unsupported language", code="unsupported_language")
    if row is None:
        row = Branding(tenant_id=db.tenant_id)
        db.add(row)
    if body.logo_upload_id and body.logo_upload_id != row.logo_upload_id:
        logo = uploads.get(db, who, body.logo_upload_id)
        if logo.kind != "image" or logo.status != "ready":
            raise Invalid("This picture is not ready", code="invalid_upload")
        if logo.size > MAX_LOGO:
            raise Invalid("A logo can have up to 1 MB", code="logo_too_large")
    words = {
        language: said.model_dump()
        for language, said in body.words.items()
        if any(said.model_dump().values())
    }
    new = {
        "accent_colour": body.accent_colour, "logo_upload_id": body.logo_upload_id,
        "sender_name": body.sender_name, "words": words,
    }  # fmt: skip
    changed = [k for k, v in new.items() if getattr(row, k) != v]
    for key in changed:
        setattr(row, key, new[key])
    if org.brand_colour != body.brand_colour:
        org.brand_colour = body.brand_colour
        changed.append("brand_colour")
    db.flush()
    if changed:
        audit.record(
            db, "branding.changed", entity_type="organisation", entity_id=org.id,
            actor_ref=who.actor_ref, fields=sorted(changed),
        )  # fmt: skip


def sender(db: TenantSession) -> str:
    row = store.get(db)
    return row.sender_name if row else ""
