"""Metering inside one organisation."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select, union
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import (
    CourseVersion,
    GuideVersion,
    Translation,
    UsageAlert,
    UsageDay,
    UsageLimit,
    User,
)


def _write(db: TenantSession, day: date, meter: str, amount: float, *, add: bool) -> None:
    row = insert(UsageDay).values(tenant_id=db.tenant_id, day=day, meter=meter, amount=amount)
    new = row.excluded.amount
    db.execute(
        row.on_conflict_do_update(
            index_elements=["tenant_id", "day", "meter"],
            set_={"amount": UsageDay.amount + new if add else func.greatest(UsageDay.amount, new)},
        )
    )


def add(db: TenantSession, day: date, meter: str, amount: float) -> None:
    _write(db, day, meter, amount, add=True)


def peak(db: TenantSession, day: date, meter: str, amount: float) -> None:
    """Keeps the highest value of the day, so measuring twice changes nothing."""
    _write(db, day, meter, amount, add=False)


def measured(db: TenantSession, day: date, meter: str) -> bool:
    q = select(UsageDay.day).where(
        UsageDay.tenant_id == db.tenant_id, UsageDay.day == day, UsageDay.meter == meter
    )
    return db.scalar(q) is not None


def amount(db: TenantSession, day: date, meter: str) -> float:
    q = select(UsageDay.amount).where(
        UsageDay.tenant_id == db.tenant_id, UsageDay.day == day, UsageDay.meter == meter
    )
    return float(db.scalar(q) or 0)


def month(db: TenantSession, start: date, end: date) -> dict[str, tuple[float, float]]:
    """For each meter: the sum and the highest day."""
    q = (
        select(UsageDay.meter, func.sum(UsageDay.amount), func.max(UsageDay.amount))
        .where(UsageDay.tenant_id == db.tenant_id, UsageDay.day >= start, UsageDay.day < end)
        .group_by(UsageDay.meter)
    )
    return {meter: (total, top) for meter, total, top in db.execute(q)}


def seats(db: TenantSession) -> int:
    q = select(func.count()).where(User.tenant_id == db.tenant_id, User.status == "active")
    return db.scalar(q) or 0


def languages(db: TenantSession) -> int:
    """In how many languages something approved is published."""
    tid = db.tenant_id
    live = (GuideVersion.tenant_id == tid, GuideVersion.state == "published")
    found = union(
        select(GuideVersion.language).where(*live),
        select(Translation.language)
        .join(
            GuideVersion,
            (GuideVersion.id == Translation.version_id)
            & (GuideVersion.tenant_id == Translation.tenant_id),
        )
        .where(*live, Translation.tenant_id == tid, Translation.state == "approved"),
        select(CourseVersion.language).where(
            CourseVersion.tenant_id == tid, CourseVersion.state == "published"
        ),
    ).subquery()
    return db.scalar(select(func.count()).select_from(found)) or 0


def limits(db: TenantSession) -> Sequence[UsageLimit]:
    return db.scalars(select(UsageLimit).where(UsageLimit.tenant_id == db.tenant_id)).all()


def limit(db: TenantSession, meter: str) -> UsageLimit | None:
    q = select(UsageLimit).where(UsageLimit.tenant_id == db.tenant_id, UsageLimit.meter == meter)
    return db.scalars(q.with_for_update()).one_or_none()


def alert(db: TenantSession, start: date, meter: str, level: int, now: datetime) -> bool:
    """False when this warning went out before."""
    row = insert(UsageAlert).values(
        tenant_id=db.tenant_id, month=start, meter=meter, level=level, at=now
    )
    done: Any = db.execute(row.on_conflict_do_nothing().returning(UsageAlert.level))
    return done.first() is not None
