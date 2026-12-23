"""The conversion workbench."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.contracts import BlockType, Risk
from app.schemas.identity import In, Out
from app.schemas.knowledge import CitationIn, Language, RowVersion
from app.schemas.learn import Code, QuestionIn, Title

Kind = Literal["objective", "gap", "module", "scene", "question"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class SceneLine(In):
    type: BlockType
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    #: Where exactly this line is from. Left out: the passage of the whole scene.
    cite: CitationIn | None = None


class Content(In):
    """One shape for every kind, so that the screen can edit them all in the same way."""

    #: An objective, a gap, or the title of a module or scene.
    text: Short | None = None
    lines: Annotated[list[SceneLine], Field(max_length=40)] = Field(default=[])
    visual: Long = ""
    narration: Long = ""
    question: QuestionIn | None = None


def check(kind: str, c: Content) -> None:
    if kind == "question":
        if c.question is None:
            raise ValueError("Write the question")
    elif c.text is None:
        raise ValueError("Write the text")
    if kind == "scene" and not c.lines:
        raise ValueError("A scene needs at least one line")


class ConversionNew(In):
    source_id: uuid.UUID
    deliverable_id: uuid.UUID | None = None
    engine: Literal["rules", "model"] = "rules"


class ItemNew(In):
    kind: Kind
    module_id: uuid.UUID | None = None
    content: Content
    cite: CitationIn | None = None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        check(self.kind, self.content)
        return self


class ItemChange(In):
    content: Content
    #: A new passage. Left out, the item keeps the one it has.
    cite: CitationIn | None = None
    row_version: RowVersion


class ItemState(In):
    state: Literal["proposed", "accepted", "rejected"]
    row_version: RowVersion


class AcceptAll(In):
    module_id: uuid.UUID


class Export(In):
    kind: Literal["course", "guide"]
    #: Needed for a new course.
    code: Code | None = None
    title: Title | None = None
    risk: Risk = "MEDIUM"
    row_version: RowVersion

    @model_validator(mode="after")
    def _named(self) -> Self:
        if self.kind == "course" and not (self.code and self.title):
            raise ValueError("A course needs a code and a title")
        return self


class ItemOut(Out):
    id: uuid.UUID
    module_id: uuid.UUID | None
    kind: Kind
    content: Content
    origin: str
    state: str
    page: int | None
    span_start: int | None
    span_end: int | None
    excerpt: str | None
    decided_by: str | None
    row_version: int


class ConversionListed(Out):
    id: uuid.UUID
    title: str
    source_id: uuid.UUID
    deliverable_id: uuid.UUID | None
    status: str
    reason: str | None
    items: int
    undecided: int
    created_at: datetime


class Exported(Out):
    kind: str
    id: uuid.UUID
    title: str


class ConversionOut(ConversionListed):
    language: Language
    engine: str | None
    model: str | None
    warnings: list[dict[str, Any]]
    exported: list[Exported]
    entries: list[ItemOut]
    row_version: int
