"""The start gate: no work beyond the first stage before the client signed and ordered."""

from __future__ import annotations

from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.principal import Principal
from app.models import Project
from app.schemas import studio as s
from app.services.knowledge import people
from app.services.lifecycle import ndas, orders


def orders_to_choose(db: TenantSession) -> list[s.StartOrder]:
    """Without amounts: a project manager needs to know which order, not what it costs."""
    return [
        s.StartOrder(id=o.id, reference=o.reference, quotation=name, title=title)
        for o, name, title in orders.verified(db)
    ]


def missing(db: TenantSession, project: Project) -> list[str]:
    if not project.gated or project.waived_at:
        return []
    out = [] if ndas.is_signed(db) else ["nda_missing"]
    # Only a checked order can be linked, and a checked order never changes.
    return out if project.order_id else [*out, "order_missing"]


def shown(db: TenantSession, who: Principal, project: Project) -> s.StartOut:
    held = missing(db, project)
    linked = next((o for o in orders_to_choose(db) if o.id == project.order_id), None)
    by = project.waived_by_ref
    return s.StartOut(
        needed=project.gated, missing=held, nda_signed=ndas.is_signed(db), order=linked,
        waived_by=people.names(db, {by}).get(by) if by else None, waived_at=project.waived_at,
        waived_reason=project.waived_reason,
        may_waive=bool(held) and project.state == "active" and Cap.START_WAIVE in who.caps,
    )  # fmt: skip
