"""What a phone may keep, and what it says about its copy (docs/ARCHITECTURE.md §10)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from app.schemas.contracts import C2KnowledgeResponse
from app.schemas.identity import In, Out
from app.schemas.knowledge import Language
from app.schemas.learn import LessonPart

Held = Annotated[list[uuid.UUID], Field(max_length=5000)]
Batch = Field(min_length=1, max_length=20)


class SyncIn(In):
    language: Language
    #: The guide versions on the phone now.
    held: Held


class KeepGuide(Out):
    key: str
    version_id: uuid.UUID
    #: Changes when one word of the text changes.
    stamp: str
    title: str
    risk: str
    #: How long it may be used without a connection (D-06).
    hours: int


class KeepLesson(Out):
    course_id: uuid.UUID
    step_id: uuid.UUID
    course: str
    title: str
    language: str
    done: bool
    hours: int


class FieldPlan(Out):
    server_time: datetime
    language: str
    guides: list[KeepGuide]
    lessons: list[KeepLesson]
    #: Guides for certain roles only. They need a connection.
    restricted: int
    #: Guides that are not approved in this language.
    other_language: int


class GuidesIn(In):
    language: Language
    keys: Annotated[list[Annotated[str, Field(max_length=120)]], Batch]


class KeptGuide(Out):
    key: str
    version_id: uuid.UUID
    stamp: str
    answer: C2KnowledgeResponse


class StepRef(In):
    course_id: uuid.UUID
    step_id: uuid.UUID


class LessonsIn(In):
    steps: Annotated[list[StepRef], Batch]


class KeptLesson(Out):
    course_id: uuid.UUID
    step_id: uuid.UUID
    parts: list[LessonPart]


class OfflineEvent(In):
    """Something done without a connection. Its age is sent, as the phone's clock may be wrong."""

    id: uuid.UUID
    kind: Literal["guide", "lesson"]
    seconds_ago: int = Field(ge=0)
    version_id: uuid.UUID | None = None
    language: Language | None = None
    course_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None


class FinishIn(In):
    held: Held
    events: Annotated[list[OfflineEvent], Field(max_length=200)]


class FinishOut(Out):
    #: Lessons that could not be counted, for example because the course has a new version.
    refused: list[uuid.UUID]


class CopyOut(Out):
    #: When this session last checked its copy. None: it never had one.
    synced_at: datetime | None


class ReaderOut(Out):
    #: None: somebody who used it inside another application, or whose account is gone.
    name: str | None
    last_at: datetime
    times: int


class PhoneOut(Out):
    name: str
    synced_at: datetime


class ReachOut(Out):
    readers: list[ReaderOut]
    phones: list[PhoneOut]
