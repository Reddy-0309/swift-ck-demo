"""Deterministic rule-based extractor.

It needs no model or GPU, so the governed workflow can be demonstrated (and B1 can be
compared against it as the "manual-equivalent" baseline). It recognises numbered steps,
warnings, prohibitions, conditions, exceptions and escalations by their wording.
"""

from __future__ import annotations

import re

from app.services.extraction.base import (
    ExtractedBlock,
    ExtractedObject,
    ExtractionOutput,
    uncertainty_for,
)
from app.services.ingestion import _LIST_KEYS, _META_LINE, _METADATA_KEYS, ParsedSource

_NUMBERED = re.compile(r"^\s*(?:step\s*)?(\d{1,3})[.):]\s+(.+)$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*[-*•]\s+(.+)$")
_LABELLED = re.compile(
    r"^\s*(warning|caution|danger|prohibited|exception|escalation|escalate|condition|"
    r"precondition|prerequisite|note)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE,
)

_LABEL_TYPE = {
    "warning": "warning",
    "caution": "warning",
    "danger": "warning",
    "prohibited": "prohibition",
    "exception": "exception",
    "escalation": "escalation",
    "escalate": "escalation",
    "condition": "condition",
    "precondition": "condition",
    "prerequisite": "condition",
    "note": "note",
}

_PROHIBITION = re.compile(
    r"^(do not|don't|never|must not|you must not|under no circumstances)\b", re.IGNORECASE
)
_EXCEPTION = re.compile(r"^(if|when|in case|where)\b.+\b(then|,)", re.IGNORECASE)
_ESCALATION = re.compile(
    r"\b(escalate|contact (your|the) (supervisor|hub|control)|"
    r"report (it )?to (your|the) (supervisor|hub))\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"^(before (you|starting|beginning)|only (when|if|after)|ensure that|"
    r"make sure)\b",
    re.IGNORECASE,
)
_SKIP_SECTIONS = re.compile(
    r"^(purpose|scope|document control|revision history|references)\b", re.IGNORECASE
)


def _classify(text: str, numbered: bool) -> str | None:
    if _PROHIBITION.search(text):
        return "prohibition"
    if _ESCALATION.search(text) and not numbered:
        return "escalation"
    if _CONDITION.search(text):
        return "condition"
    if _EXCEPTION.search(text) and not numbered:
        return "exception"
    if numbered:
        return "step"
    return None


def _section_metadata(lines: list[str]) -> tuple[dict[str, object], list[str]]:
    meta: dict[str, object] = {}
    rest: list[str] = []
    for line in lines:
        match = _META_LINE.match(line)
        key = _METADATA_KEYS.get(match.group(1).strip().lower()) if match else None
        if match and key and not _LABELLED.match(line):
            value = match.group(2).strip()
            meta[key] = (
                [v.strip() for v in re.split(r"[;,]", value) if v.strip()]
                if key in _LIST_KEYS
                else value
            )
        else:
            rest.append(line)
    return meta, rest


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)]


class HeuristicExtractor:
    name = "heuristic-v1"

    def extract(self, source: ParsedSource) -> ExtractionOutput:
        objects: list[ExtractedObject] = []
        doc_meta = source.metadata
        for section in source.sections:
            heading = section["heading"]
            if _SKIP_SECTIONS.match(heading):
                continue
            body = source.text[section["start"] : section["end"]].split("\n")
            if body and body[0].strip() == heading:
                body = body[1:]
            meta, lines = _section_metadata([ln for ln in body if ln.strip()])
            blocks: list[ExtractedBlock] = []
            for line in lines:
                block = self._block_for(line)
                if block:
                    blocks.append(block)
            if not blocks:
                continue

            def pick(key: str, meta: dict[str, object] = meta) -> list[str]:
                return _as_list(meta.get(key, doc_meta.get(key)))

            objects.append(
                ExtractedObject(
                    title=heading,
                    section_heading=heading,
                    task_ids=pick("task_id"),
                    roles=pick("roles"),
                    asset_ids=pick("asset_ids"),
                    equipment_models=pick("equipment_models"),
                    situation_codes=pick("situation_codes"),
                    workflow_states=pick("workflow_states"),
                    escalation_route=str(
                        meta.get("escalation_route") or doc_meta.get("escalation_route") or ""
                    )
                    or None,
                    blocks=blocks,
                )
            )
        return ExtractionOutput(objects=objects)

    @staticmethod
    def _block_for(line: str) -> ExtractedBlock | None:
        stripped = line.strip()
        labelled = _LABELLED.match(stripped)
        if labelled:
            kind = _LABEL_TYPE[labelled.group(1).lower()]
            text = labelled.group(2).strip()
            note = uncertainty_for(text)
            return ExtractedBlock(
                type=kind, text=text, source_quote=text, uncertain=bool(note), uncertainty_note=note
            )
        numbered = _NUMBERED.match(stripped)
        bullet = _BULLET.match(stripped)
        text = numbered.group(2) if numbered else bullet.group(1) if bullet else stripped
        kind = _classify(text, numbered=bool(numbered))
        if kind is None:
            return None
        note = uncertainty_for(text)
        return ExtractedBlock(
            type=kind,
            text=text.strip(),
            source_quote=text.strip(),
            uncertain=bool(note),
            uncertainty_note=note,
        )
