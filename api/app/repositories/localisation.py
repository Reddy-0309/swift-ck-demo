"""Queries for the localisation hub."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, select

from app.core.db import TenantSession
from app.models import (
    CultureCheck,
    GlossaryTerm,
    StringEntry,
    StringTable,
    StringTranslation,
    TableOutput,
    VoiceItem,
)


def terms(
    db: TenantSession, source_language: str | None = None, language: str | None = None
) -> Sequence[GlossaryTerm]:
    query = select(GlossaryTerm).where(GlossaryTerm.tenant_id == db.tenant_id)
    if source_language:
        query = query.where(GlossaryTerm.source_language == source_language)
    if language:
        query = query.where(GlossaryTerm.language == language)
    return db.scalars(
        query.order_by(GlossaryTerm.language, func.lower(GlossaryTerm.term), GlossaryTerm.id)
    ).all()


def tables(db: TenantSession) -> Sequence[StringTable]:
    return db.scalars(
        select(StringTable)
        .where(StringTable.tenant_id == db.tenant_id)
        .order_by(StringTable.created_at.desc(), StringTable.id)
    ).all()


def entries(db: TenantSession, table_id: uuid.UUID) -> Sequence[StringEntry]:
    return db.scalars(
        select(StringEntry)
        .where(StringEntry.tenant_id == db.tenant_id, StringEntry.table_id == table_id)
        .order_by(StringEntry.position, StringEntry.id)
    ).all()


def entry_counts(db: TenantSession) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(StringEntry.table_id, func.count())
        .where(StringEntry.tenant_id == db.tenant_id)
        .group_by(StringEntry.table_id)
    )
    return {i: n for i, n in rows}


def state_counts(db: TenantSession) -> dict[tuple[uuid.UUID, str], dict[str, int]]:
    rows = db.execute(
        select(
            StringEntry.table_id,
            StringTranslation.language,
            StringTranslation.state,
            func.count(),
        )
        .join(
            StringTranslation,
            (StringTranslation.tenant_id == StringEntry.tenant_id)
            & (StringTranslation.entry_id == StringEntry.id),
        )
        .where(StringEntry.tenant_id == db.tenant_id)
        .group_by(StringEntry.table_id, StringTranslation.language, StringTranslation.state)
    )
    out: dict[tuple[uuid.UUID, str], dict[str, int]] = {}
    for table, language, state, n in rows:
        out.setdefault((table, language), {})[state] = n
    return out


def translations(
    db: TenantSession, table_id: uuid.UUID, language: str | None = None, *, lock: bool = False
) -> Sequence[StringTranslation]:
    query = (
        select(StringTranslation)
        .join(
            StringEntry,
            (StringEntry.tenant_id == StringTranslation.tenant_id)
            & (StringEntry.id == StringTranslation.entry_id),
        )
        .where(StringTranslation.tenant_id == db.tenant_id, StringEntry.table_id == table_id)
        .order_by(StringTranslation.id)
    )
    if language:
        query = query.where(StringTranslation.language == language)
    if lock:
        query = query.with_for_update(of=StringTranslation).execution_options(
            populate_existing=True
        )
    return db.scalars(query).all()


def translation(
    db: TenantSession, entry_id: uuid.UUID, language: str, *, lock: bool = False
) -> StringTranslation | None:
    query = select(StringTranslation).where(
        StringTranslation.tenant_id == db.tenant_id,
        StringTranslation.entry_id == entry_id,
        StringTranslation.language == language,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def drop_entries(db: TenantSession, ids: Iterable[uuid.UUID]) -> None:
    db.execute(
        delete(StringEntry).where(
            StringEntry.tenant_id == db.tenant_id, StringEntry.id.in_(list(ids))
        )
    )


def outputs(db: TenantSession) -> dict[tuple[uuid.UUID, str], TableOutput]:
    found = db.scalars(select(TableOutput).where(TableOutput.tenant_id == db.tenant_id))
    return {(x.table_id, x.language): x for x in found}


def culture(db: TenantSession, table_id: uuid.UUID, language: str) -> dict[str, CultureCheck]:
    found = db.scalars(
        select(CultureCheck).where(
            CultureCheck.tenant_id == db.tenant_id,
            CultureCheck.table_id == table_id,
            CultureCheck.language == language,
        )
    )
    return {x.code: x for x in found}


def voice(
    db: TenantSession, item_id: uuid.UUID | None = None
) -> Sequence[tuple[VoiceItem, StringTranslation, StringEntry, StringTable]]:
    query = (
        select(VoiceItem, StringTranslation, StringEntry, StringTable)
        .join(
            StringTranslation,
            (StringTranslation.tenant_id == VoiceItem.tenant_id)
            & (StringTranslation.id == VoiceItem.translation_id),
        )
        .join(
            StringEntry,
            (StringEntry.tenant_id == VoiceItem.tenant_id)
            & (StringEntry.id == StringTranslation.entry_id),
        )
        .join(
            StringTable,
            (StringTable.tenant_id == VoiceItem.tenant_id)
            & (StringTable.id == StringEntry.table_id),
        )
        .where(VoiceItem.tenant_id == db.tenant_id)
        .order_by(StringTable.title, StringTranslation.language, StringEntry.position)
        .limit(2000)
    )
    if item_id:
        query = query.where(VoiceItem.id == item_id)
    return [(a, b, c, d) for a, b, c, d in db.execute(query)]


def queued(db: TenantSession, ids: Iterable[uuid.UUID]) -> set[tuple[uuid.UUID, str]]:
    """Which wording of which translation has a recording planned or made."""
    rows = db.execute(
        select(VoiceItem.translation_id, VoiceItem.text).where(
            VoiceItem.tenant_id == db.tenant_id, VoiceItem.translation_id.in_(list(ids))
        )
    )
    return {(i, t) for i, t in rows}
