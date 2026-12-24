from __future__ import annotations

from dataclasses import dataclass

from app.core import audit
from app.core.db import TenantSession
from app.models import AuditEntry
from app.repositories import identity, ops
from app.services import checkpoints


@dataclass
class Row:
    entry: AuditEntry
    actor_name: str | None


def audit_page(
    db: TenantSession, *, before: int | None, action: str | None, limit: int
) -> tuple[list[Row], int | None]:
    entries = ops.audit_page(db, before=before, action=action, limit=limit + 1)
    more = len(entries) > limit
    entries = entries[:limit]
    # Names are looked up when shown. The chain itself only ever holds the reference.
    names = identity.names_by_ref(db, {e.actor_ref for e in entries if e.actor_ref})
    rows = [Row(e, names.get(e.actor_ref or "")) for e in entries]
    return rows, entries[-1].seq if more else None


def verify(db: TenantSession) -> audit.ChainResult:
    return checkpoints.verify(db)
