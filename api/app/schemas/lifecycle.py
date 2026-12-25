"""Enquiries and confidentiality agreements."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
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


# ---------------------------------------------------------------------------- quotations

#: One hundred crore rupees. Anything above it is a typing mistake.
MOST = 100 * 10_000_000 * 100
Paise = Annotated[int, Field(ge=0, le=MOST)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class QuoteLineIn(In):
    text: Company
    quantity: Annotated[Decimal, Field(gt=0, le=1_000_000, max_digits=9, decimal_places=2)]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    price: Paise


class QuoteStepIn(In):
    title: Company
    percent: Annotated[int, Field(ge=1, le=100)]


class QuotationIn(In):
    title: Company
    scope: Long
    lines: Annotated[list[QuoteLineIn], Field(min_length=1, max_length=100)]
    #: Payment in steps. Together they make 100 percent.
    milestones: Annotated[list[QuoteStepIn], Field(min_length=1, max_length=30)]
    payment_days: Annotated[int, Field(ge=0, le=180)]
    valid_until: date
    warranty_days: Annotated[int, Field(ge=0, le=3650)]
    amc_rate: Annotated[int, Field(ge=0, le=10_000)] | None = None
    amc_hours: Annotated[int, Field(ge=0, le=2000)] = 0


class QuotationChange(QuotationIn):
    row_version: int


class QuotationSend(In):
    row_version: int


class QuotationWithdraw(In):
    reason: Annotated[Note, StringConstraints(min_length=2)]


class QuotationDecision(In):
    #: Of the offer on the person's screen.
    sha256: str = Field(min_length=64, max_length=64)
    accept: bool
    #: Needed when it is declined.
    reason: Note = ""


class QuoteLine(Out):
    text: str
    quantity: str
    unit: str
    price: int
    amount: int


class QuoteStep(Out):
    title: str
    percent: int
    amount: int


class OrderIn(In):
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    ordered_on: date
    amount: Annotated[int, Field(gt=0, le=MOST)]
    upload_id: uuid.UUID | None = None


class OrderCheck(In):
    verified: bool
    #: Needed when it goes back.
    reason: Note = ""
    row_version: int


class OrderOut(Out):
    id: uuid.UUID
    reference: str
    ordered_on: date
    amount: int
    state: Literal["placed", "verified", "returned"]
    has_file: bool
    placed_by: str | None
    checked_at: datetime | None
    reason: str
    may_check: bool
    row_version: int


class QuotationListed(Out):
    id: uuid.UUID
    code: str | None
    title: str
    total: int
    state: Literal["draft", "sent", "accepted", "declined", "withdrawn"]
    valid_until: date
    #: The last day has passed without an answer.
    expired: bool
    #: Of the newest purchase order.
    order_state: Literal["placed", "verified", "returned"] | None


class QuotationOut(QuotationListed):
    scope: str
    lines: list[QuoteLine]
    milestones: list[QuoteStep]
    payment_days: int
    warranty_days: int
    amc_rate: int | None
    amc_hours: int
    amc_amount: int | None
    sent_at: datetime | None
    sha256: str | None
    decided_by_name: str
    decided_at: datetime | None
    reason: str
    orders: list[OrderOut]
    may_decide: bool
    may_order: bool
    row_version: int


class FileLink(Out):
    url: str
