from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Words = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Needed = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Code = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
    ),
]
Track = Literal["general", "onboarding", "compliance", "sales", "university"]
Visibility = Literal["catalogue", "cohort", "private"]
Kind = Literal["lesson", "quiz", "video", "package", "link", "assignment", "session"]
Ids = Annotated[list[uuid.UUID], Field(max_length=1000)]
Percent = Annotated[int, Field(ge=0, le=100)]

# ---------------------------------------------------------------------------- questions


class Choice(In):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    right: bool = False


class QuestionIn(In):
    kind: Literal["single", "multiple", "number"]
    prompt: Needed
    choices: Annotated[list[Choice], Field(max_length=10)] = Field(default=[])
    answer: float | None = Field(default=None, allow_inf_nan=False)
    tolerance: float = Field(default=0, ge=0, allow_inf_nan=False)
    explanation: Words = ""
    points: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def _answerable(self) -> Self:
        right = sum(c.right for c in self.choices)
        if self.kind == "number":
            if self.answer is None or self.choices:
                raise ValueError("A number question needs its answer and no choices")
        elif len(self.choices) < 2 or right < 1 or (self.kind == "single" and right != 1):
            raise ValueError("Mark which of the choices is right")
        return self


class QuestionOut(Out):
    kind: str
    prompt: str
    choices: list[Choice]
    answer: float | None
    tolerance: float
    explanation: str
    points: int


class BankIn(In):
    title: Title
    language: Language
    questions: Annotated[list[QuestionIn], Field(max_length=500)] = Field(default=[])
    row_version: int = Field(default=0, ge=0)


class BankListed(Out):
    id: uuid.UUID
    title: str
    language: str
    count: int


class BankOut(Out):
    id: uuid.UUID
    title: str
    language: str
    row_version: int
    questions: list[QuestionOut]


# ---------------------------------------------------------------------------- the course document


class LessonBlock(In):
    type: Literal["heading", "text", "list", "note", "warning", "image"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] = ""
    items: Annotated[list[Needed], Field(max_length=50)] = Field(default=[])
    upload_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _filled(self) -> Self:
        if self.type == "list" and not self.items:
            raise ValueError("A list needs at least one item")
        if self.type == "image" and not self.upload_id:
            raise ValueError("Choose a picture")
        if self.type != "list" and not self.text:
            raise ValueError("Write the text. For a picture, describe it.")
        return self


class LessonBody(In):
    kind: Literal["lesson"]
    blocks: Annotated[list[LessonBlock], Field(max_length=200)] = Field(default=[])


class QuizBody(In):
    kind: Literal["quiz"]
    #: How many questions each attempt draws. 0: all of them.
    draw: int = Field(default=0, ge=0, le=500)
    shuffle: bool = True
    #: 0: no limit.
    attempts: int = Field(default=0, ge=0, le=20)
    pass_percent: Percent = 70
    #: When a learner sees the right answers.
    answers: Literal["never", "when_done", "always"] = "when_done"
    #: Asked before or after the training, to compare the two. Nobody can fail the first.
    measures: Literal["", "before", "after"] = ""


class VideoQuestion(QuestionIn):
    at: float = Field(ge=0, le=4 * 3600)


class VideoBody(In):
    kind: Literal["video"]
    watch_percent: Percent = 90
    questions: Annotated[list[VideoQuestion], Field(max_length=50)] = Field(default=[])


class PackageBody(In):
    kind: Literal["package"]


class LinkBody(In):
    kind: Literal["link"]
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
    note: Words = ""

    @field_validator("url")
    @classmethod
    def _https(cls, value: str) -> str:
        if not value.startswith("https://") or any(ch.isspace() for ch in value):
            raise ValueError("Use an address that starts with https://")
        return value


class Criterion(In):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    points: int = Field(ge=1, le=100)


class AssignmentBody(In):
    kind: Literal["assignment"]
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] = ""
    rubric: Annotated[list[Criterion], Field(max_length=20)] = Field(default=[])
    pass_percent: Percent = 60


class SessionBody(In):
    """Done by attending a session, in a room or online. Staff plan the dates separately."""

    kind: Literal["session"]
    note: Words = ""


Body = Annotated[
    LessonBody | QuizBody | VideoBody | PackageBody | LinkBody | AssignmentBody | SessionBody,
    Field(discriminator="kind"),
]


class StepIn(In):
    #: Keep it when saving, so that finished work stays with the step.
    key: uuid.UUID | None = None
    title: Title
    required: bool = True
    minutes: int = Field(default=0, ge=0, le=1440)
    guide_ids: Annotated[list[uuid.UUID], Field(max_length=20)] = Field(default=[])
    courseware_id: uuid.UUID | None = None
    video_id: uuid.UUID | None = None
    bank_id: uuid.UUID | None = None
    body: Body


class VersionIn(In):
    title: Title
    description: Words = ""
    language: Language
    ordered: bool = True
    steps: Annotated[list[StepIn], Field(max_length=200)] = Field(default=[])
    row_version: RowVersion


class CourseNew(In):
    code: Code
    title: Title
    language: Language
    track: Track = "general"


class CourseChange(In):
    track: Track
    visibility: Visibility
    requires: Ids = Field(default=[])
    group_ids: Ids = Field(default=[])
    row_version: RowVersion


class StepOut(Out):
    id: uuid.UUID
    key: uuid.UUID
    title: str
    required: bool
    minutes: int
    guide_ids: list[uuid.UUID]
    courseware_id: uuid.UUID | None
    video_id: uuid.UUID | None
    bank_id: uuid.UUID | None
    body: Body


class CourseProblem(Out):
    code: str
    step: uuid.UUID | None


class CourseVersionOut(Out):
    id: uuid.UUID
    number: int
    state: str
    title: str
    description: str
    language: str
    ordered: bool
    published_at: datetime | None
    row_version: int
    steps: list[StepOut]
    problems: list[CourseProblem]


class CourseListed(Out):
    id: uuid.UUID
    code: str
    title: str
    language: str
    track: Track
    visibility: Visibility
    archived: bool
    published: int | None
    has_draft: bool
    people: int
    finished: int


class CourseOut(Out):
    id: uuid.UUID
    code: str
    track: Track
    visibility: Visibility
    archived: bool
    requires: list[uuid.UUID]
    group_ids: list[uuid.UUID]
    row_version: int
    draft: CourseVersionOut | None
    published: CourseVersionOut | None


# ---------------------------------------------------------------------------- courseware and video


class FileNew(In):
    upload_id: uuid.UUID
    title: Title


class VideoNew(FileNew):
    watermark: bool = False


class CoursewareOut(Out):
    id: uuid.UUID
    title: str
    status: str
    reason: str | None
    standard: str | None
    items: int
    warnings: list[str]
    files: int
    size: int
    created_at: datetime


class LaunchOut(Out):
    id: uuid.UUID
    #: Holds a code that works once, for a minute.
    url: str


class LaunchBeat(Out):
    done: bool


class CaptionsIn(In):
    language: Language
    text: str = Field(max_length=600_000)


class CaptionProblem(Out):
    line: int
    code: str


class CaptionsSaved(Out):
    saved: bool
    problems: list[CaptionProblem]


class Cue(Out):
    start: float
    end: float
    text: str


class VideoOut(Out):
    id: uuid.UUID
    title: str
    status: str
    reason: str | None
    seconds: float
    width: int
    height: int
    renditions: list[str]
    watermark: bool
    captions: list[str]
    thumbnail: str | None
    created_at: datetime


class CaptionTrack(Out):
    language: str
    cues: list[Cue]


class AskedChoice(Out):
    id: str
    text: str


class Asked(Out):
    """A question as a learner sees it. Never add the answer here."""

    id: str
    kind: str
    prompt: str
    choices: list[AskedChoice]


class AskedAt(Asked):
    at: float


class PlayOut(Out):
    id: uuid.UUID
    title: str
    seconds: float
    width: int
    height: int
    playlist: str
    thumbnail: str | None
    watermark: str | None
    captions: list[CaptionTrack]
    questions: list[AskedAt]
    answered: list[str]
    #: Where to go on watching.
    position: float


class Beat(In):
    #: Stretches of the video, in seconds, played since the last beat.
    watched: Annotated[
        list[tuple[Annotated[float, Field(ge=0)], Annotated[float, Field(ge=0)]]],
        Field(max_length=100),
    ] = Field(default=[])
    position: float = Field(default=0, ge=0, allow_inf_nan=False)
    playing: bool = True


class BeatOut(Out):
    done: bool
    watched_percent: int


class AnswerIn(In):
    question_id: str = Field(max_length=40)
    choices: Annotated[list[Annotated[str, Field(max_length=40)]], Field(max_length=10)] = Field(
        default=[]
    )
    number: float | None = Field(default=None, allow_inf_nan=False)


class Answered(Out):
    right: bool
    explanation: str


# ---------------------------------------------------------------------------- learners


class GuideChoice(Out):
    id: uuid.UUID
    key: str
    title: str
    language: str


class GuideLink(Out):
    key: str
    title: str
    language: str


class LearnerStep(Out):
    id: uuid.UUID
    title: str
    kind: Kind
    required: bool
    minutes: int
    status: Literal["locked", "open", "started", "done"]
    best_score: float | None
    guides: list[GuideLink]


class CourseRef(Out):
    id: uuid.UUID
    title: str
    language: str


class LearnerCourse(Out):
    id: uuid.UUID
    code: str
    title: str
    description: str
    language: str
    track: Track
    status: Literal["available", "enrolled", "started", "done"]
    due_on: date | None
    completed_at: datetime | None
    steps: int
    steps_done: int
    waits_for: list[CourseRef]


class LearnerCourseOut(LearnerCourse):
    ordered: bool
    newer_version: bool
    #: When a manager last asked this person to go on.
    nudged_at: datetime | None
    content: list[LearnerStep]


class LearnerHome(Out):
    mine: list[LearnerCourse]
    catalogue: list[LearnerCourse]


class LessonPart(Out):
    type: str
    text: str
    items: list[str]
    image: str | None


class QuizResult(Out):
    id: str
    prompt: str
    right: bool
    explanation: str
    answer: str


class QuizState(Out):
    attempts_used: int
    attempts_allowed: int
    pass_percent: int
    questions: int
    #: The open attempt, if there is one.
    attempt_id: uuid.UUID | None
    asked: list[Asked]


class QuizAnswers(In):
    answers: Annotated[list[AnswerIn], Field(max_length=500)]


class QuizDone(Out):
    passed: bool
    score: float
    attempts_left: int | None
    #: Empty until the course allows it.
    results: list[QuizResult]


class CriterionOut(Out):
    title: str
    points: int
    given: int | None


class WorkOut(Out):
    state: str
    submitted_at: datetime
    text: str
    filename: str | None
    feedback: str
    rubric: list[CriterionOut]


class PackageItem(Out):
    title: str
    completed: bool


class SessionCard(Out):
    """A session as the learner sees it. ``link`` only for people who have a seat."""

    id: uuid.UUID
    title: str
    language: str
    course_id: uuid.UUID
    place: str
    online: bool
    link: str | None
    instructor: str | None
    starts_at: datetime
    ends_at: datetime
    timezone: str
    seats_left: int
    #: The learner's own place: booked, waiting, or null.
    mine: Literal["booked", "waiting"] | None
    attended: bool | None
    cancelled: bool
    may_rate: bool


class StepContent(Out):
    id: uuid.UUID
    title: str
    kind: Kind
    done: bool
    lesson: list[LessonPart] | None = None
    quiz: QuizState | None = None
    link: LinkBody | None = None
    instructions: str | None = None
    rubric: list[CriterionOut] | None = None
    work: WorkOut | None = None
    package: list[PackageItem] | None = None
    note: str | None = None
    sessions: list[SessionCard] | None = None


class LaunchNew(In):
    fresh: bool = False


class WorkIn(In):
    text: str = Field(default="", max_length=20_000)
    upload_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.text.strip() and not self.upload_id:
            raise ValueError("Write an answer or add a file")
        return self


class SubmissionOut(Out):
    id: uuid.UUID
    learner: str
    course: str
    step: str
    state: str
    submitted_at: datetime
    text: str
    file: str | None
    filename: str | None
    rubric: list[CriterionOut]
    pass_percent: int
    feedback: str
    row_version: int


class Grade(In):
    marks: Annotated[list[Annotated[int, Field(ge=0, le=100)]], Field(max_length=20)]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    row_version: RowVersion


# ---------------------------------------------------------------------------- enrolment


class GroupIn(In):
    name: Name
    member_ids: Annotated[list[uuid.UUID], Field(max_length=5000)] = Field(default=[])
    teacher_ids: Ids = Field(default=[])
    row_version: int = Field(default=0, ge=0)


class GroupOut(Out):
    id: uuid.UUID
    name: str
    member_ids: list[uuid.UUID]
    teacher_ids: list[uuid.UUID]
    #: The client's directory keeps the name and the members.
    kept: bool
    row_version: int


class PersonOut(Out):
    id: uuid.UUID
    name: str
    login_id: str
    teaches: bool


class PathIn(In):
    code: Code
    title: Title
    course_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=50)]
    row_version: int = Field(default=0, ge=0)


class PathOut(Out):
    id: uuid.UUID
    code: str
    title: str
    course_ids: list[uuid.UUID]
    members: int
    row_version: int


class EnrolIn(In):
    user_ids: Annotated[list[uuid.UUID], Field(max_length=5000)] = Field(default=[])
    group_ids: Ids = Field(default=[])
    due_on: date | None = None


class EnrolledOut(Out):
    added: int
    unchanged: int


class RuleIn(In):
    name: Name
    active: bool = True
    course_id: uuid.UUID | None = None
    path_id: uuid.UUID | None = None
    work_roles: Annotated[list[Name], Field(max_length=50)] = Field(default=[])
    departments: Annotated[list[Name], Field(max_length=50)] = Field(default=[])
    locations: Annotated[list[Name], Field(max_length=50)] = Field(default=[])
    hired_from: date | None = None
    due_days: int | None = Field(default=None, ge=1, le=730)
    row_version: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.course_id is None) == (self.path_id is None):
            raise ValueError("Choose a course or a path")
        return self


class RuleOut(Out):
    id: uuid.UUID
    name: str
    active: bool
    course_id: uuid.UUID | None
    path_id: uuid.UUID | None
    work_roles: list[str]
    departments: list[str]
    locations: list[str]
    hired_from: date | None
    due_days: int | None
    row_version: int


class RuleMatch(Out):
    people: int
    names: list[str]


class ImportIn(In):
    csv: str = Field(max_length=900_000)
    dry_run: bool = True


class RowProblem(Out):
    row: int
    code: str
    value: str


class ImportOut(Out):
    rows: int
    added: int
    unchanged: int
    applied: bool
    problems: list[RowProblem]


class FlagOut(Out):
    id: uuid.UUID
    code: str
    step: str
    at: datetime


class LearnerRow(Out):
    enrolment_id: uuid.UUID
    name: str
    login_id: str
    source: str
    version: int | None
    steps: int
    steps_done: int
    due_on: date | None
    last_active_at: datetime | None
    completed_at: datetime | None
    flags: list[FlagOut]


class DueIn(In):
    due_on: date | None


class Made(Out):
    id: uuid.UUID


class Moved(Out):
    moved: int


class UsageOut(Out):
    day: date
    meter: str
    amount: float


def body_of(kind: str, stored: dict[str, Any]) -> dict[str, Any]:
    return {"kind": kind, **stored}
