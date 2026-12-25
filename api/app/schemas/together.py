"""Messages, meetings, dependencies, files, hours and lessons of a project."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field

from app.schemas.identity import In, Out
from app.schemas.knowledge import RowVersion
from app.schemas.studio import Body, Ref, TaskIn, Title, _words

Audience = Literal["team", "client"]
Month = Annotated[str, Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]
LongText = Annotated[str, _words(10000, 1)]


class ClientMessageIn(In):
    text: Body


class MessageIn(ClientMessageIn):
    audience: Audience
    #: People of the team who get a mail. Only for a message to the team.
    tell: Annotated[list[Ref], Field(max_length=10, default_factory=list)]


class ProjectMessageOut(Out):
    id: uuid.UUID
    at: datetime
    by: str | None
    mine: bool
    from_client: bool
    text: str
    told: list[str]


class ProjectMessages(Out):
    """The newest first."""

    messages: list[ProjectMessageOut]
    #: There are earlier ones: ask again with the time of the last one.
    more: bool


class MeetingIn(In):
    title: Title
    held_on: date
    present: Annotated[str, _words(1000)] = ""
    notes: LongText


class MeetingChange(MeetingIn):
    row_version: RowVersion


class MeetingTask(TaskIn):
    deliverable_id: uuid.UUID


class ClientMeeting(Out):
    id: uuid.UUID
    title: str
    held_on: date
    present: str
    notes: str
    shared_at: datetime | None


class TaskFromMeeting(Out):
    id: uuid.UUID
    title: str
    owner: str | None
    due_on: date | None
    done: bool


class MeetingOut(ClientMeeting):
    by: str | None
    may_change: bool
    tasks: list[TaskFromMeeting]
    row_version: int


class NeedsIn(In):
    #: All the tasks that have to be finished first.
    needs: Annotated[list[uuid.UUID], Field(max_length=20)]
    row_version: RowVersion


class TaskFileIn(In):
    upload_id: uuid.UUID


class TaskFileOut(Out):
    id: uuid.UUID
    name: str
    size: int
    by: str | None
    at: datetime
    may_remove: bool


class HoursIn(In):
    day: date
    hours: Annotated[float, Field(gt=0, le=24, multiple_of=0.25)]
    task_id: uuid.UUID | None = None
    note: Annotated[str, _words(500)] = ""


class HoursChange(HoursIn):
    row_version: RowVersion


class HoursOut(Out):
    id: uuid.UUID
    day: date
    hours: float
    task_id: uuid.UUID | None
    task: str | None
    deliverable: str | None
    note: str
    by: str | None
    #: Their own, and not closed yet.
    may_change: bool
    row_version: int


class SpentOnTask(Out):
    task_id: uuid.UUID
    task: str
    deliverable: str
    estimated: float | None
    spent: float
    done: bool


class TimesheetOut(Out):
    #: Hours can be written from the first of these days to the second.
    earliest: date
    today: date
    closed_on: date | None
    #: One month. Everybody's for project managers, and otherwise only the reader's own.
    entries: list[HoursOut]
    #: Of all months, only for project managers. Null for everybody else.
    tasks: list[SpentOnTask] | None
    #: Hours on the project itself, without a task.
    other: float | None


class CloseHours(In):
    #: The last closed day. Null opens everything again.
    day: date | None
    row_version: RowVersion


class MonthAsk(In):
    month: Month


class LessonIn(In):
    title: Title
    happened: Body
    advice: Body


class LessonChange(LessonIn):
    row_version: RowVersion


class LessonShare(In):
    #: The reader confirms that nothing in it points to the client.
    nothing_of_the_client: Literal[True]
    row_version: RowVersion


class LessonOut(Out):
    id: uuid.UUID
    title: str
    happened: str
    advice: str
    by: str | None
    created_at: datetime
    shared_at: datetime | None
    may_change: bool
    may_share: bool
    row_version: int


Found = Literal["deliverable", "storyboard", "build", "defect", "meeting", "lesson", "collection"]


class PastWorkAsk(In):
    text: Annotated[str, _words(200)] = ""


class PastWorkHit(Out):
    kind: Found
    #: Of the thing itself. The next two say where it is, except in Swift's own collection.
    id: uuid.UUID
    project_id: uuid.UUID | None
    project: str | None
    deliverable_id: uuid.UUID | None
    title: str
    snippet: str
    at: datetime


class PastWork(Out):
    """The newest first."""

    hits: list[PastWorkHit]
    #: There are more than these.
    more: bool
    may_withdraw: bool
