"""Loads the benchmark guides through the real review services."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.capabilities import capabilities
from app.core.db import TenantSession, session_scope, tenant_scope
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import GuideBlock, GuideVersion, Source, User, UserLanguage
from app.repositories import knowledge as repo
from app.services.knowledge import guides, review, translations
from tests.conftest import make_org, make_user

DATA = Path(__file__).with_name("data")
LANGUAGES = ("en", "kn", "ta", "te", "hi", "ml", "mr", "bn", "ar", "fr", "es", "de")


def read() -> dict[str, Any]:
    out: dict[str, Any] = json.loads((DATA / "library.json").read_text("utf-8"))
    return out


class Library:
    """One organisation with its reviewers."""

    def __init__(self) -> None:
        self.org = make_org()
        self.people = {
            name: make_user("swift", role)
            for name, role in (
                ("author", "instructional_designer"),
                ("sme", "sme"),
                ("hazard", "hazard_reviewer"),
                ("bilingual", "bilingual_reviewer"),
            )
        }
        with session_scope("swift") as db:
            for who in self.people.values():
                db.add_all(
                    UserLanguage(tenant_id="swift", user_id=who.id, language=x) for x in LANGUAGES
                )

    def who(self, db: TenantSession, name: str) -> Principal:
        with tenant_scope(db, "swift"):
            user = db.scalars(select(User).where(User.id == self.people[name].id)).one()
        return Principal(
            user_id=user.id,
            actor_ref=str(user.actor_ref),
            display_name=user.display_name,
            home_tenant="swift",
            tenant_id=self.org,
            session_id=uuid.uuid4(),
            roles=tuple(user.roles),
            caps=capabilities(user.roles),
            authenticated_at=utcnow(),
            synthetic=True,
        )

    def load(self, items: list[dict[str, Any]]) -> dict[str, str]:
        """The id of each guide by its key in the file."""
        with session_scope(self.org) as db:
            staff = {name: self.who(db, name) for name in self.people}
            source = self._source(db, staff["author"])
            return {g["key"]: self._guide(db, staff, source, g) for g in items}

    def _source(self, db: TenantSession, author: Principal) -> Source:
        row = Source(
            id=uuid.uuid4(),
            tenant_id=self.org,
            document_key="BENCH",
            revision=1,
            language="en",
            title="Benchmark",
            filename="bench.md",
            media_type="text/markdown",
            object_key=f"{self.org}/files/bench",
            sha256="0" * 64,
            size=1,
            status="ready",
            created_by_ref=author.actor_ref,
        )
        db.add(row)
        db.flush()
        return row

    def _guide(
        self, db: TenantSession, staff: dict[str, Principal], source: Source, g: dict[str, Any]
    ) -> str:
        author, sme = staff["author"], staff["sme"]
        title, *texts = g["texts"]["en"]
        v = guides.create(db, author, source_id=source.id, title=title, risk="MEDIUM")
        v.task_ids, v.situation_codes = g.get("tasks", []), g.get("situations", [])
        v.equipment_models, v.audience = g.get("equipment", []), g.get("audience", [])
        db.add_all(
            GuideBlock(
                tenant_id=self.org,
                version_id=v.id,
                key=uuid.uuid4(),
                position=i,
                type=kind,
                text=words,
                origin="written",
                uncited_reason="Benchmark",
            )
            for i, (kind, words) in enumerate(zip(g["types"], texts, strict=True))
        )
        db.flush()
        review.submit(db, author, v.id, row_version=v.row_version, minor=False)
        assert v.content_hash
        while name := review.outstanding(v, repo.approvals(db, v.id)):
            review.decide(
                db, staff[name], v.id, content_hash=v.content_hash, approve=True, note="Benchmark"
            )
        state = g.get("state")
        later = utcnow() + timedelta(days=30) if state == "future" else None
        review.publish(db, sme, v.id, content_hash=v.content_hash, effective_from=later)
        for language, (name, *words) in g["texts"].items():
            if language != "en":
                self._translate(db, staff, v, language, {"title": name, "blocks": words})
        if state == "withdrawn":
            review.withdraw(db, sme, v.id, "Benchmark")
        if state == "expired":
            v.effective_to = v.effective_from
            db.flush()
        return str(v.guide_id)

    def _translate(
        self,
        db: TenantSession,
        staff: dict[str, Principal],
        v: GuideVersion,
        language: str,
        text: dict[str, Any],
    ) -> None:
        author = staff["author"]
        t = translations.create(db, v, language, author.actor_ref, sample=text)
        translations.submit(db, author, t.id, t.row_version)
        assert t.content_hash
        while t.state != "approved":
            name = "bilingual" if t.state == "bilingual_review" else "hazard"
            translations.decide(
                db, staff[name], t.id, content_hash=t.content_hash, approve=True, note="Benchmark"
            )


def filler(count: int) -> list[dict[str, Any]]:
    """English guides about nothing in the gold set, so that speed is measured on a full library."""
    nouns = "valve pump boiler mixer crane scanner printer trolley freezer oven lathe drill".split()
    verbs = "clean oil replace label calibrate paint unload pack weigh stack".split()
    parts = "filter gasket screen hose handle bearing nozzle cable panel spring".split()
    return [
        {
            "key": f"filler-{i}",
            "tasks": [f"T-FILL-{i}"],
            "types": ["step", "step", "step", "warning"],
            "texts": {
                "en": [
                    f"{verbs[i % 10].title()} the {nouns[i % 12]} {parts[i // 12 % 10]} FX-{i}",
                    f"Switch off {nouns[i % 12]} FX-{i} and wait {i % 50 + 2} min.",
                    f"{verbs[i % 7].title()} the {parts[i % 10]} and the {parts[(i + 3) % 10]}.",
                    f"Record reading RX-{i} on the {nouns[(i + 5) % 12]} sheet.",
                    f"The {parts[(i + 1) % 10]} may be hot.",
                ]
            },
        }
        for i in range(count)
    ]
