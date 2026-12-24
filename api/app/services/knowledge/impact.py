"""What changes for whom, shown before anyone confirms (docs/PRD.md §7)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.principal import Principal
from app.models import GuideVersion, MediaAsset, Translation
from app.repositories import knowledge as repo
from app.repositories import learn, practice
from app.services.knowledge import guides, media, texts
from app.services.knowledge.texts import Text
from app.services.knowledge.wording import Line

#: Who may see the name of a dependent. Everyone else sees only how many there are.
NAME_CAPS = {
    "course": (Cap.COURSE_MANAGE,),
    "scenario": (Cap.SCENARIO_MANAGE, Cap.VERSION_REVIEW),
    "package": (Cap.PACKAGE_EXPORT, Cap.PACKAGE_DOWNLOAD),
    "host": (Cap.HOST_MANAGE,),
}


@dataclass(frozen=True)
class Piece:
    op: str  # same, removed, added
    text: str


@dataclass(frozen=True)
class Row:
    key: uuid.UUID | None
    #: None for a removed block.
    type: str | None
    type_before: str | None
    status: str  # same, changed, added, removed
    moved: bool
    pieces: list[Piece]


@dataclass(frozen=True)
class LanguageDiff:
    language: str
    #: The state of this language in the new version, or "missing".
    state: str
    title: list[Piece]
    escalation_route: list[Piece]
    rows: list[Row]


def words(before: str, after: str) -> list[Piece]:
    a, b = (re.findall(r"\s+|[^\s]+", s) for s in (before, after))
    out: list[Piece] = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(Piece("same", "".join(a[i1:i2])))
            continue
        if i2 > i1:
            out.append(Piece("removed", "".join(a[i1:i2])))
        if j2 > j1:
            out.append(Piece("added", "".join(b[j1:j2])))
    return out


def rows(before: list[Line], after: list[Line]) -> list[Row]:
    old = {x.key: x for x in before}
    new = {x.key for x in after}
    # A block moved if it is not in the longest run that kept its order.
    a = [x.key for x in before if x.key in new]
    b = [x.key for x in after if x.key in old]
    kept = {
        a[m.a + i]
        for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
        for i in range(m.size)
    }
    out = []
    for x in after:
        was = old.get(x.key)
        if was is None:
            out.append(Row(x.key, x.type, None, "added", False, [Piece("added", x.text)]))
            continue
        same = (was.type, was.text) == (x.type, x.text)
        out.append(
            Row(
                x.key,
                x.type,
                was.type,
                "same" if same else "changed",
                x.key not in kept,
                words(was.text, x.text),
            )
        )
    for i, x in enumerate(before):
        if x.key in new:
            continue
        gone = Row(x.key, None, x.type, "removed", False, [Piece("removed", x.text)])
        # Show it where it used to be: after the nearest earlier block that is still there.
        earlier = {y.key for y in before[:i]}
        at = max((n + 1 for n, r in enumerate(out) if r.key in earlier), default=0)
        out.insert(at, gone)
    return out


def _language(before: Text | None, after: Text | None, language: str, state: str) -> LanguageDiff:
    blank = Text(language, "", None, [], None)
    a, b = before or blank, after or blank
    return LanguageDiff(
        language,
        state,
        words(a.title, b.title),
        words(a.escalation_route or "", b.escalation_route or ""),
        rows(a.lines, b.lines),
    )


@dataclass
class Dependents:
    kind: str
    count: int
    names: list[str]
    #: True when there are names this person may not see.
    hidden: bool


@dataclass
class Impact:
    version: GuideVersion
    compared_with: GuideVersion | None
    languages: list[LanguageDiff] = field(default_factory=list)
    #: Approved now but not in the new version: these readers get no answer after publishing.
    languages_lost: list[str] = field(default_factory=list)
    media: list[MediaAsset] = field(default_factory=list)
    media_effect: str = "stale"
    dependents: list[Dependents] = field(default_factory=list)


def _compare_with(db: TenantSession, version: GuideVersion) -> GuideVersion | None:
    """What people read now; for the version in use itself, the one it replaced."""
    others = [v for v in repo.versions(db, [version.guide_id]) if v.number < version.number]
    if version.state in ("draft", "in_review"):
        live = [v for v in others if v.state in ("published", "suspended")]
        return live[0] if live else None
    return next((v for v in others if v.published_at), None)


def of(db: TenantSession, who: Principal, version_id: uuid.UUID) -> Impact:
    version = guides.get_version(db, version_id)
    before = _compare_with(db, version)
    out = Impact(version, before, media_effect="minor" if version.minor else "stale")
    new_blocks = repo.blocks(db, version.id)
    old_blocks = repo.blocks(db, before.id) if before else []
    new: dict[str, Translation] = {}
    for t in repo.translations(db, [version.id]):
        if t.state != "withdrawn" or version.state == "withdrawn":
            # Newest revision first, but the approved one is what counts for readers.
            if t.language not in new or t.state == "approved":
                new[t.language] = t
    old = {t.language: t for t in repo.translations(db, [before.id])} if before else {}
    if before and before.state in ("published", "suspended"):
        old = {t.language: t for t in repo.translations(db, [before.id], "approved")}
    out.languages.append(
        _language(
            texts.source_text(before, old_blocks) if before else None,
            texts.source_text(version, new_blocks),
            version.language,
            version.state,
        )
    )
    for language in sorted(old.keys() | new.keys()):
        a, b = old.get(language), new.get(language)
        out.languages.append(
            _language(
                texts.translated_text(db, a, old_blocks) if a else None,
                texts.translated_text(db, b, new_blocks) if b else None,
                language,
                b.state if b else "missing",
            )
        )
    if version.state in ("draft", "in_review"):
        out.languages_lost = [
            x.language for x in out.languages[1:] if x.language in old and x.state != "approved"
        ]
    affected = before if before and version.state in ("draft", "in_review") else version
    out.media = [
        m for m in repo.media(db, version.guide_id, *media.OPEN) if m.plays_with_id == affected.id
    ]
    found: dict[str, list[str]] = {}
    for d in repo.dependents(db, version.guide_id):
        # Something that follows the guide has no version. A fixed copy names the one it holds.
        if d.state == "active" and d.version_id in (None, affected.id):
            found.setdefault(d.kind, []).append(d.name)
    if courses := learn.courses_linking(db, version.guide_id):
        found["course"] = [v.title for _, v in courses]
    if scenarios := practice.citing(db, version.guide_id):
        found["scenario"] = [v.title for v in scenarios]
    for kind, caps in NAME_CAPS.items():
        if names := found.get(kind):
            allowed = any(c in who.caps for c in caps)
            out.dependents.append(
                Dependents(kind, len(names), names if allowed else [], not allowed)
            )
    return out
