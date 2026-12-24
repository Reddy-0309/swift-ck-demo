"""Tesseract. Its confidence is kept, so a person can see which lines need a second look."""

from __future__ import annotations

import csv
import io
import re
import subprocess
from dataclasses import dataclass

from app.parsing import ParseError

#: The launch set (PRD §10). Other languages need typed text.
PACKS = {"en": "eng", "kn": "kan", "hi": "hin", "ta": "tam", "te": "tel"}
LOW = 70
#: The Indic models end many words with a joiner that joins nothing.
_LOOSE_JOINER = re.compile('\u200c(?=$|[\\s.,;:!?)"])')


@dataclass
class Line:
    text: str
    box: tuple[float, float, float, float]  # left, top, width and height as fractions
    confidence: int
    height: float


def recognise(png: bytes, language: str, width: int, height: int) -> list[Line]:
    if language not in PACKS:
        raise ParseError("ocr_language_unsupported")
    # Manuals mix scripts: a Kannada page still says "CV-1000".
    packs = "+".join(dict.fromkeys([PACKS[language], "eng"]))
    try:
        done = subprocess.run(  # noqa: S603
            ["tesseract", "stdin", "stdout", "-l", packs, "--psm", "4", "tsv"],  # noqa: S607
            input=png,
            capture_output=True,
            timeout=300,
            check=True,
        )
    except FileNotFoundError:
        raise ParseError("ocr_not_installed") from None
    except subprocess.TimeoutExpired:
        raise ParseError("took_too_long") from None
    except subprocess.CalledProcessError as exc:
        missing = b"Failed loading language" in exc.stderr or b"Error opening data" in exc.stderr
        raise ParseError("ocr_not_installed" if missing else "ocr_failed") from None

    groups: dict[tuple[str, ...], list[dict[str, str]]] = {}
    table = csv.DictReader(
        io.StringIO(done.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE
    )
    for word in table:
        if word["level"] == "5" and (word["text"] or "").strip():
            key = (word["block_num"], word["par_num"], word["line_num"])
            groups.setdefault(key, []).append(word)
    lines = []
    for words in groups.values():
        left = min(int(w["left"]) for w in words)
        top = min(int(w["top"]) for w in words)
        right = max(int(w["left"]) + int(w["width"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        letters = sum(len(w["text"]) for w in words)
        sure = sum(float(w["conf"]) * len(w["text"]) for w in words) / letters
        lines.append(
            Line(
                _LOOSE_JOINER.sub("", " ".join(w["text"] for w in words)),
                (left / width, top / height, (right - left) / width, (bottom - top) / height),
                round(sure),
                bottom - top,
            )
        )
    return lines
