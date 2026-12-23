"""The approved words of one version in one language. Everything a worker sees starts here."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.db import TenantSession
from app.models import GuideBlock, GuideVersion, Translation
from app.repositories import knowledge as repo
from app.services.knowledge import wording
from app.services.knowledge.wording import Line


@dataclass(frozen=True)
class Text:
    language: str
    title: str
    escalation_route: str | None
    lines: list[Line]
    translation: Translation | None

    @property
    def hash(self) -> str:
        fields = {"title": self.title, "escalation_route": self.escalation_route}
        return wording.content_hash(fields, self.lines)


def source_text(version: GuideVersion, blocks: Sequence[GuideBlock]) -> Text:
    lines = [Line(b.key, b.type, b.text) for b in blocks]
    return Text(version.language, version.title, version.escalation_route, lines, None)


def translated_text(db: TenantSession, row: Translation, blocks: Sequence[GuideBlock]) -> Text:
    words = repo.translated(db, row.id)
    lines = [Line(b.key, b.type, words[b.key].text if b.key in words else "") for b in blocks]
    return Text(row.language, row.title, row.escalation_route, lines, row)


def approved(db: TenantSession, version: GuideVersion, language: str) -> Text | None:
    """Nothing when this language is not approved. The caller decides what to say then."""
    blocks = repo.blocks(db, version.id)
    if language == version.language:
        return source_text(version, blocks)
    for row in repo.translations(db, [version.id], "approved"):
        if row.language == language:
            return translated_text(db, row, blocks)
    return None
