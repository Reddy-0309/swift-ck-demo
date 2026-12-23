"""String tables, glossary, cultural checks and voice-over."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import Language, RowVersion
from app.schemas.learn import Title

Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Remark = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
#: A request can be 1 MB in all.
FileText = Annotated[str, Field(max_length=900_000)]
Format = Literal["xliff", "csv"]
Culture = Literal[
    "images", "colours", "gestures", "names", "formality", "units_dates", "religion", "law"
]


class TermIn(In):
    source_language: Language
    language: Language
    term: Term
    #: The same as the term when it must not be translated.
    translation: Term
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    row_version: int = Field(default=0, ge=0)


class TermLock(In):
    locked: bool
    row_version: RowVersion


class TermOut(Out):
    id: uuid.UUID
    source_language: str
    language: str
    term: str
    translation: str
    note: str
    locked: bool
    locked_by: str | None
    created_by: str | None
    row_version: int


class TableNew(In):
    title: Title
    kind: Literal["course", "captions", "manual"]
    course_id: uuid.UUID | None = None
    video_id: uuid.UUID | None = None
    #: Which captions to translate, or the language of a table made from a file.
    source_language: Language | None = None
    languages: Annotated[list[Language], Field(min_length=1, max_length=20)]
    #: Three columns: key, context, text.
    csv: FileText | None = None

    @model_validator(mode="after")
    def _source(self) -> Self:
        right = {
            "course": self.course_id is not None,
            "captions": self.video_id is not None and self.source_language is not None,
            "manual": self.csv is not None and self.source_language is not None,
        }
        if not right[self.kind]:
            raise ValueError("Say what to translate")
        if self.source_language in self.languages or len(set(self.languages)) != len(
            self.languages
        ):
            raise ValueError("Choose each language once, and not the source language")
        return self


class TableLanguages(In):
    languages: Annotated[list[Language], Field(min_length=1, max_length=20)]
    row_version: RowVersion


class NewSource(In):
    csv: FileText


class Counts(Out):
    language: str
    not_started: int
    in_progress: int
    in_review: int
    approved: int
    outdated: int
    course_id: uuid.UUID | None


class TableOut(Out):
    id: uuid.UUID
    title: str
    kind: str
    source_language: str
    strings: int
    languages: list[Counts]
    created_at: datetime
    row_version: int


class Refreshed(Out):
    added: int
    changed: int
    removed: int


class Violation(Out):
    code: Literal["empty", "term_missing", "values_changed"]
    #: The term and its translation, or the values that are missing and added.
    expected: list[str]
    found: list[str]


class StringOut(Out):
    id: uuid.UUID
    key: str
    context: str
    source: str
    hazard: bool
    text: str
    state: Literal["not_started", "in_progress", "in_review", "approved", "outdated"]
    #: What the source said when this was translated, if that was something else.
    old_source: str | None
    note: str
    problems: list[Violation]
    translated_by: list[str]
    reviewed_by: str | None
    may_approve: bool
    row_version: int


class CultureOut(Out):
    code: Culture
    state: Literal["ok", "issue"] | None
    note: str
    by: str | None


class LanguageOut(Out):
    id: uuid.UUID
    title: str
    kind: str
    source_language: str
    language: str
    strings: list[StringOut]
    terms: list[TermOut]
    culture: list[CultureOut]
    course_id: uuid.UUID | None
    #: Everything is approved and the cultural check is complete.
    complete: bool


class StringSave(In):
    text: Annotated[str, Field(max_length=10_000)]
    row_version: int = Field(default=0, ge=0)


class StringPick(In):
    #: Left out: every string that is ready for this step.
    ids: Annotated[list[uuid.UUID], Field(max_length=5000)] | None = None


class StringDecision(StringPick):
    approve: bool
    note: Remark = ""

    @model_validator(mode="after")
    def _reason(self) -> Self:
        if not self.approve and not self.note:
            raise ValueError("Say what needs to change")
        return self


class StringsMoved(Out):
    moved: int
    #: Strings that stay where they are because of a problem.
    blocked: int


class FileOut(Out):
    filename: str
    text: str


class FileIn(In):
    format: Format
    text: FileText


class Imported(Out):
    changed: int
    same: int
    #: The source is no longer what the file says.
    outdated: int
    unknown: int
    empty: int


class CultureIn(In):
    state: Literal["ok", "issue"]
    note: Remark = ""

    @model_validator(mode="after")
    def _described(self) -> Self:
        if self.state == "issue" and not self.note:
            raise ValueError("Describe the issue")
        return self


class Applied(Out):
    #: False when some strings are not approved, or the source has changed since.
    done: bool
    course_id: uuid.UUID | None


class Listen(Out):
    kind: Literal["words", "code", "value", "hazard"]
    text: str


class VoiceOut(Out):
    id: uuid.UUID
    table_id: uuid.UUID
    table: str
    language: str
    source: str
    text: str
    #: The approved wording has changed since this was queued.
    outdated: bool
    state: Literal["queued", "recorded", "checked", "rejected"]
    voice: str
    synthetic: bool
    url: str | None
    #: What the listener has to confirm.
    listen_for: list[Listen]
    heard: list[str]
    note: str
    recorded_by: str | None
    checked_by: str | None
    may_check: bool
    row_version: int


class Recording(In):
    upload_id: uuid.UUID
    rights_id: uuid.UUID
    voice: Term
    synthetic: bool = False
    row_version: RowVersion


class ListenIn(In):
    ok: bool
    heard: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=200)] = Field(
        default=[]
    )
    note: Remark = ""
    row_version: RowVersion

    @model_validator(mode="after")
    def _reason(self) -> Self:
        if not self.ok and not self.note:
            raise ValueError("Say what is wrong with the recording")
        return self
