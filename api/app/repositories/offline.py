from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import KnowledgeEvent, OfflineCopy, OfflinePhone, User


def phone(db: TenantSession, phone_id: uuid.UUID) -> OfflinePhone | None:
    return db.scalar(
        select(OfflinePhone).where(
            OfflinePhone.tenant_id == db.tenant_id, OfflinePhone.id == phone_id
        )
    )


def seen(
    db: TenantSession, phone_id: uuid.UUID, user_id: uuid.UUID, language: str, now: datetime
) -> None:
    values = {"user_id": user_id, "language": language, "synced_at": now}
    db.execute(
        insert(OfflinePhone)
        .values(tenant_id=db.tenant_id, id=phone_id, **values)
        .on_conflict_do_update(index_elements=["id"], set_=values)
    )


def hold(db: TenantSession, phone_id: uuid.UUID, versions: Iterable[uuid.UUID]) -> None:
    rows = [{"tenant_id": db.tenant_id, "phone_id": phone_id, "version_id": v} for v in versions]
    if rows:
        db.execute(insert(OfflineCopy).values(rows).on_conflict_do_nothing())


def drop_others(db: TenantSession, phone_id: uuid.UUID, held: Iterable[uuid.UUID]) -> None:
    db.execute(
        delete(OfflineCopy).where(
            OfflineCopy.tenant_id == db.tenant_id,
            OfflineCopy.phone_id == phone_id,
            OfflineCopy.version_id.not_in(list(held)),
        )
    )


def forget(db: TenantSession, phone_id: uuid.UUID) -> None:
    db.execute(
        delete(OfflinePhone).where(
            OfflinePhone.tenant_id == db.tenant_id, OfflinePhone.id == phone_id
        )
    )


def forget_before(db: TenantSession, moment: datetime) -> None:
    db.execute(
        delete(OfflinePhone).where(
            OfflinePhone.tenant_id == db.tenant_id, OfflinePhone.synced_at < moment
        )
    )


def holders(db: TenantSession, version_id: uuid.UUID) -> Sequence[tuple[str, datetime]]:
    rows = db.execute(
        select(User.display_name, OfflinePhone.synced_at)
        .join(
            OfflineCopy,
            (OfflineCopy.tenant_id == OfflinePhone.tenant_id)
            & (OfflineCopy.phone_id == OfflinePhone.id),
        )
        .join(User, (User.tenant_id == OfflinePhone.tenant_id) & (User.id == OfflinePhone.user_id))
        .where(OfflinePhone.tenant_id == db.tenant_id, OfflineCopy.version_id == version_id)
        .order_by(OfflinePhone.synced_at)
    )
    return [(name, at) for name, at in rows]


def readers(
    db: TenantSession, guide_id: uuid.UUID, number: int
) -> Sequence[tuple[str, datetime, int]]:
    """Reference, last time and how often, for everyone who opened this version."""
    e = KnowledgeEvent
    rows = db.execute(
        select(e.actor, func.max(e.at), func.count())
        .where(
            e.tenant_id == db.tenant_id,
            e.object_id == str(guide_id),
            e.object_version == number,
            e.outcome == "answer",
        )
        .group_by(e.actor)
        .order_by(func.max(e.at).desc())
    )
    return [(actor, at, times) for actor, at, times in rows]
