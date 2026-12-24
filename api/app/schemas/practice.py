"""Scenarios, attempts and readiness."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion
from app.schemas.learn import Code, Title

Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,32}$")]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Prose = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Mode = Literal["assisted", "independent"]
RuleState = Literal["met", "broken", "missed"]
Ready = Literal["ready", "partial", "gap"]

# ---------------------------------------------------------------------------- writing


class ScenarioRule(In):
    key: Key
    text: Line = ""
    #: Must be met to pass, whatever the score.
    critical: bool = False
    guide_id: uuid.UUID | None = None
    block_key: uuid.UUID | None = None


class Option(In):
    key: Key
    text: Line = ""
    #: What happens, and why. Assisted: at once. Independent: at the end.
    feedback: Prose = ""
    #: The next scene. None ends the practice.
    next: Key | None = None
    meets: Annotated[list[Key], Field(max_length=12)] = Field(default=[])
    breaks: Annotated[list[Key], Field(max_length=12)] = Field(default=[])


class ScenarioScene(In):
    key: Key
    text: Prose = ""
    hint: Prose = ""
    choices: Annotated[list[Option], Field(max_length=6)] = Field(default=[])


class ScenarioBody(In):
    """A draft may be incomplete. ``scoring.problems`` lists what is missing."""

    situation: Prose = ""
    pass_mark: int = Field(default=100, ge=0, le=100)
    rules: Annotated[list[ScenarioRule], Field(max_length=12)] = Field(default=[])
    scenes: Annotated[list[ScenarioScene], Field(max_length=40)] = Field(default=[])
    start: Key | None = None
    #: Where independent practice starts, if it is a different situation.
    independent_start: Key | None = None

    @model_validator(mode="after")
    def _own_keys(self) -> Self:
        for keys in (
            [r.key for r in self.rules],
            [x.key for x in self.scenes],
            *([c.key for c in x.choices] for x in self.scenes),
        ):
            if len(set(keys)) != len(keys):
                raise ValueError("Two parts have the same key")
        return self


class ScenarioNew(In):
    code: Code
    title: Title
    language: Language


class VersionSave(In):
    title: Title
    language: Language
    body: ScenarioBody
    row_version: RowVersion


class ScenarioMoved(In):
    row_version: RowVersion


class ScenarioDecision(In):
    approve: bool
    #: Proves which words the reviewer saw, those of the cited guides included.
    content_hash: str = Field(max_length=64)
    note: Prose = ""

    @model_validator(mode="after")
    def _say_why(self) -> Self:
        if not self.approve and not self.note:
            raise ValueError("Say what should change")
        return self


class ScenarioProblem(Out):
    code: str
    #: The rule, scene or choice it is about. A choice is "scene.choice".
    at: str | None = None


class RuleCitation(Out):
    rule: str
    guide: str | None
    guide_title: str | None
    #: The approved words now. None when they are not in effect in this language.
    text: str | None
    reason: Literal["withdrawn", "language", "gone", "restricted"] | None = None
    #: The words changed after this version was approved.
    changed: bool = False


class ScenarioVersionOut(Out):
    id: uuid.UUID
    number: int
    state: str
    title: str
    language: str
    body: ScenarioBody
    note: str
    content_hash: str
    problems: list[ScenarioProblem]
    citations: list[RuleCitation]
    editors: list[str]
    approved_by: str | None
    published_at: datetime | None
    actions: list[Literal["edit", "submit", "recall", "decide", "withdraw"]]
    row_version: int


class ScenarioOut(Out):
    id: uuid.UUID
    code: str
    open: ScenarioVersionOut | None
    live: ScenarioVersionOut | None
    paused: bool
    may_start_draft: bool


class ScenarioListed(Out):
    id: uuid.UUID
    code: str
    title: str
    language: str
    #: The state of the newest version.
    state: str
    published: int | None
    #: Published, but its guidance is gone or worded differently.
    paused: bool
    attempts: int


class BlockChoice(Out):
    key: uuid.UUID
    type: str
    text: str


class GuideBlocks(Out):
    id: uuid.UUID
    title: str
    blocks: list[BlockChoice]


class TryOut(In):
    mode: Mode
    choices: Annotated[list[Key], Field(max_length=40)]


# ---------------------------------------------------------------------------- practising


class ModeRecord(Out):
    attempts: int
    best: int | None
    passed: bool


class PracticeCard(Out):
    id: uuid.UUID
    title: str
    language: str
    situation: str
    paused: bool
    #: Independent practice shows a situation that assisted practice does not.
    unseen: bool
    assisted: ModeRecord
    independent: ModeRecord


class AttemptNew(In):
    mode: Mode


class Choose(In):
    choice: Key
    #: How many choices were made before this one. Stops a double tap.
    after: int = Field(ge=0, le=40)


class ChoiceShown(Out):
    key: str
    text: str


class SceneShown(Out):
    text: str
    choices: list[ChoiceShown]
    has_hint: bool
    hint: str | None


class Said(Out):
    """One choice that was made."""

    scene: str
    choice: str
    #: None while an independent attempt is open.
    feedback: str | None


class RuleResult(Out):
    text: str
    critical: bool
    state: RuleState
    #: The number of the choice that decided it, from 1.
    by: int | None
    guidance: RuleCitation


class ScoreOut(Out):
    score: int
    passed: bool
    pass_mark: int
    rules: list[RuleResult]


class AttemptOut(Out):
    #: None for an author's try, which is not kept.
    id: uuid.UUID | None
    scenario_id: uuid.UUID
    title: str
    language: str
    situation: str
    mode: Mode
    state: str
    said: list[Said]
    scene: SceneShown | None
    result: ScoreOut | None


# ---------------------------------------------------------------------------- readiness


class GuideReady(Out):
    id: uuid.UUID
    key: str
    title: str
    live: bool
    languages: list[str]


class ScenarioReady(Out):
    id: uuid.UUID
    title: str
    paused: bool


class CourseReady(Out):
    id: uuid.UUID
    title: str
    status: Ready
    published: bool
    guides: list[GuideReady]
    scenarios: list[ScenarioReady]


class PathReady(Out):
    id: uuid.UUID
    title: str
    status: Ready
    courses: list[uuid.UUID]


class Readiness(Out):
    paths: list[PathReady]
    courses: list[CourseReady]
