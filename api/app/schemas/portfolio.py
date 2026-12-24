"""Figures across clients. There is no field for a person in here."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out

MONTH = r"^20\d\d-(0[1-9]|1[0-2])$"
Month = Annotated[str, StringConstraints(pattern=MONTH)]


class PortfolioClient(Out):
    tenant_id: str
    name: str
    active: bool
    synthetic: bool
    guides_live: int
    courses_live: int
    reviews_waiting: int
    #: Percent of current enrolments that are finished. Empty below five people.
    finished_percent: int | None
    overdue_percent: int | None
    projects_active: int
    deliverables_late: int
    complaints_open: int
    complaints_late: int
    privacy_open: int
    privacy_late: int


class UsageLine(Out):
    meter: str
    unit: str
    quantity: float
    included: float | None
    #: What is above the plan.
    extra: float
    #: 0, 80 or 100: the part of the plan that is used.
    level: int
    #: Only for limits that can be set here.
    row_version: int | None = Field(default=None)


class ClientUsage(Out):
    tenant_id: str
    name: str
    lines: list[UsageLine]


class Statement(Out):
    format: str = "swift-usage-1"
    month: str
    first_day: date
    last_day: date
    #: The month is still running.
    preliminary: bool
    made_at: datetime
    clients: list[ClientUsage]


class StatementAsk(In):
    month: Month
    kind: Literal["csv", "json"]
    #: One client, or all that the person may open.
    client: Annotated[str, StringConstraints(max_length=63)] | None = None


class LimitIn(In):
    client: Annotated[str, StringConstraints(max_length=63)]
    meter: Literal["seats", "storage_gb", "languages", "video_minutes", "ai_credits"]
    included: Annotated[float, Field(gt=0, lt=1e9)] | None
    row_version: Annotated[int, Field(ge=0)]
