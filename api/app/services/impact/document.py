"""The quarterly report as a tagged PDF (PDF/UA-1) and as a table for spreadsheets.

Both are made from the same schemas as the screen, so the figures cannot differ. Comments are left
out of both: people sometimes write names, and a file travels further than a screen.

Client text reaches Typst as JSON data and is never read as markup, so it cannot run anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from app.core import cells
from app.schemas import impact as s

HERE = Path(__file__).parent
HIDDEN = "hidden"


@dataclass(frozen=True)
class Contents:
    organisation: str
    made_on: date
    first: date
    overview: s.ImpactOverview
    courses: list[s.CourseReport]


def _data(c: Contents) -> dict[str, Any]:
    q = c.overview.quarter
    return {
        "organisation": c.organisation,
        "quarter": f"Quarter {q[-1]}, {q[:4]}",
        "made_on": f"{c.made_on:%d %B %Y}",
        "first": f"{c.first:%d %B %Y}",
        "until": f"{c.overview.until:%d %B %Y}",
        "overview": c.overview.model_dump(mode="json"),
        "courses": [r.model_dump(mode="json") for r in c.courses],
    }


def render(c: Contents, *, format: str = "pdf") -> bytes:
    # Loaded here: only the worker needs it.
    import typst

    options: dict[str, Any] = {"pdf_standards": ["ua-1"]} if format == "pdf" else {"ppi": 80}
    made: bytes | list[bytes] = typst.compile(  # type: ignore[call-overload]
        str(HERE / "report.typ"), root=str(HERE), font_paths=[str(HERE / "fonts")],
        ignore_system_fonts=True, format=format, sys_inputs={"data": json.dumps(_data(c))},
        **options,
    )  # fmt: skip
    return made if isinstance(made, bytes) else made[0]


Row = tuple[str, str, str, str, "float | str"]


def _rows(c: Contents) -> list[Row]:
    out: list[Row] = []

    def add(level: str, course: str, what: str, figure: str, value: float | None) -> None:
        out.append((level, course, what, figure, HIDDEN if value is None else value))

    o = c.overview
    add("guidance", "", "", "answered", o.answered)
    add("guidance", "", "", "without an answer", o.unanswered)
    for n in o.needs:
        add("guidance", "", n.about or "typed question", f"not found ({n.language})", n.times)
    for r in c.courses:
        add("course", r.title, "", "started", r.started)
        add("course", r.title, "", "completed", r.completed)
        for d in r.departments:
            add("course", r.title, d.name or "no department", "completed", d.people)
        for q in r.survey:
            add("reaction", r.title, q.text, "answers", q.answers)
            if q.kind == "rating" and q.answers != 0:
                add("reaction", r.title, q.text, "average from 1 to 5", q.mean)
                for stars, n_ in enumerate(q.spread, 1):
                    add("reaction", r.title, q.text, f"answers with {stars}", n_)
        add("learning", r.title, "before and after", "people", r.gain.people)
        if r.gain.people != 0:
            add("learning", r.title, "before and after", "before, percent", r.gain.before)
            add("learning", r.title, "before and after", "after, percent", r.gain.after)
        for i in r.items:
            what = f"{i.step}, version {i.version}: {i.prompt}"
            add("learning", r.title, what, "answers", i.answers)
            add("learning", r.title, what, "right, percent", i.right)
            if i.separates is not None:
                add("learning", r.title, what, "separates", i.separates)
        for seen in r.observed:
            for x in seen.items:
                what = f"{seen.title}: {x.text}"
                add("behaviour", r.title, what, "people seen before", x.people_before)
                if x.people_before != 0:
                    add("behaviour", r.title, what, "did it before, percent", x.before)
                add("behaviour", r.title, what, "people seen after", x.people_after)
                if x.people_after != 0:
                    add("behaviour", r.title, what, "did it after, percent", x.after)
        if r.transfer.guides:
            for figure, value in (
                ("people", r.transfer.people),
                ("used a guide before", r.transfer.used_before),
                ("used a guide after", r.transfer.used_after),
            ):
                add("behaviour", r.title, "guides used at work", figure, value)
        for k in r.kpis:
            for v in k.values:
                add("results", r.title, f"{k.name} ({k.unit})", f"{v.month:%Y-%m}", v.value)
    return out


def table(c: Contents) -> str:
    quarter, until = c.overview.quarter, c.overview.until.isoformat()
    head = ("quarter", "until", "level", "course", "about", "figure", "value")
    return cells.write([head, *((quarter, until, *r) for r in _rows(c))])
