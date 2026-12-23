"""Queries for sessions that people attend. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import and_, func, or_, select

from app.core.db import TenantSession
from app.models import SessionBooking, TrainingSession, User


def sessions(
    db: TenantSession,
    *,
    course_id: uuid.UUID | None = None,
    step_key: uuid.UUID | None = None,
    instructor_id: uuid.UUID | None = None,
    since: datetime | None = None,
) -> Sequence[TrainingSession]:
    q = select(TrainingSession).where(TrainingSession.tenant_id == db.tenant_id)
    if course_id:
        q = q.where(TrainingSession.course_id == course_id)
    if step_key:
        q = q.where(TrainingSession.step_key == step_key)
    if instructor_id:
        q = q.where(TrainingSession.instructor_id == instructor_id)
    if since:
        q = q.where(TrainingSession.ends_at >= since)
    return db.scalars(q.order_by(TrainingSession.starts_at, TrainingSession.id).limit(1000)).all()


def seats(db: TenantSession, session_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    """How many people hold a seat, wait, and came."""
    out: dict[uuid.UUID, dict[str, int]] = {}
    rows = db.execute(
        select(
            SessionBooking.session_id,
            SessionBooking.state,
            func.count(),
            func.count().filter(SessionBooking.attended.is_(True)),
        )
        .where(
            SessionBooking.tenant_id == db.tenant_id,
            SessionBooking.session_id.in_(list(session_ids)),
        )
        .group_by(SessionBooking.session_id, SessionBooking.state)
    )
    for session_id, state, n, came in rows:
        own = out.setdefault(session_id, {"attended": 0})
        own[state] = n
        own["attended"] += came
    return out


def booking(
    db: TenantSession, session_id: uuid.UUID, user_id: uuid.UUID, *, lock: bool = False
) -> SessionBooking | None:
    q = select(SessionBooking).where(
        SessionBooking.tenant_id == db.tenant_id,
        SessionBooking.session_id == session_id,
        SessionBooking.user_id == user_id,
    )
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def bookings_of(db: TenantSession, user_id: uuid.UUID) -> dict[uuid.UUID, SessionBooking]:
    rows = db.scalars(
        select(SessionBooking).where(
            SessionBooking.tenant_id == db.tenant_id, SessionBooking.user_id == user_id
        )
    )
    return {b.session_id: b for b in rows}


def roster(db: TenantSession, session_id: uuid.UUID) -> Sequence[tuple[SessionBooking, User]]:
    rows = db.execute(
        select(SessionBooking, User)
        .join(User, and_(User.tenant_id == db.tenant_id, User.id == SessionBooking.user_id))
        .where(
            SessionBooking.tenant_id == db.tenant_id,
            SessionBooking.session_id == session_id,
            or_(SessionBooking.state != "cancelled", SessionBooking.attended.is_not(None)),
        )
        .order_by(SessionBooking.asked_at, SessionBooking.id)
    ).all()
    return [(b, u) for b, u in rows]


def next_waiting(db: TenantSession, session_id: uuid.UUID, limit: int) -> Sequence[SessionBooking]:
    return db.scalars(
        select(SessionBooking)
        .where(
            SessionBooking.tenant_id == db.tenant_id,
            SessionBooking.session_id == session_id,
            SessionBooking.state == "waiting",
        )
        .order_by(SessionBooking.asked_at, SessionBooking.id)
        .limit(limit)
        .with_for_update()
    ).all()


def to_remind(
    db: TenantSession, after: datetime, before: datetime
) -> Sequence[tuple[SessionBooking, TrainingSession, User]]:
    rows = db.execute(
        select(SessionBooking, TrainingSession, User)
        .join(
            TrainingSession,
            and_(
                TrainingSession.tenant_id == db.tenant_id,
                TrainingSession.id == SessionBooking.session_id,
            ),
        )
        .join(User, and_(User.tenant_id == db.tenant_id, User.id == SessionBooking.user_id))
        .where(
            SessionBooking.tenant_id == db.tenant_id,
            SessionBooking.state == "booked",
            SessionBooking.reminded_at.is_(None),
            TrainingSession.cancelled_at.is_(None),
            TrainingSession.starts_at.between(after, before),
            User.status == "active",
            User.email.is_not(None),
        )
        .with_for_update(of=SessionBooking)
    ).all()
    return [(b, s, u) for b, s, u in rows]
