"""Swift's tax details and bank account. Finance writes them, an administrator approves them."""

from __future__ import annotations

import uuid

from app.core import audit
from app.core.capabilities import Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import BillingProfile, BillingSettings
from app.repositories import billing as repo
from app.repositories import identity, ops
from app.schemas import billing as s
from app.services import auth


def _event(db: TenantSession, who: Principal, row: BillingSettings, what: str) -> None:
    db.flush()
    audit.record(
        db, f"billing.settings_{what}", entity_type="billing_settings", entity_id=str(row.id),
        actor_ref=who.actor_ref, number=row.number,
    )  # fmt: skip


def _may_approve(who: Principal, row: BillingSettings) -> bool:
    return (
        row.approved_at is None
        and Cap.BILLING_APPROVE in who.caps
        and who.actor_ref != row.author_ref
    )


def shown(db: TenantSession, who: Principal) -> s.BillingSettingsOut:
    found = [repo.settings(db, approved=x) for x in (True, False)]
    refs = {r for row in found if row for r in (row.author_ref, row.approved_by_ref) if r}
    names = identity.names_by_ref(db, refs)

    def out(row: BillingSettings | None) -> s.SettingsOut | None:
        if row is None:
            return None
        return s.SettingsOut(
            id=row.id, number=row.number, data=s.SettingsIn.model_validate(row.data),
            author=names.get(row.author_ref), approved_by=names.get(row.approved_by_ref or ""),
            approved_at=row.approved_at, may_approve=_may_approve(who, row),
            row_version=row.row_version,
        )  # fmt: skip

    return s.BillingSettingsOut(current=out(found[0]), waiting=out(found[1]))


def write(db: TenantSession, who: Principal, body: s.SettingsChange) -> None:
    row = repo.settings(db, approved=False, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    data = body.model_dump(mode="json", exclude={"row_version"})
    if row is None:
        row = BillingSettings(
            id=uuid.uuid4(), tenant_id=db.tenant_id, data=data, author_ref=who.actor_ref,
            number=ops.next_number(db, "billing-settings"),
        )  # fmt: skip
        db.add(row)
    else:
        row.data, row.author_ref = data, who.actor_ref
    _event(db, who, row, "written")


def approve(db: TenantSession, who: Principal, body: s.SettingsApproval) -> None:
    row = repo.settings(db, approved=False, lock=True)
    if row is None:
        raise NotFound("Nothing waits for approval")
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if not _may_approve(who, row):
        raise Forbidden("Somebody else has to approve this", code="own_settings")
    auth.require_recent(who)
    row.approved_by_ref, row.approved_at = who.actor_ref, utcnow()
    _event(db, who, row, "approved")


def current(db: TenantSession) -> s.SettingsIn | None:
    """The approved version, from any organisation."""
    with tenant_scope(db, SWIFT_TENANT):
        row = repo.settings(db, approved=True)
        return s.SettingsIn.model_validate(row.data) if row else None


# ---------------------------------------------------------------------------- the client's details


def profile(db: TenantSession) -> s.ProfileOut | None:
    row = repo.profile(db)
    return s.ProfileOut.model_validate(row) if row else None


def set_profile(db: TenantSession, who: Principal, body: s.ProfileIn) -> None:
    if db.tenant_id == SWIFT_TENANT:
        raise Conflict("Open the client first", code="client_only")
    if body.gstin and body.gstin[:2] != body.state:
        raise Conflict("The GSTIN belongs to another state", code="gstin_state")
    identity.organisation(db, lock=True)
    row = repo.profile(db)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    new = body.model_dump(exclude={"row_version"})
    if row is None:
        row = BillingProfile(id=uuid.uuid4(), tenant_id=db.tenant_id, **new)
        db.add(row)
    else:
        for key, value in new.items():
            setattr(row, key, value)
    db.flush()
    audit.record(
        db, "billing.profile_changed", entity_type="billing_profile", entity_id=str(row.id),
        actor_ref=who.actor_ref, state=row.state, registered=row.gstin is not None,
    )  # fmt: skip
