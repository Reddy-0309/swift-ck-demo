from __future__ import annotations

from sqlalchemy import select

from app.core.db import TenantSession
from app.models import Branding


def get(db: TenantSession, *, lock: bool = False) -> Branding | None:
    q = select(Branding).where(Branding.tenant_id == db.tenant_id)
    if lock:
        q = q.with_for_update()
    return db.scalars(q).one_or_none()
