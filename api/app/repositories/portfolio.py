"""The portfolio console. Its database user can read the views of ``portfolio`` and nothing else."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from sqlalchemy import Connection, text


def clients(c: Connection, ids: list[str]) -> Sequence[Any]:
    q = "SELECT * FROM portfolio.clients WHERE tenant_id = ANY(:ids) ORDER BY name, tenant_id"
    return c.execute(text(q), {"ids": ids}).all()


def usage(c: Connection, ids: list[str], month: date) -> Sequence[Any]:
    q = (
        "SELECT tenant_id, meter, amount FROM portfolio.usage_months"
        " WHERE month = :month AND tenant_id = ANY(:ids)"
    )
    return c.execute(text(q), {"ids": ids, "month": month}).all()


def included(c: Connection, ids: list[str]) -> Sequence[Any]:
    q = "SELECT tenant_id, meter, included, row_version FROM portfolio.included"
    return c.execute(text(q + " WHERE tenant_id = ANY(:ids)"), {"ids": ids}).all()
