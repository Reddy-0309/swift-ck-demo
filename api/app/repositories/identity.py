"""Queries only. Every query filters by tenant as well as relying on row-level security."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, text, update

from app.core.db import TenantSession
from app.models import (
    OneTimeCode,
    Organisation,
    RecoveryCode,
    StaffAssignment,
    TotpDevice,
    User,
    UserLanguage,
    UserSession,
    UserStatus,
)


def organisation(db: TenantSession, *, lock: bool = False) -> Organisation | None:
    q = select(Organisation).where(Organisation.id == db.tenant_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def org_directory(db: TenantSession, ids: list[str] | None) -> Sequence[Any]:
    return db.execute(text("SELECT * FROM core.org_directory(:ids)"), {"ids": ids}).all()


def user(db: TenantSession, user_id: uuid.UUID, *, lock: bool = False) -> User | None:
    q = select(User).where(User.tenant_id == db.tenant_id, User.id == user_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def user_by_login(db: TenantSession, login_id: str) -> User | None:
    return db.scalars(
        select(User).where(
            User.tenant_id == db.tenant_id, func.lower(User.login_id) == login_id.strip().lower()
        )
    ).one_or_none()


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def users(
    db: TenantSession, *, search: str, status: str | None, limit: int, offset: int
) -> tuple[Sequence[User], int]:
    where = [User.tenant_id == db.tenant_id]
    where.append(User.status == status if status else User.status != "erased")
    if search:
        pattern = _like(search)
        where.append(
            or_(
                User.display_name.ilike(pattern),
                User.login_id.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(User).where(*where)) or 0
    rows = db.scalars(
        select(User)
        .where(*where)
        .order_by(func.lower(User.display_name), User.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return rows, total


def names_by_ref(db: TenantSession, refs: set[str]) -> dict[str, str]:
    if not refs:
        return {}
    rows = db.execute(
        select(User.actor_ref, User.display_name).where(
            User.tenant_id == db.tenant_id, User.actor_ref.in_([uuid.UUID(r) for r in refs])
        )
    ).all()
    return {str(ref): name for ref, name in rows}


def active_by_ref(db: TenantSession, ref: str) -> User | None:
    return db.scalars(
        select(User).where(
            User.tenant_id == db.tenant_id,
            User.actor_ref == uuid.UUID(ref),
            User.status == UserStatus.ACTIVE.value,
        )
    ).one_or_none()


def start_mfa_notice(db: TenantSession, user: User, due: datetime) -> None:
    """Without a new ``row_version``: a sign-in must not make an administrator's open form stale."""
    db.execute(
        update(User)
        .where(User.tenant_id == db.tenant_id, User.id == user.id, User.mfa_due_at.is_(None))
        .values(mfa_due_at=due, updated_at=User.updated_at)
        .execution_options(synchronize_session=False)
    )
    db.refresh(user, ["mfa_due_at"])


def other_active_admins(db: TenantSession, role: str, except_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.tenant_id == db.tenant_id,
                User.id != except_id,
                User.status == UserStatus.ACTIVE.value,
                User.roles.contains([role]),
            )
        )
        or 0
    )


def languages(db: TenantSession, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    out: dict[uuid.UUID, list[str]] = {}
    rows = db.execute(
        select(UserLanguage.user_id, UserLanguage.language)
        .where(UserLanguage.tenant_id == db.tenant_id, UserLanguage.user_id.in_(user_ids))
        .order_by(UserLanguage.language)
    )
    for user_id, language in rows:
        out.setdefault(user_id, []).append(language)
    return out


def replace_languages(db: TenantSession, user_id: uuid.UUID, values: list[str]) -> None:
    db.execute(
        delete(UserLanguage).where(
            UserLanguage.tenant_id == db.tenant_id, UserLanguage.user_id == user_id
        )
    )
    db.add_all(
        UserLanguage(tenant_id=db.tenant_id, user_id=user_id, language=v)
        for v in sorted(set(values))
    )


# --------------------------------------------------------------------------- sessions


def session(db: TenantSession, session_id: uuid.UUID, *, lock: bool = False) -> UserSession | None:
    q = select(UserSession).where(
        UserSession.tenant_id == db.tenant_id, UserSession.id == session_id
    )
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def note_delivered(db: TenantSession, row: UserSession) -> None:
    """Only for the refresh token that was read. A newer one may have replaced it by now."""
    db.execute(
        update(UserSession)
        .where(
            UserSession.tenant_id == db.tenant_id,
            UserSession.id == row.id,
            UserSession.refresh_hash == row.refresh_hash,
        )
        .values(delivered=True)
        .execution_options(synchronize_session=False)
    )


def live_sessions(db: TenantSession, user_id: uuid.UUID, now: datetime) -> Sequence[UserSession]:
    return db.scalars(
        select(UserSession)
        .where(
            UserSession.tenant_id == db.tenant_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
        .order_by(UserSession.last_seen_at.desc())
    ).all()


def revoke_sessions(
    db: TenantSession, user_id: uuid.UUID, now: datetime, *, keep: uuid.UUID | None = None
) -> None:
    q = update(UserSession).where(
        UserSession.tenant_id == db.tenant_id,
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    )
    if keep:
        q = q.where(UserSession.id != keep)
    db.execute(q.values(revoked_at=now))


# --------------------------------------------------------------------------- codes and MFA


def open_codes(db: TenantSession, user_id: uuid.UUID, now: datetime) -> Sequence[OneTimeCode]:
    return db.scalars(
        select(OneTimeCode)
        .where(
            OneTimeCode.tenant_id == db.tenant_id,
            OneTimeCode.user_id == user_id,
            OneTimeCode.used_at.is_(None),
            OneTimeCode.expires_at > now,
        )
        .with_for_update()
    ).all()


def totp(db: TenantSession, user_id: uuid.UUID, *, lock: bool = False) -> TotpDevice | None:
    q = select(TotpDevice).where(
        TotpDevice.tenant_id == db.tenant_id, TotpDevice.user_id == user_id
    )
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def recovery_codes(db: TenantSession, user_id: uuid.UUID) -> Sequence[RecoveryCode]:
    return db.scalars(
        select(RecoveryCode)
        .where(
            RecoveryCode.tenant_id == db.tenant_id,
            RecoveryCode.user_id == user_id,
            RecoveryCode.used_at.is_(None),
        )
        .with_for_update()
    ).all()


def clear_mfa(db: TenantSession, user_id: uuid.UUID) -> None:
    for model in (RecoveryCode, TotpDevice):
        db.execute(delete(model).where(model.tenant_id == db.tenant_id, model.user_id == user_id))


# --------------------------------------------------------------------------- staff


def assignment(db: TenantSession, user_id: uuid.UUID, client_id: str) -> StaffAssignment | None:
    return db.scalars(
        select(StaffAssignment).where(
            StaffAssignment.tenant_id == db.tenant_id,
            StaffAssignment.user_id == user_id,
            StaffAssignment.client_id == client_id,
        )
    ).one_or_none()


def assigned_clients(db: TenantSession, user_id: uuid.UUID) -> list[str]:
    return list(
        db.scalars(
            select(StaffAssignment.client_id).where(
                StaffAssignment.tenant_id == db.tenant_id, StaffAssignment.user_id == user_id
            )
        )
    )


def crew(db: TenantSession, client_id: str) -> Sequence[User]:
    """The Swift people who may enter a client. Runs in the Swift organisation."""
    return db.scalars(
        select(User)
        .join(
            StaffAssignment,
            (StaffAssignment.tenant_id == User.tenant_id) & (StaffAssignment.user_id == User.id),
        )
        .where(
            User.tenant_id == db.tenant_id,
            User.status == UserStatus.ACTIVE.value,
            StaffAssignment.client_id == client_id,
        )
        .order_by(func.lower(User.display_name), User.id)
    ).all()


def with_role(db: TenantSession, role: str) -> Sequence[User]:
    return db.scalars(
        select(User).where(
            User.tenant_id == db.tenant_id,
            User.status == UserStatus.ACTIVE.value,
            User.roles.contains([role]),
        )
    ).all()


def leave_org(db: TenantSession, user_id: uuid.UUID, client_id: str) -> None:
    db.execute(
        update(UserSession)
        .where(
            UserSession.tenant_id == db.tenant_id,
            UserSession.user_id == user_id,
            UserSession.active_org == client_id,
        )
        .values(active_org=None)
    )
