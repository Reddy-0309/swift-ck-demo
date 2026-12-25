"""Who someone is and which languages they are qualified in, wherever their account lives."""

from __future__ import annotations

from app.core.capabilities import ROLE_CAPS, Cap
from app.core.config import SUPPORTED_LANGUAGES, SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Forbidden, Invalid
from app.core.principal import Principal
from app.repositories import identity


def check_language(language: str) -> str:
    if language not in SUPPORTED_LANGUAGES:
        raise Invalid("This language is not supported", code="invalid_language")
    return language


def languages(db: TenantSession, who: Principal) -> frozenset[str]:
    """Recorded on the account in the person's own organisation. A role alone is not enough."""
    with tenant_scope(db, who.home_tenant):
        return frozenset(identity.languages(db, [who.user_id]).get(who.user_id, []))


def require_language(db: TenantSession, who: Principal, language: str) -> None:
    if language not in languages(db, who):
        raise Forbidden(
            "Your account is not marked as qualified in this language", code="not_qualified"
        )


def names(db: TenantSession, refs: set[str]) -> dict[str, str]:
    """Swift staff work in client organisations, so their names are looked up in their own."""
    found = identity.names_by_ref(db, refs)
    if (rest := refs - found.keys()) and db.tenant_id != SWIFT_TENANT:
        with tenant_scope(db, SWIFT_TENANT):
            found |= identity.names_by_ref(db, rest)
    return found


def work_role(db: TenantSession, who: Principal) -> tuple[str | None, bool]:
    """The role at work, and whether the person is under 18."""
    with tenant_scope(db, who.home_tenant):
        user = identity.user(db, who.user_id)
        return (user.work_role, user.is_minor) if user else (None, False)


def crew(db: TenantSession) -> list[tuple[str, str, list[str]]]:
    """The Swift people assigned to this client: reference, name and roles."""
    client = db.tenant_id
    with tenant_scope(db, SWIFT_TENANT):
        return [(str(u.actor_ref), u.display_name, u.roles) for u in identity.crew(db, client)]


def reach(db: TenantSession, ref: str) -> tuple[str, str] | None:
    """Name and address of somebody whom Swift assigned to this organisation."""
    client = db.tenant_id
    with tenant_scope(db, SWIFT_TENANT):
        for u in identity.crew(db, client):
            if str(u.actor_ref) == ref and u.email:
                return u.display_name, u.email
    return None


def holders(db: TenantSession, *caps: Cap) -> list[tuple[str, str]]:
    """Name and address of everybody with one of these: in this organisation, or assigned to it
    by Swift."""
    client = db.tenant_id
    roles = {r for r, has in ROLE_CAPS.items() if has & set(caps)}
    found = {u.id: u for r in roles for u in identity.with_role(db, r)}
    out = [(u.display_name, u.email) for u in found.values() if u.email]
    if client != SWIFT_TENANT:
        with tenant_scope(db, SWIFT_TENANT):
            out += [
                (u.display_name, u.email)
                for u in identity.crew(db, client)
                if u.email and roles & set(u.roles)
            ]
    return sorted(set(out))
