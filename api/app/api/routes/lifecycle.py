"""Enquiries, and the agreement that comes before any work."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core.capabilities import Cap
from app.schemas import lifecycle as s
from app.schemas.learn import Made
from app.services.lifecycle import enquiries, ndas, orders, quotations

router = APIRouter(prefix="/api", tags=["lifecycle"])

SELL = needs(Cap.ENQUIRY_MANAGE)
WORDING = needs(Cap.NDA_MANAGE, Cap.NDA_APPROVE)


@router.get("/enquiries", dependencies=needs(Cap.ENQUIRY_MANAGE, Cap.ORG_MANAGE))
def list_enquiries(who: CurrentUser, db: HomeDB) -> list[s.EnquiryOut]:
    return enquiries.listing(db, who)


@router.post("/enquiries", status_code=201, dependencies=SELL)
def register_enquiry(body: s.EnquiryIn, who: CurrentUser, db: HomeDB) -> Made:
    return Made(id=enquiries.register(db, who, body))


@router.put("/enquiries/{enquiry_id}", status_code=204, dependencies=SELL)
def change_enquiry(
    enquiry_id: uuid.UUID, body: s.EnquiryChange, who: CurrentUser, db: HomeDB
) -> None:
    enquiries.change(db, who, enquiry_id, body)


@router.post("/enquiries/{enquiry_id}/propose", status_code=204, dependencies=SELL)
def propose_client(
    enquiry_id: uuid.UUID, body: s.ClientProposal, who: CurrentUser, db: HomeDB
) -> None:
    enquiries.propose(db, who, enquiry_id, body)


@router.post("/enquiries/{enquiry_id}/decide", status_code=204, dependencies=needs(Cap.ORG_MANAGE))
def decide_client(
    enquiry_id: uuid.UUID, body: s.ClientDecision, who: CurrentUser, db: HomeDB
) -> None:
    enquiries.decide(db, who, enquiry_id, body)


@router.post("/enquiries/{enquiry_id}/lose", status_code=204, dependencies=SELL)
def lose_enquiry(enquiry_id: uuid.UUID, body: s.EnquiryLost, who: CurrentUser, db: HomeDB) -> None:
    enquiries.lose(db, who, enquiry_id, body)


@router.get("/nda-templates", dependencies=WORDING)
def list_nda_templates(who: CurrentUser, db: HomeDB) -> list[s.NdaTemplateOut]:
    return ndas.templates(db, who)


@router.post("/nda-templates", status_code=201, dependencies=needs(Cap.NDA_MANAGE))
def write_nda_template(body: s.NdaTemplateIn, who: CurrentUser, db: HomeDB) -> Made:
    return Made(id=ndas.write(db, who, body))


@router.put("/nda-templates/{template_id}", status_code=204, dependencies=needs(Cap.NDA_MANAGE))
def rewrite_nda_template(
    template_id: uuid.UUID, body: s.NdaTemplateChange, who: CurrentUser, db: HomeDB
) -> None:
    ndas.rewrite(db, who, template_id, body)


@router.post(
    "/nda-templates/{template_id}/approve", status_code=204, dependencies=needs(Cap.NDA_APPROVE)
)
def approve_nda_template(
    template_id: uuid.UUID, body: s.NdaTemplateApproval, who: CurrentUser, db: HomeDB
) -> None:
    ndas.approve(db, who, template_id, body)


@router.get("/ndas", dependencies=needs(Cap.NDA_MANAGE, Cap.NDA_SIGN))
def list_ndas(db: DB) -> list[s.NdaListed]:
    return ndas.listing(db)


@router.post("/ndas", status_code=201, dependencies=needs(Cap.NDA_MANAGE))
def send_nda(body: s.NdaIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=ndas.send(db, who, body))


@router.post("/ndas/preview", dependencies=needs(Cap.NDA_MANAGE))
def preview_nda(body: s.NdaIn, db: DB) -> s.NdaPreview:
    return ndas.preview(db, body)


@router.get("/ndas/{nda_id}", dependencies=needs(Cap.NDA_MANAGE, Cap.NDA_SIGN))
def show_nda(nda_id: uuid.UUID, who: CurrentUser, db: DB) -> s.NdaOut:
    return ndas.shown(db, who, nda_id)


@router.post("/ndas/{nda_id}/sign", status_code=204, dependencies=needs(Cap.NDA_SIGN))
def sign_nda(nda_id: uuid.UUID, body: s.NdaSign, who: CurrentUser, db: DB) -> None:
    ndas.sign(db, who, nda_id, body)


@router.post("/ndas/{nda_id}/cancel", status_code=204, dependencies=needs(Cap.NDA_MANAGE))
def cancel_nda(nda_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    ndas.cancel(db, who, nda_id)


# ---------------------------------------------------------------------------- quotations and orders

QUOTE = needs(Cap.QUOTE_MANAGE)
OFFERS = needs(Cap.QUOTE_MANAGE, Cap.QUOTE_ACCEPT, Cap.ORDER_VERIFY)


@router.get("/quotations", dependencies=OFFERS)
def list_quotations(who: CurrentUser, db: DB) -> list[s.QuotationListed]:
    return quotations.listing(db, who)


@router.post("/quotations", status_code=201, dependencies=QUOTE)
def write_quotation(body: s.QuotationIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=quotations.write(db, who, body))


@router.get("/quotations/{quotation_id}", dependencies=OFFERS)
def show_quotation(quotation_id: uuid.UUID, who: CurrentUser, db: DB) -> s.QuotationOut:
    return quotations.shown(db, who, quotation_id)


@router.put("/quotations/{quotation_id}", status_code=204, dependencies=QUOTE)
def rewrite_quotation(
    quotation_id: uuid.UUID, body: s.QuotationChange, who: CurrentUser, db: DB
) -> None:
    quotations.rewrite(db, who, quotation_id, body)


@router.delete("/quotations/{quotation_id}", status_code=204, dependencies=QUOTE)
def drop_quotation(quotation_id: uuid.UUID, row_version: int, who: CurrentUser, db: DB) -> None:
    quotations.drop(db, who, quotation_id, row_version)


@router.post("/quotations/{quotation_id}/copy", status_code=201, dependencies=QUOTE)
def copy_quotation(quotation_id: uuid.UUID, who: CurrentUser, db: DB) -> Made:
    return Made(id=quotations.copy(db, who, quotation_id))


@router.post("/quotations/{quotation_id}/send", status_code=204, dependencies=QUOTE)
def send_quotation(
    quotation_id: uuid.UUID, body: s.QuotationSend, who: CurrentUser, db: DB
) -> None:
    quotations.send(db, who, quotation_id, body)


@router.post("/quotations/{quotation_id}/withdraw", status_code=204, dependencies=QUOTE)
def withdraw_quotation(
    quotation_id: uuid.UUID, body: s.QuotationWithdraw, who: CurrentUser, db: DB
) -> None:
    quotations.withdraw(db, who, quotation_id, body)


@router.post(
    "/quotations/{quotation_id}/decide", status_code=204, dependencies=needs(Cap.QUOTE_ACCEPT)
)
def decide_quotation(
    quotation_id: uuid.UUID, body: s.QuotationDecision, who: CurrentUser, db: DB
) -> None:
    quotations.decide(db, who, quotation_id, body)


@router.post(
    "/quotations/{quotation_id}/orders", status_code=201, dependencies=needs(Cap.ORDER_PLACE)
)
def place_order(quotation_id: uuid.UUID, body: s.OrderIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=orders.place(db, who, quotation_id, body))


@router.post("/orders/{order_id}/check", status_code=204, dependencies=needs(Cap.ORDER_VERIFY))
def check_order(order_id: uuid.UUID, body: s.OrderCheck, who: CurrentUser, db: DB) -> None:
    orders.check(db, who, order_id, body)


@router.get("/orders/{order_id}/file", dependencies=OFFERS)
def order_file(order_id: uuid.UUID, db: DB) -> s.FileLink:
    return orders.file_link(db, order_id)
