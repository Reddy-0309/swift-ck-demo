"""Finding any row by its id, inside the tenant."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import select

from app.core.db import TenantSession
from app.models.base import Keyed


def one[R: Keyed](
    db: TenantSession, model: type[R], row_id: uuid.UUID, *, lock: bool = False
) -> R | None:
    q = select(model).where(model.tenant_id == db.tenant_id, model.id == row_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def some[R: Keyed](
    db: TenantSession, model: type[R], ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, R]:
    rows = db.scalars(select(model).where(model.tenant_id == db.tenant_id, model.id.in_(list(ids))))
    return {r.id: r for r in rows}


def every[R: Keyed](db: TenantSession, model: type[R], limit: int = 1000) -> Sequence[R]:
    return db.scalars(
        select(model).where(model.tenant_id == db.tenant_id).order_by(model.id).limit(limit)
    ).all()
