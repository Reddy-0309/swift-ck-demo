from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import RowVersion
from app.schemas.learn import LinkBody, Title


class SessionPlan(In):
    title: Title
    place: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    #: For an online session.
    meeting_url: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None
    ) = None
    instructor_id: uuid.UUID | None = None
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    capacity: int = Field(ge=1, le=1000)

    @model_validator(mode="after")
    def _sensible(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("The end must be after the start")
        if (self.ends_at - self.starts_at).total_seconds() > 24 * 3600:
            raise ValueError("Plan a separate session for each day")
        if self.meeting_url:
            LinkBody(kind="link", url=self.meeting_url)
        elif not self.place:
            raise ValueError("Say where it takes place, or give the meeting link")
        return self


class SessionNew(SessionPlan):
    course_id: uuid.UUID
    step_key: uuid.UUID


class SessionChange(SessionPlan):
    row_version: RowVersion


class SessionListed(Out):
    id: uuid.UUID
    title: str
    course: str
    language: str
    place: str
    meeting_url: str | None
    instructor: str | None
    instructor_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime
    capacity: int
    booked: int
    waiting: int
    attended: int
    cancelled: bool
    row_version: int


class RosterRow(Out):
    user_id: uuid.UUID
    name: str
    login_id: str
    state: str
    attended: bool | None
    marked_at: datetime | None
    #: True when the person used the code, false when staff marked them.
    by_code: bool | None


class SessionDetail(SessionListed):
    people: list[RosterRow]
    ratings: int
    average: float | None
    #: Without names.
    comments: list[str]


class SessionStep(Out):
    course_id: uuid.UUID
    course: str
    step_key: uuid.UUID
    step: str


class Instructor(Out):
    id: uuid.UUID
    name: str


class SessionChoices(Out):
    steps: list[SessionStep]
    instructors: list[Instructor]


class SessionPeople(In):
    user_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=1000)]


class SeatsOut(Out):
    booked: int
    waiting: int


class SeatOut(Out):
    state: str


class Mark(In):
    attended: bool


class CheckInCode(Out):
    code: str
    #: What the picture says. The code is after the "#", so no server writes it to a log.
    url: str
    seconds_left: float


class CheckIn(In):
    session_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)


class Rating(In):
    rating: int = Field(ge=1, le=5)
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
