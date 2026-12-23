"""Finds the words of a course and puts translated ones in the same places. No database."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from app.models.knowledge import HAZARD_TYPES
from app.services.knowledge.rules import classify

_FIELDS = ("title", "description", "text", "instructions", "note", "prompt", "explanation")
_PARTS = ("steps", "body", "blocks", "items", "rubric", "questions", "choices")


@dataclass(frozen=True)
class Found:
    key: str
    text: str
    context: str
    hazard: bool


def is_hazard(text: str) -> bool:
    return classify(text)[0] in HAZARD_TYPES


def walk(doc: dict[str, Any], change: Callable[[str, str, str, bool], str]) -> dict[str, Any]:
    """Calls ``change`` with key, text, context and "is a hazard" for every text for learners."""
    out = deepcopy(doc)
    _walk(out, "", str(doc.get("title", "")), change)
    return out


def _walk(
    here: dict[str, Any], path: str, context: str, change: Callable[[str, str, str, bool], str]
) -> None:
    hazard = here.get("type") == "warning"
    for name in _FIELDS:
        text = here.get(name)
        if isinstance(text, str) and text.strip():
            where = f"{context}: {here.get('type') or name}"[:300]
            here[name] = change(f"{path}{name}", text, where, hazard or is_hazard(text))
    for name in _PARTS:
        part: Any = here.get(name)
        if isinstance(part, dict):
            _walk(part, f"{path}{name}/", context, change)
        for i, x in enumerate(part if isinstance(part, list) else ()):
            # A step keeps its own key, so moving it changes nothing.
            at = f"{path}{name}/{(x.get('key') if isinstance(x, dict) else None) or i}"
            if isinstance(x, dict):
                _walk(x, f"{at}/", x["title"] if name == "steps" else context, change)
            elif x.strip():
                part[i] = change(at, x, f"{context}: list"[:300], is_hazard(x))


def find(doc: dict[str, Any]) -> list[Found]:
    out: list[Found] = []

    def note(key: str, text: str, context: str, hazard: bool) -> str:
        out.append(Found(key, text, context, hazard))
        return text

    walk(doc, note)
    return out


def put(doc: dict[str, Any], texts: dict[str, str]) -> dict[str, Any]:
    return walk(doc, lambda key, _text, _context, _hazard: texts[key])


@dataclass(frozen=True)
class Known:
    id: Any
    key: str
    text: str


def _shape(key: str) -> str:
    """Two paragraphs may be compared. A paragraph and a heading may not."""
    return re.sub(r"/\d+(?=/|$)", "/#", key)


def align(old: Sequence[Known], new: Sequence[Found]) -> Iterator[tuple[Found, Known | None]]:
    """Which old string is each new one? The same place and words first, then the same words
    somewhere else, then other words after the same neighbour, then in the same place. So a new
    paragraph at the top does not make everything below it look changed."""
    by_key = {x.key: x for x in old}
    by_text: dict[str, list[Known]] = {}
    exact = {f.key for f in new if f.key in by_key and by_key[f.key].text == f.text}
    for x in old:
        if x.key not in exact:
            by_text.setdefault(x.text, []).append(x)
    matched: dict[str, Known] = {k: by_key[k] for k in exact}
    for f in new:
        if f.key not in matched and by_text.get(f.text):
            matched[f.key] = by_text[f.text].pop(0)
    taken = {x.id for x in matched.values()}
    after = {a.id: b for a, b in pairwise(old)}
    for before, f in pairwise(new):
        if f.key not in matched and before.key in matched:
            follows = after.get(matched[before.key].id)
            if follows and follows.id not in taken and _shape(follows.key) == _shape(f.key):
                matched[f.key] = follows
                taken.add(follows.id)
    for f in new:
        if f.key not in matched and f.key in by_key and by_key[f.key].id not in taken:
            matched[f.key] = by_key[f.key]
    for f in new:
        yield f, matched.get(f.key)
