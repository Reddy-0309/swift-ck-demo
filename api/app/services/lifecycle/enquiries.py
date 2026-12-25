"""From the first call to a client. A second person approves every new client."""

from __future__ import annotations

import uuid
from typing import Any

from app.core import audit
from app.core.capabilities import ADMIN_ROLE, Cap
from app.core.config import get_settings
from app.core.db import TENANT_ID, TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Enquiry
from app.repositories import identity, ops, rows
from app.repositories import lifecycle as repo
from app.schemas import lifecycle as s
from app.services import mail, orgs


def _may_decide(who: Principal, row: Enquiry) -> bool:
    return (
        row.state == "proposed"
        and Cap.ORG_MANAGE in who.caps
        and row.proposed_by_ref != who.actor_ref
    )


def _out(who: Principal, row: Enquiry, names: dict[str, str]) -> s.EnquiryOut:
    return s.EnquiryOut.model_validate(
        {
            **{c: getattr(row, c) for c in s.EnquiryOut.model_fields if hasattr(row, c)},
            "owner": names.get(row.owner_ref),
            "may_decide": _may_decide(who, row),
        }
    )


def listing(db: TenantSession, who: Principal) -> list[s.EnquiryOut]:
    found = repo.enquiries(db)
    names = identity.names_by_ref(db, {r.owner_ref for r in found})
    return [_out(who, r, names) for r in found]


def _get(db: TenantSession, enquiry_id: uuid.UUID, row_version: int, state: str) -> Enquiry:
    row = rows.one(db, Enquiry, enquiry_id, lock=True)
    if row is None:
        raise NotFound("Enquiry not found")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row.state != state:
        raise Conflict("The enquiry has moved on. Reload to see where it is.", code="wrong_state")
    return row


def _done(db: TenantSession, who: Principal, row: Enquiry, what: str, **details: Any) -> None:
    db.flush()
    audit.record(
        db, f"enquiry.{what}", entity_type="enquiry", entity_id=str(row.id),
        actor_ref=who.actor_ref, **details,
    )  # fmt: skip


def register(db: TenantSession, who: Principal, body: s.EnquiryIn) -> uuid.UUID:
    row = Enquiry(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "enquiry"),
        owner_ref=who.actor_ref, **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    _done(db, who, row, "registered", number=row.number, source=row.source)
    return row.id


def change(db: TenantSession, who: Principal, enquiry_id: uuid.UUID, body: s.EnquiryChange) -> None:
    row = _get(db, enquiry_id, body.row_version, "open")
    values = body.model_dump(exclude={"row_version"})
    changed = sorted(k for k, v in values.items() if getattr(row, k) != v)
    for key in changed:
        setattr(row, key, values[key])
    if changed:
        _done(db, who, row, "changed", fields=changed)


def propose(
    db: TenantSession, who: Principal, enquiry_id: uuid.UUID, body: s.ClientProposal
) -> None:
    row = _get(db, enquiry_id, body.row_version, "open")
    if not TENANT_ID.match(body.code):
        raise Invalid("Use 2 to 63 lower-case letters, digits or hyphens", code="invalid_code")
    if identity.org_directory(db, [body.code]):
        raise Conflict("That organisation code is already in use", code="org_taken")
    row.state, row.client_id, row.note = "proposed", body.code, ""
    row.proposed_by_ref, row.decided_by_ref = who.actor_ref, None
    _done(db, who, row, "proposed", client=body.code)
    org = orgs.current(db)
    for admin in identity.with_role(db, ADMIN_ROLE["swift"]):
        if admin.email and str(admin.actor_ref) != who.actor_ref:
            mail.queue(
                db, to=admin.email, template="client_proposed", org=org, path="/enquiries",
                name=admin.display_name, company=row.company,
            )  # fmt: skip


def decide(
    db: TenantSession, who: Principal, enquiry_id: uuid.UUID, body: s.ClientDecision
) -> None:
    row = _get(db, enquiry_id, body.row_version, "proposed")
    if not _may_decide(who, row):
        raise Forbidden("Another person has to decide this", code="second_person")
    if not body.agree:
        if not body.note:
            raise Invalid("Say why it goes back", code="reason_needed")
        row.state, row.note, row.decided_by_ref = "open", body.note, who.actor_ref
        _done(db, who, row, "returned")
        return
    assert row.client_id
    orgs.create(db, who, org_id=row.client_id, name=row.company, region=get_settings().region)
    row.state, row.decided_by_ref, row.closed_at = "client", who.actor_ref, utcnow()
    _done(db, who, row, "approved", client=row.client_id)
    # The person who brought the client goes on with it, for as long as they work here.
    seller = identity.active_by_ref(db, str(row.proposed_by_ref))
    if seller:
        orgs.assign(db, who, seller.id, row.client_id)


def lose(db: TenantSession, who: Principal, enquiry_id: uuid.UUID, body: s.EnquiryLost) -> None:
    row = _get(db, enquiry_id, body.row_version, "open")
    row.state, row.lost_reason, row.closed_at = "lost", body.reason, utcnow()
    _done(db, who, row, "lost", reason=body.reason)
