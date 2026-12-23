"""The workbench: people accept, edit or reject each proposal, and export makes new drafts."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import Conversion, ConversionItem, Source
from app.models.knowledge import HAZARD_TYPES
from app.repositories import rows
from app.repositories import workbench as store
from app.schemas import workbench as w
from app.schemas.knowledge import CitationIn, fields
from app.schemas.learn import BankIn, LessonBlock, LessonBody, QuizBody, StepIn, VersionIn
from app.services.knowledge import guides, people, sources
from app.services.learn import courses, questions
from app.services.studio import projects

MAX_ITEMS = 3000


def _get(db: TenantSession, conversion_id: uuid.UUID, *, lock: bool = False) -> Conversion:
    row = rows.one(db, Conversion, conversion_id, lock=lock)
    if row is None:
        raise NotFound("Conversion not found")
    return row


def _open(db: TenantSession, conversion_id: uuid.UUID) -> Conversion:
    row = _get(db, conversion_id, lock=True)
    if row.status != "ready":
        raise Conflict("This is not open for changes", code="conversion_closed")
    return row


def _event(db: TenantSession, action: str, who: str, row: Conversion, **details: Any) -> None:
    audit.record(
        db, action, entity_type="conversion", entity_id=str(row.id), actor_ref=who, **details
    )


# ---------------------------------------------------------------------------- drafting


def start(db: TenantSession, who: Principal, body: w.ConversionNew) -> uuid.UUID:
    source = sources.get(db, body.source_id, lock=True)
    if source.status != "ready":
        raise Conflict("The document has not been read yet", code="source_not_ready")
    if store.running(db, source.id):
        raise Conflict("Drafting is already running", code="extraction_running")
    if body.deliverable_id:
        item = projects.deliverable(db, body.deliverable_id)
        projects.open_project(db, item.project_id)
    row = Conversion(
        id=uuid.uuid4(), tenant_id=db.tenant_id, source_id=source.id, title=source.title,
        deliverable_id=body.deliverable_id, status="queued", requested_engine=body.engine,
        warnings=[], exported=[], created_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    enqueue(db, "conversion.draft", conversion_id=str(row.id))
    return row.id


def begin(db: TenantSession, conversion_id: uuid.UUID) -> tuple[Conversion, Source] | None:
    row = _get(db, conversion_id)
    return (row, sources.get(db, row.source_id)) if row.status == "queued" else None


def finish(db: TenantSession, conversion_id: uuid.UUID, result: Any) -> None:
    """``result`` is a ``drafting.Result``; this module must not import the drafting itself."""
    row = _get(db, conversion_id, lock=True)
    if row.status != "queued":
        return
    row.engine, row.model = result.engine, result.model
    row.prompt_version, row.input_hash = result.prompt_version, result.input_hash
    row.warnings = result.warnings[:200]
    ids = [uuid.uuid4() for _ in result.items]
    made = [
        ConversionItem(
            id=ids[i], tenant_id=db.tenant_id, conversion_id=row.id, position=(i + 1) * 100,
            module_id=ids[x.module] if x.module is not None else None, kind=x.kind,
            content=_clean(x.kind, x.content), origin="drafted", state="proposed", page=x.page,
            span_start=x.start, span_end=x.end, excerpt=x.excerpt,
        )
        for i, x in enumerate(result.items)
    ]  # fmt: skip
    # Modules first: the others point at them.
    db.add_all([x for x in made if x.module_id is None])
    db.flush()
    db.add_all([x for x in made if x.module_id is not None])
    row.status = "ready" if made else "failed"
    row.reason = None if made else "nothing_found"
    db.flush()
    _event(db, "conversion.drafted", row.created_by_ref, row, engine=row.engine, items=len(made))


def _clean(kind: str, content: dict[str, Any]) -> dict[str, Any]:
    found = w.Content.model_validate(content)
    w.check(kind, found)
    return found.model_dump(mode="json")


# ---------------------------------------------------------------------------- looking


def _listed(row: Conversion, counts: tuple[int, int]) -> dict[str, Any]:
    known = {"items": counts[0], "undecided": counts[1]}
    return fields(w.ConversionListed, row) | known


def listing(db: TenantSession) -> list[w.ConversionListed]:
    counts = store.counts(db)
    return [
        w.ConversionListed.model_validate(_listed(r, counts.get(r.id, (0, 0))))
        for r in store.conversions(db)
    ]


def shown(db: TenantSession, conversion_id: uuid.UUID) -> w.ConversionOut:
    row = _get(db, conversion_id)
    found = store.items(db, row.id)
    names = people.names(db, {x.decided_by_ref for x in found if x.decided_by_ref})
    entries = [
        w.ItemOut.model_validate(
            {**fields(w.ItemOut, x), "decided_by": names.get(x.decided_by_ref or "")}
        )
        for x in found
    ]
    counts = len(found), sum(x.state == "proposed" for x in found)
    return w.ConversionOut.model_validate(
        {
            **fields(w.ConversionOut, row),
            **_listed(row, counts),
            "language": sources.get(db, row.source_id).language,
            "entries": entries,
        }
    )


# ---------------------------------------------------------------------------- deciding


def _item(db: TenantSession, item_id: uuid.UUID, row_version: int) -> ConversionItem:
    found = rows.one(db, ConversionItem, item_id)
    if found is None:
        raise NotFound("Item not found")
    _open(db, found.conversion_id)
    row = rows.one(db, ConversionItem, item_id, lock=True)
    if row is None:
        raise NotFound("Item not found")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return row


def _pages(db: TenantSession, conversion: Conversion) -> dict[int, str]:
    return {p.number: p.text for p in sources.texts(db, conversion.source_id)}


def _passage(pages: dict[int, str], cite: CitationIn) -> str:
    excerpt = pages.get(cite.page, "")[cite.start : cite.end]
    if not excerpt.strip():
        raise Invalid("The passage is not in the document", code="invalid_citation")
    return excerpt


def _cite(row: ConversionItem, pages: dict[int, str], cite: CitationIn) -> None:
    row.excerpt = _passage(pages, cite)
    row.page, row.span_start, row.span_end = cite.page, cite.start, cite.end


def _check_lines(pages: dict[int, str], content: w.Content) -> None:
    for line in content.lines:
        if line.cite:
            _passage(pages, line.cite)


def add(db: TenantSession, who: Principal, conversion_id: uuid.UUID, body: w.ItemNew) -> uuid.UUID:
    conversion = _open(db, conversion_id)
    found = store.items(db, conversion.id)
    if len(found) >= MAX_ITEMS:
        raise Conflict("There are too many items", code="too_many")
    module = next((x for x in found if x.id == body.module_id), None)
    if body.module_id and (module is None or module.kind != "module" or body.kind == "module"):
        raise NotFound("Module not found")
    pages = _pages(db, conversion)
    _check_lines(pages, body.content)
    family = [x.position for x in found if module and x.module_id == module.id]
    row = ConversionItem(
        id=uuid.uuid4(), tenant_id=db.tenant_id, conversion_id=conversion.id,
        module_id=module.id if module else None, kind=body.kind,
        position=(
            max([module.position, *family]) + 1
            if module
            else max((x.position for x in found), default=0) + 100
        ),
        content=body.content.model_dump(mode="json"), origin="written", state="proposed",
    )  # fmt: skip
    if body.cite:
        _cite(row, pages, body.cite)
    db.add(row)
    return row.id


def edit(db: TenantSession, who: Principal, item_id: uuid.UUID, body: w.ItemChange) -> None:
    """An edit is a new proposal: somebody has to accept these words."""
    row = _item(db, item_id, body.row_version)
    try:
        w.check(row.kind, body.content)
    except ValueError as exc:
        raise Invalid(str(exc), code="incomplete_item") from None
    pages = _pages(db, _get(db, row.conversion_id))
    _check_lines(pages, body.content)
    row.content = body.content.model_dump(mode="json")
    if row.origin == "drafted":
        row.origin = "edited"
    if body.cite:
        _cite(row, pages, body.cite)
    row.state, row.decided_by_ref = "proposed", None


def decide(db: TenantSession, who: Principal, item_id: uuid.UUID, body: w.ItemState) -> None:
    row = _item(db, item_id, body.row_version)
    if body.state == "accepted":
        _accept(row, who)
    else:
        row.state = body.state
        row.decided_by_ref = who.actor_ref if body.state == "rejected" else None


def _accept(row: ConversionItem, who: Principal) -> None:
    if not row.excerpt:
        raise Invalid("Point at the passage in the document first", code="uncited")
    row.state, row.decided_by_ref = "accepted", who.actor_ref


def accept_module(
    db: TenantSession, who: Principal, conversion_id: uuid.UUID, module_id: uuid.UUID
) -> int:
    """Everything in one module that nobody has decided on. What has no source stays open."""
    row = _open(db, conversion_id)
    open_ = [
        x
        for x in store.items(db, row.id)
        if module_id in (x.id, x.module_id) and x.state == "proposed" and x.excerpt
    ]
    for x in open_:
        _accept(x, who)
    return len(open_)


# ---------------------------------------------------------------------------- export


def export(
    db: TenantSession, who: Principal, conversion_id: uuid.UUID, body: w.Export
) -> list[w.Exported]:
    """Makes ordinary drafts. They go through the same review as everything else."""
    if (Cap.COURSE_MANAGE if body.kind == "course" else Cap.DRAFT_EDIT) not in who.caps:
        raise Forbidden("You may not write this kind of draft")
    row = _open(db, conversion_id)
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    found = store.items(db, row.id)
    if any(x.state == "proposed" for x in found):
        raise Conflict("Accept or reject every item first", code="undecided")
    kept = [x for x in found if x.state == "accepted"]
    if any(not x.excerpt for x in kept):
        raise Invalid("Some items have no source", code="uncited")
    parts = _parts(kept)
    if not parts:
        raise Conflict("Accept at least one scene", code="nothing_accepted")
    try:
        if body.kind == "course":
            made = [_course(db, who, row, body, kept, parts)]
        else:
            made = [_guide(db, who, row, body.risk, title, scenes) for title, scenes, _ in parts]
    except ValidationError:
        raise Invalid("Some items are too long for this export", code="too_long") from None
    row.status, row.exported_at = "exported", utcnow()
    row.exported = [x.model_dump(mode="json") for x in made]
    _event(db, "conversion.exported", who.actor_ref, row, kind=body.kind, drafts=len(made))
    return made


type Part = tuple[str, list[w.Content], list[w.Content]]


def _content(x: ConversionItem) -> w.Content:
    """Every line gets a passage: its own, or the one of the whole item."""
    out = w.Content.model_validate(x.content)
    if x.page and x.span_start is not None and x.span_end is not None:
        cite = CitationIn(page=x.page, start=x.span_start, end=x.span_end)
        for line in out.lines:
            line.cite = line.cite or cite
    return out


def _parts(kept: Sequence[ConversionItem]) -> list[Part]:
    """Title, scenes and questions of every module. A rejected module keeps its accepted parts."""
    titles = {x.id: _content(x).text or "" for x in kept if x.kind == "module"}
    order: dict[uuid.UUID | None, tuple[list[w.Content], list[w.Content]]] = {}
    for x in kept:
        if x.kind in ("scene", "question"):
            here = order.setdefault(x.module_id, ([], []))
            here[x.kind == "question"].append(_content(x))
    out: list[Part] = []
    for module, (scenes, asked) in order.items():
        if scenes:
            title = titles.get(module) if module else None
            out.append(((title or scenes[0].text or "")[:200], scenes, asked))
        elif out:
            out[-1][2].extend(asked)
    return out


def _course(
    db: TenantSession, who: Principal, row: Conversion, body: w.Export,
    kept: Sequence[ConversionItem], parts: list[Part],
) -> w.Exported:  # fmt: skip
    assert body.code and body.title
    language = sources.get(db, row.source_id).language
    course = courses.create(
        db, who, code=body.code, title=body.title, language=language, track="general"
    )
    steps: list[StepIn] = []
    for title, scenes, asked in parts:
        blocks = [b for x in scenes for b in _lesson(x)]
        steps.append(
            StepIn(
                title=title,
                minutes=max(1, len(scenes)),
                body=LessonBody(kind="lesson", blocks=blocks),
            )
        )
        if asked:
            bank = questions.save_bank(
                db, who, None,
                BankIn(
                    title=f"{body.code}: {title}"[:200], language=language,
                    questions=[x.question for x in asked if x.question],
                ),
            )  # fmt: skip
            steps.append(StepIn(title=title, body=QuizBody(kind="quiz"), bank_id=bank.id))
    goals = "\n".join(f"- {_content(x).text}" for x in kept if x.kind == "objective")
    draft = courses.open_draft(db, course.id)
    doc = VersionIn(
        title=body.title, description=goals[:2000], language=language, steps=steps,
        row_version=draft.row_version,
    )  # fmt: skip
    courses.save(db, who, draft.id, doc)
    return w.Exported(kind="course", id=course.id, title=body.title)


def _lesson(scene: w.Content) -> list[LessonBlock]:
    out = [LessonBlock(type="heading", text=scene.text or "")]
    for line in scene.lines:
        if line.type == "step":
            if out[-1].type == "list":
                out[-1].items.append(line.text)
            else:
                out.append(LessonBlock(type="list", items=[line.text]))
        elif line.type in HAZARD_TYPES:
            out.append(LessonBlock(type="warning", text=line.text))
        else:
            out.append(LessonBlock(type="note", text=line.text))
    return out


def _guide(
    db: TenantSession, who: Principal, row: Conversion, risk: str, title: str,
    scenes: list[w.Content],
) -> w.Exported:  # fmt: skip
    version = guides.create(db, who, source_id=row.source_id, title=title, risk=risk)
    blocks = [
        guides.BlockEdit(
            None, x.type, x.text, guides.Citation(x.cite.page, x.cite.start, x.cite.end)
        )
        for scene in scenes
        for x in scene.lines
        if x.cite
    ]
    guides.save(db, who, version.id, row_version=version.row_version, fields={}, blocks=blocks)
    return w.Exported(kind="guide", id=version.guide_id, title=title)
