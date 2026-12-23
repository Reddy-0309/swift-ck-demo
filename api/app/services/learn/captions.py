"""Reads WebVTT and SubRip captions strictly, and names the line of every mistake."""

from __future__ import annotations

import re
from typing import Any

from app.schemas.learn import CaptionProblem

MAX_CUES = 10_000
_TIME = r"(?:(\d{1,2}):)?([0-5]\d):([0-5]\d)[.,](\d{3})"
_ARROW = re.compile(rf"^{_TIME}\s+-->\s+{_TIME}(?:\s+.*)?$")
_TAG = re.compile(r"</?[a-zA-Z][^>]{0,200}>|<\d[\d:.]{0,20}>")


def _seconds(h: str | None, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def clock(seconds: float, point: str = ".") -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{point}{ms:03}"


def write(cues: list[dict[str, Any]], kind: str) -> str:
    """WebVTT or SubRip. An empty line would end a cue too early, and markup would be hidden."""
    point = "," if kind == "srt" else "."
    out = [] if kind == "srt" else ["WEBVTT\n"]
    for n, c in enumerate(cues, start=1):
        words = "\n".join(line for line in c["text"].splitlines() if line.strip())
        if kind == "vtt":
            words = words.replace("&", "&amp;").replace("<", "&lt;")
        words = words.replace("-->", "\u2192")
        times = f"{clock(c['start'], point)} --> {clock(c['end'], point)}"
        out.append((f"{n}\n" if kind == "srt" else "") + f"{times}\n{words}\n")
    return "\n".join(out)


def read(text: str, length: float) -> tuple[list[dict[str, Any]], list[CaptionProblem]]:
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cues: list[dict[str, Any]] = []
    problems: list[CaptionProblem] = []
    i, last = 0, 0.0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith(("NOTE", "STYLE", "REGION")) or (i == 0 and line.startswith("WEBVTT")):
            while i < len(lines) and lines[i].strip():
                i += 1
            continue
        if "-->" not in line:
            following = lines[i + 1] if i + 1 < len(lines) else ""
            if line and "-->" not in following:
                problems.append(CaptionProblem(line=i + 1, code="no_time"))
                while i < len(lines) and lines[i].strip():
                    i += 1
            i += 1
            continue
        at, found = i + 1, _ARROW.match(line)
        i += 1
        words = []
        while i < len(lines) and lines[i].strip():
            words.append(_TAG.sub("", lines[i]).strip())
            i += 1
        if found is None:
            problems.append(CaptionProblem(line=at, code="bad_time"))
            continue
        g = found.groups()
        start, end = _seconds(*g[:4]), _seconds(*g[4:])
        if end <= start:
            problems.append(CaptionProblem(line=at, code="ends_before_start"))
        elif start < last:
            problems.append(CaptionProblem(line=at, code="out_of_order"))
        elif start >= length:
            problems.append(CaptionProblem(line=at, code="after_the_end"))
        elif not any(words):
            problems.append(CaptionProblem(line=at, code="no_words"))
        else:
            last = start
            cues.append({"start": start, "end": min(end, length), "text": "\n".join(words)})
    if not cues and not problems:
        problems.append(CaptionProblem(line=1, code="no_captions"))
    if len(cues) > MAX_CUES:
        problems.append(CaptionProblem(line=1, code="too_many"))
    return cues, problems[:100]
