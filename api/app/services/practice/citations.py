"""The approved words behind each rule, looked up now, so nothing withdrawn is ever shown."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.core.db import TenantSession
from app.core.security import sha256_hex, utcnow
from app.models import Guide, GuideVersion, ScenarioVersion
from app.repositories import knowledge as repo
from app.schemas.practice import RuleCitation, ScenarioBody, ScenarioRule
from app.services.knowledge import texts
from app.services.knowledge.delivery import Reader
from app.services.knowledge.texts import Text


@dataclass
class Shelf:
    """Guides in effect, read once for each request."""

    db: TenantSession
    _live: dict[uuid.UUID, GuideVersion] | None = None
    _texts: dict[tuple[uuid.UUID, str], Text | None] = field(default_factory=dict)
    _guides: dict[uuid.UUID, Guide] = field(default_factory=dict)

    @property
    def live(self) -> dict[uuid.UUID, GuideVersion]:
        if self._live is None:
            self._live = {v.guide_id: v for v in repo.effective(self.db, utcnow())}
        return self._live

    def text(self, guide_id: uuid.UUID, language: str) -> Text | None:
        key = (guide_id, language)
        if key not in self._texts:
            version = self.live.get(guide_id)
            self._texts[key] = texts.approved(self.db, version, language) if version else None
        return self._texts[key]

    def key(self, guide_id: uuid.UUID) -> str | None:
        if guide_id not in self._guides:
            self._guides |= {g.id: g for g in repo.guides(self.db, [guide_id])}
        found = self._guides.get(guide_id)
        return found.key if found else None

    def cite(self, rule: ScenarioRule, language: str, me: Reader | None = None) -> RuleCitation:
        """What this rule rests on now. ``me`` limits it to what that person may read."""

        def none(reason: str | None) -> RuleCitation:
            return RuleCitation.model_validate(
                {"rule": rule.key, "guide": None, "guide_title": None, "text": None,
                 "reason": reason}
            )  # fmt: skip

        if rule.guide_id is None or rule.block_key is None:
            return none(None)
        version = self.live.get(rule.guide_id)
        if me and version and not me.may_read(version):
            return none("restricted")
        if version is None:
            return none("withdrawn")
        text = self.text(rule.guide_id, language)
        if text is None:
            return none("language")
        line = next((x for x in text.lines if x.key == rule.block_key), None)
        if line is None:
            return none("gone")
        return RuleCitation(
            rule=rule.key, guide=self.key(rule.guide_id), guide_title=text.title, text=line.text
        )

    def hashes(self, body: ScenarioBody, language: str) -> dict[str, str]:
        """Rule to the hash of its cited words. A rule whose words are not in effect is left out."""
        out = {}
        for r in body.rules:
            if (now := self.cite(r, language)).text is not None:
                out[r.key] = sha256_hex(f"{r.guide_id}\n{r.block_key}\n{now.text}")
        return out

    def changed(self, version: ScenarioVersion, body: ScenarioBody) -> set[str]:
        """Rules whose words are gone or different since the version was approved."""
        now = self.hashes(body, version.language)
        return {k for k, h in version.cited.items() if now.get(k) != h}


def readable(shelf: Shelf, body: ScenarioBody, me: Reader) -> bool:
    """A scenario about restricted guidance is not named to people who may not read it."""
    live = [shelf.live.get(r.guide_id) for r in body.rules if r.guide_id]
    return all(v is None or me.may_read(v) for v in live)
