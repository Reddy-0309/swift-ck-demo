from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any
from zoneinfo import available_timezones

from sqlalchemy.exc import IntegrityError

from app.core import audit
from app.core.capabilities import ALLOWED_ROLES, Cap
from app.core.config import SUPPORTED_LANGUAGES, SWIFT_TENANT, get_settings
from app.core.db import TENANT_ID, TenantSession, tenant_scope
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Organisation, StaffAssignment, UserStatus
from app.repositories import identity as repo

BRAND = {"brand_colour"}
SETTINGS = {"name", "timezone", "default_language", "mfa_roles", "single_session", "active"}


def contrast_with_white(colour: str) -> float:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
        raise Invalid("Use a colour like #1F4E79", code="invalid_colour")

    def channel(i: int) -> float:
        c = int(colour[i : i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else float(((c + 0.055) / 1.055) ** 2.4)

    luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)
    return 1.05 / (luminance + 0.05)


def darker_until_readable(colour: str) -> str:
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    while contrast_with_white(colour) < 4.5:
        rgb = [int(c * 0.94) for c in rgb]
        colour = "#" + "".join(f"{c:02X}" for c in rgb)
    return colour


def check_colour(colour: str) -> None:
    if contrast_with_white(colour) < 4.5:
        raise Invalid(
            f"White text would be hard to read. Try {darker_until_readable(colour)}.",
            code="low_contrast",
        )


def _check(changes: dict[str, Any], kind: str) -> None:
    if colour := changes.get("brand_colour"):
        check_colour(colour)
    if (zone := changes.get("timezone")) and zone not in available_timezones():
        raise Invalid("Unknown timezone", code="invalid_timezone")
    if (lang := changes.get("default_language")) and lang not in SUPPORTED_LANGUAGES:
        raise Invalid("Unsupported language", code="unsupported_language")
    if set(changes.get("mfa_roles") or []) - ALLOWED_ROLES[kind]:
        raise Invalid("Unknown role", code="role_not_allowed")


def current(db: TenantSession) -> Organisation:
    org = repo.organisation(db)
    if org is None:
        raise NotFound("Organisation not found")
    return org


def create(
    db: TenantSession,
    actor: Principal | None,
    *,
    org_id: str,
    name: str,
    region: str,
    kind: str = "client",
    synthetic: bool = False,
    **settings: Any,
) -> Organisation:
    if not TENANT_ID.match(org_id):
        raise Invalid("Use 2 to 63 lower-case letters, digits or hyphens", code="invalid_code")
    _check(settings, kind)
    if get_settings().is_production and region != get_settings().region:
        # D-04: a label is not residency. Each region has its own deployment.
        raise Conflict(
            f"This deployment only holds data for {get_settings().region}", code="region"
        )
    org = Organisation(
        id=org_id, name=name.strip(), kind=kind, region=region, synthetic=synthetic, **settings
    )
    try:
        with tenant_scope(db, org_id):
            db.add(org)
            db.flush()
    except IntegrityError as exc:
        raise Conflict("That organisation code is already in use", code="org_taken") from exc
    audit.record(
        db,
        "org.created",
        entity_type="organisation",
        entity_id=org_id,
        tenant_id=org_id,
        actor_ref=actor.actor_ref if actor else None,
        kind=kind,
        region=region,
    )
    if actor:
        assign(db, actor, actor.user_id, org_id)
    return org


def update(
    db: TenantSession, actor: Principal, row_version: int, changes: dict[str, Any]
) -> Organisation:
    allowed = set(BRAND) if Cap.BRANDING_MANAGE in actor.caps else set()
    if Cap.ORG_MANAGE in actor.caps:
        allowed |= BRAND | SETTINGS
    if set(changes) - allowed:
        actor.require(Cap.ORG_MANAGE)
        raise Invalid("A field cannot be changed", code="invalid_field")
    org = repo.organisation(db, lock=True)
    if org is None:
        raise NotFound("Organisation not found")
    if org.row_version != row_version:
        raise Conflict("Someone else changed these settings. Reload and try again.", code="stale")
    _check(changes, org.kind)
    if org.id == SWIFT_TENANT and changes.get("active") is False:
        raise Conflict("Swift's own organisation cannot be closed", code="invalid_field")
    changed = sorted(k for k, v in changes.items() if getattr(org, k) != v)
    for key in changed:
        setattr(org, key, changes[key])
    if changed:
        audit.record(
            db,
            "org.updated",
            entity_type="organisation",
            entity_id=org.id,
            actor_ref=actor.actor_ref,
            fields=changed,
        )
    return org


# --------------------------------------------------------------------------- Swift staff


def visible(db: TenantSession, actor: Principal) -> tuple[Sequence[Any], set[str]]:
    """Clients a Swift person may enter; administrators also see the rest, to assign people."""
    mine = set(repo.assigned_clients(db, actor.user_id))
    ids = None if Cap.ORG_MANAGE in actor.caps else sorted(mine)
    return [o for o in repo.org_directory(db, ids) if o.kind == "client"], mine


def _client(db: TenantSession, client_id: str) -> Any:
    found = [o for o in repo.org_directory(db, [client_id]) if o.kind == "client"]
    if not found:
        raise NotFound("Organisation not found")
    return found[0]


def assign(db: TenantSession, actor: Principal, user_id: uuid.UUID, client_id: str) -> None:
    _client(db, client_id)
    user = repo.user(db, user_id)
    if user is None or user.status == UserStatus.DEACTIVATED:
        raise NotFound("User not found")
    if repo.assignment(db, user_id, client_id):
        return
    db.add(
        StaffAssignment(
            tenant_id=db.tenant_id, user_id=user_id, client_id=client_id, created_at=utcnow()
        )
    )
    audit.record(
        db,
        "staff.assigned",
        entity_type="user",
        entity_id=str(user_id),
        actor_ref=actor.actor_ref,
        client=client_id,
    )


def unassign(db: TenantSession, actor: Principal, user_id: uuid.UUID, client_id: str) -> None:
    row = repo.assignment(db, user_id, client_id)
    if row is None:
        raise NotFound("Assignment not found")
    db.delete(row)
    repo.leave_org(db, user_id, client_id)
    audit.record(
        db,
        "staff.unassigned",
        entity_type="user",
        entity_id=str(user_id),
        actor_ref=actor.actor_ref,
        client=client_id,
    )


def enter(db: TenantSession, actor: Principal, client_id: str) -> Any:
    """Move this session into one client. The client's own audit trail shows it."""
    if repo.assignment(db, actor.user_id, client_id) is None:
        raise NotFound("Organisation not found")
    org = _client(db, client_id)
    session = repo.session(db, actor.session_id, lock=True)
    if session is None:
        raise NotFound("Session not found")
    if session.active_org != client_id:
        session.active_org = client_id
        audit.record(
            db,
            "staff.entered",
            entity_type="organisation",
            entity_id=client_id,
            actor_ref=actor.actor_ref,
            tenant_id=client_id,
        )
    return org


def leave(db: TenantSession, actor: Principal) -> None:
    session = repo.session(db, actor.session_id, lock=True)
    if session:
        session.active_org = None
