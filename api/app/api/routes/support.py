"""After delivery. The client's tickets have their own addresses, without Swift's notes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import support as s
from app.schemas.learn import Made
from app.services.support import contracts, tickets

router = APIRouter(prefix="/api", tags=["support"])

STAFF = needs(Cap.TICKET_MANAGE)
CLIENT = needs(Cap.TICKET_RAISE)
EITHER = needs(Cap.TICKET_MANAGE, Cap.TICKET_RAISE)
COVER = needs(Cap.TICKET_MANAGE, Cap.TICKET_RAISE, Cap.QUOTE_MANAGE, Cap.INVOICE_MANAGE)


@router.get("/support/contracts", dependencies=COVER)
def list_contracts(who: CurrentUser, db: DB) -> list[s.ContractOut]:
    return contracts.listing(db, who)


@router.post("/support/contracts", status_code=201, dependencies=STAFF)
def record_delivery(body: s.DeliveryIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=contracts.deliver(db, who, body))


@router.put("/support/contracts/{contract_id}", status_code=204, dependencies=STAFF)
def correct_delivery(
    contract_id: uuid.UUID, body: s.DeliveryChange, who: CurrentUser, db: DB
) -> None:
    contracts.correct(db, who, contract_id, body)


@router.post(
    "/support/contracts/{contract_id}/years",
    status_code=201,
    dependencies=needs(Cap.ORDER_PLACE),
)
def order_maintenance(contract_id: uuid.UUID, body: s.YearIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=contracts.order_year(db, who, contract_id, body))


@router.get("/support/projects", dependencies=STAFF)
def projects_for_changes(db: DB) -> list[s.ActiveProject]:
    return tickets.active_projects(db)


@router.get("/support/tickets", dependencies=EITHER)
def list_tickets(db: DB) -> list[s.TicketListed]:
    return tickets.listing(db)


@router.post("/support/tickets", status_code=201, dependencies=EITHER)
def raise_ticket(body: s.TicketIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=tickets.raise_ticket(db, who, body))


@router.get("/support/tickets/{ticket_id}", dependencies=STAFF)
def staff_ticket(ticket_id: uuid.UUID, db: DB) -> s.StaffTicket:
    return tickets.for_staff(db, ticket_id)


@router.post("/support/tickets/{ticket_id}/replies", status_code=204, dependencies=STAFF)
def staff_reply(ticket_id: uuid.UUID, body: s.StaffReply, who: CurrentUser, db: DB) -> None:
    tickets.staff_reply(db, who, ticket_id, body)


@router.post("/support/tickets/{ticket_id}/check", status_code=204, dependencies=STAFF)
def check_ticket(ticket_id: uuid.UUID, body: s.TicketCheck, who: CurrentUser, db: DB) -> None:
    tickets.check(db, who, ticket_id, body)


@router.post("/support/tickets/{ticket_id}/solve", status_code=204, dependencies=STAFF)
def solve_ticket(ticket_id: uuid.UUID, body: s.TicketSolve, who: CurrentUser, db: DB) -> None:
    tickets.solve(db, who, ticket_id, body)


@router.post("/support/tickets/{ticket_id}/change", status_code=204, dependencies=STAFF)
def move_ticket(ticket_id: uuid.UUID, body: s.TicketMove, who: CurrentUser, db: DB) -> None:
    tickets.move(db, who, ticket_id, body)


@router.get("/client/tickets/{ticket_id}", dependencies=CLIENT)
def client_ticket(ticket_id: uuid.UUID, db: DB) -> s.ClientTicket:
    return tickets.for_client(db, ticket_id)


@router.post("/client/tickets/{ticket_id}/replies", status_code=204, dependencies=CLIENT)
def client_reply(ticket_id: uuid.UUID, body: s.ClientReply, who: CurrentUser, db: DB) -> None:
    tickets.client_reply(db, who, ticket_id, body.text)
