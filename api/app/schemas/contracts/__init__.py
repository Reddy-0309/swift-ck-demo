"""C1 to C5, version 1.0 (docs/PRD.md §6). Frozen: a change needs a new contract version.

The published JSON Schemas are in ``contracts/v1.0``. A test compares them with these models.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Version = Literal["1.0"]
CONTRACT_VERSION: Version = "1.0"
Code = Annotated[str, Field(min_length=1, max_length=64)]
BlockType = Literal[
    "step", "warning", "prohibition", "condition", "exception", "escalation", "note"
]
Risk = Literal["LOW", "MEDIUM", "HIGH"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class C1ContextRequest(Contract):
    """What the person is doing. Their role comes from the verified identity, never from here."""

    contract_version: Version
    tenant_id: Code
    request_id: Code
    language: str = Field(min_length=2, max_length=8)
    host_app_id: Code
    host_version: str = Field(min_length=1, max_length=32)
    task_id: Code | None = None
    workflow_state: Code | None = None
    screen_id: Code | None = None
    asset_id: Code | None = None
    equipment_model: Code | None = None
    zone_id: Code | None = None
    situation_code: Code | None = None
    query: str | None = Field(default=None, min_length=1, max_length=500)


class Outcome(StrEnum):
    ANSWER = "answer"
    NEED_CONTEXT = "need_context"
    ABSTAIN = "abstain"
    NOT_PERMITTED = "not_permitted"


class Reason(StrEnum):
    NO_APPROVED_MATCH = "NO_APPROVED_MATCH"
    LANGUAGE_NOT_APPROVED = "LANGUAGE_NOT_APPROVED"
    WITHDRAWN = "WITHDRAWN"
    AMBIGUOUS_CONTEXT = "AMBIGUOUS_CONTEXT"
    RESTRICTED_ROLE = "RESTRICTED_ROLE"


OUTCOME_OF = {
    Reason.NO_APPROVED_MATCH: Outcome.ABSTAIN,
    Reason.LANGUAGE_NOT_APPROVED: Outcome.ABSTAIN,
    Reason.WITHDRAWN: Outcome.ABSTAIN,
    Reason.AMBIGUOUS_CONTEXT: Outcome.NEED_CONTEXT,
    Reason.RESTRICTED_ROLE: Outcome.NOT_PERMITTED,
}


class ContentBlock(Contract):
    id: str
    type: BlockType
    order: int = Field(ge=0)
    text: str = Field(min_length=1)


class SourceCitation(Contract):
    source_document_id: str
    document_key: str
    title: str
    revision: int
    section: str | None
    span_start: int | None
    span_end: int | None


class C4MediaReference(Contract):
    media_id: str
    type: Literal["slides", "audio", "diagram"]
    title: str
    #: The version the media was made from.
    object_version_hash: str
    language_version_id: str | None
    rights_license_id: str
    approval_state: Literal["approved", "minor_revision_pending"]
    #: Works for a few minutes only. Ask again for a new one.
    rendition_uri: str
    expires_at: AwareDatetime


class C2KnowledgeResponse(Contract):
    contract_version: Version = CONTRACT_VERSION
    request_id: str
    outcome: Outcome
    reason: Reason | None = None
    reason_detail: str | None = Field(default=None, max_length=64)
    object_id: str | None = None
    object_version: int | None = None
    language_version_id: str | None = None
    risk_class: Risk | None = None
    title: str | None = None
    content: list[ContentBlock] | None = None
    source_citation: SourceCitation | None = None
    effective_from: AwareDatetime | None = None
    effective_to: AwareDatetime | None = None
    media_refs: list[C4MediaReference] | None = None
    escalation_route: str | None = None
    required_context: list[str] | None = None
    #: Approved languages of a guide this person may read. The person chooses, never the system.
    available_languages: list[str] | None = None

    @model_validator(mode="after")
    def _fits_the_outcome(self) -> C2KnowledgeResponse:
        needed = (
            self.object_id,
            self.object_version,
            self.language_version_id,
            self.risk_class,
            self.title,
            self.source_citation,
            self.effective_from,
        )
        if self.outcome is Outcome.ANSWER:
            if any(f is None for f in needed) or not self.content:
                raise ValueError("an answer needs its version, content and citation")
            if self.reason or self.reason_detail or self.required_context:
                raise ValueError("an answer has no reason and asks for nothing")
            return self
        extra = (self.effective_to, self.media_refs, self.escalation_route, self.content)
        if any(f is not None for f in (*needed, *extra)):
            raise ValueError(f"{self.outcome} must not carry object fields")
        if self.reason is None or OUTCOME_OF[self.reason] is not self.outcome:
            raise ValueError(f"{self.outcome} needs one of its own reasons")
        if (self.outcome is Outcome.NEED_CONTEXT) != bool(self.required_context):
            raise ValueError("need_context, and only it, lists required_context")
        if self.available_languages and self.reason is not Reason.LANGUAGE_NOT_APPROVED:
            raise ValueError("available_languages belongs to LANGUAGE_NOT_APPROVED")
        return self


class SourceSpan(Contract):
    block_id: str
    page: int
    span_start: int
    span_end: int


class C3VersionReference(Contract):
    object_id: str
    version: int
    source_document_id: str | None
    source_hash: str | None
    spans: list[SourceSpan]
    approval_state: Literal[
        "draft", "in_review", "published", "superseded", "withdrawn", "suspended"
    ]
    #: A pseudonymous reference, never a name.
    approver: UUID | None
    effective_from: AwareDatetime | None
    effective_to: AwareDatetime | None
    superseded_by: int | None
    withdrawn_at: AwareDatetime | None


OBJECT_EVENTS = frozenset({"knowledge.viewed", "media.played", "media.opened"})
EventName = Literal[
    "knowledge.viewed",
    "media.played",
    "media.opened",
    "practice.attempted",
    "knowledge.requested",
    "knowledge.abstained",
    "knowledge.need_context",
    "knowledge.not_permitted",
    "help.opened",
]


class C5AnalyticsEvent(Contract):
    schema_version: Version
    event_name: EventName
    event_id: str = Field(min_length=8, max_length=64)
    tenant: Code
    #: A pseudonymous reference, never a name.
    actor: Code
    timestamp: AwareDatetime
    channel: str = Field(min_length=1, max_length=32)
    context: dict[str, str | None] = Field(default_factory=dict, max_length=20)
    object_id: str | None = None
    object_version: int | None = Field(default=None, ge=1)
    language: str | None = Field(default=None, max_length=8)
    outcome: Outcome | None = None

    @model_validator(mode="after")
    def _names_its_object(self) -> C5AnalyticsEvent:
        if self.event_name in OBJECT_EVENTS and not (self.object_id and self.object_version):
            raise ValueError(f"{self.event_name} needs object_id and object_version")
        return self


CONTRACTS: dict[str, type[Contract]] = {
    "C1ContextRequest": C1ContextRequest,
    "C2KnowledgeResponse": C2KnowledgeResponse,
    "C3VersionReference": C3VersionReference,
    "C4MediaReference": C4MediaReference,
    "C5AnalyticsEvent": C5AnalyticsEvent,
}
__all__ = ["CONTRACTS", "CONTRACT_VERSION", *CONTRACTS]
