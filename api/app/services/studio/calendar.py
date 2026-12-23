"""Working time. Each project has its own timezone, week, hours and holidays."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Calendar:
    zone: ZoneInfo
    #: ISO weekdays, 1 is Monday.
    workdays: frozenset[int]
    starts: time
    ends: time
    holidays: frozenset[date]

    def works(self, day: date) -> bool:
        return day.isoweekday() in self.workdays and day not in self.holidays

    def _next(self, day: date) -> date:
        day += timedelta(days=1)
        while not self.works(day):
            day += timedelta(days=1)
        return day

    def _previous(self, day: date) -> date:
        day -= timedelta(days=1)
        while not self.works(day):
            day -= timedelta(days=1)
        return day

    def open_from(self, moment: datetime) -> datetime:
        """The same moment, or the next one at which somebody works."""
        local = moment.astimezone(self.zone)
        day = local.date()
        if not self.works(day) or local.time() >= self.ends:
            local = datetime.combine(self._next(day), self.starts, self.zone)
        elif local.time() < self.starts:
            local = datetime.combine(day, self.starts, self.zone)
        return local

    def add(self, moment: datetime, days: int) -> datetime:
        """The same time of day, that many working days later. The clock on the wall counts, so
        a change to summer time in between does not move it."""
        local = self.open_from(moment)
        day = local.date()
        for _ in range(days):
            day = self._next(day)
        return datetime.combine(day, local.time(), self.zone).astimezone(UTC)

    def shift(self, day: date, days: int) -> date:
        for _ in range(days):
            day = self._next(day)
        return day

    def back(self, day: date, days: int) -> date:
        for _ in range(days):
            day = self._previous(day)
        return day

    def day_of(self, moment: datetime) -> date:
        return moment.astimezone(self.zone).date()
