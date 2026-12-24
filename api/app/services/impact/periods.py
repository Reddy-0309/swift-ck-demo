"""Calendar quarters where the organisation is.

Only whole quarters are offered. Free dates would let a reader subtract two periods that differ by
one day, and so see what one person did.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.db import TenantSession
from app.core.errors import Invalid
from app.core.security import utcnow
from app.repositories import identity


@dataclass(frozen=True)
class Period:
    name: str
    first: date
    #: The last day that counts.
    last: date
    zone: ZoneInfo

    def moment(self, day: date) -> datetime:
        return datetime.combine(day, time(), self.zone)

    @property
    def start(self) -> datetime:
        return self.moment(self.first)

    @property
    def end(self) -> datetime:
        """Not included."""
        return self.moment(self.last + timedelta(days=1))


def name_of(day: date) -> str:
    return f"{day.year}-Q{(day.month + 2) // 3}"


def first_of(name: str) -> date:
    return date(int(name[:4]), int(name[-1]) * 3 - 2, 1)


def before(day: date) -> date:
    """The first day of the quarter before the one that starts on ``day``."""
    return first_of(name_of(day - timedelta(days=1)))


def today(db: TenantSession, now: datetime | None = None) -> tuple[date, ZoneInfo]:
    org = identity.organisation(db)
    zone = ZoneInfo(org.timezone if org else "UTC")
    return (now or utcnow()).astimezone(zone).date(), zone


def offered(db: TenantSession) -> list[str]:
    """Newest first. Events are kept for two years."""
    day = first_of(name_of(today(db)[0]))
    out = []
    for _ in range(8):
        out.append(name_of(day))
        day = before(day)
    return out


def period(db: TenantSession, name: str | None = None) -> Period:
    day, zone = today(db)
    name = name or name_of(day)
    if name not in offered(db):
        raise Invalid("Choose one of the quarters in the list", code="unknown_quarter")
    first = first_of(name)
    following = first_of(name_of(first + timedelta(days=100)))
    return Period(name, first, min(following, day) - timedelta(days=1), zone)
