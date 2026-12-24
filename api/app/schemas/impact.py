"""Surveys, observations, business figures and reports."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion
from app.schemas.learn import Code, RowProblem, Title

Text300 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
PartKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,16}$")]
Quarter = Annotated[str, StringConstraints(pattern=r"^20[0-9]{2}-Q[1-4]$")]
Seen = Literal["yes", "no", "na"]

# ---------------------------------------------------------------------------- surveys


class SurveyQuestion(In):
    #: Leave out for a new question.
    key: PartKey | None = None
    kind: Literal["rating", "text"]
    text: Text300


class SurveyIn(In):
    open: bool = True
    questions: Annotated[list[SurveyQuestion], Field(min_length=1, max_length=20)]
    #: Leave out when the course has no survey yet.
    row_version: RowVersion | None = None


class SurveyAsked(Out):
    key: str
    kind: Literal["rating", "text"]
    text: str


class SurveyOut(Out):
    open: bool
    questions: list[SurveyAsked]
    row_version: int


class SurveyForMe(Out):
    #: ``later``: finish the course first. ``none``: nothing is asked.
    state: Literal["none", "later", "open", "answered"]
    questions: list[SurveyAsked]


class SurveyReply(In):
    ratings: Annotated[dict[PartKey, Annotated[int, Field(ge=1, le=5)]], Field(max_length=20)] = (
        Field(default={})
    )
    texts: Annotated[dict[PartKey, Note], Field(max_length=20)] = Field(default={})


# ---------------------------------------------------------------------------- observations


class ChecklistItem(In):
    key: PartKey | None = None
    text: Text300


class ChecklistIn(In):
    title: Title
    language: Language
    course_id: uuid.UUID | None = None
    items: Annotated[list[ChecklistItem], Field(min_length=1, max_length=30)]


class ChecklistChange(ChecklistIn):
    row_version: RowVersion


class ChecklistPart(Out):
    key: str
    text: str


class ChecklistOut(Out):
    id: uuid.UUID
    title: str
    language: str
    course_id: uuid.UUID | None
    items: list[ChecklistPart]
    row_version: int


class ObservationIn(In):
    checklist_id: uuid.UUID
    user_id: uuid.UUID
    day: date
    results: Annotated[dict[PartKey, Seen], Field(min_length=1, max_length=30)]
    note: Note = ""


class ObservationOut(Out):
    id: uuid.UUID
    checklist: str
    language: str
    day: date
    yes: int
    no: int
    note: str
    mine: bool


# ---------------------------------------------------------------------------- the team

Sign = Literal["overdue", "quiet", "not_started", "failing", "no_attempts"]


class StuckCourse(Out):
    enrolment_id: uuid.UUID
    title: str
    language: str
    due_on: date | None
    last_active_at: datetime | None
    signs: list[Sign]
    nudged_at: datetime | None


class Teammate(Out):
    user_id: uuid.UUID
    name: str
    work_role: str | None
    stuck: list[StuckCourse]
    observations: int


# ---------------------------------------------------------------------------- business figures


class KpiIn(In):
    code: Code
    name: Title
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    better: Literal["up", "down"]
    course_id: uuid.UUID | None = None


class KpiChange(In):
    name: Title
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    better: Literal["up", "down"]
    course_id: uuid.UUID | None = None
    row_version: RowVersion


class KpiPoint(Out):
    month: date
    value: float


class KpiOut(Out):
    id: uuid.UUID
    code: str
    name: str
    unit: str
    better: Literal["up", "down"]
    course_id: uuid.UUID | None
    values: list[KpiPoint]
    row_version: int


class KpiFile(In):
    text: Annotated[str, Field(max_length=500_000)]
    dry_run: bool = True


class KpiImported(Out):
    rows: int
    changed: int
    applied: bool
    problems: list[RowProblem]


# ---------------------------------------------------------------------------- reports

#: ``None`` in a count, a mean or a share: too few people, so the figure is hidden.
Count = int | None


class GroupCount(Out):
    #: None: people without a department.
    name: str | None
    people: Count


class SurveyResult(Out):
    key: str
    kind: Literal["rating", "text"]
    text: str
    answers: Count
    mean: float | None
    #: From 1 to 5.
    spread: list[Count]
    comments: list[str]


class Gain(Out):
    people: Count
    before: int | None
    after: int | None


class ItemResult(Out):
    step: str
    version: int
    prompt: str
    answers: Count
    right: int | None
    #: How far people who do well elsewhere in the quiz also do well here, from -1 to 1.
    separates: float | None
    signs: list[Literal["too_easy", "too_hard", "misleading"]]


class ObservedItem(Out):
    text: str
    #: People seen before and after they finished the course, and the share that did it.
    people_before: Count
    before: int | None
    people_after: Count
    after: int | None


class ObservedList(Out):
    title: str
    language: str
    items: list[ObservedItem]


class Transfer(Out):
    guides: int
    people: Count
    used_before: Count
    used_after: Count


class KpiResult(Out):
    name: str
    unit: str
    better: Literal["up", "down"]
    values: list[KpiPoint]


class CourseReport(Out):
    id: uuid.UUID
    title: str
    language: str
    quarter: str
    started: Count
    completed: Count
    departments: list[GroupCount]
    survey: list[SurveyResult]
    gain: Gain
    items: list[ItemResult]
    observed: list[ObservedList]
    transfer: Transfer
    kpis: list[KpiResult]
    minimum: int
    #: What each figure means, by the name of its part.
    definitions: dict[str, str]


class CourseImpact(Out):
    id: uuid.UUID
    title: str
    language: str
    started: Count
    completed: Count
    rating: float | None
    gain: int | None


class NeedGroup(Out):
    reason: str
    #: What the request was about, for example a task or a screen. Empty: a typed question.
    about: str
    language: str
    times: int


class ImpactOverview(Out):
    quarter: str
    quarters: list[str]
    #: Until the end of this day. A running quarter still changes.
    until: date
    answered: int
    unanswered: int
    courses: list[CourseImpact]
    needs: list[NeedGroup]
    minimum: int
    definitions: dict[str, str]


# ---------------------------------------------------------------------------- documents


class ReportNew(In):
    quarter: Annotated[str, StringConstraints(pattern=r"^\d{4}-Q[1-4]$")]


class ReportOut(Out):
    id: uuid.UUID
    quarter: str
    scheduled: bool
    #: "late": not ready after an hour. Somebody may ask for it again.
    state: Literal["waiting", "late", "ready"]
    size: int | None
    created_at: datetime


class ReportLink(Out):
    url: str


class ReportReaderOut(Out):
    user_id: uuid.UUID
    name: str
    chosen: bool


class ReportReadersIn(In):
    user_ids: Annotated[list[uuid.UUID], Field(max_length=50)]
