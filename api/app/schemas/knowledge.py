from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.schemas.contracts import BlockType, Risk
from app.schemas.identity import In, Out

Language = Annotated[str, Field(min_length=2, max_length=8)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Tags = Annotated[list[Tag], Field(max_length=50)]
RowVersion = Annotated[int, Field(ge=1)]

# ---------------------------------------------------------------------------- sources


class SourceNew(In):
    upload_id: uuid.UUID
    title: Title
    language: Language
    document_key: str = Field(default="", max_length=64)


class FindingOut(Out):
    kind: str
    page: int | None = None
    excerpt: str = ""


class SourceOut(Out):
    id: uuid.UUID
    document_key: str
    revision: int
    title: str
    language: str
    filename: str
    status: str
    reason: str | None
    superseded_by: uuid.UUID | None
    findings: list[FindingOut]
    created_at: datetime
    pages: int
    scanned_pages: int
    lowest_confidence: int | None


class WarningOut(Out):
    kind: str
    text: str = ""


class RunNew(In):
    engine: Literal["rules", "model"] = "rules"


class RunOut(Out):
    id: uuid.UUID
    requested_engine: str
    engine: str | None
    model: str | None
    prompt_version: str | None
    input_hash: str | None
    status: str
    reason: str | None
    warnings: list[WarningOut]
    created_at: datetime
    finished_at: datetime | None


class SourceDetail(Out):
    source: SourceOut
    runs: list[RunOut]
    model_available: bool


class LineOut(Out):
    s: int
    e: int
    box: list[float] | None = None
    conf: int | None = None


class PageOut(Out):
    number: int
    text: str
    lines: list[LineOut]
    ocr: bool
    confidence: int | None
    low_confidence: bool
    image_url: str | None


class LinkOut(Out):
    url: str


# ---------------------------------------------------------------------------- guides


class GuideNew(In):
    source_id: uuid.UUID
    title: Title
    risk: Risk = "MEDIUM"


class VersionRef(Out):
    id: uuid.UUID
    number: int
    state: str
    title: str
    language: str
    risk: str
    minor: bool
    effective_from: datetime | None
    effective_to: datetime | None
    published_at: datetime | None
    stop_reason: str | None
    updated_at: datetime


class GuideRow(Out):
    id: uuid.UUID
    key: str
    source_changed: bool
    latest: VersionRef
    published: VersionRef | None
    languages: list[str]


class GuideOut(Out):
    id: uuid.UUID
    key: str
    source_changed: bool
    versions: list[VersionRef]


class CitationIn(In):
    page: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(ge=1)


class BlockIn(In):
    key: uuid.UUID | None = None
    type: BlockType
    text: str = Field(min_length=1, max_length=4000)
    cite: CitationIn | None = None
    uncited_reason: str | None = Field(default=None, max_length=300)


class DraftIn(In):
    row_version: RowVersion
    title: Title
    escalation_route: str | None = Field(default=None, max_length=300)
    audience: Tags = Field(default_factory=list)
    task_ids: Tags = Field(default_factory=list)
    situation_codes: Tags = Field(default_factory=list)
    equipment_models: Tags = Field(default_factory=list)
    asset_ids: Tags = Field(default_factory=list)
    zone_ids: Tags = Field(default_factory=list)
    workflow_states: Tags = Field(default_factory=list)
    screen_ids: Tags = Field(default_factory=list)
    blocks: list[BlockIn] = Field(max_length=300)


class BlockOut(Out):
    key: uuid.UUID
    type: str
    text: str
    origin: str
    doubt: str | None
    source_id: uuid.UUID | None
    page: int | None
    span_start: int | None
    span_end: int | None
    excerpt: str | None
    uncited_reason: str | None
    differs: list[str]


class DraftProblemOut(Out):
    code: str
    block_key: uuid.UUID | None


class ProblemOut(DraftProblemOut):
    missing: list[str]
    added: list[str]


class DecisionOut(Out):
    kind: str
    decision: str
    round: int
    language: str
    note: str | None
    at: datetime
    name: str | None = None


class CommentOut(Out):
    id: uuid.UUID
    block_key: uuid.UUID | None
    language: str
    body: str
    created_at: datetime
    resolved_at: datetime | None
    name: str | None = None


class TranslationRef(Out):
    id: uuid.UUID
    language: str
    revision: int
    state: str
    title: str
    origin: str
    updated_at: datetime


class VersionOut(VersionRef):
    guide_id: uuid.UUID
    guide_key: str
    source_changed: bool
    source_id: uuid.UUID | None
    source_label: str | None
    newer_source_id: uuid.UUID | None
    section: str | None
    run_id: uuid.UUID | None
    round: int
    row_version: int
    escalation_route: str | None
    audience: list[str]
    task_ids: list[str]
    situation_codes: list[str]
    equipment_models: list[str]
    asset_ids: list[str]
    zone_ids: list[str]
    workflow_states: list[str]
    screen_ids: list[str]
    content_hash: str | None
    hazard_check_required: bool
    blocks: list[BlockOut]
    problems: list[DraftProblemOut]
    not_minor: list[str]
    decisions: list[DecisionOut]
    comments: list[CommentOut]
    translations: list[TranslationRef]
    editors: list[str]
    published_by: str | None
    next_role: str | None
    actions: list[str]


class Versioned(In):
    row_version: RowVersion


class RiskIn(Versioned):
    risk: Risk
    reason: Reason = ""


class SubmitIn(Versioned):
    minor: bool = False


class DecisionIn(In):
    #: The text the person was looking at. A decision about anything else is refused.
    content_hash: Hash
    approve: bool
    note: Reason = ""
    confirm_minor: bool = False


class PublishIn(In):
    content_hash: Hash
    effective_from: AwareDatetime | None = None


class StopIn(In):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class CommentIn(In):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    block_key: uuid.UUID | None = None
    language: Language | None = None


class TaskOut(Out):
    kind: str
    guide_key: str
    title: str
    risk: str
    language: str
    version_id: uuid.UUID
    number: int
    translation_id: uuid.UUID | None
    since: datetime


# ---------------------------------------------------------------------------- impact


class PieceOut(Out):
    op: str
    text: str


class DiffRow(Out):
    key: uuid.UUID | None
    type: str | None
    type_before: str | None
    status: str
    moved: bool
    pieces: list[PieceOut]


class LanguageDiffOut(Out):
    language: str
    state: str
    title: list[PieceOut]
    escalation_route: list[PieceOut]
    rows: list[DiffRow]


class DependentsOut(Out):
    kind: str
    count: int
    names: list[str]
    hidden: bool


class AffectedMedia(Out):
    id: uuid.UUID
    kind: str
    language: str
    title: str
    state: str


class ImpactOut(Out):
    version: VersionRef
    compared_with: VersionRef | None
    languages: list[LanguageDiffOut]
    languages_lost: list[str]
    media: list[AffectedMedia]
    media_effect: str
    dependents: list[DependentsOut]


# ---------------------------------------------------------------------------- translations


class TranslationNew(In):
    language: Language


class TranslationIn(Versioned):
    title: str = Field(max_length=300)
    escalation_route: str | None = Field(default=None, max_length=300)
    blocks: dict[uuid.UUID, Annotated[str, Field(max_length=6000)]] = Field(max_length=300)


class PairOut(Out):
    key: uuid.UUID
    type: str
    source: str
    text: str


class TranslationOut(TranslationRef):
    guide_id: uuid.UUID
    guide_key: str
    version: VersionRef
    row_version: int
    round: int
    escalation_route: str | None
    source_escalation_route: str | None
    content_hash: str | None
    hazard_check_required: bool
    stop_reason: str | None
    blocks: list[PairOut]
    problems: list[ProblemOut]
    decisions: list[DecisionOut]
    comments: list[CommentOut]
    translators: list[str]
    actions: list[str]


class TranslationDecision(In):
    content_hash: Hash
    approve: bool
    note: Reason = ""


# ---------------------------------------------------------------------------- media


class RightsNew(In):
    kind: Literal["licence", "voice_release", "own_work"] = "licence"
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    holder: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    licence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    expires_at: AwareDatetime | None = None


class RightsChange(Versioned):
    licence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    expires_at: AwareDatetime | None = None


class RightsOut(Out):
    id: uuid.UUID
    kind: str
    title: str
    holder: str
    licence: str
    expires_at: datetime | None
    row_version: int


class TemplateNew(In):
    upload_id: uuid.UUID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class TemplateOut(Out):
    id: uuid.UUID
    name: str
    created_at: datetime


class LabelIn(In):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    block_key: uuid.UUID | None = None


class MediaNew(In):
    version_id: uuid.UUID
    language: Language
    kind: Literal["slides", "audio", "diagram"]
    title: Title
    rights_id: uuid.UUID
    upload_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    labels: list[LabelIn] = Field(default=[], max_length=40)


class LabelOut(Out):
    x: float
    y: float
    text: str
    block_key: uuid.UUID | None


class MediaOut(Out):
    id: uuid.UUID
    guide_id: uuid.UUID
    version_id: uuid.UUID
    plays_with_id: uuid.UUID
    language: str
    kind: str
    title: str
    state: str
    reason: str | None
    labels: list[LabelOut]
    rights: RightsOut
    rights_expired: bool
    checked_at: datetime | None
    approved_at: datetime | None
    mine: bool
    row_version: int
    url: str | None


class ScriptLineOut(Out):
    key: uuid.UUID
    type: str
    label: str
    text: str


class ScriptOut(Out):
    title: str
    lines: list[ScriptLineOut]


# ---------------------------------------------------------------------------- reading


class LibraryItem(Out):
    key: str
    title: str
    title_language: str
    risk: str
    languages: list[str]
    task_ids: list[str]
    situation_codes: list[str]
    equipment_models: list[str]
    asset_ids: list[str]


class NeedOut(Out):
    id: uuid.UUID
    at: datetime
    language: str
    channel: str
    reason: str
    reason_detail: str | None
    context: dict[str, str]
    question: str | None


def fields(model: type[Out], row: Any) -> dict[str, Any]:
    """The attributes of ``row`` that ``model`` shows, to add computed ones beside them."""
    return {n: getattr(row, n) for n in model.model_fields if hasattr(row, n)}
