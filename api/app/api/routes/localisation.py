"""The localisation hub."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import localisation as z
from app.schemas.knowledge import RowVersion
from app.schemas.learn import Made
from app.services.studio import localisation as hub

router = APIRouter(prefix="/api", tags=["localisation"])
VIEW = needs(Cap.LANGUAGE_DRAFT, Cap.LANGUAGE_APPROVE, Cap.MEDIA_PRODUCE)
WRITE = needs(Cap.LANGUAGE_DRAFT)
APPROVE = needs(Cap.LANGUAGE_APPROVE)
#: Makes or changes a course draft.
APPLY = needs(Cap.COURSE_MANAGE)
RECORD = needs(Cap.MEDIA_PRODUCE)
Lang = Annotated[str, Path(min_length=2, max_length=8)]
TABLE = "/string-tables/{table_id}"
IN = TABLE + "/{language}"


@router.get("/glossary", dependencies=VIEW)
def glossary(db: DB) -> list[z.TermOut]:
    return hub.terms(db)


@router.post("/glossary", status_code=201, dependencies=WRITE)
def add_term(body: z.TermIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=hub.save_term(db, who, None, body))


@router.put("/glossary/{term_id}", status_code=204, dependencies=WRITE)
def change_term(term_id: uuid.UUID, body: z.TermIn, who: CurrentUser, db: DB) -> None:
    hub.save_term(db, who, term_id, body)


@router.put("/glossary/{term_id}/lock", status_code=204, dependencies=APPROVE)
def lock_term(term_id: uuid.UUID, body: z.TermLock, who: CurrentUser, db: DB) -> None:
    hub.lock_term(db, who, term_id, body)


@router.delete("/glossary/{term_id}", status_code=204, dependencies=WRITE)
def drop_term(term_id: uuid.UUID, row_version: Annotated[RowVersion, Query()], db: DB) -> None:
    hub.drop_term(db, term_id, row_version)


@router.get("/string-tables", dependencies=VIEW)
def tables(db: DB) -> list[z.TableOut]:
    return hub.listing(db)


@router.post("/string-tables", status_code=201, dependencies=WRITE)
def create(body: z.TableNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=hub.create(db, who, body))


@router.put(TABLE + "/languages", status_code=204, dependencies=WRITE)
def languages(table_id: uuid.UUID, body: z.TableLanguages, db: DB) -> None:
    hub.set_languages(db, table_id, body)


@router.post(TABLE + "/refresh", dependencies=WRITE)
def refresh(table_id: uuid.UUID, who: CurrentUser, db: DB) -> z.Refreshed:
    return hub.refresh(db, who, table_id)


@router.put(TABLE + "/source", dependencies=WRITE)
def replace(table_id: uuid.UUID, body: z.NewSource, who: CurrentUser, db: DB) -> z.Refreshed:
    return hub.replace(db, who, table_id, body.csv)


@router.get(IN, dependencies=VIEW)
def shown(table_id: uuid.UUID, language: Lang, who: CurrentUser, db: DB) -> z.LanguageOut:
    return hub.shown(db, who, table_id, language)


@router.put("/strings/{entry_id}/{language}", status_code=204, dependencies=WRITE)
def save(entry_id: uuid.UUID, language: Lang, body: z.StringSave, who: CurrentUser, db: DB) -> None:
    hub.save(db, who, entry_id, language, body)


@router.post(IN + "/submit", dependencies=WRITE)
def submit(
    table_id: uuid.UUID, language: Lang, body: z.StringPick, who: CurrentUser, db: DB
) -> z.StringsMoved:
    return hub.submit(db, who, table_id, language, body)


@router.post(IN + "/decision", dependencies=APPROVE)
def decide(
    table_id: uuid.UUID, language: Lang, body: z.StringDecision, who: CurrentUser, db: DB
) -> z.StringsMoved:
    return hub.decide(db, who, table_id, language, body)


@router.put(IN + "/culture/{code}", status_code=204, dependencies=APPROVE)
def culture(
    table_id: uuid.UUID, language: Lang, code: z.Culture, body: z.CultureIn, who: CurrentUser,
    db: DB,
) -> None:  # fmt: skip
    hub.check_culture(db, who, table_id, language, code, body)


@router.get(IN + "/file", dependencies=VIEW)
def export(
    table_id: uuid.UUID, language: Lang, db: DB,
    format: Annotated[Literal["xliff", "csv", "vtt", "srt"], Query()] = "xliff",
) -> z.FileOut:  # fmt: skip
    return hub.export(db, table_id, language, format)


@router.post(IN + "/file", dependencies=WRITE)
def load(
    table_id: uuid.UUID, language: Lang, body: z.FileIn, who: CurrentUser, db: DB
) -> z.Imported:
    return hub.load(db, who, table_id, language, body)


@router.post(IN + "/apply", dependencies=APPLY)
def apply(table_id: uuid.UUID, language: Lang, who: CurrentUser, db: DB) -> z.Applied:
    return hub.apply(db, who, table_id, language)


@router.post(IN + "/voice", dependencies=WRITE)
def queue_voice(
    table_id: uuid.UUID, language: Lang, body: z.StringPick, who: CurrentUser, db: DB
) -> z.StringsMoved:
    return hub.queue_voice(db, who, table_id, language, body)


@router.get("/voice-items", dependencies=VIEW)
def voice(who: CurrentUser, db: DB) -> list[z.VoiceOut]:
    return hub.voice(db, who)


@router.put("/voice-items/{item_id}/recording", status_code=204, dependencies=RECORD)
def record(item_id: uuid.UUID, body: z.Recording, who: CurrentUser, db: DB) -> None:
    hub.record(db, who, item_id, body)


@router.put("/voice-items/{item_id}/check", status_code=204, dependencies=APPROVE)
def listen(item_id: uuid.UUID, body: z.ListenIn, who: CurrentUser, db: DB) -> None:
    hub.listen(db, who, item_id, body)
