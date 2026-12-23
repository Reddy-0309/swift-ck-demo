"""How a learner books a session. Always for themselves, from a step that is open to them."""

from __future__ import annotations

import uuid

from app.core.db import TenantSession
from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import TrainingSession
from app.repositories import training as store
from app.services import limits
from app.services.learn import learner, training


def _session(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    session_id: uuid.UUID,
) -> TrainingSession:
    here = learner.open_step(db, who, course_id, step_id, "session")
    row = training.get(db, session_id, lock=True)
    if (row.course_id, row.step_key) != (course_id, here.step.key):
        raise NotFound("Session not found")
    if row.cancelled_at:
        raise Conflict("This session was cancelled", code="session_cancelled")
    if row.starts_at <= utcnow():
        raise Conflict("This session has started", code="session_started")
    return row


def book(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    session_id: uuid.UUID,
) -> str:
    row = _session(db, who, course_id, step_id, session_id)
    held = store.bookings_of(db, who.user_id)
    for other in store.sessions(db, course_id=course_id, step_key=row.step_key, since=utcnow()):
        b = held.get(other.id)
        if other.id != row.id and not other.cancelled_at and b and b.state != "cancelled":
            raise Conflict("Give back your other seat first", code="already_booked")
    return training.take_seat(db, row, who.user_id, actor_ref=who.actor_ref, by_self=True)


def leave(
    db: TenantSession,
    who: Principal,
    course_id: uuid.UUID,
    step_id: uuid.UUID,
    session_id: uuid.UUID,
) -> None:
    row = _session(db, who, course_id, step_id, session_id)
    training.give_back(db, row, who.user_id, actor_ref=who.actor_ref, by_self=True)


def check_in(db: TenantSession, who: Principal, session_id: uuid.UUID, code: str) -> None:
    limits.hit(limits.CHECK_IN, str(who.user_id))
    training.check_in(db, who, session_id, code)
