"""Invoices, payments and the settings they need. Money is whole paise."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints

from app.core import gst
from app.schemas.identity import In, Out
from app.schemas.lifecycle import MOST, Company, Note


def _gstin(text: str) -> str:
    if not gst.is_gstin(text):
        raise ValueError("this is not a valid GSTIN")
    return text


def _state(text: str) -> str:
    if text not in gst.STATES:
        raise ValueError("choose a state")
    return text


Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
Gstin = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True), AfterValidator(_gstin)
]
State = Annotated[str, AfterValidator(_state)]
Sac = Annotated[str, StringConstraints(pattern=r"^99\d{4}$")]
#: Hundredths of a percent.
Rate = Annotated[int, Field(ge=0, le=10_000)]
Reason = Annotated[Note, StringConstraints(min_length=2)]


class Bank(In):
    holder: Company
    name: Company
    account: Annotated[str, StringConstraints(pattern=r"^\d{6,20}$")]
    ifsc: Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")]


class SettingsIn(In):
    legal_name: Company
    address: Address
    gstin: Gstin
    #: Starts every invoice number: SSP/26-27/00001.
    prefix: Annotated[str, StringConstraints(pattern=r"^[A-Z]{1,3}$")]
    work_sac: Sac
    work_rate: Rate
    amc_sac: Sac
    amc_rate: Rate
    bank: Bank
    #: Printed below "for", as the person who answers for the invoice.
    signatory: Company


class SettingsChange(SettingsIn):
    #: Of the version that waits for approval. 0 starts a new one.
    row_version: int


class SettingsApproval(In):
    row_version: int


class SettingsOut(Out):
    id: uuid.UUID
    number: int
    data: SettingsIn
    author: str | None
    approved_by: str | None
    approved_at: datetime | None
    may_approve: bool
    row_version: int


class BillingSettingsOut(Out):
    current: SettingsOut | None
    waiting: SettingsOut | None


class ProfileIn(In):
    legal_name: Company
    address: Address
    gstin: Gstin | None = None
    state: State
    row_version: int = 0


class ProfileOut(Out):
    legal_name: str
    address: str
    gstin: str | None
    state: str
    row_version: int


class StateOut(Out):
    code: str
    name: str


class Billable(Out):
    order_id: uuid.UUID
    kind: Literal["milestone", "amc"]
    step: int
    title: str
    amount: int
    #: Maintenance only. Null: finance has to say when the first year starts.
    period_start: date | None


class BillableOrder(Out):
    quotation: str
    title: str
    reference: str
    open: list[Billable]


class ToInvoice(Out):
    #: What finance has to do first: "settings_missing" or "profile_missing".
    missing: list[str]
    orders: list[BillableOrder]


class InvoiceAsk(In):
    order_id: uuid.UUID
    kind: Literal["milestone", "amc"]
    step: Annotated[int, Field(ge=1, le=100)]
    period_start: date | None = None


class InvoiceIn(InvoiceAsk):
    #: Of the preview on the person's screen.
    fingerprint: str = Field(min_length=64, max_length=64)


class Seller(Out):
    legal_name: str
    address: str
    gstin: str
    state: str
    bank: Bank
    signatory: str


class Buyer(Out):
    legal_name: str
    address: str
    gstin: str | None
    state: str


class Paper(Out):
    description: str
    quotation: str
    order_reference: str
    seller: Seller
    buyer: Buyer
    seller_state: str
    #: The state of the client, by name.
    place_of_supply: str
    sac: str
    rate: int
    taxable: int
    cgst: int
    sgst: int
    #: SGST, or UTGST in a union territory without a legislature.
    state_tax: str
    igst: int
    total: int
    period_start: date | None
    period_end: date | None


class InvoicePreview(Paper):
    payment_days: int
    fingerprint: str


Status = Literal["open", "overdue", "paid", "credited"]


class InvoiceListed(Out):
    id: uuid.UUID
    code: str
    description: str
    issued_on: date
    due_on: date
    total: int
    #: Still to come.
    outstanding: int
    status: Status
    days_late: int


class PaymentIn(In):
    received_on: date
    amount: Annotated[int, Field(ge=0, le=2 * MOST)]
    tds: Annotated[int, Field(ge=0, le=MOST)]
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class PaymentVoid(In):
    reason: Reason
    row_version: int


class CreditIn(In):
    reason: Reason
    row_version: int


class PaymentOut(Out):
    id: uuid.UUID
    received_on: date
    amount: int
    tds: int
    reference: str
    void_reason: str
    row_version: int


class InvoiceOut(Paper, InvoiceListed):
    credit_code: str | None
    credited_on: date | None
    credit_reason: str
    has_file: bool
    has_credit_file: bool
    payments: list[PaymentOut]
    may_change: bool
    row_version: int


class Ageing(Out):
    """What is still to come, by days after the last day to pay."""

    not_due: int
    to_30: int
    to_60: int
    to_90: int
    over_90: int
    total: int


class ClientAgeing(Ageing):
    client: str
    name: str


class Receivables(Out):
    on: date
    clients: list[ClientAgeing]
    sum: Ageing


class RegisterAsk(In):
    month: Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]
