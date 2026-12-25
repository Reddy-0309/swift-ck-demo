"""Requests about personal data, consent, holds and retention."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language

Words = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
Category = Literal["events", "security", "usage", "people", "complaints", "enquiries"]


class PrivacyAsk(In):
    kind: Literal["access", "correction", "erasure"]
    note: Words = ""


class PrivacyAnswer(In):
    agree: bool
    #: Sent to the person. Needed to refuse.
    reason: Words = ""


class PrivacyRequestOut(Out):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    kind: str
    state: str
    note: str
    reason: str
    created_at: datetime
    answer_by: date
    finished_at: datetime | None
    ready: bool
    expires_at: datetime | None
    may_decide: bool
    may_download: bool


class PrivacyLink(Out):
    url: str


class HoldNew(In):
    #: Nobody named: the whole organisation.
    user_id: uuid.UUID | None = None
    reason: Reason


class HoldOut(Out):
    id: uuid.UUID
    user_id: uuid.UUID | None
    name: str
    reason: str
    created_at: datetime
    lifted_at: datetime | None


class NoticeNew(In):
    language: Language
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=20000)]


class NoticeOut(Out):
    version: int
    language: str
    text: str
    created_at: datetime


class ParentalConsent(In):
    #: The version of the text that the parent saw.
    version: int
    method: Literal["signed_form", "in_person", "video_call", "government_id"]
    evidence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]


class MinorOut(Out):
    user_id: uuid.UUID
    name: str
    status: str
    version: int | None
    method: str | None
    given_at: datetime | None


class PeriodOut(Out):
    category: str
    years: int
    default: int
    shortest: int
    longest: int
    row_version: int


class PeriodIn(In):
    years: Annotated[int, Field(ge=1, le=50)]
    #: 0 while the default still counts.
    row_version: Annotated[int, Field(ge=0)]


class PurgeNew(In):
    category: Category


class PurgeOut(Out):
    id: uuid.UUID
    category: str
    years: int
    before: datetime
    counts: dict[str, int]
    created_at: datetime
    approved_at: datetime | None
    finished_at: datetime | None
    automatic: bool
    may_approve: bool


class RetentionOut(Out):
    held: bool
    periods: list[PeriodOut]
    runs: list[PurgeOut]
