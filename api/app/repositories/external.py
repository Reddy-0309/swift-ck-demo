"""Queries for people and groups from a client's own systems."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update

from app.core.db import TenantSession
from app.models import (
    ExternalIdentity,
    Group,
    ScimGroup,
    ScimToken,
    ScimUser,
    SignInAttempt,
    SsoConnection,
    User,
)


def connection(db: TenantSession, *, lock: bool = False) -> SsoConnection | None:
    q = select(SsoConnection).where(SsoConnection.tenant_id == db.tenant_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def identity(db: TenantSession, kind: str, issuer: str, subject: str) -> ExternalIdentity | None:
    return db.scalars(
        select(ExternalIdentity).where(
            ExternalIdentity.tenant_id == db.tenant_id,
            ExternalIdentity.kind == kind,
            ExternalIdentity.issuer == issuer,
            ExternalIdentity.subject == subject,
        )
    ).one_or_none()


def identities(db: TenantSession, user_id: uuid.UUID) -> Sequence[ExternalIdentity]:
    return db.scalars(
        select(ExternalIdentity)
        .where(ExternalIdentity.tenant_id == db.tenant_id, ExternalIdentity.user_id == user_id)
        .order_by(ExternalIdentity.created_at)
    ).all()


def forget_attempts(db: TenantSession, now: datetime) -> None:
    db.execute(
        delete(SignInAttempt).where(
            SignInAttempt.tenant_id == db.tenant_id,
            SignInAttempt.expires_at < now - timedelta(days=1),
        )
    )


# ---------------------------------------------------------------------------- directory


def token(db: TenantSession, *, token_id: uuid.UUID | None = None) -> ScimToken | None:
    q = select(ScimToken).where(ScimToken.tenant_id == db.tenant_id, ScimToken.revoked_at.is_(None))
    if token_id:
        q = q.where(ScimToken.id == token_id)
    return db.scalars(q).one_or_none()


def token_used(db: TenantSession, token_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(ScimToken)
        .where(ScimToken.tenant_id == db.tenant_id, ScimToken.id == token_id)
        .values(last_used_at=now)
    )


def scim_user(db: TenantSession, user_id: uuid.UUID) -> ScimUser | None:
    return db.scalars(
        select(ScimUser).where(ScimUser.tenant_id == db.tenant_id, ScimUser.user_id == user_id)
    ).one_or_none()


def scim_user_by_external(db: TenantSession, external_ids: list[str]) -> Sequence[ScimUser]:
    return db.scalars(
        select(ScimUser).where(
            ScimUser.tenant_id == db.tenant_id,
            ScimUser.external_id.in_(external_ids),
            ScimUser.deleted_at.is_(None),
        )
    ).all()


def directory_users(
    db: TenantSession,
    *,
    user_id: uuid.UUID | None = None,
    login: str | None = None,
    external_id: str | None = None,
    email: str | None = None,
    offset: int = 0,
    limit: int = 1,
) -> tuple[Sequence[tuple[User, ScimUser | None]], int]:
    """Everybody whom the directory has not removed."""
    q = (
        select(User, ScimUser)
        .outerjoin(ScimUser, (ScimUser.tenant_id == User.tenant_id) & (ScimUser.user_id == User.id))
        .where(User.tenant_id == db.tenant_id, ScimUser.deleted_at.is_(None))
    )
    if user_id:
        q = q.where(User.id == user_id)
    if login is not None:
        q = q.where(func.lower(User.login_id) == login.lower())
    if external_id is not None:
        q = q.where(ScimUser.external_id == external_id)
    if email is not None:
        q = q.where(func.lower(User.email) == email.lower())
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    found = db.execute(q.order_by(User.created_at, User.id).offset(offset).limit(limit)).all()
    return [(u, s) for u, s in found], total


def directory_groups(
    db: TenantSession,
    *,
    group_id: uuid.UUID | None = None,
    name: str | None = None,
    external_id: str | None = None,
    offset: int = 0,
    limit: int = 1,
) -> tuple[Sequence[tuple[Group, ScimGroup]], int]:
    """Only groups that the directory made."""
    q = (
        select(Group, ScimGroup)
        .join(
            ScimGroup, (ScimGroup.tenant_id == Group.tenant_id) & (ScimGroup.group_id == Group.id)
        )
        .where(Group.tenant_id == db.tenant_id)
    )
    if group_id:
        q = q.where(Group.id == group_id)
    if name is not None:
        q = q.where(func.lower(Group.name) == name.lower())
    if external_id is not None:
        q = q.where(ScimGroup.external_id == external_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    found = db.execute(q.order_by(Group.created_at, Group.id).offset(offset).limit(limit)).all()
    return [(g, s) for g, s in found], total


def kept_groups(db: TenantSession) -> set[uuid.UUID]:
    return set(db.scalars(select(ScimGroup.group_id).where(ScimGroup.tenant_id == db.tenant_id)))
