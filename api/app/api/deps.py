"""Request dependencies: database session and the verified principal."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import Forbidden
from app.core.security import AuthError, Capability, Principal, decode_token
from app.models import Organisation, OrgKind, User

DB = Annotated[Session, Depends(get_db)]


def current_principal(
    db: DB,
    authorization: Annotated[str | None, Header()] = None,
    x_org: Annotated[str | None, Header()] = None,
) -> Principal:
    """Verify the bearer token, then resolve the organisation the request works on.

    Client staff and workers always work on their own organisation. Swift staff choose a
    client with ``X-Org``; every query downstream is filtered on that organisation.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Missing bearer token")
    principal = decode_token(authorization.split(" ", 1)[1].strip())
    user = db.get(User, principal.user_id)
    if user is None or not user.active or user.tenant_id != principal.home_org:
        raise AuthError("User is not active")
    if not principal.is_swift_staff:
        if x_org and x_org != principal.home_org:
            raise Forbidden("This account can only work on its own organisation")
        return principal
    org_key = x_org or db.scalar(
        select(Organisation.key)
        .where(Organisation.kind == OrgKind.CLIENT, Organisation.active)
        .order_by(Organisation.created_at, Organisation.key)
        .limit(1)
    )
    if org_key is None:
        return principal
    org = db.get(Organisation, org_key)
    if (
        org is None
        or not org.active
        or (org.kind != OrgKind.CLIENT and org.key != get_settings().swift_org)
    ):
        raise Forbidden(f"Unknown organisation '{org_key}'")
    return replace(principal, tenant_id=org.key)


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def requires(capability: Capability):
    def _check(principal: CurrentPrincipal) -> Principal:
        if not principal.can(capability):
            raise Forbidden(f"Missing capability '{capability.value}'")
        return principal

    return Depends(_check)
