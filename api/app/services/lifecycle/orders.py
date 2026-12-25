"""Purchase orders: the client places one, and finance compares it with the quotation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from app.adapters.storage import private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import PurchaseOrder, Quotation
from app.repositories import lifecycle as repo
from app.repositories import ops, rows
from app.schemas import lifecycle as s
from app.services import uploads
from app.services.lifecycle import quotations


def _event(db: TenantSession, who: Principal, row: PurchaseOrder, what: str, **more: Any) -> None:
    db.flush()
    audit.record(
        db, f"order.{what}", entity_type="purchase_order", entity_id=str(row.id),
        actor_ref=who.actor_ref, amount=row.amount, **more,
    )  # fmt: skip


def place(db: TenantSession, who: Principal, quotation_id: uuid.UUID, body: s.OrderIn) -> uuid.UUID:
    if who.is_swift:
        raise Forbidden("Only the client can place an order", code="client_decides")
    quotation = quotations.get(db, who, quotation_id, lock=True)
    if quotation.state != "accepted":
        raise Conflict("Accept the quotation first", code="not_accepted")
    if any(o.state != "returned" for o in repo.orders(db, [quotation.id])):
        raise Conflict("There is already an order for this quotation", code="order_exists")
    if repo.reference_used(db, body.reference):
        raise Conflict("Another order has this number", code="reference_used")
    if body.ordered_on > quotations.today(db):
        raise Invalid("The date is in the future", code="date_ahead")
    if body.upload_id:
        file = uploads.get(db, who, body.upload_id)
        if file.kind != "order" or file.status != "ready":
            raise Invalid("This file is not ready", code="invalid_upload")
    row = PurchaseOrder(
        id=uuid.uuid4(), tenant_id=db.tenant_id, quotation_id=quotation.id,
        placed_by_ref=who.actor_ref, state="placed", **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "placed", quotation=quotation.number)
    return row.id


def _get(db: TenantSession, order_id: uuid.UUID, *, lock: bool = False) -> PurchaseOrder:
    row = rows.one(db, PurchaseOrder, order_id, lock=lock)
    if row is None:
        raise NotFound("Order not found")
    return row


def check(db: TenantSession, who: Principal, order_id: uuid.UUID, body: s.OrderCheck) -> None:
    row = _get(db, order_id, lock=True)
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row.state != "placed":
        raise Conflict("This order was checked already", code="wrong_state")
    quotation = quotations.get(db, who, row.quotation_id)
    if not quotations.may_check(who, quotation, row):
        raise Forbidden("Somebody who did not write the quotation checks it", code="second_person")
    if body.verified and row.amount != quotation.total:
        raise Conflict(
            "The amount differs from the quotation. Send the order back.", code="order_differs"
        )
    if not body.verified and not body.reason:
        raise Invalid("Say why it goes back", code="reason_needed")
    row.state = "verified" if body.verified else "returned"
    row.checked_by_ref, row.checked_at = who.actor_ref, utcnow()
    row.reason = "" if body.verified else body.reason
    _event(db, who, row, row.state, quotation=quotation.number)


@dataclass(frozen=True)
class Deal:
    """A checked order with its quotation, for the invoices."""

    order: PurchaseOrder
    quotation: Quotation
    code: str


def deals(db: TenantSession) -> list[Deal]:
    return [Deal(o, q, quotations.code(db.tenant_id, q.number or 0)) for o, q in repo.agreed(db)]


def deal(db: TenantSession, order_id: uuid.UUID, *, lock: bool) -> Deal:
    _get(db, order_id, lock=lock)
    found = next((d for d in deals(db) if d.order.id == order_id), None)
    if found is None:
        raise Conflict("Finance has not checked this order", code="order_not_checked")
    return found


def verified(db: TenantSession) -> list[tuple[PurchaseOrder, str, str]]:
    """Every checked order, with the number and title of its quotation."""
    return [(d.order, d.code, d.quotation.title) for d in deals(db)]


def file_link(db: TenantSession, order_id: uuid.UUID) -> s.FileLink:
    row = _get(db, order_id)
    file = ops.upload(db, row.upload_id) if row.upload_id else None
    if file is None or file.object_key is None:
        raise NotFound("This order has no file")
    return s.FileLink(url=private_storage().presign_download(file.object_key, file.filename))
