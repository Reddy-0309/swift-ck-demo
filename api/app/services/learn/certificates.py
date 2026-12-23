"""Certificates: numbers without gaps, validity, renewal, withdrawal and the public check."""

from __future__ import annotations

import calendar
import secrets
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.config import get_settings
from app.core.db import TENANT_ID, TenantSession, session_scope
from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.core.security import normalise_code, utcnow
from app.models import Certificate, CertificateRule, CourseVersion, Enrolment, Organisation
from app.repositories import awards as store
from app.repositories import identity, ops, rows
from app.schemas import awards as a
from app.services import limits, webhooks

_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def label(org_id: str, number: int) -> str:
    return f"{org_id.upper()}-{number:06d}"


def add_months(day: date, months: int) -> date:
    """The same day of a later month, or its last day."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _org(db: TenantSession) -> Organisation:
    org = identity.organisation(db)
    assert org is not None
    return org


def local_day(org: Organisation, at: datetime | None = None) -> date:
    return (at or utcnow()).astimezone(ZoneInfo(org.timezone)).date()


def state(row: Certificate, today: date) -> a.CertificateState:
    if row.revoked_at:
        return "revoked"
    return "lapsed" if row.expires_on and row.expires_on < today else "valid"


def issue(db: TenantSession, enrolment: Enrolment, version: CourseVersion) -> Certificate | None:
    """Once for each finished enrolment. The number is taken in the same transaction, so a
    completion that fails gives its number back."""
    rule = store.rule(db, enrolment.course_id)
    if rule is None or store.of_enrolment(db, enrolment.id):
        return None
    holder = identity.user(db, enrolment.user_id)
    assert holder is not None and enrolment.completed_at is not None
    day = local_day(_org(db), enrolment.completed_at)
    row = Certificate(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "certificate"),
        code="".join(secrets.choice(_ALPHABET) for _ in range(16)), user_id=enrolment.user_id,
        course_id=enrolment.course_id, enrolment_id=enrolment.id, holder=holder.display_name,
        title=version.title, language=version.language, issued_at=enrolment.completed_at,
        expires_on=add_months(day, rule.months) if rule.months else None,
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record(
        db, "certificate.issued", entity_type="certificate", entity_id=str(row.id),
        actor_ref=None, course_id=str(row.course_id), number=row.number,
        expires=row.expires_on.isoformat() if row.expires_on else None,
    )  # fmt: skip
    _tell(db, "certificate.issued", row, str(holder.actor_ref))
    return row


def _tell(db: TenantSession, event: str, row: Certificate, person: str) -> None:
    webhooks.emit(
        db, event, person=person, course_id=str(row.course_id), certificate_id=str(row.id),
        label=label(db.tenant_id, row.number),
        expires_on=row.expires_on.isoformat() if row.expires_on else None,
    )  # fmt: skip


def set_rule(db: TenantSession, course_id: uuid.UUID, new: a.CertificateRuleIn | None) -> None:
    """Counts from now on. Certificates that exist keep what they say."""
    row = store.rule(db, course_id)
    if new is None:
        if row:
            db.delete(row)
    elif row is None:
        db.add(CertificateRule(tenant_id=db.tenant_id, course_id=course_id, **new.model_dump()))
    else:
        row.months, row.renew_days = new.months, new.renew_days
    db.flush()


def _shown(org: Organisation, row: Certificate) -> a.CertificateOut:
    return a.CertificateOut(
        id=row.id, label=label(org.id, row.number), course_id=row.course_id, title=row.title,
        language=row.language, holder=row.holder, organisation=org.name,
        brand_colour=org.brand_colour, state=state(row, local_day(org)),
        issued_on=local_day(org, row.issued_at), expires_on=row.expires_on,
        verify_url=f"{get_settings().portal_origin(org.id)}/verify/{org.id}.{row.code}",
    )  # fmt: skip


def mine(db: TenantSession, who: Principal) -> list[a.CertificateOut]:
    org = _org(db)
    return [_shown(org, r) for r in store.held(db, [who.user_id])]


def listing(db: TenantSession, words: str, limit: int, offset: int) -> a.CertificatePage:
    org = _org(db)
    today = local_day(org)
    found, total = store.search(db, words.strip(), limit, offset)
    return a.CertificatePage(
        items=[
            a.CertificateRow(
                id=r.id, label=label(org.id, r.number), holder=r.holder, login_id=login,
                title=r.title, state=state(r, today),
                issued_on=local_day(org, r.issued_at), expires_on=r.expires_on,
                revoked_for=r.revoked_for,
            )
            for r, login in found
        ],
        total=total,
    )  # fmt: skip


def revoke(db: TenantSession, who: Principal, certificate_id: uuid.UUID, reason: str) -> None:
    row = rows.one(db, Certificate, certificate_id, lock=True)
    if row is None:
        raise NotFound("Certificate not found")
    if row.revoked_at:
        raise Conflict("This certificate is already withdrawn", code="already_revoked")
    row.revoked_at, row.revoked_for, row.revoked_by_ref = utcnow(), reason, who.actor_ref
    audit.record(
        db, "certificate.revoked", entity_type="certificate", entity_id=str(row.id),
        actor_ref=who.actor_ref, number=row.number, reason=reason,
    )  # fmt: skip
    holder = identity.user(db, row.user_id)
    assert holder is not None
    _tell(db, "certificate.revoked", row, str(holder.actor_ref))


# ---------------------------------------------------------------------------- the public check


def short_name(name: str) -> str:
    first, *rest = name.split() or [""]
    return " ".join([first, *(f"{r[0]}." for r in rest if r[0].isalpha())])


def verify(code: str, ip: str) -> a.Verified:
    """The code names its organisation, so the search runs under that tenant's own rules."""
    limits.hit(limits.VERIFY_IP, ip)
    org_id, _, secret = code.partition(".")
    missing = NotFound("No certificate has this code", code="certificate_not_found")
    if not TENANT_ID.match(org_id):
        raise missing
    with session_scope(org_id) as db:
        org, row = identity.organisation(db), store.by_code(db, normalise_code(secret))
        if org is None or row is None:
            raise missing
        return a.Verified(
            label=label(org.id, row.number), state=state(row, local_day(org)),
            holder=short_name(row.holder), title=row.title, language=row.language,
            organisation=org.name, issued_on=local_day(org, row.issued_at),
            expires_on=row.expires_on,
        )  # fmt: skip
