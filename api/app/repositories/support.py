from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select, update

from app.core.db import TenantSession
from app.models import CareContract, CareYear, Ticket, TicketEntry


def contracts(db: TenantSession) -> Sequence[CareContract]:
    return db.scalars(select(CareContract).where(CareContract.tenant_id == db.tenant_id)).all()


def years(db: TenantSession, contract_ids: Sequence[uuid.UUID]) -> Sequence[CareYear]:
    return db.scalars(
        select(CareYear)
        .where(CareYear.tenant_id == db.tenant_id, CareYear.contract_id.in_(contract_ids))
        .order_by(CareYear.number)
    ).all()


def reminded(db: TenantSession, contract_id: uuid.UUID, days: int) -> None:
    """Not a change of the contract, so its version stays."""
    db.execute(
        update(CareContract)
        .where(CareContract.tenant_id == db.tenant_id, CareContract.id == contract_id)
        .values(reminded_days=days, row_version=CareContract.row_version)
        .execution_options(synchronize_session=False)
    )


def hours_used(db: TenantSession, but: uuid.UUID | None = None) -> dict[uuid.UUID, float]:
    """By year of maintenance, without the ticket ``but``."""
    q = select(Ticket.year_id, func.sum(Ticket.hours)).where(
        Ticket.tenant_id == db.tenant_id, Ticket.year_id.is_not(None), Ticket.hours > 0
    )
    if but:
        q = q.where(Ticket.id != but)
    return {year: float(total) for year, total in db.execute(q.group_by(Ticket.year_id)) if year}


def tickets(db: TenantSession) -> Sequence[Ticket]:
    """Newest first."""
    return db.scalars(
        select(Ticket)
        .where(Ticket.tenant_id == db.tenant_id)
        .order_by(Ticket.number.desc())
        .limit(500)
    ).all()


def entries(db: TenantSession, ticket_id: uuid.UUID) -> Sequence[TicketEntry]:
    return db.scalars(
        select(TicketEntry)
        .where(TicketEntry.tenant_id == db.tenant_id, TicketEntry.ticket_id == ticket_id)
        .order_by(TicketEntry.at, TicketEntry.id)
    ).all()
