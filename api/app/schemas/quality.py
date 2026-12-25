"""Test cases, test runs and defects. Only Swift's own people get any of this."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import RowVersion
from app.schemas.studio import Body, Crew, Note, Reason, Ref, Title

Severity = Literal["critical", "major", "minor", "trivial"]
Outcome = Literal["passed", "failed", "blocked"]
DefectState = Literal["open", "fixed", "closed"]
Step = Literal["fixed", "retested", "not_a_defect", "reopened"]


class CaseIn(In):
    title: Title
    steps: Body
    expected: Reason


class CaseChange(CaseIn):
    row_version: RowVersion


class RunIn(In):
    #: "Pixel 6a, Chrome 140", for example.
    device: Title


class DefectNew(In):
    title: Title
    body: Body
    severity: Severity
    picture_ids: Annotated[list[uuid.UUID], Field(max_length=5)] = Field(default=[])


class ResultIn(In):
    outcome: Outcome
    note: Note = ""
    #: For a failure: a defect that is known already, or a new one.
    defect_id: uuid.UUID | None = None
    defect: DefectNew | None = None

    @model_validator(mode="after")
    def _explained(self) -> Self:
        if self.outcome != "passed" and not self.note:
            raise ValueError("Say what happened")
        if (self.outcome == "failed") != ((self.defect_id is None) != (self.defect is None)):
            raise ValueError("A failure needs one defect")
        if self.outcome != "failed" and self.defect:
            raise ValueError("Only a failure has a defect")
        return self


class DefectStep(In):
    step: Step
    note: Note = ""
    row_version: RowVersion


class SeverityIn(In):
    severity: Severity
    note: Note = ""
    row_version: RowVersion


class DefectNote(In):
    text: Reason


class DefectTask(In):
    owner_ref: Ref | None = None
    due_on: date | None = None
    row_version: RowVersion


class NewestBuild(Out):
    id: uuid.UUID
    number: int
    kind: str
    version: str | None
    ready: bool


class LastResult(Out):
    outcome: Outcome
    at: datetime


class CaseOut(Out):
    id: uuid.UUID
    number: int
    title: str
    steps: str
    expected: str
    row_version: int
    #: On the newest build, with the words as they are now.
    last: LastResult | None


class RunListed(Out):
    id: uuid.UUID
    build: int
    device: str
    by: str | None
    started_at: datetime
    finished_at: datetime | None
    passed: int
    failed: int
    blocked: int
    mine: bool


class DefectListed(Out):
    id: uuid.UUID
    code: str
    title: str
    severity: Severity
    state: DefectState
    closed_as: str | None
    #: The numbers of the builds where it was found, and where it was seen last.
    build: int
    seen_build: int
    created_at: datetime


class QualityOut(Out):
    project_id: uuid.UUID
    project: str
    deliverable_id: uuid.UUID
    deliverable: str
    newest: NewestBuild | None
    may_write: bool
    #: Null, or why this person cannot start a run: ``no_build``, ``not_ready``, ``own_work``,
    #: ``no_cases``.
    run_blocked: str | None
    cases: list[CaseOut]
    runs: list[RunListed]
    defects: list[DefectListed]


class ResultOut(Out):
    outcome: Outcome
    note: str
    defect_id: uuid.UUID | None
    defect: str | None


class RunCase(Out):
    case_id: uuid.UUID
    number: int
    title: str
    steps: str
    expected: str
    result: ResultOut | None


class TestRunOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    deliverable_id: uuid.UUID
    deliverable: str
    build_id: uuid.UUID
    build: int
    kind: str
    address: str | None
    version: str | None
    superseded: bool
    device: str
    by: str | None
    started_at: datetime
    finished_at: datetime | None
    #: Only the person who started it, until it is finished.
    may_edit: bool
    cases: list[RunCase]
    #: Those that a failure can point at.
    known: list[DefectListed]


class DefectEntryOut(Out):
    kind: str
    text: str
    build: int | None
    severity: Severity | None
    by: str | None
    at: datetime


class LinkedTask(Out):
    title: str
    owner: str | None
    due_on: date | None
    done: bool


class DefectOut(DefectListed):
    body: str
    project_id: uuid.UUID
    project: str
    deliverable_id: uuid.UUID
    deliverable: str
    build_id: uuid.UUID
    newest: NewestBuild | None
    reported_by: str | None
    pictures: list[str]
    entries: list[DefectEntryOut]
    task: LinkedTask | None
    steps: list[Step]
    #: Why a fixed defect cannot be closed by this person now: ``no_new_build`` or ``own_work``.
    retest_blocked: str | None
    may_lower: bool
    may_edit: bool
    may_plan: bool
    #: Only for those who may plan.
    crew: list[Crew]
    row_version: int
