"""Provisional C1–C5 contracts (v0.1-demo).

Field lists follow Appendix D of the D07 Developer Commissioning Brief and the
"Minimum proposed contracts" table in the Technical Validation Baseline V0.2.2.
Optional fields keep the API independent of maps, assets and screens.
These are not stable production APIs; promotion to v1.0 is Stage C scope.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import CONTRACT_VERSION

ContractVersion = Literal["0.1-demo"]

CONTRACT_CHANGES: list[dict[str, str]] = [
    {
        "version": CONTRACT_VERSION,
        "change": "C2.required_context added for need_context outcomes",
        "reason": "D07 Appendix D proposal; pending D-18 confirmation at M0",
    },
    {
        "version": CONTRACT_VERSION,
        "change": "C2.reason added: machine code for non-answer outcomes",
        "reason": "Presentations need to render the correct non-answer message; "
        "never identifies an object",
    },
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------- C1


class C1ContextRequest(_Strict):
    """Context request. The user/role claim is the signed bearer token, not a body field."""

    contract_version: str
    tenant_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=1, max_length=64)
    language: str = Field(min_length=2, max_length=8)
    task_id: str | None = Field(default=None, max_length=64)
    workflow_state: str | None = Field(default=None, max_length=64)
    screen_id: str | None = Field(default=None, max_length=64)
    asset_id: str | None = Field(default=None, max_length=64)
    equipment_model: str | None = Field(default=None, max_length=64)
    zone_id: str | None = Field(default=None, max_length=64)
    situation_code: str | None = Field(default=None, max_length=64)
    query: str | None = Field(default=None, max_length=500)
    host_app_id: str = Field(min_length=1, max_length=64)
    host_version: str = Field(min_length=1, max_length=32)


# ----------------------------------------------------------------------------- C2


class Outcome(StrEnum):
    ANSWER = "answer"
    ABSTAIN = "abstain"
    NEED_CONTEXT = "need_context"
    NOT_PERMITTED = "not_permitted"


class ContentBlock(_Strict):
    id: str
    type: Literal["step", "warning", "prohibition", "condition", "exception", "escalation", "note"]
    order: int = Field(ge=0)
    text: str = Field(min_length=1)


class SourceCitation(_Strict):
    source_document_id: str
    document_key: str
    title: str
    revision: int
    section: str | None
    span_start: int | None
    span_end: int | None


class MediaRef(_Strict):
    media_id: str
    type: str
    title: str
    rendition_uri: str
    object_version_hash: str


class C2KnowledgeResponse(_Strict):
    contract_version: ContractVersion = CONTRACT_VERSION
    request_id: str
    outcome: Outcome
    object_id: str | None = None
    object_version: int | None = None
    language_version_id: str | None = None
    risk_class: Literal["LOW", "MEDIUM", "HIGH"] | None = None
    title: str | None = None
    content: list[ContentBlock] | None = None
    approved_explanation_id: None = None
    source_citation: SourceCitation | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    media_refs: list[MediaRef] | None = None
    escalation_route: str | None = None
    required_context: list[str] | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _field_rules(self) -> C2KnowledgeResponse:
        """C2 field rules by outcome (D07 Appendix D)."""
        object_fields = (
            self.object_id,
            self.object_version,
            self.language_version_id,
            self.risk_class,
            self.content,
            self.source_citation,
            self.effective_from,
        )
        if self.outcome is Outcome.ANSWER:
            if any(f is None for f in object_fields) or not self.content:
                raise ValueError("answer requires object, version, content and citation fields")
            if self.required_context:
                raise ValueError("answer must not carry required_context")
        else:
            if any(f is not None for f in object_fields) or self.media_refs:
                raise ValueError(f"{self.outcome} must not carry object fields")
            if self.outcome is Outcome.NEED_CONTEXT and not self.required_context:
                raise ValueError("need_context requires required_context")
            if self.outcome is not Outcome.NEED_CONTEXT and self.required_context:
                raise ValueError("required_context is only valid for need_context")
        return self


# ----------------------------------------------------------------------------- C3


class C3ContentVersionReference(_Strict):
    object_id: str
    version: int
    source_document_id: str | None
    source_hash: str | None
    span: list[dict] | None
    approval_state: str
    approver: str | None
    effective_from: datetime | None
    effective_to: datetime | None
    superseded_by: str | None
    withdrawn_at: datetime | None


# ----------------------------------------------------------------------------- C4


class C4MediaReference(_Strict):
    media_id: str
    type: str
    object_version_hash: str
    language_version_id: str | None
    rights_license_id: str
    approval_state: str
    rendition_uri: str


# ----------------------------------------------------------------------------- C5

OBJECT_BOUND_EVENTS = {
    "knowledge.viewed",
    "media.played",
    "media.opened",
}

KNOWN_EVENTS = OBJECT_BOUND_EVENTS | {
    "practice.attempted",
    "knowledge.requested",
    "knowledge.abstained",
    "knowledge.need_context",
    "knowledge.not_permitted",
    "help.opened",
}


class C5AnalyticsEvent(_Strict):
    event_name: str = Field(min_length=3, max_length=64)
    schema_version: ContractVersion
    event_id: str = Field(min_length=8, max_length=64)
    tenant: str = Field(min_length=1, max_length=64)
    actor: str = Field(min_length=1, max_length=64, description="pseudonymous actor id")
    timestamp: datetime
    context: dict[str, str | None] = Field(default_factory=dict)
    object_id: str | None = None
    object_version: int | None = Field(default=None, ge=1)
    language: str | None = None
    outcome: str | None = Field(default=None, max_length=32)
    channel: str = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _rules(self) -> C5AnalyticsEvent:
        if self.event_name not in KNOWN_EVENTS:
            raise ValueError(f"unknown event_name '{self.event_name}'")
        if self.event_name in OBJECT_BOUND_EVENTS and (
            self.object_id is None or self.object_version is None
        ):
            raise ValueError(f"{self.event_name} requires object_id and object_version")
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return self


ALL_CONTRACTS = {
    "C1ContextRequest": C1ContextRequest,
    "C2KnowledgeResponse": C2KnowledgeResponse,
    "C3ContentVersionReference": C3ContentVersionReference,
    "C4MediaReference": C4MediaReference,
    "C5AnalyticsEvent": C5AnalyticsEvent,
}
