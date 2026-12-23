"""The localisation hub: strings from start to approval, files for translators, and voice-over."""

from __future__ import annotations

import csv
import re
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import ValidationError

from app.adapters.storage import private_storage
from app.core import audit, cells
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import (
    CultureCheck,
    GlossaryTerm,
    StringEntry,
    StringTable,
    StringTranslation,
    TableOutput,
    VoiceItem,
)
from app.repositories import localisation as store
from app.repositories import ops, rows
from app.schemas import localisation as z
from app.schemas.knowledge import fields
from app.schemas.learn import BankIn, QuestionIn, VersionIn
from app.services import uploads
from app.services.knowledge import media, people, wording
from app.services.learn import captions, courses, questions, videos
from app.services.studio import projects, strings, xliff
from app.services.studio.strings import Found, Known

CULTURE = ("images", "colours", "gestures", "names", "formality", "units_dates", "religion", "law")
MAX_STRINGS, MAX_TEXT = 5000, 10_000
_SPACES = re.compile(r"\s+")


def _stale() -> Conflict:
    return Conflict("Someone else changed this. Reload and try again.", code="stale")


def _event(
    db: TenantSession, action: str, who: Principal, entity: str, entity_id: uuid.UUID, **d: Any
) -> None:
    audit.record(
        db, action, entity_type=entity, entity_id=str(entity_id), actor_ref=who.actor_ref, **d
    )


# ---------------------------------------------------------------------------- glossary


def _term_out(t: GlossaryTerm, names: dict[str, str]) -> z.TermOut:
    return z.TermOut.model_validate(
        {
            **fields(z.TermOut, t),
            "locked_by": names.get(t.locked_by_ref or ""),
            "created_by": names.get(t.created_by_ref),
        }
    )


def terms(
    db: TenantSession, source_language: str | None = None, language: str | None = None
) -> list[z.TermOut]:
    found = store.terms(db, source_language, language)
    refs = {t.created_by_ref for t in found} | {t.locked_by_ref for t in found if t.locked_by_ref}
    names = people.names(db, refs)
    return [_term_out(t, names) for t in found]


def _term(db: TenantSession, term_id: uuid.UUID, row_version: int) -> GlossaryTerm:
    row = rows.one(db, GlossaryTerm, term_id, lock=True)
    if row is None:
        raise NotFound("Term not found")
    if row.row_version != row_version:
        raise _stale()
    return row


def save_term(
    db: TenantSession, who: Principal, term_id: uuid.UUID | None, body: z.TermIn
) -> uuid.UUID:
    people.check_language(body.source_language)
    people.check_language(body.language)
    if body.source_language == body.language:
        raise Invalid("Choose two different languages", code="same_language")
    same = body.term.casefold()
    for t in store.terms(db, body.source_language, body.language):
        if t.term.casefold() == same and t.id != term_id:
            raise Conflict("This term is in the glossary already", code="term_exists")
    if term_id is None:
        row = GlossaryTerm(id=uuid.uuid4(), tenant_id=db.tenant_id, locked=False)
        db.add(row)
    else:
        row = _term(db, term_id, body.row_version)
        if row.locked:
            raise Conflict("Unlock the term first", code="term_locked")
    for name in ("source_language", "language", "term", "translation", "note"):
        setattr(row, name, getattr(body, name))
    row.created_by_ref, row.locked_by_ref = who.actor_ref, None
    return row.id


def lock_term(db: TenantSession, who: Principal, term_id: uuid.UUID, body: z.TermLock) -> None:
    row = _term(db, term_id, body.row_version)
    people.require_language(db, who, row.language)
    if row.locked == body.locked:
        return
    if body.locked and row.created_by_ref == who.actor_ref:
        raise Forbidden("Somebody else must lock your term", code="own_work")
    row.locked, row.locked_by_ref = body.locked, who.actor_ref if body.locked else None
    _event(
        db, "glossary.locked", who, "glossary_term", row.id, locked=body.locked,
        language=row.language,
    )  # fmt: skip


def drop_term(db: TenantSession, term_id: uuid.UUID, row_version: int) -> None:
    row = _term(db, term_id, row_version)
    if row.locked:
        raise Conflict("Unlock the term first", code="term_locked")
    db.delete(row)


def _has(text: str, term: str) -> bool:
    """A whole word in Latin script. Other scripts join endings to the word."""
    text, term = (_SPACES.sub(" ", wording.plain(x)).casefold() for x in (text, term))
    if term.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text))
    return term in text


def problems(
    source: str, target: str, pair: tuple[str, str], known: Iterable[GlossaryTerm]
) -> list[z.Violation]:
    """What stops an approval."""
    if not target.strip():
        return [z.Violation(code="empty", expected=[], found=[])]
    out = [
        z.Violation(code="term_missing", expected=[t.term, t.translation], found=[])
        for t in known
        if t.locked and _has(source, t.term) and not _has(target, t.translation)
    ]
    if gap := wording.compare(source, target, *pair):
        out.append(z.Violation(code="values_changed", expected=gap.missing, found=gap.added))
    return out


# ---------------------------------------------------------------------------- tables


def _table(db: TenantSession, table_id: uuid.UUID, *, lock: bool = False) -> StringTable:
    row = rows.one(db, StringTable, table_id, lock=lock)
    if row is None:
        raise NotFound("String table not found")
    return row


def _in_language(
    db: TenantSession, table_id: uuid.UUID, language: str, *, lock: bool = False
) -> StringTable:
    row = _table(db, table_id, lock=lock)
    if language not in row.languages:
        raise NotFound("The table has no such language")
    return row


def _caption(cues: Sequence[dict[str, Any]]) -> list[Found]:
    return [
        Found(f"cues/{i}", c["text"], captions.clock(c["start"], "."), strings.is_hazard(c["text"]))
        for i, c in enumerate(cues)
    ]


def _from_csv(text: str) -> list[Found]:
    """Key, context, text. A first row that says so is a heading."""
    try:
        table = cells.read(text)
    except csv.Error:
        raise Invalid("The file is not readable as CSV", code="csv_unreadable") from None
    if table and [c.strip().lower() for c in table[0][:3]] == ["key", "context", "text"]:
        table = table[1:]
    if not table or any(len(r) < 3 or not r[0].strip() or len(r[0]) > 200 for r in table):
        raise Invalid("Every row needs a key, a context and a text", code="csv_columns")
    if len({r[0] for r in table}) != len(table):
        raise Invalid("Two rows have the same key", code="duplicate_key")
    return [Found(r[0], r[2], r[1][:300], strings.is_hazard(r[2])) for r in table if r[2].strip()]


def _course_doc(db: TenantSession, course_id: uuid.UUID) -> dict[str, Any]:
    return courses.document(db, courses.newest(db, course_id))


def _read(db: TenantSession, row: StringTable) -> list[Found]:
    if row.kind == "course":
        assert row.course_id
        return strings.find(_course_doc(db, row.course_id))
    assert row.video_id
    return _caption(videos.cues(db, row.video_id, row.source_language))


def create(db: TenantSession, who: Principal, body: z.TableNew) -> uuid.UUID:
    source_language = body.source_language
    if body.kind == "course":
        assert body.course_id
        source_language = courses.newest(db, body.course_id).language
    assert source_language
    for language in (source_language, *body.languages):
        people.check_language(language)
    if source_language in body.languages:
        raise Invalid("Choose another language than the source", code="same_language")
    row = StringTable(
        id=uuid.uuid4(), tenant_id=db.tenant_id, title=body.title, kind=body.kind,
        source_language=source_language, languages=body.languages,
        course_id=body.course_id if body.kind == "course" else None,
        video_id=body.video_id if body.kind == "captions" else None,
        created_by_ref=who.actor_ref,
    )  # fmt: skip
    found = _from_csv(body.csv or "") if body.kind == "manual" else _read(db, row)
    db.add(row)
    db.flush()
    _store(db, row, found)
    _event(
        db, "strings.created", who, "string_table", row.id, kind=row.kind, strings=len(found),
        languages=row.languages,
    )  # fmt: skip
    return row.id


def set_languages(db: TenantSession, table_id: uuid.UUID, body: z.TableLanguages) -> None:
    row = _table(db, table_id, lock=True)
    if row.row_version != body.row_version:
        raise _stale()
    for language in body.languages:
        people.check_language(language)
    if row.source_language in body.languages:
        raise Invalid("Choose another language than the source", code="same_language")
    if set(row.languages) - set(body.languages):
        used = {language for table, language in store.state_counts(db) if table == row.id}
        if used - set(body.languages):
            raise Conflict("There are translations in this language", code="language_in_use")
    row.languages = body.languages


def _store(db: TenantSession, row: StringTable, found: list[Found]) -> z.Refreshed:
    """Changed words make their translations outdated. Moved ones keep them."""
    if not found:
        raise Conflict("There is no text to translate", code="no_strings")
    if len(found) > MAX_STRINGS or any(len(f.text) > MAX_TEXT for f in found):
        raise Conflict("There is too much text for one table", code="too_many")
    old = {x.id: x for x in store.entries(db, row.id)}
    pairs = list(strings.align([Known(x.id, x.key, x.text) for x in old.values()], found))
    kept = {k.id for _, k in pairs if k}
    changed = {k.id for f, k in pairs if k and k.text != f.text}
    store.drop_entries(db, old.keys() - kept)
    for i, (f, known) in enumerate(pairs):
        entry = old[known.id] if known else StringEntry(id=uuid.uuid4(), tenant_id=db.tenant_id)
        entry.table_id, entry.key, entry.position = row.id, f.key, i
        entry.context, entry.text, entry.hazard = f.context, f.text, f.hazard
        if known is None:
            db.add(entry)
    # The rows above change in the session only, so the order with the next query matters.
    db.flush()
    for t in store.translations(db, row.id, lock=True):
        if t.entry_id in changed:
            now = old[t.entry_id].text
            # Somebody took a change back: the approved words are right again.
            t.state = "outdated" if t.source_text != now else _back(t)
    db.flush()
    return z.Refreshed(
        added=sum(k is None for _, k in pairs), changed=len(changed), removed=len(old) - len(kept)
    )


def _back(t: StringTranslation) -> str:
    return "approved" if t.reviewed_by_ref else "in_progress"


def refresh(db: TenantSession, who: Principal, table_id: uuid.UUID) -> z.Refreshed:
    row = _table(db, table_id, lock=True)
    if row.kind == "manual":
        raise Conflict("Upload the new file instead", code="manual_table")
    return _refreshed(db, who, row, _read(db, row))


def replace(db: TenantSession, who: Principal, table_id: uuid.UUID, text: str) -> z.Refreshed:
    row = _table(db, table_id, lock=True)
    if row.kind != "manual":
        raise Conflict("This table is read from its source", code="not_manual")
    return _refreshed(db, who, row, _from_csv(text))


def _refreshed(
    db: TenantSession, who: Principal, row: StringTable, found: list[Found]
) -> z.Refreshed:
    out = _store(db, row, found)
    if out.added or out.changed or out.removed:
        _event(db, "strings.refreshed", who, "string_table", row.id, **out.model_dump())
    return out


def listing(db: TenantSession) -> list[z.TableOut]:
    totals, states, made = store.entry_counts(db), store.state_counts(db), store.outputs(db)
    out = []
    for t in store.tables(db):
        total = totals.get(t.id, 0)
        languages = []
        for language in t.languages:
            n = states.get((t.id, language), {})
            result = made.get((t.id, language))
            languages.append(
                z.Counts(
                    language=language, not_started=total - sum(n.values()),
                    in_progress=n.get("in_progress", 0), in_review=n.get("in_review", 0),
                    approved=n.get("approved", 0), outdated=n.get("outdated", 0),
                    course_id=result.course_id if result else None,
                )
            )  # fmt: skip
        out.append(
            z.TableOut.model_validate(
                {**fields(z.TableOut, t), "strings": total, "languages": languages}
            )
        )
    return out


def _culture(db: TenantSession, row: StringTable, language: str) -> dict[str, CultureCheck]:
    return store.culture(db, row.id, language)


def _complete(
    entries: Sequence[StringEntry],
    done: dict[uuid.UUID, StringTranslation],
    culture: dict[str, CultureCheck],
) -> bool:
    return all(e.id in done and done[e.id].state == "approved" for e in entries) and all(
        c in culture and culture[c].state == "ok" for c in CULTURE
    )


def shown(db: TenantSession, who: Principal, table_id: uuid.UUID, language: str) -> z.LanguageOut:
    row = _in_language(db, table_id, language)
    entries = store.entries(db, row.id)
    done = {t.entry_id: t for t in store.translations(db, row.id, language)}
    known = store.terms(db, row.source_language, language)
    culture = _culture(db, row, language)
    refs = {r for t in done.values() for r in (*t.translator_refs, t.reviewed_by_ref) if r}
    refs |= {c.by_ref for c in culture.values()}
    refs |= {r for t in known for r in (t.created_by_ref, t.locked_by_ref) if r}
    names = people.names(db, refs)
    pair = (row.source_language, language)
    listed = []
    for e in entries:
        t = done.get(e.id)
        listed.append(
            z.StringOut(
                id=e.id, key=e.key, context=e.context, source=e.text, hazard=e.hazard,
                text=t.text if t else "", state=t.state if t else "not_started",
                old_source=t.source_text if t and t.source_text != e.text else None,
                note=t.note if t else "",
                problems=problems(e.text, t.text, pair, known) if t else [],
                translated_by=[names[r] for r in t.translator_refs if r in names] if t else [],
                reviewed_by=names.get(t.reviewed_by_ref or "") if t else None,
                may_approve=t is not None and who.actor_ref not in t.translator_refs,
                row_version=t.row_version if t else 0,
            )
        )  # fmt: skip
    made = store.outputs(db).get((row.id, language))
    return z.LanguageOut.model_validate(
        {
            **fields(z.LanguageOut, row),
            "language": language,
            "strings": listed,
            "terms": [_term_out(t, names) for t in known],
            "culture": [
                z.CultureOut(
                    code=c,
                    state=culture[c].state if c in culture else None,
                    note=culture[c].note if c in culture else "",
                    by=names.get(culture[c].by_ref) if c in culture else None,
                )
                for c in CULTURE
            ],
            "course_id": made.course_id if made else None,
            "complete": _complete(entries, done, culture),
        }
    )


# ---------------------------------------------------------------------------- translating


def _write(
    db: TenantSession, who: Principal, entry: StringEntry, language: str, text: str,
    row: StringTranslation | None,
) -> None:  # fmt: skip
    if row is None:
        row = StringTranslation(
            id=uuid.uuid4(), tenant_id=db.tenant_id, entry_id=entry.id, language=language,
            translator_refs=[],
        )  # fmt: skip
        db.add(row)
    row.text, row.source_text, row.state = text, entry.text, "in_progress"
    row.reviewed_by_ref = row.reviewed_at = None
    if who.actor_ref not in row.translator_refs:
        row.translator_refs = [*row.translator_refs, who.actor_ref]


def save(
    db: TenantSession, who: Principal, entry_id: uuid.UUID, language: str, body: z.StringSave
) -> None:
    entry = rows.one(db, StringEntry, entry_id)
    if entry is None:
        raise NotFound("String not found")
    # The table is locked by a refresh, so a string cannot change while it is translated.
    _in_language(db, entry.table_id, language, lock=True)
    entry = rows.one(db, StringEntry, entry_id, lock=True)
    if entry is None:
        raise NotFound("String not found")
    row = store.translation(db, entry.id, language, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise _stale()
    if row and row.text == body.text and row.source_text == entry.text:
        return
    _write(db, who, entry, language, body.text, row)


def _pick(
    db: TenantSession, table_id: uuid.UUID, language: str, body: z.StringPick, state: str
) -> tuple[StringTable, dict[uuid.UUID, StringEntry], list[StringTranslation]]:
    row = _in_language(db, table_id, language, lock=True)
    entries = {e.id: e for e in store.entries(db, row.id)}
    wanted = set(body.ids) if body.ids is not None else None
    found = [
        t
        for t in store.translations(db, row.id, language, lock=True)
        if t.state == state and (wanted is None or t.entry_id in wanted)
    ]
    return row, entries, found


def submit(
    db: TenantSession, who: Principal, table_id: uuid.UUID, language: str, body: z.StringPick
) -> z.StringsMoved:
    row, _, found = _pick(db, table_id, language, body, "in_progress")
    moved = [t for t in found if t.text.strip()]
    for t in moved:
        t.state, t.note = "in_review", ""
    if moved:
        _event(
            db, "strings.submitted", who, "string_table", row.id, language=language,
            strings=len(moved),
        )  # fmt: skip
    return z.StringsMoved(moved=len(moved), blocked=len(found) - len(moved))


def decide(
    db: TenantSession, who: Principal, table_id: uuid.UUID, language: str, body: z.StringDecision
) -> z.StringsMoved:
    people.require_language(db, who, language)
    row, entries, found = _pick(db, table_id, language, body, "in_review")
    if not found:
        raise Conflict("Nothing here waits for review", code="not_in_review")
    if body.approve and body.ids is not None:
        # Named strings give a clear answer. "All" skips what cannot be approved.
        if any(who.actor_ref in t.translator_refs for t in found):
            raise Forbidden("Somebody else must approve your translation", code="own_work")
    known = store.terms(db, row.source_language, language)
    pair, moved, codes = (row.source_language, language), 0, Counter[str]()
    for t in found:
        if not body.approve:
            t.state, t.note = "in_progress", body.note
        elif who.actor_ref in t.translator_refs:
            codes["own_work"] += 1
            continue
        elif wrong := problems(entries[t.entry_id].text, t.text, pair, known):
            codes[wrong[0].code] += 1
            continue
        else:
            t.state, t.note = "approved", ""
            t.reviewed_by_ref, t.reviewed_at = who.actor_ref, utcnow()
        moved += 1
    if codes and not moved:
        code = codes.most_common(1)[0][0]
        if code == "own_work":
            raise Forbidden("Somebody else must approve your translation", code="own_work")
        raise Invalid("The text breaks the glossary or changes a value", code=code)
    _event(
        db, "strings.approved" if body.approve else "strings.returned", who, "string_table",
        row.id, language=language, strings=moved,
    )  # fmt: skip
    return z.StringsMoved(moved=moved, blocked=len(found) - moved)


def check_culture(
    db: TenantSession, who: Principal, table_id: uuid.UUID, language: str, code: str,
    body: z.CultureIn,
) -> None:  # fmt: skip
    row = _in_language(db, table_id, language, lock=True)
    people.require_language(db, who, language)
    found = _culture(db, row, language).get(code)
    if found is None:
        found = CultureCheck(tenant_id=db.tenant_id, table_id=row.id, language=language, code=code)
        db.add(found)
    found.state, found.note, found.by_ref, found.at = (
        body.state, body.note, who.actor_ref, utcnow(),
    )  # fmt: skip


# ---------------------------------------------------------------------------- files


def export(db: TenantSession, table_id: uuid.UUID, language: str, kind: str) -> z.FileOut:
    row = _in_language(db, table_id, language)
    entries = store.entries(db, row.id)
    done = {t.entry_id: t for t in store.translations(db, row.id, language)}
    name = re.sub(r"[^A-Za-z0-9]+", "-", row.title).strip("-") or "strings"
    if kind in ("vtt", "srt"):
        if row.kind != "captions":
            raise Conflict("Only captions become subtitles", code="not_captions")
        text = captions.write(_cues(db, row, entries, done), kind)
        return z.FileOut(filename=f"{name}.{language}.{kind}", text=text)
    units = [
        xliff.Unit(
            e.key, e.text, t.text if t else "", e.context, t.state if t else "not_started",
            t.note if t else "",
        )
        for e in entries
        for t in [done.get(e.id)]
    ]  # fmt: skip
    if kind == "xliff":
        text = xliff.write(row.title, row.source_language, language, units)
        return z.FileOut(filename=f"{name}.{language}.xlf", text=text)
    head = ("key", "context", "source", "target", "state")
    table = [head, *((u.key, u.context, u.source, u.target, u.state) for u in units)]
    return z.FileOut(filename=f"{name}.{language}.csv", text=cells.write(table))


def _units(body: z.FileIn, row: StringTable, language: str) -> list[xliff.Unit]:
    if body.format == "xliff":
        try:
            file = xliff.read(body.text)
        except xliff.XliffError as exc:
            raise Invalid("The file is not a readable XLIFF 1.2 file", code=str(exc)) from None
        if (file.source_language, file.language) != (row.source_language, language):
            raise Invalid("The file is for other languages", code="wrong_language")
        return file.units
    try:
        table = cells.read(body.text)
    except csv.Error:
        raise Invalid("The file is not readable as CSV", code="csv_unreadable") from None
    head = [c.strip().lower() for c in table[0]] if table else []
    if not {"key", "source", "target"} <= set(head) or any(len(r) != len(head) for r in table):
        raise Invalid("The file needs the columns key, source and target", code="csv_columns")
    at = [head.index(c) for c in ("key", "source", "target")]
    return [xliff.Unit(*(r[i] for i in at)) for r in table[1:]]


def load(
    db: TenantSession, who: Principal, table_id: uuid.UUID, language: str, body: z.FileIn
) -> z.Imported:
    """A file brings words, never an approval. What it did not change keeps its state."""
    row = _in_language(db, table_id, language, lock=True)
    entries = {e.key: e for e in store.entries(db, row.id)}
    done = {t.entry_id: t for t in store.translations(db, row.id, language, lock=True)}
    units = _units(body, row, language)
    if len({u.key for u in units}) != len(units):
        raise Invalid("Two strings have the same key", code="duplicate_key")
    if any(len(u.target) > MAX_TEXT for u in units):
        raise Invalid("A text is too long", code="too_long")
    n = Counter[str]()
    for u in units:
        entry = entries.get(u.key)
        old = done.get(entry.id) if entry else None
        if entry is None:
            n["unknown"] += 1
        elif _comparable(entry.text) != _comparable(u.source):
            n["outdated"] += 1
        elif not u.target.strip():
            n["empty"] += 1
        elif old and _comparable(old.text) == _comparable(u.target):
            n["same"] += 1
        else:
            _write(db, who, entry, language, u.target, old)
            n["changed"] += 1
    out = z.Imported(**{k: n[k] for k in z.Imported.model_fields})
    _event(
        db, "strings.imported", who, "string_table", row.id, language=language,
        format=body.format, strings=out.changed,
    )  # fmt: skip
    return out


def _comparable(text: str) -> str:
    """What a file can carry. Some tools rewrite line ends, which is not a change of wording."""
    return xliff.UNSAFE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


# ---------------------------------------------------------------------------- results


def _cues(
    db: TenantSession, row: StringTable, entries: Sequence[StringEntry],
    done: dict[uuid.UUID, StringTranslation],
) -> list[dict[str, Any]]:  # fmt: skip
    assert row.video_id
    texts = {e.key: done[e.id].text for e in entries if e.id in done}
    return [
        {**c, "text": texts[f"cues/{i}"]}
        for i, c in enumerate(videos.cues(db, row.video_id, row.source_language))
        if texts.get(f"cues/{i}", "").strip()
    ]


def apply(db: TenantSession, who: Principal, table_id: uuid.UUID, language: str) -> z.Applied:
    """Approved words become subtitles, or the draft of a course in this language."""
    row = _in_language(db, table_id, language, lock=True)
    if row.kind == "manual":
        raise Conflict("Download the file instead", code="manual_table")
    _refreshed(db, who, row, _read(db, row))
    entries = store.entries(db, row.id)
    done = {t.entry_id: t for t in store.translations(db, row.id, language)}
    if any(e.id not in done or done[e.id].state != "approved" for e in entries):
        # Kept, so that the screen shows what is outdated. A refusal would roll it back.
        return z.Applied(done=False, course_id=None)
    if not _complete(entries, done, _culture(db, row, language)):
        raise Conflict("The cultural check is not complete", code="culture_open")
    if row.kind == "captions":
        assert row.video_id
        videos.store_captions(
            db, who, row.video_id, language=language, cues=_cues(db, row, entries, done)
        )
        course = None
    else:
        try:
            course = _course(db, who, row, language, {e.key: done[e.id].text for e in entries})
        except ValidationError:
            raise Invalid("A translation is too long for its place", code="too_long") from None
    _event(
        db, "strings.applied", who, "string_table", row.id, language=language,
        course_id=str(course) if course else None,
    )  # fmt: skip
    return z.Applied(done=True, course_id=course)


def _course(
    db: TenantSession, who: Principal, row: StringTable, language: str, texts: dict[str, str]
) -> uuid.UUID:
    assert row.course_id
    doc = strings.put(_course_doc(db, row.course_id), texts)
    made = store.outputs(db).get((row.id, language))
    if made is None:
        origin = courses.get(db, row.course_id)
        code = f"{origin.code}-{language.upper()}"
        course = courses.create(
            db, who, code=code, title=doc["title"], language=language, track=origin.track
        )
        made = TableOutput(
            tenant_id=db.tenant_id, table_id=row.id, language=language, course_id=course.id,
            step_keys={}, bank_ids={}, applied_at=utcnow(),
        )  # fmt: skip
        db.add(made)
        projects.add_language(db, who, row.course_id, course.id, doc["title"])
    draft = courses.draft_to_edit(db, who, made.course_id)
    steps, banks = [], dict(made.bank_ids)
    for x in doc["steps"]:
        asked, bank_id = x.pop("questions", None), x["bank_id"]
        if asked is not None and bank_id:
            banks[bank_id] = bank_id = _bank(
                db, who, banks.get(bank_id), x["title"], language, asked
            )
        steps.append({**x, "bank_id": bank_id, "key": made.step_keys.get(x["key"])})
    saved = courses.save(
        db, who, draft.id,
        VersionIn.model_validate(
            {
                "title": doc["title"], "description": doc["description"], "language": language,
                "ordered": doc["ordered"], "steps": steps, "row_version": draft.row_version,
            }
        ),
    )  # fmt: skip
    keys = [str(k) for k in courses.step_keys(db, saved.id)]
    made.step_keys = {x["key"]: k for x, k in zip(doc["steps"], keys, strict=True)}
    made.bank_ids, made.applied_at = banks, utcnow()
    db.flush()
    return made.course_id


def _bank(
    db: TenantSession, who: Principal, known: str | None, title: str, language: str,
    asked: list[dict[str, Any]],
) -> str:  # fmt: skip
    old = questions.get_bank(db, uuid.UUID(known)) if known else None
    body = BankIn(
        title=title, language=language, row_version=old.row_version if old else 0,
        questions=[QuestionIn.model_validate(q) for q in asked],
    )  # fmt: skip
    return str(questions.save_bank(db, who, old.id if old else None, body).id)


# ---------------------------------------------------------------------------- voice-over


def listen_for(text: str, language: str, hazard: bool) -> list[z.Listen]:
    """The listener confirms each of these by ear: the words, codes, values and the warning."""
    out = [z.Listen(kind="words", text=text)]
    for value in wording.protected(text, language):
        out.append(z.Listen(kind="value" if value[0].isdigit() or value[0] == "-" else "code",
                            text=value))  # fmt: skip
    if hazard:
        out.append(z.Listen(kind="hazard", text=text))
    return out


def _token(x: z.Listen) -> str:
    return x.kind if x.kind in ("words", "hazard") else f"{x.kind}:{x.text}"


def queue_voice(
    db: TenantSession, who: Principal, table_id: uuid.UUID, language: str, body: z.StringPick
) -> z.StringsMoved:
    """Only approved words are recorded."""
    row, _, found = _pick(db, table_id, language, body, "approved")
    planned = store.queued(db, [t.id for t in found])
    new = [t for t in found if (t.id, t.text) not in planned]
    db.add_all(
        VoiceItem(
            id=uuid.uuid4(), tenant_id=db.tenant_id, translation_id=t.id, text=t.text,
            state="queued", heard=[], voice="", note="", synthetic=False,
        )
        for t in new
    )  # fmt: skip
    if new:
        _event(db, "voice.queued", who, "string_table", row.id, language=language, strings=len(new))
    return z.StringsMoved(moved=len(new), blocked=len(found) - len(new))


def voice(db: TenantSession, who: Principal) -> list[z.VoiceOut]:
    found = store.voice(db)
    refs = {r for v, *_ in found for r in (v.recorded_by_ref, v.checked_by_ref) if r}
    names = people.names(db, refs)
    storage = private_storage()
    out = []
    for v, t, e, table in found:
        upload = ops.upload(db, v.upload_id) if v.upload_id else None
        out.append(
            z.VoiceOut.model_validate(
                {
                    **fields(z.VoiceOut, v),
                    "table_id": table.id,
                    "table": table.title,
                    "language": t.language,
                    "source": e.text,
                    "outdated": t.state != "approved" or t.text != v.text,
                    "url": storage.presign_view(upload.object_key, upload.media_type)
                    if upload and upload.object_key and upload.media_type
                    else None,
                    "listen_for": listen_for(v.text, t.language, e.hazard),
                    "recorded_by": names.get(v.recorded_by_ref or ""),
                    "checked_by": names.get(v.checked_by_ref or ""),
                    "may_check": v.state == "recorded" and v.recorded_by_ref != who.actor_ref,
                }
            )
        )
    return out


def _voice(
    db: TenantSession, item_id: uuid.UUID, row_version: int
) -> tuple[VoiceItem, StringTranslation, StringEntry]:
    row = rows.one(db, VoiceItem, item_id, lock=True)
    if row is None:
        raise NotFound("Recording not found")
    if row.row_version != row_version:
        raise _stale()
    ((_, t, e, _),) = store.voice(db, row.id)
    if t.state != "approved" or t.text != row.text:
        raise Conflict("The text has changed. Queue it again.", code="voice_outdated")
    return row, t, e


def record(db: TenantSession, who: Principal, item_id: uuid.UUID, body: z.Recording) -> None:
    row, _, _ = _voice(db, item_id, body.row_version)
    if row.state == "checked":
        raise Conflict("This recording was checked already", code="already_decided")
    upload = uploads.get(db, who, body.upload_id)
    if upload.kind != "audio" or upload.status != "ready":
        raise Conflict("The upload is not ready", code="upload_not_ready")
    rights = media.valid_rights(db, body.rights_id)
    if not body.synthetic and rights.kind != "voice_release":
        raise Invalid("Choose the release of the speaker", code="voice_release_required")
    row.rights_id = rights.id
    row.upload_id, row.voice, row.synthetic = upload.id, body.voice, body.synthetic
    row.state, row.heard, row.note = "recorded", [], ""
    row.recorded_by_ref, row.checked_by_ref = who.actor_ref, None


def listen(db: TenantSession, who: Principal, item_id: uuid.UUID, body: z.ListenIn) -> None:
    row, t, e = _voice(db, item_id, body.row_version)
    if row.state != "recorded":
        raise Conflict("There is no recording to check", code="not_recorded")
    if row.recorded_by_ref == who.actor_ref:
        raise Forbidden("Somebody else must listen to this", code="own_work")
    people.require_language(db, who, t.language)
    needed = {_token(x) for x in listen_for(row.text, t.language, e.hazard)}
    if body.ok and (left := needed - set(body.heard)):
        raise Invalid(f"Not confirmed: {', '.join(sorted(left))}"[:300], code="not_all_heard")
    row.state = "checked" if body.ok else "rejected"
    row.heard, row.note = sorted(needed & set(body.heard)), body.note
    row.checked_by_ref = who.actor_ref
    _event(db, "voice.checked", who, "voice_item", row.id, ok=body.ok, language=t.language)
