"""Complaints and their two clocks (SECURITY §8).

Both clocks start when a complaint arrives and run in calendar time. Nothing stops them except an
answer that a named person gives.
"""

from __future__ import annotations

import base64
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from app.core import audit
from app.core.config import SWIFT_TENANT
from app.core.db import TENANT_ID, TenantSession, session_scope, tenant_scope
from app.core.errors import Conflict, Forbidden, NotFound, TooManyRequests
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import Grievance, GrievanceEntry, GrievanceOfficer, User
from app.repositories import grievance as repo
from app.repositories import identity, ops, rows
from app.schemas import grievance as s
from app.services import limits, mail

#: How long each clock runs, and with how many hours left it warns.
CLOCKS: dict[str, tuple[timedelta, tuple[int, ...]]] = {
    "acknowledge": (timedelta(hours=72), (24, 6)),
    "resolve": (timedelta(days=30), (168, 48)),
}
CLOCK_WORDS = {"acknowledge": "the first answer", "resolve": "the decision"}


def _hash(code: str) -> str:
    return sha256_hex("".join(c for c in code.upper() if c.isalnum()))


def _new_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(10)).decode()
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def _event(db: TenantSession, action: str, by: str | None, row: Grievance, **more: Any) -> None:
    audit.record(
        db, action, entity_type="grievance", entity_id=str(row.id), actor_ref=by, **more
    )  # fmt: skip


def _entry(
    db: TenantSession, row: Grievance, kind: str, at: datetime, text: str,
    by: Principal | None = None, name: str = "",
) -> None:  # fmt: skip
    db.add(
        GrievanceEntry(
            id=uuid.uuid4(), tenant_id=db.tenant_id, grievance_id=row.id, kind=kind, text=text,
            by_ref=by.actor_ref if by else None, by_name=by.display_name if by else name, at=at,
        )
    )  # fmt: skip
    db.flush()


# ---------------------------------------------------------------------------- mail


def _to_person(db: TenantSession, row: Grievance, template: str, **values: object) -> None:
    org = identity.organisation(db)
    user = identity.user(db, row.user_id) if row.user_id else None
    address = user.email if user else row.email
    if org is None or not address:
        return
    try:  # Anybody can type anybody's address into the form.
        limits.hit(limits.COMPLAINT_MAIL, sha256_hex(address.lower()))
    except TooManyRequests:
        return
    path = "/account" if user else "/complaint"
    mail.queue(db, to=address, template=template, org=org, path=path, **values)


def _to_desk(db: TenantSession, template: str, **values: object) -> None:
    """The officer and the administrators of this organisation."""
    org = identity.organisation(db)
    if org is None:
        return
    officer = repo.officer(db)
    role = "admin" if org.kind == "swift" else "client_admin"
    addresses = {u.email.lower() for u in identity.with_role(db, role) if u.email}
    if officer:
        addresses.add(officer.email.lower())
    for address in sorted(addresses):
        mail.queue(db, to=address, template=template, org=org, path="/grievances", **values)


# ---------------------------------------------------------------------------- the clocks


def check_clocks(db: TenantSession, row: Grievance, now: datetime) -> None:
    """Warn, or record that a deadline has passed. Doing it twice changes nothing."""
    for clock, (_, warnings) in CLOCKS.items():
        done = row.acknowledged_at if clock == "acknowledge" else row.resolved_at
        if done or getattr(row, f"{clock}_missed_at"):
            continue
        left = getattr(row, f"{clock}_by") - now
        if left < timedelta(0):
            setattr(row, f"{clock}_missed_at", now)
            db.flush()
            _event(db, "grievance.missed", None, row, clock=clock)
            _escalate(db, row, clock)
            continue
        reached = [h for h in warnings if left <= timedelta(hours=h)]
        last = getattr(row, f"{clock}_warned")
        if reached and (last is None or min(reached) < last):
            setattr(row, f"{clock}_warned", min(reached))
            db.flush()
            _to_desk(
                db, "grievance_due", number=row.number, clock=CLOCK_WORDS[clock],
                hours=min(reached),
            )  # fmt: skip


def _escalate(db: TenantSession, row: Grievance, clock: str) -> None:
    words = {"number": row.number, "clock": CLOCK_WORDS[clock]}
    org = identity.organisation(db)
    _to_desk(db, "grievance_missed", about=org.name if org else db.tenant_id, **words)
    if org and db.tenant_id != SWIFT_TENANT:
        with tenant_scope(db, SWIFT_TENANT):
            _to_desk(db, "grievance_missed", about=org.name, **words)


def tick(db: TenantSession, now: datetime) -> None:
    for row in repo.running(db):
        check_clocks(db, row, now)


# ---------------------------------------------------------------------------- the person


def _file(
    db: TenantSession, body: s.ComplaintIn, *, by: str | None, user: User | None,
    name: str, email: str | None, language: str, typed_org: str = "",
) -> s.ComplaintFiled:  # fmt: skip
    now, code = utcnow(), _new_code()
    row = Grievance(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "grievance"),
        code_hash=_hash(code), user_id=user.id if user else None, filed_by_ref=by, name=name,
        email=email, language=language, topic=body.topic, text=body.text, state="received",
        received_at=now, acknowledge_by=now + CLOCKS["acknowledge"][0],
        resolve_by=now + CLOCKS["resolve"][0],
    )  # fmt: skip
    db.add(row)
    db.flush()
    _entry(db, row, "receipt", now, f"Organisation typed: {typed_org}" if typed_org else "")
    _event(db, "grievance.received", by, row, topic=row.topic, number=row.number)
    _to_person(db, row, "grievance_receipt", code=code)
    _to_desk(db, "grievance_new", number=row.number)
    return s.ComplaintFiled(code=code, acknowledge_by=row.acknowledge_by, resolve_by=row.resolve_by)


def _desk_of(typed: str) -> str:
    """The organisation whose desk takes it. Swift takes what names no organisation."""
    if TENANT_ID.match(typed):
        with session_scope(typed) as db:
            org = identity.organisation(db)
            if org and org.active:
                return typed
    return SWIFT_TENANT


def file_in_public(body: s.PublicComplaint, ip: str) -> s.ComplaintFiled:
    limits.hit(limits.COMPLAINT_IP, ip)
    desk = _desk_of(body.org.lower())
    with session_scope(desk) as db:
        return _file(
            db, body, by=None, user=None, name=body.name, email=body.email,
            language=body.language, typed_org="" if desk == body.org.lower() else body.org,
        )  # fmt: skip


def file_own(db: TenantSession, who: Principal, body: s.ComplaintIn) -> s.ComplaintFiled:
    user = identity.user(db, who.user_id)
    if user is None:
        raise NotFound("User not found")
    return _file(
        db, body, by=who.actor_ref, user=user, name=user.display_name, email=None,
        language=user.language,
    )  # fmt: skip


def _shown(db: TenantSession, row: Grievance) -> s.ComplaintOut:
    officer = repo.officer(db)
    return s.ComplaintOut(
        id=row.id, topic=row.topic, text=row.text, state=row.state, received_at=row.received_at,
        acknowledge_by=row.acknowledge_by, acknowledged_at=row.acknowledged_at,
        resolve_by=row.resolve_by, resolved_at=row.resolved_at, outcome=row.outcome,
        late=bool(row.acknowledge_missed_at or row.resolve_missed_at),
        officer=officer.name if officer else "",
        entries=[
            s.ComplaintEntryOut.model_validate(e)
            for e in repo.entries(db, row.id)
            if e.kind in ("answer", "reply")
        ],
    )  # fmt: skip


def _by_code(db: TenantSession, code: str, *, lock: bool = False) -> Grievance:
    row = repo.by_code(db, _hash(code), lock=lock)
    if row is None:
        raise NotFound("Nothing matches this code", code="unknown_code")
    return row


def status_in_public(body: s.ComplaintKey, ip: str) -> s.ComplaintOut:
    limits.hit(limits.COMPLAINT_IP, ip)
    with session_scope(_desk_of(body.org.lower())) as db:
        return _shown(db, _by_code(db, body.code))


def reply_in_public(body: s.PublicReply, ip: str) -> s.ComplaintOut:
    limits.hit(limits.COMPLAINT_IP, ip)
    with session_scope(_desk_of(body.org.lower())) as db:
        row = _by_code(db, body.code, lock=True)
        _reply(db, row, body.text, None, row.name)
        return _shown(db, row)


def own(db: TenantSession, who: Principal) -> list[s.ComplaintOut]:
    return [_shown(db, r) for r in repo.listed(db, who.user_id)]


def reply_own(db: TenantSession, who: Principal, row_id: uuid.UUID, text: str) -> None:
    row = rows.one(db, Grievance, row_id, lock=True)
    if row is None or row.user_id != who.user_id:
        raise NotFound("There is no such complaint")
    _reply(db, row, text, who, who.display_name)


def _reply(db: TenantSession, row: Grievance, text: str, by: Principal | None, name: str) -> None:
    if row.state == "resolved":
        raise Conflict("This complaint is closed", code="complaint_closed")
    if row.state == "waiting":
        row.state = "acknowledged"
        db.flush()
    _entry(db, row, "reply", utcnow(), text, by, name)
    _event(db, "grievance.replied", by.actor_ref if by else None, row)
    _to_desk(db, "grievance_replied", number=row.number)


# ---------------------------------------------------------------------------- the desk


def _row(row: Grievance, who: Principal) -> dict[str, Any]:
    own = row.filed_by_ref == who.actor_ref
    fields = s.GrievanceRow.model_fields.keys() - {"own"}
    return {**{f: getattr(row, f) for f in fields}, "own": own}


def listing(db: TenantSession, who: Principal) -> list[s.GrievanceRow]:
    return [s.GrievanceRow(**_row(r, who)) for r in repo.listed(db)]


def _get(db: TenantSession, row_id: uuid.UUID, *, lock: bool = False) -> Grievance:
    row = rows.one(db, Grievance, row_id, lock=lock)
    if row is None:
        raise NotFound("There is no such complaint")
    return row


def detail(db: TenantSession, who: Principal, row_id: uuid.UUID) -> s.GrievanceOut:
    row = _get(db, row_id)
    return s.GrievanceOut(
        **_row(row, who), name=row.name, email=row.email, language=row.language, text=row.text,
        has_account=row.user_id is not None,
        entries=[s.ComplaintEntryOut.model_validate(e) for e in repo.entries(db, row.id)],
    )  # fmt: skip


def _to_answer(db: TenantSession, who: Principal, row_id: uuid.UUID, now: datetime) -> Grievance:
    row = _get(db, row_id, lock=True)
    if row.filed_by_ref == who.actor_ref:
        raise Forbidden("Somebody else answers your own complaint", code="second_person")
    if row.state == "resolved":
        raise Conflict("This complaint is closed", code="complaint_closed")
    check_clocks(db, row, now)  # a late answer is recorded as late, whatever the hour
    return row


def _acknowledge(db: TenantSession, who: Principal, row: Grievance, now: datetime) -> None:
    if row.acknowledged_at is None:
        row.acknowledged_at, row.acknowledged_by_ref = now, who.actor_ref
        _event(db, "grievance.acknowledged", who.actor_ref, row)


def answer(
    db: TenantSession, who: Principal, row_id: uuid.UUID, body: s.GrievanceAnswer,
    now: datetime | None = None,
) -> None:  # fmt: skip
    now = now or utcnow()
    row = _to_answer(db, who, row_id, now)
    _acknowledge(db, who, row, now)
    row.state = "waiting" if body.waiting else "acknowledged"
    db.flush()
    _entry(db, row, "answer", now, body.text, who)
    _event(db, "grievance.answered", who.actor_ref, row, waiting=body.waiting)
    _to_person(db, row, "grievance_answer")


def note(db: TenantSession, who: Principal, row_id: uuid.UUID, text: str) -> None:
    row = _get(db, row_id, lock=True)
    if row.filed_by_ref == who.actor_ref:
        raise Forbidden("Somebody else answers your own complaint", code="second_person")
    _entry(db, row, "note", utcnow(), text, who)


def resolve(
    db: TenantSession, who: Principal, row_id: uuid.UUID, body: s.GrievanceEnd,
    now: datetime | None = None,
) -> None:  # fmt: skip
    now = now or utcnow()
    row = _to_answer(db, who, row_id, now)
    _acknowledge(db, who, row, now)
    row.state, row.outcome = "resolved", body.outcome
    row.resolved_at, row.resolved_by_ref = now, who.actor_ref
    db.flush()
    _entry(db, row, "answer", now, body.text, who)
    _event(db, "grievance.resolved", who.actor_ref, row, outcome=body.outcome)
    _to_person(db, row, "grievance_answer")


# ---------------------------------------------------------------------------- the officer


def officer_name(org: str, ip: str) -> s.OfficerOut:
    limits.hit(limits.PORTAL_IP, ip)
    with session_scope(_desk_of(org.lower())) as db:
        row = repo.officer(db)
        return s.OfficerOut(name=row.name if row else "")


def officer(db: TenantSession) -> s.OfficerSettings:
    row = repo.officer(db)
    if row is None:
        return s.OfficerSettings(name="", email="", row_version=0)
    return s.OfficerSettings.model_validate(row)


def save_officer(db: TenantSession, who: Principal, body: s.OfficerIn) -> None:
    identity.organisation(db, lock=True)
    row = repo.officer(db, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row is None:
        row = GrievanceOfficer(tenant_id=db.tenant_id)
        db.add(row)
    row.name, row.email = body.name, body.email
    db.flush()
    audit.record(
        db, "grievance.officer_changed", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=who.actor_ref,
    )  # fmt: skip
