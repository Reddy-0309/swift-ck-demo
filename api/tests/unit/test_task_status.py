"""The one label of a task, at every boundary of CLIENT_LIFECYCLE §3."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.models import ProjectTask
from app.services.studio import tracking
from app.services.studio.calendar import Calendar

#: Monday to Friday; Wednesday 9 January 2030 is a holiday.
CAL = Calendar(
    ZoneInfo("Asia/Kolkata"), frozenset({1, 2, 3, 4, 5}), time(9), time(18),
    frozenset({date(2030, 1, 9)}),
)  # fmt: skip
MON, TUE = date(2030, 1, 7), date(2030, 1, 8)


def task(**values: Any) -> ProjectTask:
    return ProjectTask(**{"state": "todo", "progress": 0, "title": "x", **values})


@pytest.mark.parametrize(
    ("values", "today", "status"),
    [
        ({}, MON, "todo"),
        ({"state": "doing"}, MON, "doing"),
        ({"state": "held"}, MON, "risk"),
        # Two working days before Friday is Tuesday, because Wednesday is a holiday.
        ({"due_on": date(2030, 1, 11)}, MON, "todo"),
        ({"due_on": date(2030, 1, 11)}, TUE, "risk"),
        # Two working days before Monday is the Thursday before the weekend.
        ({"state": "doing", "due_on": date(2030, 1, 14)}, TUE, "doing"),
        ({"state": "doing", "due_on": date(2030, 1, 14)}, date(2030, 1, 10), "risk"),
        ({"due_on": MON}, MON, "risk"),
        ({"due_on": MON}, TUE, "overdue"),
        ({"state": "review", "due_on": MON}, MON, "review"),
        ({"state": "rework", "due_on": MON}, MON, "rework"),
        ({"state": "review", "due_on": MON}, TUE, "overdue"),
        ({"done_at": datetime(2030, 1, 7, tzinfo=UTC), "due_on": date(2030, 1, 1)}, MON, "done"),
    ],
)
def test_the_first_rule_that_fits_wins(values: dict[str, Any], today: date, status: str) -> None:
    assert tracking.status(task(**values), CAL, today) == status


def test_progress_counts_hours_not_tasks() -> None:
    done = datetime(2030, 1, 7, tzinfo=UTC)
    tasks = [task(hours=1, done_at=done), task(hours=199), task(done_at=done)]
    assert tracking.progress(tasks) == (0, 1)
    assert tracking.progress([task(hours=2, done_at=done), task(hours=1)]) == (66, 0)
    assert tracking.progress([task()]) == (None, 1)
    assert tracking.progress([]) == (None, 0)


def test_hours_left_follow_the_progress() -> None:
    assert tracking.left([task(hours=8, progress=25), task()]) == 6.0
