"""Extraction adapter interface. Every adapter returns *draft* structures that quote the
source verbatim; the service rejects any block whose quote cannot be found."""

from __future__ import annotations

import re
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.services.ingestion import ParsedSource

BlockKind = Literal[
    "step", "warning", "prohibition", "condition", "exception", "escalation", "note"
]


class ExtractedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: BlockKind
    text: str = Field(min_length=1, max_length=2000)
    source_quote: str = Field(min_length=1, max_length=2000)
    uncertain: bool = False
    uncertainty_note: str = ""


class ExtractedObject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    section_heading: str = Field(min_length=1, max_length=300)
    task_ids: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)
    equipment_models: list[str] = Field(default_factory=list)
    situation_codes: list[str] = Field(default_factory=list)
    workflow_states: list[str] = Field(default_factory=list)
    escalation_route: str | None = None
    blocks: list[ExtractedBlock] = Field(min_length=1)


class ExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objects: list[ExtractedObject]


class ExtractionError(RuntimeError):
    """Raised when an adapter cannot produce schema-valid output."""


class Extractor(Protocol):
    name: str

    def extract(self, source: ParsedSource) -> ExtractionOutput: ...


_HEDGES = re.compile(
    r"\b(may|might|should|as needed|if possible|where appropriate|as appropriate|"
    r"approximately|about|etc\.?|and so on|tbd|to be confirmed)\b",
    re.IGNORECASE,
)


def uncertainty_for(text: str) -> str:
    """Return a reviewer note when wording is hedged or ambiguous; empty when clear."""
    notes: list[str] = []
    hedge = _HEDGES.search(text)
    if hedge:
        notes.append(f"hedged wording '{hedge.group(0)}'")
    if len(text) > 400:
        notes.append("very long block; may combine several steps")
    if text.rstrip().endswith((",", ";", "-", "and", "or")):
        notes.append("block appears truncated")
    return "; ".join(notes)
