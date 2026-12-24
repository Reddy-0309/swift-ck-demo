"""Writing, reviewing and stopping scenarios."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import Scenario, ScenarioVersion
from app.repositories import practice as store
from app.repositories import rows
from app.schemas import practice as p
from app.services.knowledge import delivery, people
from app.services.knowledge.people import check_language
from app.services.practice import scoring
from app.services.practice.citations import Shelf


def _event(db: TenantSession, action: str, who: Principal, v: ScenarioVersion, **d: Any) -> None:
    audit.record(
        db, action, entity_type="scenario", entity_id=str(v.scenario_id), actor_ref=who.actor_ref,
        version=v.number, **d,
    )  # fmt: skip


def body_of(v: ScenarioVersion) -> p.ScenarioBody:
    return p.ScenarioBody.model_validate(v.body)


def content_hash(v: ScenarioVersion, cited: dict[str, str]) -> str:
    """What a reviewer approves: the scenario, and the words that it cites today."""
    parts = [v.title, v.language, v.body, cited]
    return sha256_hex(json.dumps(parts, ensure_ascii=False, sort_keys=True))


def _version(
    db: TenantSession, version_id: uuid.UUID, state: str, row_version: int | None = None
) -> ScenarioVersion:
    v = rows.one(db, ScenarioVersion, version_id, lock=True)
    if v is None:
        raise NotFound("Scenario not found")
    if v.state != state:
        raise Conflict("This is not possible in its present state", code="wrong_state")
    if row_version is not None and v.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return v


def _problems(shelf: Shelf, v: ScenarioVersion, body: p.ScenarioBody) -> list[p.ScenarioProblem]:
    found = list(scoring.problems(body))
    for r in body.rules:
        reason = shelf.cite(r, v.language).reason
        if reason:
            found.append(p.ScenarioProblem(code=f"cited_{reason}", at=r.key))
    return found


# ---------------------------------------------------------------------------- reading


def listing(db: TenantSession) -> list[p.ScenarioListed]:
    by_scenario: dict[uuid.UUID, list[ScenarioVersion]] = {}
    for v in store.versions(db):
        by_scenario.setdefault(v.scenario_id, []).append(v)
    shelf, counts = Shelf(db), store.attempt_counts(db)
    codes = rows.some(db, Scenario, by_scenario)
    out = []
    for key, versions in by_scenario.items():
        newest = versions[0]
        live = next((v for v in versions if v.state == "published"), None)
        out.append(
            p.ScenarioListed(
                id=key, code=codes[key].code, title=newest.title, language=newest.language,
                state=newest.state, published=live.number if live else None,
                paused=bool(live and shelf.changed(live, body_of(live))),
                attempts=counts.get(key, 0),
            )
        )  # fmt: skip
    return sorted(out, key=lambda x: x.title.casefold())


def _shown(
    shelf: Shelf, who: Principal, v: ScenarioVersion, names: dict[str, str]
) -> p.ScenarioVersionOut:
    body = body_of(v)
    changed = shelf.changed(v, body) if v.state == "published" else set()
    own = who.actor_ref in v.editor_refs
    actions: list[str] = []
    if v.state == "draft" and Cap.SCENARIO_MANAGE in who.caps:
        actions = ["edit", "submit"]
    if v.state == "in_review":
        if own:
            actions.append("recall")
        elif Cap.VERSION_REVIEW in who.caps:
            actions.append("decide")
    if v.state == "published":
        actions.append("withdraw")
    return p.ScenarioVersionOut.model_validate(
        {
            "id": v.id, "number": v.number, "state": v.state, "title": v.title,
            "language": v.language, "body": body, "note": v.note,
            "content_hash": content_hash(v, shelf.hashes(body, v.language)),
            "problems": _problems(shelf, v, body) if v.state in ("draft", "in_review") else [],
            "citations": [
                shelf.cite(r, v.language).model_copy(update={"changed": r.key in changed})
                for r in body.rules
            ],
            "editors": [names[x] for x in v.editor_refs if x in names],
            "approved_by": names.get(v.approved_by_ref or ""),
            "published_at": v.published_at, "actions": actions, "row_version": v.row_version,
        }
    )  # fmt: skip


def shown(db: TenantSession, who: Principal, scenario_id: uuid.UUID) -> p.ScenarioOut:
    row = rows.one(db, Scenario, scenario_id)
    if row is None:
        raise NotFound("Scenario not found")
    versions = store.versions(db, [row.id])
    names = people.names(
        db, {r for v in versions for r in (*v.editor_refs, v.approved_by_ref) if r}
    )
    shelf = Shelf(db)
    open_ = next((v for v in versions if v.state in ("draft", "in_review")), None)
    live = next((v for v in versions if v.state == "published"), None)
    return p.ScenarioOut(
        id=row.id, code=row.code,
        open=_shown(shelf, who, open_, names) if open_ else None,
        live=_shown(shelf, who, live, names) if live else None,
        paused=bool(live and shelf.changed(live, body_of(live))),
        may_start_draft=open_ is None and Cap.SCENARIO_MANAGE in who.caps,
    )  # fmt: skip


def citable(db: TenantSession, language: str) -> list[p.GuideBlocks]:
    """Guides in effect whose words are approved in this language."""
    check_language(language)
    shelf = Shelf(db)
    out = []
    for guide_id in shelf.live:
        if text := shelf.text(guide_id, language):
            lines = [p.BlockChoice(key=x.key, type=x.type, text=x.text) for x in text.lines]
            out.append(p.GuideBlocks(id=guide_id, title=text.title, blocks=lines))
    return sorted(out, key=lambda x: x.title.casefold())


# ---------------------------------------------------------------------------- writing


def create(db: TenantSession, who: Principal, body: p.ScenarioNew) -> uuid.UUID:
    check_language(body.language)
    if store.by_code(db, body.code):
        raise Conflict("Another scenario already has this code", code="code_taken")
    row = Scenario(
        id=uuid.uuid4(), tenant_id=db.tenant_id, code=body.code, created_by_ref=who.actor_ref
    )
    db.add(row)
    db.flush()
    v = ScenarioVersion(
        id=uuid.uuid4(), tenant_id=db.tenant_id, scenario_id=row.id, number=1, state="draft",
        title=body.title, language=body.language, body=p.ScenarioBody().model_dump(mode="json"),
        editor_refs=[who.actor_ref],
    )  # fmt: skip
    db.add(v)
    db.flush()
    _event(db, "scenario.created", who, v)
    return row.id


def new_draft(db: TenantSession, who: Principal, scenario_id: uuid.UUID) -> uuid.UUID:
    if rows.one(db, Scenario, scenario_id, lock=True) is None:
        raise NotFound("Scenario not found")
    versions = store.versions(db, [scenario_id])
    last = versions[0]
    if last.state in ("draft", "in_review"):
        raise Conflict("There is already a draft", code="draft_exists")
    v = ScenarioVersion(
        id=uuid.uuid4(), tenant_id=db.tenant_id, scenario_id=scenario_id, number=last.number + 1,
        state="draft", title=last.title, language=last.language, body=dict(last.body),
        # Those who wrote the earlier words still cannot approve them.
        editor_refs=list(dict.fromkeys([*last.editor_refs, who.actor_ref])),
    )  # fmt: skip
    db.add(v)
    db.flush()
    store.replace_guides(db, v.id, {r.guide_id for r in body_of(v).rules if r.guide_id})
    return v.id


def save(db: TenantSession, who: Principal, version_id: uuid.UUID, body: p.VersionSave) -> None:
    check_language(body.language)
    v = _version(db, version_id, "draft", body.row_version)
    guides = {r.guide_id for r in body.body.rules if r.guide_id}
    if not delivery.guides_exist(db, guides):
        raise NotFound("Guide not found")
    v.title, v.language = body.title, body.language
    v.body = body.body.model_dump(mode="json")
    if who.actor_ref not in v.editor_refs:
        v.editor_refs = [*v.editor_refs, who.actor_ref]
    v.row_version = body.row_version + 1
    db.flush()
    store.replace_guides(db, v.id, guides)


def submit(db: TenantSession, who: Principal, version_id: uuid.UUID, row_version: int) -> None:
    v = _version(db, version_id, "draft", row_version)
    if _problems(Shelf(db), v, body_of(v)):
        raise Invalid("Mend the listed problems first", code="has_problems")
    v.state, v.note = "in_review", ""
    _event(db, "scenario.submitted", who, v)


def recall(db: TenantSession, who: Principal, version_id: uuid.UUID, row_version: int) -> None:
    v = _version(db, version_id, "in_review", row_version)
    if who.actor_ref not in v.editor_refs:
        raise Forbidden("Only its authors can take it back", code="not_yours")
    v.state = "draft"
    _event(db, "scenario.recalled", who, v)


def decide(
    db: TenantSession, who: Principal, version_id: uuid.UUID, body: p.ScenarioDecision
) -> None:
    v = _version(db, version_id, "in_review")
    if who.actor_ref in v.editor_refs:
        raise Forbidden("Somebody else must approve your work", code="own_work")
    if not body.approve:
        v.state, v.note = "draft", body.note
        _event(db, "scenario.returned", who, v)
        return
    shelf, doc = Shelf(db), body_of(v)
    cited = shelf.hashes(doc, v.language)
    if content_hash(v, cited) != body.content_hash:
        raise Conflict("The scenario or its guidance changed. Read it again.", code="stale")
    if _problems(shelf, v, doc):
        raise Invalid("The guidance behind it is no longer in effect", code="has_problems")
    now = utcnow()
    for old in store.versions(db, [v.scenario_id], "published"):
        old.state = "superseded"
        store.end_open(db, old.id, now)
    db.flush()  # only one version may be live at a time
    v.state, v.cited, v.note = "published", cited, body.note
    v.approved_by_ref, v.published_at = who.actor_ref, now
    _event(db, "scenario.published", who, v, content_hash=body.content_hash)


def withdraw(db: TenantSession, who: Principal, version_id: uuid.UUID, row_version: int) -> None:
    v = _version(db, version_id, "published", row_version)
    v.state = "withdrawn"
    store.end_open(db, v.id, utcnow())
    _event(db, "scenario.withdrawn", who, v)
