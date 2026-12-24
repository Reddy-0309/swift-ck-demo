"""Text for spreadsheets. A cell that starts like a formula would run when somebody opens it."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

_RISKY = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")


def cell(text: str) -> str:
    """The apostrophe itself is escaped too, so that ``uncell`` gives back every text exactly."""
    return f"'{text}" if text.startswith((*_RISKY, "'")) or text[:1].isspace() else text


def uncell(text: str) -> str:
    return text[1:] if text.startswith("'") else text


def write(rows: Iterable[Iterable[str | float | None]]) -> str:
    """Numbers stay numbers, so a spreadsheet can add them up. Only text can hide a formula."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerows([cell(c) if isinstance(c, str) else c for c in row] for row in rows)
    return "\ufeff" + out.getvalue()


def read(text: str) -> list[list[str]]:
    """Raises ``csv.Error``."""
    source = io.StringIO(text.removeprefix("\ufeff"), newline="")
    return [[uncell(c) for c in row] for row in csv.reader(source, strict=True) if row]
