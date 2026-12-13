"""People in an organisation: Swift staff manage any working organisation; a client admin manages
only their own organisation's client-side roles."""

from __future__ import annotations

import re

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.security import Capability, PlatformRole, hash_password
from app.models import Organisation, OrgKind, User
from app.services.common import audit

router = APIRouter(tags=["users"])

CLIENT_ROLES = {PlatformRole.CLIENT_ADMIN, PlatformRole.LEARNING_LEAD, PlatformRole.WORKER}
SWIFT_ROLES = set(PlatformRole) - CLIENT_ROLES


def _allowed_roles(db: DB, principal: CurrentPrincipal) -> set[PlatformRole]:
    org = db.get(Organisation, principal.tenant_id)
    if org is None:
        raise NotFound("Organisation not found")
    return SWIFT_ROLES if org.kind == OrgKind.SWIFT else CLIENT_ROLES


def _view(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "roles": u.roles,
        "work_role": u.work_role,
        "email": u.email,
        "sso": bool(u.external_id),
        "active": u.active,
        "created_at": u.created_at,
    }


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    display_name: str = Field(min_length=1, max_length=128)
    role: PlatformRole
    work_role: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)


class UserPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    role: PlatformRole | None = None
    work_role: str | None = Field(default=None, max_length=64)
    active: bool | None = None
    email: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, min_length=8, max_length=128)


@router.get("/users", dependencies=[requires(Capability.USER_MANAGE)])
def list_users(db: DB, principal: CurrentPrincipal) -> dict:
    rows = db.scalars(
        select(User).where(User.tenant_id == principal.tenant_id).order_by(User.display_name)
    ).all()
    return {
        "users": [_view(u) for u in rows],
        "assignable_roles": sorted(r.value for r in _allowed_roles(db, principal)),
    }


@router.post("/users", status_code=201, dependencies=[requires(Capability.USER_MANAGE)])
def create_user(body: UserIn, db: DB, principal: CurrentPrincipal) -> dict:
    if body.role not in _allowed_roles(db, principal):
        raise Forbidden(f"Role '{body.role.value}' cannot be assigned in this organisation")
    if not principal.is_swift_staff and body.role == PlatformRole.WORKER and not body.work_role:
        raise ValidationFailed("A worker needs a work role so the right guides are offered")
    exists = db.scalar(
        select(User.id).where(User.tenant_id == principal.tenant_id, User.username == body.username)
    )
    if exists:
        raise Conflict(f"Username '{body.username}' is already in use")
    user = User(
        tenant_id=principal.tenant_id,
        username=body.username,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        roles=[body.role.value],
        work_role=body.work_role,
        email=body.email.lower() if body.email else None,
    )
    db.add(user)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        username=user.username,
        role=body.role.value,
    )
    return _view(user)


@router.patch("/users/{user_id}", dependencies=[requires(Capability.USER_MANAGE)])
def update_user(user_id: str, body: UserPatch, db: DB, principal: CurrentPrincipal) -> dict:
    user = db.get(User, user_id)
    if user is None or user.tenant_id != principal.tenant_id:
        raise NotFound("User not found")
    changes: dict[str, object] = {}
    if body.role is not None:
        if body.role not in _allowed_roles(db, principal):
            raise Forbidden(f"Role '{body.role.value}' cannot be assigned in this organisation")
        if user.id == principal.user_id:
            raise ValidationFailed("You cannot change your own role")
        user.roles = [body.role.value]
        changes["role"] = body.role.value
    if body.active is not None:
        if user.id == principal.user_id and not body.active:
            raise ValidationFailed("You cannot deactivate yourself")
        user.active = body.active
        changes["active"] = body.active
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.work_role is not None:
        user.work_role = body.work_role or None
        changes["work_role"] = user.work_role
    if body.email is not None:
        email = body.email.strip().lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValidationFailed("That email address does not look right")
        user.email = email or None
    if body.password is not None:
        user.password_hash = hash_password(body.password)
        changes["password_reset"] = True
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        **changes,
    )
    return _view(user)
