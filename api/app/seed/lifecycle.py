"""A demo of what comes before a project: enquiries, a wording, and two agreements.

The companies and people are fictional. The wording is a sample that no lawyer has read.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from app.core import gst
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.principal import Principal
from app.repositories import billing as billing_repo
from app.repositories import identity
from app.repositories import lifecycle as repo
from app.repositories import support as support_repo
from app.schemas import billing
from app.schemas import lifecycle as s
from app.schemas import support as care
from app.seed.knowledge import as_principal
from app.services.billing import invoices, settings
from app.services.lifecycle import enquiries, ndas, orders, quotations
from app.services.support import contracts, tickets

WORDING = """SAMPLE TEXT FOR THE DEMO. A lawyer has not read it. Do not use it for a real contract.

This agreement is made on {{date}} between Swift Solution Pvt Ltd ("Swift") and {{client}}, {{address}} ("the Client").

1. Purpose
Swift and the Client want to talk about training and guidance for the Client's staff. For this, each side may see information that belongs to the other.

2. What is confidential
Documents, recordings, plans, prices and personal data that one side gives to the other, in any form. Information that is already public is not confidential.

3. What each side promises
Each side uses the information only for the purpose above, shows it only to people who need it for their work, and protects it as well as its own.

4. How long
These promises last for three years after the last information was given.

5. Return
When the other side asks, each side returns or deletes the information, except for copies that the law makes it keep."""  # noqa: E501

#: Invented. The numbers are well formed, and belong to nobody that we know of.
BILLING = billing.SettingsChange(
    legal_name="Swift Solution Pvt Ltd (demo)", address="1 Sample Street, Bengaluru, Karnataka",
    gstin="29ABCDE1234F1Z" + gst.check_digit("29ABCDE1234F1Z"), prefix="DMO",
    work_sac="998314", work_rate=1800, amc_sac="998319", amc_rate=1800,
    bank=billing.Bank(
        holder="Swift Solution Pvt Ltd (demo)", name="Sample Bank", account="000000000000",
        ifsc="DEMO0000000",
    ),
    signatory="Demo Signatory", row_version=0,
)  # fmt: skip

ENQUIRIES = (
    ("Malnad Coffee Exports (demo)", "Rohan Gowda (demo)", "rohan@malnad.example",
     "Food safety training in Kannada for 120 people in two processing units.", "referral"),
    ("Konkan Ferry Services (demo)", "Teresa Lobo (demo)", "teresa@konkan.example",
     "Boarding and life-jacket guidance on phones, usable without a connection.", "website"),
    ("Deccan Tile Works (demo)", "Salim Pasha (demo)", "salim@deccan.example",
     "Converting five old slide decks about kiln safety.", "event"),
)  # fmt: skip


def _person(db: TenantSession, home: str, login: str) -> Principal:
    client = db.tenant_id
    with tenant_scope(db, home):
        user = identity.user_by_login(db, login)
    assert user is not None
    return replace(as_principal(user, home, client), mfa=True)


def load(db: TenantSession) -> None:
    """In Swift's own organisation."""
    sales, admin = (_person(db, SWIFT_TENANT, x) for x in ("sales", "admin"))
    if not any(billing_repo.settings(db, approved=x) for x in (True, False)):
        settings.write(db, _person(db, SWIFT_TENANT, "finance"), BILLING)
        settings.approve(db, admin, billing.SettingsApproval(row_version=1))
    if repo.templates(db):
        return
    title = "Confidentiality agreement (sample)"
    made = ndas.write(db, sales, s.NdaTemplateIn(title=title, body=WORDING))
    ndas.approve(db, admin, made, s.NdaTemplateApproval(row_version=1))
    ids = [
        enquiries.register(
            db, sales,
            s.EnquiryIn(company=c, contact_name=n, contact_email=e, need=need, source=source),
        )
        for c, n, e, need, source in ENQUIRIES
    ]  # fmt: skip
    enquiries.propose(db, sales, ids[1], s.ClientProposal(code="konkan-ferry", row_version=1))
    enquiries.lose(db, sales, ids[2], s.EnquiryLost(reason="timing", row_version=1))


ADDRESSES = {
    "logistics": "14 Hub Road, Hubballi, Karnataka",
    "manufacturing": "Plot 7, Industrial Area, Hosapete, Karnataka",
}


def agree(db: TenantSession) -> None:
    """In a client: one agreement signed by both sides, one that waits."""
    address = ADDRESSES.get(db.tenant_id)
    if address is None or repo.ndas(db):
        return
    org = identity.organisation(db)
    assert org is not None
    sales = _person(db, SWIFT_TENANT, "sales")
    made = ndas.send(db, sales, s.NdaIn(legal_name=org.name, address=address))
    if db.tenant_id != "logistics":
        return
    sha = ndas.shown(db, sales, made).sha256
    for home, login, job in (
        (db.tenant_id, "client.admin", "Head of HR"), (SWIFT_TENANT, "admin", "Director"),
    ):  # fmt: skip
        signed = s.NdaSign(sha256=sha, job_title=job, agree=True)
        ndas.sign(db, _person(db, home, login), made, signed)


def order(db: TenantSession) -> None:
    """In a client: an offer that became a checked order, and one that waits for an answer."""
    if db.tenant_id not in ADDRESSES or repo.quotations(db, drafts=True):
        return
    sales, finance = (_person(db, SWIFT_TENANT, x) for x in ("sales", "finance"))
    buyer = _person(db, db.tenant_id, "client.admin")
    lines = (
        ("Storyboard and design", 6, "day", 850_000),
        ("Recording, English and Hindi", 2, "language", 2_400_000),
        ("Course build and test", 8, "day", 780_000),
    )  # fmt: skip
    offer = s.QuotationIn(
        title="Parcel safety course (demo)",
        scope="One course of 30 minutes in English and Hindi, with a quiz. Filming on site is not"
        " included. The prices are invented for this demo.",
        lines=[s.QuoteLineIn(text=a, quantity=Decimal(n), unit=u, price=p) for a, n, u, p in lines],
        milestones=[
            s.QuoteStepIn(title="Order received", percent=30),
            s.QuoteStepIn(title="Storyboard signed off", percent=30),
            s.QuoteStepIn(title="Course delivered", percent=40),
        ],
        payment_days=30,
        valid_until=quotations.today(db) + timedelta(days=60),
        warranty_days=90,
        amc_rate=1500,
        amc_hours=20,
    )
    made = quotations.write(db, sales, offer)
    quotations.send(db, sales, made, s.QuotationSend(row_version=1))
    if db.tenant_id != "logistics":
        return
    shown = quotations.shown(db, buyer, made)
    yes = s.QuotationDecision(sha256=str(shown.sha256), accept=True)
    quotations.decide(db, buyer, made, yes)
    paper = s.OrderIn(
        reference="NL/PO/2041",
        ordered_on=quotations.today(db) - timedelta(days=150),
        amount=shown.total,
    )
    placed = orders.place(db, buyer, made, paper)
    orders.check(db, finance, placed, s.OrderCheck(verified=True, row_version=1))


def invoice(db: TenantSession) -> None:
    """In a client: the first payment step is invoiced, and part of the money arrived."""
    if db.tenant_id != "logistics" or billing_repo.profile(db):
        return
    finance = _person(db, SWIFT_TENANT, "finance")
    org = identity.organisation(db)
    assert org is not None
    address = ADDRESSES[db.tenant_id]
    settings.set_profile(
        db, finance, billing.ProfileIn(legal_name=org.name, address=address, state="29")
    )
    found = orders.deals(db)
    if not found or settings.current(db) is None:
        return
    ask = billing.InvoiceAsk(order_id=found[0].order.id, kind="milestone", step=1)
    seen = invoices.preview(db, ask).fingerprint
    made = invoices.issue(db, finance, billing.InvoiceIn(**ask.model_dump(), fingerprint=seen))
    part = billing.PaymentIn(
        received_on=quotations.today(db), amount=2_000_000, tds=0, reference="UTR-DEMO-1"
    )
    invoices.pay(db, finance, made, part)


def support(db: TenantSession) -> None:
    """In a client: a warranty that ends in a week, and three tickets on their way."""
    found = orders.deals(db)
    if db.tenant_id != "logistics" or not found or support_repo.contracts(db):
        return
    pm = _person(db, SWIFT_TENANT, "pm")
    lead = _person(db, db.tenant_id, "lead")
    gone = found[0].quotation.warranty_days - 7
    delivered = quotations.today(db) - timedelta(days=gone)
    contract = contracts.deliver(
        db, pm, care.DeliveryIn(order_id=found[0].order.id, delivered_on=delivered)
    )

    def ticket(kind: care.Kind, title: str, body: str) -> uuid.UUID:
        new = care.TicketIn(kind=kind, title=title, body=body, contract_id=contract)
        return tickets.raise_ticket(db, lead, new)

    first = ticket("question", "Who gets the certificate?", "Do contract staff get one, too?")
    tickets.check(db, pm, first, care.TicketCheck(kind="question", row_version=1))
    said = "Yes. Everybody who passes the quiz gets one."
    tickets.solve(db, pm, first, care.TicketSolve(text=said, row_version=2))
    second = ticket("change", "Add our new logo", "We changed our logo. Please use it everywhere.")
    tickets.check(db, pm, second, care.TicketCheck(kind="change", hours=3, row_version=1))
    ticket("fault", "Video stops on slide 4", "On two phones the video stops after ten seconds.")
