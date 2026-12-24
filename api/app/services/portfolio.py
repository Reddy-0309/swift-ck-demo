"""Figures across clients, for Swift staff. People see the clients they may open."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta

from sqlalchemy import Connection

from app.core import audit, cells
from app.core.db import TenantSession, portfolio_engine, tenant_scope
from app.core.errors import Invalid, NotFound, Unavailable
from app.core.principal import Principal
from app.core.security import utcnow
from app.models.usage import PEAKS, SUMS
from app.repositories import portfolio as repo
from app.schemas import portfolio as s
from app.services import orgs, usage

UNITS = {
    "seats": "accounts", "storage_gb": "GB", "languages": "languages", "video_minutes": "minutes",
    "ai_credits": "credits", "retainer_hours": "hours", "billable_hours": "hours",
}  # fmt: skip


@contextmanager
def _console() -> Iterator[Connection]:
    engine = portfolio_engine()
    if engine is None:
        raise Unavailable("The portfolio console has no database user", code="portfolio_off")
    with engine.connect() as c:
        yield c


def _ids(db: TenantSession, who: Principal) -> list[str]:
    return [o.id for o in orgs.visible(db, who)[0]]


def clients(db: TenantSession, who: Principal) -> list[s.PortfolioClient]:
    ids = _ids(db, who)
    with _console() as c:
        return [s.PortfolioClient.model_validate(r) for r in repo.clients(c, ids)]


def statement(
    db: TenantSession, who: Principal, month: str, client: str | None = None
) -> s.Statement:
    now = utcnow()
    first, after = usage.bounds(date.fromisoformat(f"{month}-01"))
    if first > now.date():
        raise Invalid("This month has not started", code="month_ahead")
    ids = _ids(db, who)
    if client is not None:
        if client not in ids:
            raise NotFound("Organisation not found")
        ids = [client]
    with _console() as c:
        names = {r.tenant_id: r.name for r in repo.clients(c, ids)}
        used = {(r.tenant_id, r.meter): float(r.amount) for r in repo.usage(c, ids, first)}
        plans = {(r.tenant_id, r.meter): r for r in repo.included(c, ids)}
    found = []
    for tenant_id, name in names.items():
        lines = []
        for meter, unit in UNITS.items():
            plan = plans.get((tenant_id, meter))
            quantity = round(used.get((tenant_id, meter), 0.0), 2)
            included = float(plan.included) if plan else None
            settable = meter in (*PEAKS, *SUMS)
            lines.append(
                s.UsageLine(
                    meter=meter, unit=unit, quantity=quantity, included=included,
                    extra=round(max(0.0, quantity - included), 2) if included is not None else 0.0,
                    level=usage.level(quantity, included),
                    row_version=(plan.row_version if plan else 0) if settable else None,
                )
            )  # fmt: skip
        found.append(s.ClientUsage(tenant_id=tenant_id, name=name, lines=lines))
    return s.Statement(
        month=month, first_day=first, last_day=after - timedelta(days=1),
        preliminary=after > now.date(), made_at=now, clients=found,
    )  # fmt: skip


def export(db: TenantSession, who: Principal, body: s.StatementAsk) -> tuple[str, str]:
    """The file and its media type."""
    made = statement(db, who, body.month, body.client)
    audit.record(
        db, "usage.exported", entity_type="organisation", entity_id=body.client or db.tenant_id,
        actor_ref=who.actor_ref, month=body.month, kind=body.kind, clients=len(made.clients),
    )  # fmt: skip
    if body.kind == "json":
        return made.model_dump_json(indent=2), "application/json"
    head = ("month", "preliminary", "client", "name", "meter", "unit", "quantity", "included",
            "extra")  # fmt: skip
    lines = [
        (made.month, "yes" if made.preliminary else "no", c.tenant_id, c.name, x.meter, x.unit,
         x.quantity, x.included, x.extra)
        for c in made.clients for x in c.lines
    ]  # fmt: skip
    return cells.write([head, *lines]), "text/csv; charset=utf-8"


def set_limit(db: TenantSession, who: Principal, body: s.LimitIn) -> None:
    if body.client not in _ids(db, who):
        raise NotFound("Organisation not found")
    with tenant_scope(db, body.client):
        usage.set_limit(db, who, meter=body.meter, included=body.included, version=body.row_version)
