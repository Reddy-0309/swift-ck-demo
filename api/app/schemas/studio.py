from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator

from app.core.config import SUPPORTED_LANGUAGES
from app.schemas.identity import In, Out
from app.schemas.knowledge import RowVersion

Format = Literal[
    "course", "microlearning", "game", "video", "guide", "ilt_kit", "localisation", "application"
]
Tool = Literal[
    "storyline", "rise", "captivate", "ispring", "platform", "custom", "camera", "animation",
    "screen_recording", "powerpoint", "web_app",
]  # fmt: skip
Device = Literal["phone", "tablet", "laptop", "kiosk", "classroom"]
Gate = Literal["none", "client", "release"]
Kind = Literal["course", "guide", "video", "document", "application"]
#: start also takes a task back from review; approve and return are the reviewer's.
TaskStep = Literal["start", "hold", "send", "return", "approve", "finish", "reopen"]
Category = Literal["content", "design", "language", "technical", "accessibility"]


def _words(most: int, least: int = 0) -> Any:
    return StringConstraints(strip_whitespace=True, min_length=least, max_length=most)


Title = Annotated[str, _words(200, 1)]
Note = Annotated[str, _words(2000)]
Reason = Annotated[str, _words(2000, 1)]
Body = Annotated[str, _words(4000, 1)]
Ref = Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]


def _zone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone")
    return value


def _languages(values: list[str]) -> list[str]:
    if any(v not in SUPPORTED_LANGUAGES for v in values):
        raise ValueError("Unknown language")
    return list(dict.fromkeys(values))


def _workdays(values: list[int]) -> list[int]:
    if any(not 1 <= v <= 7 for v in values):
        raise ValueError("Unknown day")
    return sorted(set(values))


def _test_address(value: str) -> str:
    """Everybody who reviews the build reads it, so nothing in it may let somebody in."""
    parts = urlsplit(value)
    if (
        not value.startswith("https://")
        or not parts.hostname
        or "@" in parts.netloc
        or "?" in value
        or "#" in value
        or re.search(r"[\s\\\x00-\x1f\x7f]", value)
    ):
        raise ValueError("Use an https address without sign-in data, a question mark or an anchor")
    return value


Zone = Annotated[str, AfterValidator(_zone)]
LanguageList = Annotated[list[str], Field(max_length=20), AfterValidator(_languages)]
Workdays = Annotated[list[int], Field(max_length=7), AfterValidator(_workdays)]
Holidays = Annotated[list[date], Field(max_length=200), AfterValidator(lambda d: sorted(set(d)))]


# ---------------------------------------------------------------------------- the needs form


class Scope(In):
    title: Title
    kind: Kind | None = None


class Answers(In):
    """The form as far as it is filled in. Anything may still be missing."""

    title: Annotated[str, _words(200)] = ""
    goal: Note = ""
    audience: Annotated[str, _words(1000)] = ""
    devices: Annotated[list[Device], Field(max_length=5)] = Field(default=[])
    languages: LanguageList = Field(default=[])
    format: Format | None = None
    tool: Tool | None = None
    deliverables: Annotated[list[Scope], Field(max_length=50)] = Field(default=[])
    launch_on: date | None = None
    timezone: Zone | None = None
    workdays: Workdays = Field(default=[1, 2, 3, 4, 5])
    day_starts: time = time(9)
    day_ends: time = time(18)
    holidays: Holidays = Field(default=[])


class BriefSave(In):
    answers: Answers
    row_version: RowVersion


class BriefOut(Out):
    id: uuid.UUID
    answers: Answers
    #: Field names that a project still needs.
    missing: list[str]
    #: Working days that the chosen format takes.
    working_days: int | None
    by: str
    updated_at: datetime
    row_version: int


class FormatOut(Out):
    code: str
    kind: str
    tools: list[str]
    stages: list[str]
    working_days: int


# ---------------------------------------------------------------------------- projects


class Crew(Out):
    ref: str
    name: str
    roles: list[str]


class ProjectListed(Out):
    id: uuid.UUID
    code: str
    title: str
    format: str
    state: str
    manager: str | None
    launch_on: date | None
    deliverables: int
    finished: int
    overdue: int


class StageOut(Out):
    id: uuid.UUID
    title: str
    days: int
    gate: str
    rounds: int


class StageIn(In):
    #: Missing for a new stage.
    id: uuid.UUID | None = None
    title: Annotated[str, _words(120, 1)]
    days: int = Field(ge=0, le=400)
    gate: Gate = "none"
    rounds: int = Field(default=0, ge=0, le=20)


class StagesIn(In):
    stages: Annotated[list[StageIn], Field(min_length=2, max_length=20)]
    row_version: RowVersion


class StudioTaskOut(Out):
    id: uuid.UUID
    stage_id: uuid.UUID
    title: str
    required: bool
    owner_ref: str | None
    owner: str | None
    reviewer_ref: str | None
    reviewer: str | None
    priority: str
    state: str
    progress: int
    hours: float | None
    starts_on: date | None
    due_on: date | None
    #: The one label that people see: done, overdue, review, rework, risk, doing or todo.
    status: str
    #: What the reader may do with it now.
    steps: list[TaskStep]
    overdue: bool
    done: bool
    done_by: str | None
    #: The tasks that have to be finished first.
    needs: list[uuid.UUID]
    #: Titles of those that are still open. Until then the task can only be put on hold.
    waits_for: list[str]
    #: Planned to start before one of them is due.
    too_early: bool
    files: int
    row_version: int


class TaskListed(StudioTaskOut):
    project_id: uuid.UUID
    project: str
    project_code: str
    deliverable_id: uuid.UUID
    deliverable: str
    stage: str
    #: The reader owns it, or has to review it now.
    mine: bool


class Workload(Out):
    #: Null for tasks that nobody owns.
    name: str | None
    open: int
    overdue: int
    risk: int
    #: Estimated hours still to do.
    hours: float
    unestimated: int


class TasksOut(Out):
    tasks: list[TaskListed]
    #: Only for project managers.
    people: list[Workload]


class TaskIn(In):
    title: Annotated[str, _words(300, 1)]
    stage_id: uuid.UUID
    required: bool = True
    owner_ref: Ref | None = None
    reviewer_ref: Ref | None = None
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    hours: Annotated[float, Field(ge=0, le=1000)] | None = None
    starts_on: date | None = None
    due_on: date | None = None

    @model_validator(mode="after")
    def _possible(self) -> Self:
        if self.starts_on and self.due_on and self.starts_on > self.due_on:
            raise ValueError("The task starts after its due date")
        if self.reviewer_ref and self.reviewer_ref == self.owner_ref:
            raise ValueError("The reviewer is a different person from the owner")
        if self.reviewer_ref and not self.owner_ref:
            raise ValueError("A task with a reviewer needs an owner")
        return self


class TaskMove(In):
    step: TaskStep
    progress: Annotated[int, Field(ge=0, le=100)] | None = None
    note: Note = ""
    row_version: RowVersion


class TaskChange(TaskIn):
    row_version: RowVersion


class Done(In):
    done: bool


class DeliverableOut(Out):
    id: uuid.UUID
    title: str
    kind: str
    stage_id: uuid.UUID
    entered_at: datetime
    due_at: datetime
    #: When it should be finished if each later stage takes as long as planned.
    planned_end: datetime
    overdue: bool
    finished_at: datetime | None
    round: int
    rounds: int
    blockers: list[str]
    open_comments: int
    tasks: list[StudioTaskOut]
    build_id: uuid.UUID | None
    course_id: uuid.UUID | None
    guide_id: uuid.UUID | None
    row_version: int


class StartOrder(Out):
    id: uuid.UUID
    reference: str
    #: Its number, such as ACME-Q0001.
    quotation: str
    title: str


class StartOut(Out):
    #: False for projects from before this rule.
    needed: bool
    #: What still holds the project in its first stage.
    missing: list[str]
    nda_signed: bool
    order: StartOrder | None
    waived_by: str | None
    waived_at: datetime | None
    waived_reason: str
    may_waive: bool


class OrderLink(In):
    order_id: uuid.UUID
    row_version: RowVersion


class StartWaive(In):
    reason: Reason
    row_version: RowVersion


class ProjectOut(Out):
    id: uuid.UUID
    code: str
    title: str
    goal: str
    audience: str
    devices: list[str]
    languages: list[str]
    tool: str
    format: str
    #: Finished hours of all estimated hours, in percent. Null without an estimate.
    progress: int | None
    #: Tasks without an estimate, which the percentage leaves out.
    unestimated: int
    launch_on: date | None
    state: str
    manager_ref: str
    manager: str | None
    timezone: str
    workdays: list[int]
    day_starts: time
    day_ends: time
    holidays: list[date]
    retainer_hours: int
    row_version: int
    stages: list[StageOut]
    deliverables: list[DeliverableOut]
    crew: list[Crew]
    #: The plan ends after the launch date.
    late: bool
    start: StartOut


class ProjectChange(In):
    title: Title
    goal: Reason
    audience: Annotated[str, _words(1000, 1)]
    launch_on: date | None = None
    state: Literal["active", "on_hold", "closed"]
    manager_ref: Ref
    timezone: Zone
    workdays: Annotated[Workdays, Field(min_length=1)]
    day_starts: time
    day_ends: time
    holidays: Holidays
    retainer_hours: int = Field(ge=0, le=10_000)
    row_version: RowVersion

    @model_validator(mode="after")
    def _hours(self) -> Self:
        if self.day_ends <= self.day_starts:
            raise ValueError("The working day must end after it starts")
        return self


class DeliverableIn(In):
    title: Title
    kind: Kind


class DeliverableChange(In):
    title: Title
    course_id: uuid.UUID | None = None
    guide_id: uuid.UUID | None = None
    row_version: RowVersion


class Move(In):
    stage_id: uuid.UUID
    #: Needed when it goes back.
    note: Note = ""
    row_version: RowVersion


class EventOut(Out):
    id: uuid.UUID
    at: datetime
    by: str | None
    kind: str
    deliverable: str | None
    details: dict[str, Any]
    note: str


# ---------------------------------------------------------------------------- builds and review


class SceneIn(In):
    title: Title
    screen: Annotated[str, _words(5000)] = ""
    narration: Annotated[str, _words(5000)] = ""
    #: What the picture shows, and how it moves.
    visual: Annotated[str, _words(2000)] = ""

    @model_validator(mode="after")
    def _filled(self) -> Self:
        if not (self.screen or self.narration or self.visual):
            raise ValueError("Describe the scene")
        return self


class BuildNew(In):
    kind: Literal["storyboard", "pdf", "video", "live", "course", "guide", "app"]
    note: Note = ""
    internal_note: Note = ""
    #: The upload, video, package, course version or guide version. None for a storyboard.
    target_id: uuid.UUID | None = None
    scenes: Annotated[list[SceneIn], Field(max_length=300)] = Field(default=[])
    #: Of an application: where it can be tried, what runs there, and who else made it.
    address: Annotated[str, _words(500, 1), AfterValidator(_test_address)] | None = None
    version: Annotated[str, _words(60, 1)] | None = None
    made_with: Annotated[list[Ref], Field(max_length=50)] = Field(default=[])

    @model_validator(mode="after")
    def _has_content(self) -> Self:
        if self.kind == "app":
            if not self.address or not self.version or self.scenes or self.target_id:
                raise ValueError("Give the address and the version")
            return self
        if self.address or self.version or self.made_with:
            raise ValueError("Only an application has an address")
        if self.kind == "storyboard":
            if not self.scenes or self.target_id:
                raise ValueError("Write at least one scene")
        elif self.scenes or not self.target_id:
            raise ValueError("Choose what to look at")
        return self


class Line(Out):
    kind: str
    text: str


class SceneOut(Out):
    key: str
    title: str
    lines: list[Line]
    #: A package or a video that opens on its own.
    opens: Literal["package", "video"] | None = None


class BuildPage(Out):
    number: int
    width: int
    height: int
    url: str


class SignOffOut(Out):
    kind: str
    decision: str
    note: str
    by: str | None
    at: datetime


class Anchor(In):
    """Fractions of the page or picture, so a pin stays in place at every size."""

    page: int | None = Field(default=None, ge=1, le=2000)
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    seconds: float | None = Field(default=None, ge=0, le=6 * 3600)
    scene: Annotated[str, _words(64)] | None = None

    @model_validator(mode="after")
    def _pairs(self) -> Self:
        if (self.x is None) != (self.y is None):
            raise ValueError("Give both x and y")
        return self


class ReplyOut(Out):
    id: uuid.UUID
    body: str
    by: str | None
    at: datetime


class PinOut(Out):
    """What a client sees."""

    id: uuid.UUID
    build_id: uuid.UUID
    #: Which build it was made on. Open ones stay in view on later builds.
    build: int
    category: str
    anchor: Anchor
    body: str
    state: str
    by: str | None
    by_client: bool
    #: This person may say that it is solved, or open it again.
    may_verify: bool
    created_at: datetime
    replies: list[ReplyOut]
    row_version: int


class StaffReplyOut(ReplyOut):
    internal: bool


class StaffPinOut(PinOut):
    internal: bool
    owner_ref: str | None
    owner: str | None
    replies: list[StaffReplyOut]  # type: ignore[assignment]


class BuildListed(Out):
    id: uuid.UUID
    number: int
    kind: str
    status: str
    reason: str | None
    note: str
    created_at: datetime
    shared_at: datetime | None
    sign_offs: list[SignOffOut]


class ClientBuild(Out):
    """Everything a client gets about one build. It has no field for anything internal."""

    id: uuid.UUID
    number: int
    kind: str
    note: str
    shared_at: datetime | None
    project: str
    deliverable: str
    stage: str
    language: str
    #: The first characters of the hash, to compare with a file.
    fingerprint: str
    #: A newer build is ready. A decision about this one no longer counts.
    superseded: bool
    may_sign: bool
    #: Of an application. It opens outside this platform.
    address: str | None
    version: str | None
    pages: list[BuildPage]
    scenes: list[SceneOut]
    sign_offs: list[SignOffOut]
    pins: list[PinOut]


class StaffBuild(ClientBuild):
    status: str
    reason: str | None
    internal_note: str
    project_id: uuid.UUID
    deliverable_id: uuid.UUID
    made_by: list[str]
    crew: list[Crew]
    pins: list[StaffPinOut]  # type: ignore[assignment]


class ReviewListed(Out):
    build_id: uuid.UUID
    number: int
    kind: str
    project: str
    deliverable: str
    stage: str
    shared_at: datetime
    decision: str | None
    open_comments: int
    #: The stage waits for a client's decision on this build.
    waiting: bool


class PinNew(In):
    category: Category
    anchor: Anchor
    body: Body


class StaffPinNew(PinNew):
    internal: bool = False
    owner_ref: Ref | None = None


class ReplyNew(In):
    body: Body


class StaffReplyNew(ReplyNew):
    internal: bool = False


class PinState(In):
    state: Literal["open", "resolved", "verified"]
    row_version: RowVersion


class PinOwner(In):
    owner_ref: Ref | None
    row_version: RowVersion


class Decision(In):
    decision: Literal["approved", "changes"]
    note: Note = ""

    @model_validator(mode="after")
    def _explained(self) -> Self:
        if self.decision == "changes" and not self.note:
            raise ValueError("Say what should change")
        return self


# ---------------------------------------------------------------------------- release


class CheckOut(Out):
    code: str
    #: Filled in by the system from what it can see.
    automatic: bool
    state: str | None
    evidence: str
    evidence_url: str | None
    by: str | None
    at: datetime | None


class ReleaseOut(Out):
    build_id: uuid.UUID
    project_id: uuid.UUID
    deliverable_id: uuid.UUID
    number: int
    fingerprint: str
    newest: bool
    ready: bool
    may_sign: bool
    checks: list[CheckOut]
    sign_offs: list[SignOffOut]


class ReleaseCheckIn(In):
    state: Literal["pass", "fail", "not_applicable"]
    evidence: Reason
    evidence_id: uuid.UUID | None = None


# ---------------------------------------------------------------------------- change requests


class ChangeNew(In):
    title: Title
    body: Body
    deliverable_id: uuid.UUID | None = None


class Estimate(In):
    billing: Literal["in_scope", "billable", "retainer"]
    hours: float = Field(ge=0, le=10_000)
    days: int = Field(ge=0, le=400)
    note: Note = ""
    row_version: RowVersion

    @field_validator("hours")
    @classmethod
    def _quarters(cls, value: float) -> float:
        return round(value * 4) / 4

    @model_validator(mode="after")
    def _priced(self) -> Self:
        if self.billing != "in_scope" and self.hours == 0:
            raise ValueError("Estimate the hours")
        return self


class ChangeDecision(In):
    accept: bool
    note: Note = ""
    row_version: RowVersion


class ChangeStep(In):
    state: Literal["started", "done"]
    row_version: RowVersion


class ChangeOut(Out):
    id: uuid.UUID
    code: str
    title: str
    body: str
    deliverable_id: uuid.UUID | None
    deliverable: str | None
    state: str
    billing: str | None
    hours: float
    days: int
    asked_by: str | None
    decided_by: str | None
    created_at: datetime
    row_version: int
    history: list[EventOut]


class RetainerOut(Out):
    month: str
    hours: int
    used: float


class ChangesOut(Out):
    project: str
    retainer: RetainerOut
    changes: list[ChangeOut]


class ClientProject(Out):
    """A client's view of a project: progress and dates, no tasks and no notes."""

    id: uuid.UUID
    code: str
    title: str
    state: str
    launch_on: date | None
    stages: list[str]
    deliverables: list[ClientDeliverable]


class ClientDeliverable(Out):
    id: uuid.UUID
    title: str
    stage: int
    due_at: datetime
    finished: bool
