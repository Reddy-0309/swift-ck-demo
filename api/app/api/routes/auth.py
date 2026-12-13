from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal
from app.core.config import get_settings
from app.core.errors import Forbidden
from app.core.security import AuthError, Principal, issue_token, verify_password
from app.models import Organisation, User
from app.services.common import pseudonym

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(default="swift", min_length=1, max_length=64)


def _brand(db, tenant_id: str) -> dict:
    org = db.get(Organisation, tenant_id)
    return {
        "name": org.name if org else "",
        "short_name": org.short_name if org else "",
        "colour": org.colour if org else "#1f4f99",
        "logo": org.logo if org else None,
    }


def _me(principal: Principal, db=None) -> dict:
    return {
        "user_id": principal.user_id,
        "tenant_id": principal.tenant_id,
        "home_org": principal.home_org or principal.tenant_id,
        "is_swift_staff": principal.is_swift_staff,
        "display_name": principal.display_name,
        "roles": list(principal.roles),
        "work_role": principal.work_role,
        "capabilities": sorted(c.value for c in principal.capabilities),
        "actor": pseudonym(principal.user_id),
        "brand": _brand(db, principal.tenant_id) if db is not None else None,
    }


@router.post("/login")
def login(body: LoginRequest, db: DB) -> dict:
    user = db.scalar(
        select(User).where(
            User.tenant_id == body.tenant_id, User.username == body.username.strip().lower()
        )
    )
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        raise AuthError("Invalid username or password")
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        home_org=user.tenant_id,
        display_name=user.display_name,
        roles=tuple(user.roles),
        work_role=user.work_role,
    )
    return {
        "access_token": issue_token(principal),
        "token_type": "bearer",
        "user": _me(principal, db),
    }


@router.get("/me")
def me(principal: CurrentPrincipal, db: DB) -> dict:
    return _me(principal, db)


@router.get("/demo-users")
def demo_users(db: DB) -> list[dict]:
    """Synthetic sign-in personas grouped by organisation. Off in production unless enabled."""
    settings = get_settings()
    if settings.environment == "production" and not settings.demo_login:
        raise Forbidden("Demo users are not available in production")
    orgs = db.scalars(select(Organisation).where(Organisation.active)).all()
    users = db.scalars(select(User).where(User.active).order_by(User.username)).all()
    by_org: dict[str, list[dict]] = {}
    for u in users:
        by_org.setdefault(u.tenant_id, []).append(
            {
                "username": u.username,
                "display_name": u.display_name,
                "roles": u.roles,
                "work_role": u.work_role,
            }
        )
    ordered = sorted(orgs, key=lambda o: (o.key != settings.swift_org, o.name))
    return [
        {
            "org": o.key,
            "name": o.name,
            "short_name": o.short_name,
            "kind": o.kind.value,
            "colour": o.colour,
            "users": by_org.get(o.key, []),
        }
        for o in ordered
    ]
