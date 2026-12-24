"""P5.2: holidays, working weeks and timezones."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.services.studio import templates
from app.services.studio.calendar import Calendar


def cal(
    zone: str = "Asia/Kolkata", days: tuple[int, ...] = (1, 2, 3, 4, 5), *off: date
) -> Calendar:
    return Calendar(ZoneInfo(zone), frozenset(days), time(9), time(18), frozenset(off))


def local(c: Calendar, moment: datetime) -> str:
    return moment.astimezone(c.zone).strftime("%Y-%m-%d %H:%M")


def test_two_days_from_friday_end_on_tuesday() -> None:
    c = cal()
    friday = datetime(2030, 1, 4, 15, 0, tzinfo=c.zone)
    assert local(c, c.add(friday, 2)) == "2030-01-08 15:00"


def test_a_holiday_does_not_count() -> None:
    c = cal("Asia/Kolkata", (1, 2, 3, 4, 5), date(2030, 1, 7))
    friday = datetime(2030, 1, 4, 15, 0, tzinfo=c.zone)
    assert local(c, c.add(friday, 1)) == "2030-01-08 15:00"


def test_a_week_from_sunday_to_thursday() -> None:
    c = cal("Asia/Dubai", (7, 1, 2, 3, 4))
    thursday = datetime(2030, 1, 3, 10, 0, tzinfo=c.zone)
    assert local(c, c.add(thursday, 1)) == "2030-01-06 10:00"


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        ("2030-01-04 20:00", "2030-01-08 09:00"),  # Friday evening counts from Monday morning
        ("2030-01-05 11:00", "2030-01-08 09:00"),  # so does Saturday
        ("2030-01-07 06:00", "2030-01-08 09:00"),  # before work starts
        ("2030-01-07 18:00", "2030-01-09 09:00"),  # exactly at the end of the day
    ],
)
def test_outside_working_hours(at: str, expected: str) -> None:
    c = cal()
    moment = datetime.strptime(at, "%Y-%m-%d %H:%M").replace(tzinfo=c.zone)
    assert local(c, c.add(moment, 1)) == expected


def test_the_project_decides_which_day_it_is() -> None:
    """18:30 UTC on Thursday is Friday in India and still Thursday in London."""
    moment = datetime(2030, 1, 3, 18, 45, tzinfo=UTC)
    assert cal().day_of(moment) == date(2030, 1, 4)
    assert cal("Europe/London").day_of(moment) == date(2030, 1, 3)


def test_the_wall_clock_holds_when_the_clocks_change() -> None:
    c = cal("Europe/London")
    friday = datetime(2030, 3, 29, 15, 0, tzinfo=c.zone)  # clocks change on the Sunday
    due = c.add(friday, 1)
    assert local(c, due) == "2030-04-01 15:00"
    assert due.astimezone(UTC).hour == 14


@pytest.mark.parametrize("name", templates.FORMATS)
def test_every_format_and_tool_gives_a_complete_plan(name: str) -> None:
    found = templates.FORMATS[name]
    assert found.make in {x.title for x in found.stages}
    for tool in found.tools:
        plan = templates.stages(name, tool)
        assert (plan[0].title, plan[0].days, plan[-1].title) == ("Discovery", 2, "Published")
        gates = [x.gate for x in plan]
        assert gates[-1] == "none"
        assert "release" in gates and "client" in gates
        assert gates.index("client") < gates.index("release")
        made = next(x for x in plan if x.title == found.make)
        assert set(templates.TOOLS[tool]) <= set(made.tasks)
        assert all(x.rounds for x in plan if x.gate == "client")
