"""People under 18, and consent for each optional purpose."""

from __future__ import annotations

import uuid
from typing import Any

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Consent, ConsentNotice, User
from app.repositories import identity
from app.repositories import privacy as repo
from app.schemas import privacy as s
from app.services import users


def notices(db: TenantSession) -> list[s.NoticeOut]:
    return [s.NoticeOut.model_validate(n) for n in repo.notices(db)]


def publish(db: TenantSession, who: Principal, body: s.NoticeNew) -> None:
    identity.organisation(db, lock=True)  # one new version at a time
    earlier = repo.notices(db)
    row = ConsentNotice(
        id=uuid.uuid4(), tenant_id=db.tenant_id, text=body.text, language=body.language,
        version=earlier[0].version + 1 if earlier else 1, by_ref=who.actor_ref,
        created_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record(
        db, "consent.notice_published", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=who.actor_ref, version=row.version,
    )  # fmt: skip


def children(db: TenantSession) -> list[s.MinorOut]:
    versions = {n.id: n.version for n in repo.notices(db)}
    out = []
    for user in repo.minors(db):
        now = next((c for c in repo.consents(db, user.id) if c.id == user.consent_id), None)
        out.append(
            s.MinorOut(
                user_id=user.id, name=user.display_name, status=user.status,
                version=versions[now.notice_id] if now and now.notice_id else None,
                method=now.method if now else None, given_at=now.given_at if now else None,
            )
        )  # fmt: skip
    return out


def _event(
    db: TenantSession, action: str, who: Principal, user: User, purpose: str, **details: Any
) -> None:
    audit.record(
        db, action, entity_type="user", entity_id=str(user.id), actor_ref=who.actor_ref,
        purpose=purpose, **details,
    )  # fmt: skip


def give(
    db: TenantSession, who: Principal, user_id: uuid.UUID, body: s.ParentalConsent
) -> str | None:
    """A parent agreed and somebody checked who they are. Opens the account."""
    user = users.get(db, user_id, lock=True)
    if not user.is_minor or user.status in ("deactivated", "erased"):
        raise Conflict("This account does not wait for a parent", code="not_waiting")
    if user.consent_id:
        raise Conflict("Consent is already recorded", code="already_given")
    latest = next(iter(repo.notices(db)), None)
    if latest is None:
        raise Invalid("Publish the text that parents agree to first", code="notice_missing")
    if latest.version != body.version:
        raise Conflict("The text has changed. Reload and try again.", code="stale")
    row = Consent(
        id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=user.id, purpose="parental",
        notice_id=latest.id, method=body.method, evidence=body.evidence, by_ref=who.actor_ref,
        given_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    user.consent_id = row.id
    db.flush()
    _event(db, "consent.given", who, user, "parental", version=latest.version, method=body.method)
    return users.open_minor(db, who, user)


def withdraw(db: TenantSession, who: Principal, user_id: uuid.UUID) -> None:
    user = users.get(db, user_id, lock=True)
    if not user.consent_id:
        raise Conflict("There is no consent to withdraw", code="not_given")
    users.close_minor(db, who, user)  # first: nobody under 18 is active without consent
    db.flush()
    end(db, who, user, "parental")


def start(db: TenantSession, who: Principal, purpose: str) -> None:
    """The person agrees for themselves."""
    user = users.get(db, who.user_id)
    if repo.open_consent(db, user.id, purpose):
        return
    db.add(
        Consent(
            id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=user.id, purpose=purpose,
            evidence="", by_ref=who.actor_ref, given_at=utcnow(),
        )
    )  # fmt: skip
    db.flush()
    _event(db, "consent.given", who, user, purpose)


def end(db: TenantSession, who: Principal, user: User, purpose: str) -> None:
    row = repo.open_consent(db, user.id, purpose)
    if row is None:
        return
    row.withdrawn_at, row.withdrawn_by_ref = utcnow(), who.actor_ref
    if purpose == "parental":
        user.consent_id = None
    _event(db, "consent.withdrawn", who, user, purpose)
