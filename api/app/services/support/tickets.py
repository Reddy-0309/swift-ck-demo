"""Tickets: raised by the client, compared with the plan, then solved or turned into a change."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import CareYear, ChangeRequest, Ticket, TicketEntry
from app.repositories import identity, ops, rows
from app.repositories import studio as studio_repo
from app.repositories import support as repo
from app.schemas import studio as studio_schemas
from app.schemas import support as s
from app.services import mail
from app.services.knowledge import people
from app.services.lifecycle import orders, quotations
from app.services.studio import changes
from app.services.support import contracts

#: An answer within this time opens a solved ticket again. Later it is a new matter.
REOPEN = timedelta(days=14)
STALE = "Someone else changed this. Reload and try again."


def code(tenant_id: str, number: int) -> str:
    return f"{tenant_id.upper()}-T{number:04d}"


def _event(db: TenantSession, who: Principal, row: Ticket, what: str, **more: Any) -> None:
    db.flush()
    audit.record(
        db, f"ticket.{what}", entity_type="ticket", entity_id=str(row.id),
        actor_ref=who.actor_ref, number=row.number, **more,
    )  # fmt: skip


def _entry(db: TenantSession, who: Principal, row: Ticket, kind: str, text: str) -> None:
    db.flush()
    db.add(
        TicketEntry(
            id=uuid.uuid4(), tenant_id=db.tenant_id, ticket_id=row.id, kind=kind, text=text,
            by_ref=who.actor_ref, at=utcnow(),
        )
    )  # fmt: skip


def _get(db: TenantSession, ticket_id: uuid.UUID, version: int | None = None) -> Ticket:
    row = rows.one(db, Ticket, ticket_id, lock=True)
    if row is None:
        raise NotFound("Ticket not found")
    if version is not None and row.row_version != version:
        raise Conflict(STALE, code="stale")
    return row


# ---------------------------------------------------------------------------- mail


def _send(
    db: TenantSession, row: Ticket, template: str, path: str, to: list[tuple[str, str]]
) -> None:
    """The text stays in the platform."""
    org = identity.organisation(db)
    assert org is not None
    for name, email in to:
        mail.queue(
            db, to=email, template=template, org=org, path=f"{path}/{row.id}", name=name,
            code=code(db.tenant_id, row.number), client=org.name,
        )  # fmt: skip


def _to_staff(db: TenantSession, row: Ticket, template: str) -> None:
    _send(db, row, template, "/support/tickets", people.holders(db, Cap.TICKET_MANAGE))


def _to_client(db: TenantSession, row: Ticket) -> None:
    """To whoever raised it. After a call that Swift wrote down: to the client administrators."""
    user = identity.active_by_ref(db, row.raised_by_ref)
    if user:
        to = [(user.display_name, user.email)] if user.email else []
    else:
        to = people.holders(db, Cap.ORDER_PLACE)
    _send(db, row, "ticket_answer", "/support/tickets", to)


# ---------------------------------------------------------------------------- raising and talking


def raise_ticket(db: TenantSession, who: Principal, body: s.TicketIn) -> uuid.UUID:
    today = quotations.today(db)
    if body.contract_id:
        covered = contracts.care(db, body.contract_id).on(today)[0]
        if covered is None and body.kind != "danger":
            raise Conflict("There is no cover today", code="not_covered")
    elif body.kind != "danger":
        raise Invalid("Say which work this is about", code="contract_needed")
    row = Ticket(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "ticket"),
        contract_id=body.contract_id, title=body.title, body=body.body, asked_kind=body.kind,
        kind=body.kind, state="new", raised_by_ref=who.actor_ref, raised_on=today, hours=0,
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "raised", kind=row.kind)
    _to_staff(db, row, "ticket_danger" if row.kind == "danger" else "ticket_new")
    return row.id


def _late(row: Ticket) -> bool:
    return row.state == "solved" and row.solved_at is not None and utcnow() - row.solved_at > REOPEN


def _may_reply(row: Ticket) -> bool:
    return row.state != "moved" and not _late(row)


def client_reply(db: TenantSession, who: Principal, ticket_id: uuid.UUID, text: str) -> None:
    row = _get(db, ticket_id)
    if not _may_reply(row):
        raise Conflict("This ticket is closed", code="ticket_closed")
    again = row.state == "solved"
    if again:
        row.state, row.solved_at = "open", None
    elif row.state == "waiting":
        row.state = "open" if row.cover else "new"
    _entry(db, who, row, "reopened" if again else "message", text)
    _event(db, who, row, "replied", state=row.state)
    _to_staff(db, row, "ticket_replied")


def staff_reply(
    db: TenantSession, who: Principal, ticket_id: uuid.UUID, body: s.StaffReply
) -> None:
    row = _get(db, ticket_id)
    if body.note:
        _entry(db, who, row, "note", body.text)
        return
    if row.state in ("solved", "moved"):
        raise Conflict("This ticket is closed", code="ticket_closed")
    if body.waiting:
        row.state = "waiting"
    _entry(db, who, row, "message", body.text)
    _event(db, who, row, "replied", state=row.state)
    _to_client(db, row)


# ---------------------------------------------------------------------------- the plan


def _plan(
    db: TenantSession, row: Ticket, *, lock: bool = False
) -> tuple[str | None, CareYear | None, float | None]:
    """The cover on the day it was raised, the year, and the hours that are left in it."""
    if row.contract_id is None:
        return None, None, None
    # Two estimates for the same year wait for each other here.
    kind, year = contracts.care(db, row.contract_id, lock=lock).on(row.raised_on)
    if year is None:
        return kind, None, None
    return kind, year, year.hours - repo.hours_used(db, but=row.id).get(year.id, 0)


def check(db: TenantSession, who: Principal, ticket_id: uuid.UUID, body: s.TicketCheck) -> None:
    """The project manager says what it is. The plan says whether it is included."""
    row = _get(db, ticket_id, body.row_version)
    if row.state in ("solved", "moved"):
        raise Conflict("This ticket is closed", code="ticket_closed")
    if body.kind == "change" and body.hours == 0:
        raise Invalid("Estimate the hours", code="hours_needed")
    runs, year, left = _plan(db, row, lock=True)
    row.kind, row.hours = body.kind, body.hours if body.kind == "change" else 0
    if body.kind == "danger":
        row.cover = "danger"
    elif body.kind == "change":
        row.cover = "maintenance" if left is not None and row.hours <= left else "outside"
    else:
        row.cover = runs or "outside"
    row.year_id = year.id if year and row.cover == "maintenance" else None
    row.checked_by_ref, row.checked_at, row.state = who.actor_ref, utcnow(), "open"
    _entry(db, who, row, "checked", row.cover)
    _event(
        db, who, row, "checked", kind=row.kind, cover=row.cover, minutes=round(row.hours * 60)
    )  # fmt: skip


def solve(db: TenantSession, who: Principal, ticket_id: uuid.UUID, body: s.TicketSolve) -> None:
    row = _get(db, ticket_id, body.row_version)
    if row.state in ("solved", "moved"):
        raise Conflict("This ticket is closed", code="ticket_closed")
    if row.cover is None:
        raise Conflict("Compare it with the plan first", code="check_first")
    row.state, row.solved_at = "solved", utcnow()
    _entry(db, who, row, "solved", body.text)
    _event(db, who, row, "solved")
    _to_client(db, row)


def move(db: TenantSession, who: Principal, ticket_id: uuid.UUID, body: s.TicketMove) -> None:
    """Work outside the plan: a billable change request that the client decides about."""
    row = _get(db, ticket_id, body.row_version)
    if row.state in ("solved", "moved"):
        raise Conflict("This ticket is closed", code="ticket_closed")
    if row.cover != "outside":
        raise Conflict("Only work outside the plan is billable", code="included")
    name = code(db.tenant_id, row.number)
    asked = studio_schemas.ChangeNew(title=f"{name} {row.title}"[:200], body=row.body)
    change_id = changes.ask(db, who, body.project_id, asked)
    made = rows.one(db, ChangeRequest, change_id)
    assert made is not None
    changes.estimate(
        db, who, change_id,
        studio_schemas.Estimate(
            billing="billable", hours=body.hours, days=body.days, note=body.note,
            row_version=made.row_version,
        ),
    )  # fmt: skip
    row.state, row.change_id = "moved", change_id
    _entry(db, who, row, "moved", changes.code(db.tenant_id, made.number))
    _event(db, who, row, "moved", change=made.number)
    _to_client(db, row)


# ---------------------------------------------------------------------------- reading


def _works(db: TenantSession) -> dict[uuid.UUID, str]:
    titles = {d.order.id: d.quotation.title for d in orders.deals(db)}
    return {c.id: titles[c.order_id] for c in repo.contracts(db) if c.order_id in titles}


def _listed(db: TenantSession, row: Ticket, works: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        **{c: getattr(row, c) for c in s.TicketListed.model_fields if hasattr(row, c)},
        "code": code(db.tenant_id, row.number),
        "work": works.get(row.contract_id) if row.contract_id else None,
    }


def listing(db: TenantSession) -> list[s.TicketListed]:
    """Dangers that are not solved come first."""
    works = _works(db)
    found = sorted(
        repo.tickets(db), key=lambda t: t.kind != "danger" or t.state in ("solved", "moved")
    )
    return [s.TicketListed.model_validate(_listed(db, t, works)) for t in found]


def _shown(db: TenantSession, ticket_id: uuid.UUID, *, notes: bool) -> tuple[Ticket, Any]:
    row = rows.one(db, Ticket, ticket_id)
    if row is None:
        raise NotFound("Ticket not found")
    said = [e for e in repo.entries(db, row.id) if notes or e.kind != "note"]
    names = people.names(db, {row.raised_by_ref, *(e.by_ref for e in said)})
    change = rows.one(db, ChangeRequest, row.change_id) if row.change_id else None
    return row, {
        **_listed(db, row, _works(db)),
        "body": row.body, "asked_kind": row.asked_kind, "hours": row.hours,
        "raised_by": names.get(row.raised_by_ref), "may_reply": _may_reply(row),
        "entries": [
            {"id": e.id, "kind": e.kind, "text": e.text, "by": names.get(e.by_ref), "at": e.at}
            for e in said
        ],
        "change": change and {
            "code": changes.code(db.tenant_id, change.number), "project_id": change.project_id,
            "state": change.state,
        },
    }  # fmt: skip


def for_client(db: TenantSession, ticket_id: uuid.UUID) -> s.ClientTicket:
    return s.ClientTicket.model_validate(_shown(db, ticket_id, notes=False)[1])


def for_staff(db: TenantSession, ticket_id: uuid.UUID) -> s.StaffTicket:
    row, shown = _shown(db, ticket_id, notes=True)
    left = _plan(db, row)[2]
    return s.StaffTicket.model_validate(
        {**shown, "hours_left": left, "row_version": row.row_version}
    )


def active_projects(db: TenantSession) -> list[s.ActiveProject]:
    return [
        s.ActiveProject(id=p.id, title=p.title)
        for p in studio_repo.projects(db)
        if p.state == "active"
    ]
