"""Bring an existing database up to the current models by adding what is missing.

Hosts with no release step (serverless) create tables with ``create_all``, which never changes a
table that already exists. This adds new columns and fixes the few indexes that changed, and
does nothing destructive. Where migrations are run (Docker, CI) they remain the source of truth.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Boolean, Engine, inspect, text
from sqlalchemy.schema import Column

from app.core.db import Base


def _literal(col: Column) -> str | None:
    """A default the database can fill into existing rows for a NOT NULL column."""
    default = getattr(col.default, "arg", None)
    if callable(default):
        try:
            default = default(None)
        except TypeError:
            default = None
    if default is None:
        return None
    if isinstance(col.type, Boolean):
        return "TRUE" if default else "FALSE"
    if isinstance(default, (list, dict)):
        return "'" + json.dumps(default) + "'"
    if isinstance(default, (int, float)):
        return str(default)
    return "'" + str(default).replace("'", "''") + "'"


def sync(engine: Engine) -> list[str]:
    changes: list[str] = []
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                kind = col.type.compile(engine.dialect)
                null = "" if col.nullable else " NOT NULL"
                dflt = ""
                if not col.nullable:
                    lit = _literal(col)
                    if lit is None:
                        null = ""  # nothing sensible to back-fill: leave it nullable
                    else:
                        dflt = f" DEFAULT {lit}"
                conn.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {kind}{dflt}{null}')
                )
                changes.append(f"{table.name}.{col.name}")
        # One certificate per course completion, no longer one per enrolment (renewals add more).
        if insp.has_table("lms_certificates"):
            for ix in insp.get_indexes("lms_certificates"):
                if ix["name"] == "ix_lms_certificates_enrolment_id" and ix.get("unique"):
                    conn.execute(text("DROP INDEX ix_lms_certificates_enrolment_id"))
                    conn.execute(
                        text(
                            "CREATE INDEX ix_lms_certificates_enrolment_id "
                            "ON lms_certificates (enrolment_id)"
                        )
                    )
                    changes.append("lms_certificates index")
        # Indexes declared on columns we have just added.
        insp = inspect(engine)
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have_ix = {i["name"] for i in insp.get_indexes(table.name)}
            for ix in table.indexes:
                if ix.name and ix.name not in have_ix:
                    ix.create(conn, checkfirst=True)
                    changes.append(f"index {ix.name}")
    return changes


def describe(changes: list[Any]) -> str:
    return ", ".join(changes) if changes else "none"
