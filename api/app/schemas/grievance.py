"""Complaints: the public form, the person's own view, and the desk that answers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import Email, In, Out
from app.schemas.knowledge import Language

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=5000)]
Topic = Literal["privacy", "wrong_guidance", "access", "conduct", "other"]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=40)]
OrgCode = Annotated[str, StringConstraints(strip_whitespace=True, max_length=63)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class ComplaintIn(In):
    topic: Topic
    text: Text


class PublicComplaint(ComplaintIn):
    #: Which organisation it is about. Empty or unknown: Swift takes it.
    org: OrgCode = ""
    name: Name = ""
    email: Email | None = None
    language: Language = "en"


class ComplaintFiled(Out):
    """The code is shown once. It opens the complaint without an account."""

    code: str
    acknowledge_by: datetime
    resolve_by: datetime


class ComplaintKey(In):
    org: OrgCode = ""
    code: Code


class ComplaintReply(In):
    text: Text


class PublicReply(ComplaintKey):
    text: Text


class ComplaintEntryOut(Out):
    kind: str
    by_name: str
    text: str
    at: datetime


class ComplaintOut(Out):
    """What the person sees. Staff notes are not in here."""

    id: uuid.UUID
    topic: str
    text: str
    state: str
    received_at: datetime
    acknowledge_by: datetime
    acknowledged_at: datetime | None
    resolve_by: datetime
    resolved_at: datetime | None
    outcome: str | None
    late: bool
    officer: str
    entries: list[ComplaintEntryOut]


class OfficerOut(Out):
    name: str


class OfficerSettings(Out):
    name: str
    email: str
    row_version: int


class OfficerIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    email: Email
    row_version: Annotated[int, Field(ge=0)]


class GrievanceRow(Out):
    id: uuid.UUID
    number: int
    topic: str
    state: str
    received_at: datetime
    acknowledge_by: datetime
    acknowledged_at: datetime | None
    acknowledge_missed_at: datetime | None
    resolve_by: datetime
    resolved_at: datetime | None
    resolve_missed_at: datetime | None
    outcome: str | None
    #: The reader filed it, so somebody else has to answer.
    own: bool


class GrievanceOut(GrievanceRow):
    name: str
    email: str | None
    language: str
    text: str
    has_account: bool
    entries: list[ComplaintEntryOut]


class GrievanceAnswer(In):
    text: Text
    #: The person has to do something first. Both clocks go on.
    waiting: bool = False


class GrievanceEnd(In):
    outcome: Literal["upheld", "partly_upheld", "not_upheld"]
    text: Text
