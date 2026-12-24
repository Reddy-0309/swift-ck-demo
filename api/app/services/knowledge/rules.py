"""Splits a document into guides and blocks by its own wording. No model and no guessing:
a line it does not recognise becomes a note with a doubt, never nothing."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.models.knowledge import HAZARD_TYPES
from app.services.knowledge.labels import LABELS

_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_NUMBER = re.compile(r"^\s*(?:step\s*)?\d{1,3}[.):]\s+(.+)$", re.IGNORECASE | re.DOTALL)
_BULLET = re.compile(r"^\s*[-*•▪●]\s+(.+)$", re.DOTALL)
_ENGLISH_LABELS = {
    "warning": "warning", "caution": "warning", "danger": "warning", "hazard": "warning",
    "prohibited": "prohibition", "forbidden": "prohibition", "exception": "exception",
    "escalation": "escalation", "escalate": "escalation", "emergency": "escalation",
    "condition": "condition", "precondition": "condition", "prerequisite": "condition",
    "important": "note", "note": "note", "tip": "note",
}  # fmt: skip
_LABELS = _ENGLISH_LABELS | {
    word.casefold(): kind for words in LABELS.values() for kind, word in words.items()
}
_LABELLED = re.compile(
    r"^\s*(" + "|".join(re.escape(w) for w in sorted(_LABELS, key=len, reverse=True)) + r")"
    r"\s*[!:\-–]+\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_META = re.compile(r"^\s*([A-Za-z][A-Za-z ]{1,30}):\s*(.+?)\s*$")
#: Header lines that describe a document or section, and where each one goes.
FIELDS = {
    "task id": "task_ids", "task": "task_ids", "task ids": "task_ids",
    "role": "audience", "roles": "audience", "asset": "asset_ids", "assets": "asset_ids",
    "equipment model": "equipment_models", "equipment models": "equipment_models",
    "situation": "situation_codes", "situations": "situation_codes",
    "workflow state": "workflow_states", "zone": "zone_ids", "zones": "zone_ids",
    "screen": "screen_ids", "escalation route": "escalation_route",
}  # fmt: skip
_IGNORED = {"document id", "document key", "title", "language", "owner", "revision", "date"}
_PROHIBITION = re.compile(
    r"^(do not|don'?t|never|must not|you must not|under no circumstances|"
    r"no (one|person) (may|must))"
    r"\b"
    r"|(ಬೇಡಿ|ಬಾರದು|ಕೂಡದು|வேண்டாம்|கூடாது|వద్దు|కూడదు|రాదు|ന करें|न करें|मत करें|नका"
    r"|নয়"
    r"|করবেন না"
    r"|ചെയ്യരുത്|രുത്)\s*[.।]?$",
    re.IGNORECASE,
)
_ESCALATION = re.compile(
    r"\b(escalate|(contact|call|inform|tell|alert) (your|the) [\w -]{0,24}"
    r"(supervisor|engineer|manager|control room|officer|lead)|"
    r"report (it |this )?to (your|the))\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"^(before (you|starting|beginning|work)|only (when|if|after)|ensure that|make sure)\b", re.I
)
_EXCEPTION = re.compile(r"^(if|when|in case|where|unless)\b.+(\bthen\b|,)", re.IGNORECASE)
_BACKGROUND = re.compile(
    r"^(purpose|scope|document control|revision history|references|definitions|contents|"
    r"table of contents|abbreviations)\b",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(may|might|should|as needed|if possible|where appropriate|as appropriate|"
    r"approximately|about|etc|and so on|tbd|to be confirmed)\b",
    re.IGNORECASE,
)
_ENDS = tuple(".!?।:;|\"'”)۔؟")


@dataclass(frozen=True)
class PageText:
    number: int
    text: str
    ocr: bool = False
    #: Start and end of lines that were read with low confidence.
    unsure: tuple[tuple[int, int], ...] = ()


@dataclass
class Found:
    type: str
    text: str
    page: int
    start: int
    end: int
    excerpt: str
    doubt: str = ""


@dataclass
class Section:
    title: str
    fields: dict[str, list[str]] = field(default_factory=dict)
    blocks: list[Found] = field(default_factory=list)


NOT_CLEAR = "Not clearly a step or a warning"


def strip_markers(text: str) -> tuple[str, str | None, bool]:
    """The words of a line without its number or label, the label's type, and "had a number"."""
    text = " ".join(text.split())
    numbered = _NUMBER.match(text)
    if numbered:
        text = numbered.group(1)
    elif bullet := _BULLET.match(text):
        text = bullet.group(1)
    if label := _LABELLED.match(text):
        return label.group(2).strip(), _LABELS[label.group(1).casefold()], bool(numbered)
    return text.strip(), None, bool(numbered)


def classify(text: str) -> tuple[str, str, bool]:
    """Type, clean text, and whether the wording made the type clear."""
    clean, label, numbered = strip_markers(text)
    if label:
        return label, clean, True
    if _PROHIBITION.search(clean):
        return "prohibition", clean, True
    if _ESCALATION.search(clean) and not numbered:
        return "escalation", clean, True
    if _CONDITION.search(clean):
        return "condition", clean, True
    if _EXCEPTION.search(clean) and not numbered:
        return "exception", clean, True
    if numbered:
        return "step", clean, True
    return "note", clean, False


def doubts(text: str, page: PageText, start: int, end: int, *, clear: bool) -> str:
    notes = []
    if any(s < end and e > start for s, e in page.unsure):
        notes.append("The scan is hard to read here")
    elif page.ocr:
        notes.append("Read from a scan")
    if not clear:
        notes.append(NOT_CLEAR)
    if hedge := _HEDGE.search(text):
        notes.append(f'Vague wording: "{hedge.group(0)}"')
    if len(text) > 400:
        notes.append("Long: may hold several steps")
    if text.rstrip().endswith((",", " and", " or", "-")):
        notes.append("May be cut off")
    return "; ".join(notes)[:300]


def _lines(pages: list[PageText]) -> Iterator[tuple[PageText, int, int, str]]:
    for page in pages:
        at = 0
        for line in page.text.split("\n"):
            if line.strip():
                yield page, at, at + len(line), line
            at += len(line) + 1


def _starts_new(line: str) -> bool:
    return bool(_NUMBER.match(line) or _BULLET.match(line) or _LABELLED.match(line))


def _bullets_as_steps(section: Section) -> None:
    """Many procedures use bullets instead of numbers. A person still confirms each one."""
    if any(b.type == "step" for b in section.blocks):
        return
    for b in section.blocks:
        if b.type == "note" and _BULLET.match(b.excerpt):
            b.type = "step"
            b.doubt = b.doubt.replace(
                NOT_CLEAR, "A bullet without a number: check that it is a step"
            )


def split(pages: list[PageText], title: str) -> tuple[list[Section], list[dict[str, str]]]:
    """Guides in document order, and what was left out and why."""
    top: dict[str, list[str]] = {}
    sections = [Section(title)]
    spans: list[list[tuple[PageText, int, int]]] = [[]]
    headed = False
    for page, start, end, line in _lines(pages):
        if heading := _HEADING.match(line):
            sections.append(Section(heading.group(1).strip()[:300]))
            spans.append([])
            headed = True
            continue
        meta = _META.match(line)
        name = meta.group(1).strip().lower() if meta else ""
        if meta and (name in FIELDS or name in _IGNORED):
            if name in FIELDS:
                values = [meta.group(2).strip()]
                if FIELDS[name] != "escalation_route":
                    values = [v.strip()[:64] for v in re.split(r"[;,]", values[0]) if v.strip()]
                (sections[-1].fields if headed else top)[FIELDS[name]] = values
            continue
        here = spans[-1]
        previous = here[-1] if here else None
        wrapped = (
            previous is not None
            and previous[0] is page
            and previous[2] + 1 == start
            and not _starts_new(line)
            and not page.text[previous[1] : previous[2]].rstrip().endswith(_ENDS)
            # A short line without a full stop is a list item, unless the next one carries on.
            and (
                line.lstrip()[0].islower()
                or previous[2] - page.text.rfind("\n", 0, previous[2]) > 40
            )
        )
        if wrapped and previous:
            here[-1] = (page, previous[1], end)
        else:
            here.append((page, start, end))

    warnings: list[dict[str, str]] = []
    kept = []
    for section, found in zip(sections, spans, strict=True):
        for page, start, end in found:
            excerpt = page.text[start:end]
            kind, text, clear = classify(excerpt)
            if text:
                doubt = doubts(text, page, start, end, clear=clear)
                section.blocks.append(Found(kind, text, page.number, start, end, excerpt, doubt))
        if not section.blocks:
            continue
        _bullets_as_steps(section)
        hazards = any(b.type in HAZARD_TYPES for b in section.blocks)
        steps = any(b.type == "step" for b in section.blocks)
        background = _BACKGROUND.match(section.title) or (section is sections[0] and headed)
        if background and not hazards and not steps:
            warnings.append({"kind": "section_left_out", "text": section.title[:200]})
            continue
        section.fields = top | section.fields
        kept.append(section)
    return kept, warnings
