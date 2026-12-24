"""Business figures that the client measures. One number for each month."""

from __future__ import annotations

import csv
import io
import math
import uuid
from datetime import date

from app.core import audit
from app.core.cells import uncell
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.models import Kpi
from app.repositories import impact as store
from app.schemas import impact as s
from app.schemas.learn import RowProblem
from app.services import limits
from app.services.impact import periods
from app.services.learn import courses

MAX_ROWS = 5000


def listing(db: TenantSession) -> list[s.KpiOut]:
    rows = store.kpis(db)
    values = store.kpi_values(db, [k.id for k in rows], date.min, date.max)
    return [
        s.KpiOut(
            id=k.id, code=k.code, name=k.name, unit=k.unit, better=k.better,
            course_id=k.course_id, row_version=k.row_version,
            values=[s.KpiPoint(month=v.month, value=v.value) for v in values.get(k.id, [])][-24:],
        )
        for k in rows
    ]  # fmt: skip


def save(
    db: TenantSession, actor: Principal, body: s.KpiIn | s.KpiChange, kpi_id: uuid.UUID | None
) -> uuid.UUID:
    if body.course_id:
        courses.get(db, body.course_id)
    if isinstance(body, s.KpiIn):
        if any(k.code == body.code for k in store.kpis(db)):
            raise Conflict("This code is taken", code="code_taken")
        row = Kpi(id=uuid.uuid4(), tenant_id=db.tenant_id, code=body.code)
        db.add(row)
    else:
        found = store.one(db, Kpi, kpi_id, lock=True) if kpi_id else None
        if found is None:
            raise NotFound("Figure not found")
        row = found
        if row.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    row.name, row.unit, row.better, row.course_id = (
        body.name,
        body.unit,
        body.better,
        body.course_id,
    )
    db.flush()
    audit.record(
        db, "kpi.changed", entity_type="kpi", entity_id=str(row.id), actor_ref=actor.actor_ref
    )
    return row.id


def _month(text: str) -> date | None:
    try:
        return date.fromisoformat(text if len(text) == 10 else f"{text}-01").replace(day=1)
    except ValueError:
        return None


def _number(text: str) -> float | None:
    """Digits, a sign and one decimal point. 1,234 could mean two things, so it is refused."""
    try:
        value = float(text) if set(text) <= set("0123456789.-") else math.nan
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def import_csv(db: TenantSession, actor: Principal, text: str, *, dry_run: bool) -> s.KpiImported:
    """Columns code, month and value. All rows or none."""
    limits.hit(limits.IMPORTS, str(actor.user_id))
    text = text.removeprefix("\ufeff")
    first = text.split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text), delimiter=";" if ";" in first else ",")
    try:
        header = [h.strip().lower() for h in next(reader)]
        if not {"code", "month", "value"} <= set(header):
            raise Invalid(
                "The first row must name the columns code, month and value", code="bad_header"
            )
        lines = [(reader.line_num, r) for r in reader if any(c.strip() for c in r)]
    except (StopIteration, csv.Error):
        raise Invalid("The file cannot be read", code="unreadable_file") from None
    if len(lines) > MAX_ROWS:
        raise Invalid(f"The limit is {MAX_ROWS} rows", code="too_many_rows")
    at = [header.index(n) for n in ("code", "month", "value")]
    known = {k.code: k.id for k in store.kpis(db)}
    this_month = periods.today(db)[0].replace(day=1)
    problems, good = [], {}
    for number, cells in lines:
        code, month, value = (uncell(cells[i].strip()) if i < len(cells) else "" for i in at)
        day, amount = _month(month), _number(value)
        wrong = None
        if code.upper() not in known:
            wrong = ("unknown_code", code)
        elif day is None:
            wrong = ("bad_month", month)
        elif day > this_month:
            wrong = ("in_the_future", month)
        elif amount is None:
            wrong = ("bad_number", value)
        elif (code.upper(), day) in good:
            wrong = ("duplicate", f"{code} {month}")
        if wrong or day is None or amount is None:
            name, what = wrong or ("bad_number", value)
            problems.append(RowProblem(row=number, code=name, value=what[:120]))
        else:
            good[code.upper(), day] = amount
    out = s.KpiImported(rows=len(lines), changed=0, applied=False, problems=problems)
    if problems and not dry_run:
        return out
    nested = db.begin_nested()
    out.changed = sum(
        store.set_value(db, known[code], day, amount) for (code, day), amount in good.items()
    )
    if dry_run:
        nested.rollback()
        return out
    nested.commit()
    out.applied = True
    audit.record(
        db, "kpi.imported", entity_type="import", entity_id=str(uuid.uuid4()),
        actor_ref=actor.actor_ref, rows=out.rows,
    )  # fmt: skip
    return out
