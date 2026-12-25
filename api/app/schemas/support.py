"""Warranty, maintenance and tickets. The client's shapes have no field for a note."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator

from app.schemas.identity import In, Out
from app.schemas.studio import Body, Note, Reason, Title

Kind = Literal["danger", "fault", "question", "change"]
State = Literal["new", "open", "waiting", "solved", "moved"]
Cover = Literal["danger", "warranty", "maintenance", "outside"]


class DeliveryIn(In):
    order_id: uuid.UUID
    delivered_on: date


class DeliveryChange(In):
    delivered_on: date
    row_version: int


class YearIn(In):
    """What the client saw on the screen. Anything else is refused."""

    number: int
    starts_on: date
    amount: int


class YearOut(Out):
    number: int
    starts_on: date
    ends_on: date
    #: Null for people who do not deal with prices.
    amount: int | None
    hours: int
    hours_used: float


class NextYear(Out):
    number: int
    starts_on: date
    ends_on: date
    amount: int | None
    hours: int


class ContractOut(Out):
    """A checked order. Without ``id`` nobody has recorded its delivery."""

    id: uuid.UUID | None
    order_id: uuid.UUID
    quotation: str
    title: str
    reference: str
    warranty_days: int
    delivered_on: date | None
    warranty_until: date | None
    #: What runs today.
    cover: Literal["warranty", "maintenance"] | None
    #: The last day of everything that is ordered, or that was.
    covered_until: date | None
    years: list[YearOut]
    #: What the client can order now. Null: nothing was offered, or one waits for its start.
    next_year: NextYear | None
    offered: bool
    row_version: int


class TicketIn(In):
    kind: Kind
    title: Title
    body: Body
    contract_id: uuid.UUID | None = None


class ClientReply(In):
    text: Reason


class StaffReply(ClientReply):
    #: For Swift only.
    note: bool = False
    #: The client has to answer first.
    waiting: bool = False


class TicketCheck(In):
    kind: Kind
    #: For a change.
    hours: Annotated[float, Field(ge=0, le=2000)] = 0
    row_version: int

    @field_validator("hours")
    @classmethod
    def _quarters(cls, value: float) -> float:
        return round(value * 4) / 4


class TicketSolve(ClientReply):
    row_version: int


class TicketMove(In):
    project_id: uuid.UUID
    hours: Annotated[float, Field(gt=0, le=10_000)]
    days: Annotated[int, Field(ge=0, le=400)]
    note: Note = ""
    row_version: int


class TicketListed(Out):
    id: uuid.UUID
    code: str
    title: str
    kind: Kind
    state: State
    cover: Cover | None
    raised_on: date
    #: The title of the work it belongs to.
    work: str | None


class EntryOut(Out):
    id: uuid.UUID
    kind: Literal["message", "checked", "solved", "moved", "reopened"]
    text: str
    by: str | None
    at: datetime


class ChangeLink(Out):
    code: str
    project_id: uuid.UUID
    state: str


class ClientTicket(TicketListed):
    body: str
    asked_kind: Kind
    hours: float
    raised_by: str | None
    entries: list[EntryOut]
    change: ChangeLink | None
    #: Messages are possible.
    may_reply: bool


class StaffEntry(EntryOut):
    kind: Literal["message", "note", "checked", "solved", "moved", "reopened"]  # type: ignore[assignment]


class StaffTicket(ClientTicket):
    entries: list[StaffEntry]  # type: ignore[assignment]
    #: Of the year on whose day it was raised, without this ticket. Null without maintenance.
    hours_left: float | None
    row_version: int


class ActiveProject(Out):
    id: uuid.UUID
    title: str
