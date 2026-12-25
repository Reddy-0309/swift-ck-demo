"""Enquiries and confidentiality agreements."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import Email, In, OrgCode, Out, Text

Company = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=5000)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+() .-]{0,40}$")]
Source = Literal["website", "referral", "event", "call", "tender", "existing", "other"]
Lost = Literal["price", "timing", "competitor", "no_answer", "not_a_fit", "duplicate", "other"]


class EnquiryIn(In):
    company: Company
    contact_name: Text
    contact_email: Email | None = None
    contact_phone: Phone = ""
    need: Long
    source: Source


class EnquiryChange(EnquiryIn):
    row_version: int


class ClientProposal(In):
    code: OrgCode
    row_version: int


class ClientDecision(In):
    agree: bool
    #: Needed when it goes back.
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    row_version: int


class EnquiryLost(In):
    reason: Lost
    row_version: int


class EnquiryOut(Out):
    id: uuid.UUID
    number: int
    company: str
    contact_name: str
    contact_email: str | None
    contact_phone: str
    need: str
    source: Source
    state: Literal["open", "proposed", "client", "lost"]
    owner: str | None
    client_id: str | None
    note: str
    lost_reason: Lost | None
    created_at: datetime
    row_version: int
    may_decide: bool


class NdaTemplateIn(In):
    title: Company
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=50, max_length=60000)]


class NdaTemplateChange(NdaTemplateIn):
    row_version: int


class NdaTemplateApproval(In):
    row_version: int


class NdaTemplateOut(Out):
    id: uuid.UUID
    number: int
    title: str
    body: str
    author: str | None
    approved_by: str | None
    approved_at: datetime | None
    #: The one that new agreements are made from.
    current: bool
    may_approve: bool
    row_version: int


class NdaIn(In):
    legal_name: Company
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class NdaPreview(Out):
    title: str
    body: str


class NdaSign(In):
    #: Of the words on the person's screen. Other words cannot be signed by mistake.
    sha256: str = Field(min_length=64, max_length=64)
    job_title: Text
    agree: Literal[True]


class NdaSignatureOut(Out):
    side: Literal["swift", "client"]
    name: str
    job_title: str
    at: datetime


class NdaListed(Out):
    id: uuid.UUID
    number: int
    legal_name: str
    title: str
    state: Literal["sent", "signed", "cancelled"]
    created_at: datetime
    signed_at: datetime | None
    signatures: list[NdaSignatureOut]


class NdaOut(NdaListed):
    template_number: int
    body: str
    sha256: str
    may_sign: bool
