"""Confidentiality agreements: Swift's wording, and who accepted it (decision D-16)."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.capabilities import ADMIN_ROLE, Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import Nda, NdaSignature, NdaTemplate
from app.repositories import identity, ops, rows
from app.repositories import lifecycle as repo
from app.schemas import lifecycle as s
from app.services import auth, mail, orgs

BLANK = re.compile(r"\{\{\s*(.*?)\s*\}\}")
BLANKS = ("client", "address", "date")


def fingerprint(title: str, body: str) -> str:
    return sha256_hex(f"{title}\n\n{body}")


# ---------------------------------------------------------------------------- the wording


def _check(body: str) -> None:
    used = BLANK.findall(body)
    if unknown := sorted(set(used) - set(BLANKS)):
        raise Invalid(f"Unknown blank: {unknown[0][:40]}", code="unknown_blank")
    if "client" not in used:
        raise Invalid("The text must name the client with {{client}}", code="blank_missing")


def _record(db: TenantSession, who: Principal, row: NdaTemplate, what: str) -> None:
    db.flush()
    audit.record(
        db, f"nda_template.{what}", entity_type="nda_template", entity_id=str(row.id),
        actor_ref=who.actor_ref, number=row.number, sha256=fingerprint(row.title, row.body),
    )  # fmt: skip


def _may_approve(who: Principal, row: NdaTemplate) -> bool:
    return (
        row.approved_at is None and Cap.NDA_APPROVE in who.caps and row.author_ref != who.actor_ref
    )


def templates(db: TenantSession, who: Principal) -> list[s.NdaTemplateOut]:
    found = repo.templates(db)
    names = identity.names_by_ref(
        db, {r for t in found for r in (t.author_ref, t.approved_by_ref) if r}
    )
    current = next((t.id for t in found if t.approved_at), None)
    return [
        s.NdaTemplateOut(
            id=t.id, number=t.number, title=t.title, body=t.body, author=names.get(t.author_ref),
            approved_by=names.get(t.approved_by_ref or ""), approved_at=t.approved_at,
            current=t.id == current, may_approve=_may_approve(who, t), row_version=t.row_version,
        )
        for t in found
    ]  # fmt: skip


def write(db: TenantSession, who: Principal, body: s.NdaTemplateIn) -> uuid.UUID:
    _check(body.body)
    row = NdaTemplate(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "nda_template"),
        title=body.title, body=body.body, author_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    _record(db, who, row, "written")
    return row.id


def _draft(db: TenantSession, template_id: uuid.UUID, row_version: int) -> NdaTemplate:
    row = rows.one(db, NdaTemplate, template_id, lock=True)
    if row is None:
        raise NotFound("Template not found")
    if row.approved_at:
        raise Conflict("An approved text never changes. Write a new version.", code="immutable")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return row


def rewrite(
    db: TenantSession, who: Principal, template_id: uuid.UUID, body: s.NdaTemplateChange
) -> None:
    row = _draft(db, template_id, body.row_version)
    _check(body.body)
    row.title, row.body, row.author_ref = body.title, body.body, who.actor_ref
    _record(db, who, row, "written")


def approve(
    db: TenantSession, who: Principal, template_id: uuid.UUID, body: s.NdaTemplateApproval
) -> None:
    row = _draft(db, template_id, body.row_version)
    if not _may_approve(who, row):
        raise Forbidden("Another person has to approve this", code="second_person")
    row.approved_by_ref, row.approved_at = who.actor_ref, utcnow()
    _record(db, who, row, "approved")


# ---------------------------------------------------------------------------- agreements


def _filled(db: TenantSession, body: s.NdaIn) -> tuple[int, str, str]:
    if db.tenant_id == SWIFT_TENANT:
        raise Conflict("Open the client first", code="client_only")
    with tenant_scope(db, SWIFT_TENANT):
        template = repo.approved_template(db)
    if template is None:
        raise Conflict("No wording has been approved yet", code="no_template")
    today = utcnow().astimezone(ZoneInfo(orgs.current(db).timezone)).date()
    values = {"client": body.legal_name, "address": body.address, "date": f"{today:%d %B %Y}"}
    # One pass, so a name with braces in it is never filled in again.
    text = BLANK.sub(lambda m: values[m[1]], template.body)
    return template.number, template.title, text


def preview(db: TenantSession, body: s.NdaIn) -> s.NdaPreview:
    _, title, text = _filled(db, body)
    return s.NdaPreview(title=title, body=text)


def send(db: TenantSession, who: Principal, body: s.NdaIn) -> uuid.UUID:
    number, title, text = _filled(db, body)
    if repo.open_nda(db):
        raise Conflict("An agreement is already waiting. Cancel it first.", code="nda_open")
    row = Nda(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "nda"),
        template_number=number, legal_name=body.legal_name, title=title, body=text,
        sha256=fingerprint(title, text), sent_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "sent", template=number)
    _tell(db, "nda_sent", ADMIN_ROLE["client"], row)
    return row.id


def _event(db: TenantSession, who: Principal, row: Nda, what: str, **details: Any) -> None:
    db.flush()
    audit.record(
        db, f"nda.{what}", entity_type="nda", entity_id=str(row.id), actor_ref=who.actor_ref,
        number=row.number, sha256=row.sha256, **details,
    )  # fmt: skip


def _tell(db: TenantSession, template: str, role: str, row: Nda) -> None:
    org = orgs.current(db)
    for person in identity.with_role(db, role):
        if person.email:
            mail.queue(
                db, to=person.email, template=template, org=org, path="/agreements",
                name=person.display_name, client=row.legal_name,
            )  # fmt: skip


def _side(who: Principal) -> str:
    return "swift" if who.is_swift else "client"


def _may_sign(who: Principal, row: Nda, signed: list[NdaSignature]) -> bool:
    return (
        row.state == "sent"
        and Cap.NDA_SIGN in who.caps
        and row.sent_by_ref != who.actor_ref
        and all(x.side != _side(who) for x in signed)
    )


def _signatures(db: TenantSession, found: list[Nda]) -> dict[uuid.UUID, list[NdaSignature]]:
    out: dict[uuid.UUID, list[NdaSignature]] = defaultdict(list)
    for x in repo.signatures(db, [n.id for n in found]):
        out[x.nda_id].append(x)
    return out


def listing(db: TenantSession) -> list[s.NdaListed]:
    found = list(repo.ndas(db))
    signed = _signatures(db, found)
    return [
        s.NdaListed(
            id=n.id, number=n.number, legal_name=n.legal_name, title=n.title, state=n.state,
            created_at=n.created_at, signed_at=n.signed_at,
            signatures=[s.NdaSignatureOut.model_validate(x) for x in signed[n.id]],
        )
        for n in found
    ]  # fmt: skip


def shown(db: TenantSession, who: Principal, nda_id: uuid.UUID) -> s.NdaOut:
    row = rows.one(db, Nda, nda_id)
    if row is None:
        raise NotFound("Agreement not found")
    signed = _signatures(db, [row])[row.id]
    return s.NdaOut(
        id=row.id, number=row.number, legal_name=row.legal_name, title=row.title, state=row.state,
        created_at=row.created_at, signed_at=row.signed_at, body=row.body, sha256=row.sha256,
        template_number=row.template_number, may_sign=_may_sign(who, row, signed),
        signatures=[s.NdaSignatureOut.model_validate(x) for x in signed],
    )  # fmt: skip


def _waiting(db: TenantSession, nda_id: uuid.UUID) -> Nda:
    row = rows.one(db, Nda, nda_id, lock=True)
    if row is None:
        raise NotFound("Agreement not found")
    if row.state != "sent":
        raise Conflict("This agreement is no longer waiting", code="wrong_state")
    return row


def sign(db: TenantSession, who: Principal, nda_id: uuid.UUID, body: s.NdaSign) -> None:
    """Both sides may go first. The agreement counts once the second one has signed."""
    row = _waiting(db, nda_id)
    signed = _signatures(db, [row])[row.id]
    side = _side(who)
    if any(x.side == side for x in signed):
        raise Conflict("Somebody has already signed for your side", code="already_signed")
    if not _may_sign(who, row, signed):
        raise Forbidden("Another person has to sign this", code="second_person")
    if not who.mfa:
        raise Forbidden(
            "Signing needs an authenticator. Turn it on under Account.", code="authenticator_needed"
        )
    auth.require_recent(who)
    if body.sha256 != row.sha256:
        raise Conflict("The text is not the one you read. Reload it.", code="stale")
    now = utcnow()
    db.add(
        NdaSignature(
            id=uuid.uuid4(), tenant_id=db.tenant_id, nda_id=row.id, side=side,
            by_ref=who.actor_ref, name=who.display_name, job_title=body.job_title,
            sha256=row.sha256, at=now,
        )
    )  # fmt: skip
    _event(db, who, row, "signed", side=side)
    if signed:
        row.state, row.signed_at = "signed", now
        _event(db, who, row, "completed")
    elif side == "client":
        with tenant_scope(db, SWIFT_TENANT):
            _tell(db, "nda_countersign", ADMIN_ROLE["swift"], row)


def is_signed(db: TenantSession) -> bool:
    return repo.signed_nda(db)


def cancel(db: TenantSession, who: Principal, nda_id: uuid.UUID) -> None:
    row = _waiting(db, nda_id)
    row.state, row.cancelled_by_ref = "cancelled", who.actor_ref
    _event(db, who, row, "cancelled")
