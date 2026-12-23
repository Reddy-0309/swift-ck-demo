"""Sessions that people attend: dates, seats, the waiting list, attendance and feedback.

Locks are always taken in this order: enrolment, session, booking.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import constant_equal, normalise_code, seal, unseal, utcnow
from app.models import Enrolment, SessionBooking, TrainingSession, User
from app.repositories import identity, rows
from app.repositories import learn as repo
from app.repositories import training as store
from app.schemas import training as t
from app.schemas.learn import SessionCard
from app.services import mail
from app.services.learn import progress

#: The check-in code changes this often. The one before still works, for slow phones.
CODE_SECONDS = 20
CHECK_IN_OPENS = timedelta(minutes=45)
CHECK_IN_CLOSES = timedelta(minutes=15)


def _event(
    db: TenantSession, action: str, ref: str | None, row: TrainingSession | SessionBooking,
    **details: Any,
) -> None:  # fmt: skip
    entity = "session" if isinstance(row, TrainingSession) else "booking"
    audit.record(db, action, entity_type=entity, entity_id=str(row.id), actor_ref=ref, **details)


def get(db: TenantSession, session_id: uuid.UUID, *, lock: bool = False) -> TrainingSession:
    row = rows.one(db, TrainingSession, session_id, lock=lock)
    if row is None:
        raise NotFound("Session not found")
    return row


def _run(
    db: TenantSession, who: Principal, session_id: uuid.UUID, *, lock: bool = False
) -> TrainingSession:
    """Instructors reach only the sessions they run."""
    row = get(db, session_id, lock=lock)
    if Cap.SESSION_MANAGE not in who.caps and row.instructor_id != who.user_id:
        raise NotFound("Session not found")
    return row


# ---------------------------------------------------------------------------- telling people


def _tell(db: TenantSession, row: TrainingSession, template: str, users: Iterable[User]) -> None:
    org = identity.organisation(db)
    assert org is not None
    zone = ZoneInfo(org.timezone)
    start, end = row.starts_at.astimezone(zone), row.ends_at.astimezone(zone)
    when = f"{start:%A %-d %B %Y, %H:%M} to {end:%H:%M} ({org.timezone})"
    for user in users:
        if user.email and user.status == "active":
            mail.queue(
                db, to=user.email, template=template, org=org, path="/learn",
                name=user.display_name, session=row.title, when=when,
                place=row.place or "It takes place online.",
            )  # fmt: skip


def remind(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly: once, the day before."""
    from app.services.learn.enrolment import FROM_HOUR, TO_HOUR

    now = now or utcnow()
    org = identity.organisation(db)
    if org is None or not org.active:
        return 0
    if not FROM_HOUR <= now.astimezone(ZoneInfo(org.timezone)).hour < TO_HOUR:
        return 0
    found = store.to_remind(db, now, now + timedelta(hours=26))
    for booking, row, user in found:
        booking.reminded_at = now
        _tell(db, row, "session_soon", [user])
    return len(found)


# ---------------------------------------------------------------------------- planning


def choices(db: TenantSession) -> t.SessionChoices:
    live = {v.id: v for v in repo.versions(db, None, "published")}
    people, _ = identity.users(db, search="", status=None, limit=5000, offset=0)
    return t.SessionChoices(
        steps=[
            t.SessionStep(
                course_id=live[x.version_id].course_id, course=live[x.version_id].title,
                step_key=x.key, step=x.title,
            )
            for x in repo.steps(db, live)
            if x.kind == "session"
        ],
        instructors=[
            t.Instructor(id=u.id, name=u.display_name)
            for u in people
            if "instructor" in u.roles and u.status not in ("suspended", "deactivated")
        ],
    )  # fmt: skip


def _check(db: TenantSession, body: t.SessionPlan) -> None:
    if body.instructor_id is None:
        return
    user = identity.user(db, body.instructor_id)
    if user is None or "instructor" not in user.roles:
        raise Invalid("This person is not an instructor", code="not_an_instructor")


def plan(db: TenantSession, who: Principal, body: t.SessionNew) -> uuid.UUID:
    version = next(iter(repo.versions(db, [body.course_id], "published")), None)
    step = next(
        (x for x in repo.steps(db, [version.id] if version else []) if x.key == body.step_key), None
    )
    if version is None or step is None or step.kind != "session":
        raise NotFound("Step not found")
    if body.starts_at <= utcnow():
        raise Invalid("Choose a time in the future", code="in_the_past")
    _check(db, body)
    row = TrainingSession(
        id=uuid.uuid4(), tenant_id=db.tenant_id, language=version.language,
        sealed_secret=seal(secrets.token_hex(32)), created_by_ref=who.actor_ref,
        **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(
        db, "session.created", who.actor_ref, row,
        course_id=str(row.course_id), capacity=row.capacity,
    )  # fmt: skip
    return row.id


def change(db: TenantSession, who: Principal, session_id: uuid.UUID, body: t.SessionChange) -> None:
    row = get(db, session_id, lock=True)
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row.cancelled_at:
        raise Conflict("This session was cancelled", code="session_cancelled")
    _check(db, body)
    new = body.model_dump(exclude={"row_version"})
    changed = sorted(k for k, v in new.items() if getattr(row, k) != v)
    if not changed:
        return
    held = store.seats(db, [row.id]).get(row.id, {}).get("booked", 0)
    if body.capacity < held:
        raise Conflict("More people than that have a seat", code="capacity_below_booked")
    for k in changed:
        setattr(row, k, new[k])
    _event(db, "session.changed", who.actor_ref, row, fields=changed)
    db.flush()
    if {"starts_at", "ends_at", "place"} & set(changed) and row.starts_at > utcnow():
        people = store.roster(db, row.id)
        for booking, _ in people:
            booking.reminded_at = None
        _tell(db, row, "session_changed", [u for b, u in people if b.state == "booked"])
    _fill(db, row)


def cancel(db: TenantSession, who: Principal, session_id: uuid.UUID) -> None:
    row = get(db, session_id, lock=True)
    if row.cancelled_at:
        return
    people = store.roster(db, row.id)
    if any(b.attended for b, _ in people):
        raise Conflict("People have attended this session", code="already_attended")
    row.cancelled_at = utcnow()
    _event(db, "session.cancelled", who.actor_ref, row, people=len(people))
    if row.ends_at > utcnow():
        _tell(db, row, "session_cancelled", [u for _, u in people])


# ---------------------------------------------------------------------------- seats


def _fill(db: TenantSession, row: TrainingSession) -> None:
    """Give free seats to the people who waited longest. Call with the session locked."""
    if row.cancelled_at or row.starts_at <= utcnow():
        return
    db.flush()
    free = row.capacity - store.seats(db, [row.id]).get(row.id, {}).get("booked", 0)
    if free <= 0:
        return
    moved = store.next_waiting(db, row.id, free)
    for b in moved:
        b.state = "booked"
        _event(db, "session.booked", None, b, state="booked", by_self=False)
    db.flush()
    _tell(db, row, "seat", repo.people(db, [b.user_id for b in moved]).values())


def take_seat(
    db: TenantSession, row: TrainingSession, user_id: uuid.UUID, *, actor_ref: str, by_self: bool
) -> str:
    """Call with the session locked, so that two people cannot get the last seat."""
    booking = store.booking(db, row.id, user_id, lock=True)
    if booking and booking.state != "cancelled":
        return booking.state
    counts = store.seats(db, [row.id]).get(row.id, {})
    free = counts.get("booked", 0) < row.capacity and not counts.get("waiting", 0)
    if booking is None:
        booking = SessionBooking(
            id=uuid.uuid4(), tenant_id=db.tenant_id, session_id=row.id, user_id=user_id
        )
        db.add(booking)
    booking.state, booking.asked_at = "booked" if free else "waiting", utcnow()
    booking.reminded_at = None
    db.flush()
    _event(db, "session.booked", actor_ref, booking, state=booking.state, by_self=by_self)
    return booking.state


def give_back(
    db: TenantSession, row: TrainingSession, user_id: uuid.UUID, *, actor_ref: str, by_self: bool
) -> None:
    booking = store.booking(db, row.id, user_id, lock=True)
    if booking is None or booking.state == "cancelled":
        raise NotFound("Booking not found")
    if booking.attended is not None:
        raise Conflict("Attendance is already recorded", code="already_attended")
    booking.state = "cancelled"
    _event(db, "session.left", actor_ref, booking, by_self=by_self)
    _fill(db, row)


def release(db: TenantSession, who: Principal, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """Somebody left the course: their seats in the future are free again."""
    bookings = store.bookings_of(db, user_id)
    for row in store.sessions(db, course_id=course_id, since=utcnow()):
        b = bookings.get(row.id)
        if b and b.state != "cancelled" and b.attended is None:
            give_back(
                db, get(db, row.id, lock=True), user_id, actor_ref=who.actor_ref, by_self=False
            )


def add_people(
    db: TenantSession, who: Principal, session_id: uuid.UUID, user_ids: list[uuid.UUID]
) -> t.SeatsOut:
    row = get(db, session_id, lock=True)
    if row.cancelled_at:
        raise Conflict("This session was cancelled", code="session_cancelled")
    on_course = {e.user_id for e in repo.enrolments(db, course_id=row.course_id)}
    if set(user_ids) - on_course:
        raise Invalid("Add these people to the course first", code="not_enrolled")
    states = [
        take_seat(db, row, u, actor_ref=who.actor_ref, by_self=False)
        for u in dict.fromkeys(user_ids)
    ]
    return t.SeatsOut(booked=states.count("booked"), waiting=states.count("waiting"))


def remove_person(
    db: TenantSession, who: Principal, session_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    give_back(
        db, get(db, session_id, lock=True), user_id, actor_ref=who.actor_ref, by_self=False
    )  # fmt: skip


# ---------------------------------------------------------------------------- staff views


def _listed(db: TenantSession, found: Iterable[TrainingSession]) -> list[t.SessionListed]:
    found = list(found)
    counts = store.seats(db, [r.id for r in found])
    names = repo.people(db, [r.instructor_id for r in found if r.instructor_id])
    titles = {v.course_id: v.title for v in repo.versions(db, None, "published")}
    return [
        t.SessionListed(
            id=r.id, title=r.title, course=titles.get(r.course_id, ""), language=r.language,
            place=r.place, meeting_url=r.meeting_url, instructor_id=r.instructor_id,
            instructor=names[r.instructor_id].display_name if r.instructor_id in names else None,
            starts_at=r.starts_at, ends_at=r.ends_at, capacity=r.capacity,
            booked=counts.get(r.id, {}).get("booked", 0),
            waiting=counts.get(r.id, {}).get("waiting", 0),
            attended=counts.get(r.id, {}).get("attended", 0),
            cancelled=r.cancelled_at is not None, row_version=r.row_version,
        )
        for r in found
    ]  # fmt: skip


def listing(db: TenantSession, who: Principal, *, past: bool) -> list[t.SessionListed]:
    mine = None if Cap.SESSION_MANAGE in who.caps else who.user_id
    found = store.sessions(db, instructor_id=mine, since=None if past else utcnow())
    if past:
        found = [r for r in reversed(found) if r.ends_at < utcnow()][:200]
    return _listed(db, found)


def detail(db: TenantSession, who: Principal, session_id: uuid.UUID) -> t.SessionDetail:
    row = _run(db, who, session_id)
    people = store.roster(db, row.id)
    given = [b for b, _ in people if b.rating]
    # Few answers would show who said what.
    enough = len(given) >= get_settings().min_cell_size
    return t.SessionDetail(
        **_listed(db, [row])[0].model_dump(),
        people=[
            t.RosterRow(
                user_id=u.id, name=u.display_name, login_id=u.login_id, state=b.state,
                attended=b.attended, marked_at=b.marked_at,
                by_code=None if b.attended is None else b.marked_by_ref is None,
            )
            for b, u in people
        ],
        ratings=len(given),
        average=round(sum(b.rating or 0 for b in given) / len(given), 1) if enough else None,
        comments=sorted(b.comment for b in given if b.comment) if enough else [],
    )  # fmt: skip


# ---------------------------------------------------------------------------- attendance


def settle(db: TenantSession, enrolment: Enrolment) -> None:
    """Finish the steps whose session this person attended. Call with the enrolment locked.

    Attendance can come before the person starts the course, so it is also counted when they do.
    """
    if enrolment.version_id is None or enrolment.removed_at:
        return
    # A session from an earlier round does not count when somebody takes the course again.
    came = {
        k
        for k, b in store.bookings_of(db, enrolment.user_id).items()
        if b.attended and b.marked_at and b.marked_at >= enrolment.created_at
    }
    if not came:
        return
    keys = {r.step_key for r in rows.some(db, TrainingSession, came).values()}
    done = progress.done_keys(repo.progress(db, [enrolment.id]).get(enrolment.id, {}))
    for step in repo.steps(db, [enrolment.version_id]):
        if step.kind == "session" and step.key in keys - done:
            attempt = progress.new_attempt(db, enrolment, step, utcnow())
            progress.finish(db, enrolment, attempt, passed=None)


def _attend(
    db: TenantSession, row: TrainingSession, user_id: uuid.UUID, came: bool, ref: str | None
) -> None:
    enrolment = repo.enrolment(db, user_id, row.course_id, lock=True)
    booking = store.booking(db, row.id, user_id, lock=True)
    if booking is None or booking.state == "cancelled":
        raise NotFound("Booking not found")
    before = booking.attended
    if before == came:
        return
    booking.attended, booking.marked_at, booking.marked_by_ref = came, utcnow(), ref
    if before is None:
        _event(
            db, "attendance.recorded", ref, booking,
            session_id=str(row.id), attended=came, how="staff" if ref else "code",
        )  # fmt: skip
    else:
        _event(
            db, "attendance.corrected", ref, booking,
            session_id=str(row.id), before=before, after=came,
        )  # fmt: skip
    db.flush()
    if came and enrolment:
        settle(db, enrolment)


def mark(
    db: TenantSession, who: Principal, session_id: uuid.UUID, user_id: uuid.UUID, came: bool
) -> None:
    row = _run(db, who, session_id)
    if user_id == who.user_id:
        raise Forbidden("Somebody else must record your attendance", code="own_work")
    if row.cancelled_at:
        raise Conflict("This session was cancelled", code="session_cancelled")
    if utcnow() < row.starts_at - CHECK_IN_OPENS:
        raise Conflict("This session has not started", code="too_early")
    _attend(db, row, user_id, came, who.actor_ref)


def _code(row: TrainingSession, slot: int) -> str:
    message = f"{row.id}:{slot}".encode()
    digest = hmac.new(unseal(row.sealed_secret).encode(), message, hashlib.sha256).digest()
    return base64.b32encode(digest)[:8].decode()


def _check_in_open(row: TrainingSession, now: datetime) -> None:
    if row.cancelled_at:
        raise Conflict("This session was cancelled", code="session_cancelled")
    if now < row.starts_at - CHECK_IN_OPENS:
        raise Conflict("Check-in is not open yet", code="too_early")
    if now > row.ends_at + CHECK_IN_CLOSES:
        raise Conflict("Check-in is closed", code="check_in_closed")


def current_code(db: TenantSession, who: Principal, session_id: uuid.UUID) -> t.CheckInCode:
    row, now = _run(db, who, session_id), utcnow()
    _check_in_open(row, now)
    slot, into = divmod(now.timestamp(), CODE_SECONDS)
    code = _code(row, int(slot))
    return t.CheckInCode(
        code=code,
        url=f"{get_settings().portal_origin(db.tenant_id)}/check-in/{row.id}#{code}",
        seconds_left=round(CODE_SECONDS - into, 1),
    )


def check_in(db: TenantSession, who: Principal, session_id: uuid.UUID, code: str) -> None:
    """The person's own seat only: a code passed on to somebody without one does nothing."""
    row, now = get(db, session_id), utcnow()
    _check_in_open(row, now)
    slot = int(now.timestamp() // CODE_SECONDS)
    given = normalise_code(code)
    if not any([constant_equal(_code(row, s), given) for s in (slot, slot - 1)]):
        raise Invalid("This code has expired. Scan the new one.", code="code_expired")
    booking = store.booking(db, row.id, who.user_id)
    if booking is None or booking.state != "booked":
        raise Conflict("You have no seat in this session", code="no_seat")
    if booking.attended is None:
        _attend(db, row, who.user_id, True, None)
    elif not booking.attended:
        raise Conflict("Speak to the instructor", code="marked_absent")


# ---------------------------------------------------------------------------- for the learner


def cards(
    db: TenantSession, who: Principal, step: tuple[uuid.UUID, uuid.UUID] | None = None
) -> list[SessionCard]:
    """The dates of one step, or without a step the person's own seats still to come."""
    now, mine = utcnow(), store.bookings_of(db, who.user_id)
    if step:
        found = store.sessions(db, course_id=step[0], step_key=step[1])
    else:
        found = store.sessions(db, since=now)
    org = identity.organisation(db)
    counts = store.seats(db, [r.id for r in found])
    names = repo.people(db, [r.instructor_id for r in found if r.instructor_id])
    out = []
    for r in found:
        b = mine.get(r.id)
        has = b if b and b.state != "cancelled" else None
        if not has and (step is None or r.cancelled_at or r.starts_at <= now):
            continue
        seat = has and has.state == "booked" and not r.cancelled_at
        out.append(
            SessionCard(
                id=r.id, title=r.title, language=r.language, course_id=r.course_id, place=r.place,
                online=bool(r.meeting_url),
                link=r.meeting_url if seat else None,
                instructor=names[r.instructor_id].display_name
                if r.instructor_id in names else None,
                starts_at=r.starts_at, ends_at=r.ends_at, timezone=org.timezone if org else "UTC",
                seats_left=max(0, r.capacity - counts.get(r.id, {}).get("booked", 0)),
                mine=has.state if has else None, attended=has.attended if has else None,
                cancelled=r.cancelled_at is not None,
                may_rate=bool(has and has.attended and has.rating is None),
            )
        )  # fmt: skip
    return out


def rate(db: TenantSession, who: Principal, session_id: uuid.UUID, body: t.Rating) -> None:
    booking = store.booking(db, session_id, who.user_id, lock=True)
    if booking is None or not booking.attended:
        raise NotFound("Booking not found")
    booking.rating, booking.comment = body.rating, body.comment
