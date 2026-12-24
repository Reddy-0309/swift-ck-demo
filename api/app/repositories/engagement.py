"""Queries for the optional extras. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date

from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import (
    CourseQuestion,
    EngagementSettings,
    Enrolment,
    FeedCard,
    FeedSeen,
    LeaderboardMember,
    PointEntry,
    User,
)


def settings(db: TenantSession, *, lock: bool = False) -> EngagementSettings | None:
    q = select(EngagementSettings).where(EngagementSettings.tenant_id == db.tenant_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def add_points(
    db: TenantSession, user_id: uuid.UUID, kind: str, ref: uuid.UUID, points: int, day: date
) -> None:
    db.execute(
        insert(PointEntry)
        .values(
            id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=user_id, kind=kind, ref=ref,
            points=points, day=day,
        )
        .on_conflict_do_nothing()
    )  # fmt: skip


def total(db: TenantSession, user_id: uuid.UUID) -> int:
    q = select(func.coalesce(func.sum(PointEntry.points), 0)).where(
        PointEntry.tenant_id == db.tenant_id, PointEntry.user_id == user_id
    )
    return int(db.scalar(q) or 0)


def days(db: TenantSession, user_id: uuid.UUID) -> set[date]:
    q = select(PointEntry.day).where(
        PointEntry.tenant_id == db.tenant_id, PointEntry.user_id == user_id
    )
    return set(db.scalars(q.distinct()))


def courses_done(db: TenantSession, user_id: uuid.UUID) -> int:
    q = select(func.count(func.distinct(Enrolment.course_id))).where(
        Enrolment.tenant_id == db.tenant_id,
        Enrolment.user_id == user_id,
        Enrolment.completed_at.is_not(None),
    )
    return db.scalar(q) or 0


def is_member(db: TenantSession, user_id: uuid.UUID) -> bool:
    q = select(LeaderboardMember.user_id).where(
        LeaderboardMember.tenant_id == db.tenant_id, LeaderboardMember.user_id == user_id
    )
    return db.scalar(q) is not None


def leave(db: TenantSession, user_id: uuid.UUID) -> None:
    db.execute(
        delete(LeaderboardMember).where(
            LeaderboardMember.tenant_id == db.tenant_id, LeaderboardMember.user_id == user_id
        )
    )


def ranking(
    db: TenantSession, user_ids: Iterable[uuid.UUID], since: date
) -> Sequence[tuple[uuid.UUID, str, int]]:
    """Only people who chose to be listed. Under-18s never are, whatever a row says."""
    points = func.coalesce(func.sum(PointEntry.points), 0)
    rows = db.execute(
        select(User.id, User.display_name, points)
        .join(
            LeaderboardMember,
            and_(
                LeaderboardMember.tenant_id == User.tenant_id,
                LeaderboardMember.user_id == User.id,
            ),
        )
        .outerjoin(
            PointEntry,
            and_(
                PointEntry.tenant_id == User.tenant_id,
                PointEntry.user_id == User.id,
                PointEntry.day >= since,
            ),
        )
        .where(
            User.tenant_id == db.tenant_id,
            User.id.in_(list(user_ids)),
            User.is_minor.is_(False),
            User.status == "active",
        )
        .group_by(User.id, User.display_name)
        .order_by(points.desc(), func.lower(User.display_name), User.id)
    ).all()
    return [(i, name, int(p)) for i, name, p in rows]


# ---------------------------------------------------------------------------- cards


def cards(db: TenantSession, *states: str, limit: int = 500) -> Sequence[FeedCard]:
    q = select(FeedCard).where(FeedCard.tenant_id == db.tenant_id)
    if states:
        q = q.where(FeedCard.state.in_(states))
    return db.scalars(q.order_by(FeedCard.created_at.desc(), FeedCard.id).limit(limit)).all()


def feed(db: TenantSession, user_id: uuid.UUID, language: str, limit: int) -> Sequence[FeedCard]:
    """Published cards in one language that this person has not seen, newest first."""
    seen = select(FeedSeen.card_id).where(
        FeedSeen.tenant_id == db.tenant_id, FeedSeen.user_id == user_id
    )
    return db.scalars(
        select(FeedCard)
        .where(
            FeedCard.tenant_id == db.tenant_id,
            FeedCard.state == "published",
            FeedCard.language == language,
            FeedCard.id.not_in(seen),
        )
        .order_by(FeedCard.published_at.desc(), FeedCard.id)
        .limit(limit)
    ).all()


def note_seen(db: TenantSession, row: dict[str, object]) -> bool:
    """False if the person had seen the card before: the first answer counts."""
    done = db.scalar(
        insert(FeedSeen)
        .values(tenant_id=db.tenant_id, **row)
        .on_conflict_do_nothing()
        .returning(FeedSeen.card_id)
    )
    return done is not None


def seen_counts(db: TenantSession) -> dict[uuid.UUID, tuple[int, int]]:
    rows = db.execute(
        select(FeedSeen.card_id, func.count(), func.count().filter(FeedSeen.right.is_(True)))
        .where(FeedSeen.tenant_id == db.tenant_id)
        .group_by(FeedSeen.card_id)
    )
    return {c: (n, right) for c, n, right in rows}


# ---------------------------------------------------------------------------- questions


def course_questions(
    db: TenantSession,
    *,
    course_id: uuid.UUID | None = None,
    user_ids: Iterable[uuid.UUID] | None = None,
    state: str | None = None,
) -> Sequence[CourseQuestion]:
    q = select(CourseQuestion).where(CourseQuestion.tenant_id == db.tenant_id)
    if course_id:
        q = q.where(CourseQuestion.course_id == course_id)
    if user_ids is not None:
        q = q.where(CourseQuestion.user_id.in_(list(user_ids)))
    if state:
        q = q.where(CourseQuestion.state == state)
    return db.scalars(
        q.order_by(CourseQuestion.asked_at.desc(), CourseQuestion.id).limit(200)
    ).all()
