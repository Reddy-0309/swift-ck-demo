"""What people ask about their own data, who answers, and legal holds."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.adapters.storage import private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import LegalHold, PrivacyRequest, User
from app.repositories import identity, rows
from app.repositories import privacy as repo
from app.schemas import privacy as s
from app.services import auth, mail, users
from app.services.privacy import copying, erasing

ANSWER_WITHIN = timedelta(days=30)
LINK_LASTS = timedelta(days=7)
OUTCOMES = {
    ("access", "done"): "A copy of your data is ready. Sign in to download it within 7 days.",
    ("correction", "done"): "Your data was corrected.",
    ("correction", "refused"): "Your data was not corrected.",
    ("erasure", "refused"): "Your data was not erased.",
    ("erasure", "done"): "Your personal data was erased and your account is closed.",
}


def _event(
    db: TenantSession, action: str, by_ref: str, row: PrivacyRequest | LegalHold, **details: Any
) -> None:
    audit.record(
        db, action, entity_type="user" if row.user_id else "organisation",
        entity_id=str(row.user_id or db.tenant_id), actor_ref=by_ref, **details,
    )  # fmt: skip


def _tell(db: TenantSession, user: User, row: PrivacyRequest) -> None:
    org = identity.organisation(db)
    if org is None or not user.email:
        return
    mail.queue(
        db, to=user.email, template="privacy_answer", org=org, path="/account",
        name=user.display_name, outcome=OUTCOMES[(row.kind, row.state)], reason=row.reason,
    )  # fmt: skip


def _get(db: TenantSession, request_id: uuid.UUID) -> PrivacyRequest:
    row = rows.one(db, PrivacyRequest, request_id, lock=True)
    if row is None:
        raise NotFound("There is no such request")
    return row


def _ask(db: TenantSession, user: User, by_ref: str, body: s.PrivacyAsk) -> uuid.UUID:
    if user.status == "erased":
        raise NotFound("User not found")
    if repo.running(db, user.id, body.kind):
        raise Conflict("The same request is already open", code="already_asked")
    now = utcnow()
    row = PrivacyRequest(
        id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=user.id,
        subject_ref=str(user.actor_ref), kind=body.kind, note=body.note, asked_by_ref=by_ref,
        state="approved" if body.kind == "access" else "open", reason="",
        answer_by=(now + ANSWER_WITHIN).date(), created_at=now,
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(db, "privacy.requested", by_ref, row, kind=row.kind)
    if row.kind == "access":  # nothing to decide
        enqueue(db, "privacy.copy", request_id=str(row.id))
    return row.id


def ask(db: TenantSession, who: Principal, body: s.PrivacyAsk) -> uuid.UUID:
    return _ask(db, users.get(db, who.user_id, lock=True), who.actor_ref, body)


def ask_for(db: TenantSession, who: Principal, user_id: uuid.UUID, body: s.PrivacyAsk) -> uuid.UUID:
    """Somebody asked on paper, by phone, or for their child."""
    return _ask(db, users.get(db, user_id, lock=True), who.actor_ref, body)


def _out(row: PrivacyRequest, names: dict[uuid.UUID, str], who: Principal) -> s.PrivacyRequestOut:
    ready = row.object_key is not None and row.expires_at is not None and row.expires_at > utcnow()
    return s.PrivacyRequestOut(
        id=row.id, user_id=row.user_id, name=names.get(row.user_id, ""), kind=row.kind,
        state=row.state, note=row.note, reason=row.reason, created_at=row.created_at,
        answer_by=row.answer_by, finished_at=row.finished_at, ready=ready,
        expires_at=row.expires_at if ready else None,
        may_decide=row.state == "open"
        and who.actor_ref != row.subject_ref
        and not (row.kind == "erasure" and who.actor_ref == row.asked_by_ref),
        may_download=ready and who.actor_ref in (row.subject_ref, row.asked_by_ref),
    )  # fmt: skip


def own(db: TenantSession, who: Principal) -> list[s.PrivacyRequestOut]:
    return [_out(r, {}, who) for r in repo.requests(db, who.user_id)]


def listing(db: TenantSession, who: Principal) -> list[s.PrivacyRequestOut]:
    found = repo.requests(db)
    names = repo.names(db, {r.user_id for r in found})
    return [_out(r, names, who) for r in found]


def take_back(db: TenantSession, who: Principal, request_id: uuid.UUID) -> None:
    row = _get(db, request_id)
    if row.user_id != who.user_id:
        raise NotFound("There is no such request")
    if row.state != "open":
        raise Conflict("This request was already answered", code="already_answered")
    row.state, row.finished_at = "withdrawn", utcnow()
    _event(db, "privacy.request_withdrawn", who.actor_ref, row, kind=row.kind)


def decide(db: TenantSession, who: Principal, request_id: uuid.UUID, body: s.PrivacyAnswer) -> None:
    row = _get(db, request_id)
    if row.state != "open":
        raise Conflict("This request was already answered", code="already_answered")
    if who.actor_ref == row.subject_ref or (
        row.kind == "erasure" and who.actor_ref == row.asked_by_ref
    ):
        raise Forbidden("Another person has to decide this", code="second_person")
    user = users.get(db, row.user_id, lock=True)
    row.decided_by_ref, row.decided_at, row.reason = who.actor_ref, utcnow(), body.reason
    if not body.agree:
        if not body.reason:
            raise Invalid("Say why, because the person reads it", code="reason_needed")
        row.state, row.finished_at = "refused", utcnow()
    elif row.kind == "correction":
        row.state, row.finished_at = "done", utcnow()
    else:
        auth.require_recent(who)
        if repo.held(db, user.id):
            raise Conflict("A legal hold forbids this", code="legal_hold")
        users.keep_an_admin(db, user)
        row.state = "approved"
        enqueue(db, "privacy.erase", request_id=str(row.id))
    db.flush()
    _event(db, "privacy.decided", who.actor_ref, row, kind=row.kind, state=row.state)
    if row.state in ("refused", "done"):
        _tell(db, user, row)


def link(
    db: TenantSession, who: Principal, request_id: uuid.UUID, *, own_only: bool = False
) -> str:
    row = _get(db, request_id)
    if who.actor_ref != row.subject_ref and (own_only or who.actor_ref != row.asked_by_ref):
        raise NotFound("There is no such request")
    if row.object_key is None or row.expires_at is None or row.expires_at <= utcnow():
        raise NotFound("The file is not there any more", code="copy_expired")
    auth.require_recent(who)
    _event(db, "privacy.copy_downloaded", who.actor_ref, row)
    return private_storage().presign_download(row.object_key, "your-data.zip")


# ---------------------------------------------------------------------------- worker


def begin_copy(db: TenantSession, request_id: uuid.UUID) -> copying.Contents | None:
    row = rows.one(db, PrivacyRequest, request_id)
    if row is None or row.kind != "access" or row.state != "approved":
        return None
    user = identity.user(db, row.user_id)
    return copying.collect(db, user) if user and user.status != "erased" else None


def copy_key(tenant_id: str, request_id: uuid.UUID) -> str:
    return f"{tenant_id}/copies/{request_id}.zip"


def finish_copy(db: TenantSession, request_id: uuid.UUID, size: int) -> None:
    row = rows.one(db, PrivacyRequest, request_id, lock=True)
    key = copy_key(db.tenant_id, request_id)
    user = identity.user(db, row.user_id) if row else None
    if row is None or user is None or row.state != "approved" or user.status == "erased":
        private_storage().delete(key)
        return
    row.state, row.finished_at = "done", utcnow()
    row.object_key, row.size, row.expires_at = key, size, utcnow() + LINK_LASTS
    db.flush()
    _event(db, "privacy.copy_made", "", row)
    _tell(db, user, row)


def erase(db: TenantSession, request_id: uuid.UUID) -> None:
    row = rows.one(db, PrivacyRequest, request_id, lock=True)
    if row is None or row.kind != "erasure" or row.state != "approved":
        return
    user = identity.user(db, row.user_id, lock=True)
    assert user
    if repo.held(db, user.id):
        return  # placed since the approval; the sweep comes back once it is lifted
    row.state, row.finished_at = "done", utcnow()
    _tell(db, user, row)  # while the address is still known; the message is cleared once sent
    row.reason = ""
    erasing.erase(db, user, by_ref=row.decided_by_ref or "", cause="request")


def sweep(db: TenantSession) -> None:
    now = utcnow()
    for row in repo.expired_copies(db, now):
        assert row.object_key
        private_storage().delete(row.object_key)
        row.object_key = None
    for row in repo.unfinished_erasures(db, now - timedelta(hours=2)):
        if not repo.held(db, row.user_id):
            enqueue(db, "privacy.erase", request_id=str(row.id))


# ---------------------------------------------------------------------------- legal holds


def holds(db: TenantSession) -> list[s.HoldOut]:
    found = repo.holds(db)
    names = repo.names(db, {h.user_id for h in found if h.user_id})
    return [
        s.HoldOut(
            id=h.id, user_id=h.user_id, name=names.get(h.user_id, "") if h.user_id else "",
            reason=h.reason, created_at=h.created_at, lifted_at=h.lifted_at,
        )
        for h in found
    ]  # fmt: skip


def hold(db: TenantSession, who: Principal, body: s.HoldNew) -> uuid.UUID:
    if body.user_id and users.get(db, body.user_id, lock=True).status == "erased":
        raise NotFound("User not found")
    row = LegalHold(
        id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=body.user_id, reason=body.reason,
        by_ref=who.actor_ref, created_at=utcnow(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(db, "privacy.hold_placed", who.actor_ref, row)
    return row.id


def lift(db: TenantSession, who: Principal, hold_id: uuid.UUID) -> None:
    auth.require_recent(who)
    row = rows.one(db, LegalHold, hold_id, lock=True)
    if row is None or row.lifted_at:
        raise NotFound("There is no such hold")
    row.lifted_at, row.lifted_by_ref = utcnow(), who.actor_ref
    _event(db, "privacy.hold_lifted", who.actor_ref, row)
