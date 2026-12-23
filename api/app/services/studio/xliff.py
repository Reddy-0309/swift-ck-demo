"""XLIFF 1.2, which every translation tool reads. Plain text in, plain text out."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from xml.sax.saxutils import escape

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

NAMESPACE = "urn:oasis:names:tc:xliff:document:1.2"
#: Characters that XML cannot hold at all.
UNSAFE = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_STATES = {
    "not_started": "new",
    "in_progress": "translated",
    "in_review": "needs-review-translation",
    "approved": "signed-off",
    "outdated": "needs-translation",
}


class XliffError(ValueError):
    pass


@dataclass(frozen=True)
class Unit:
    key: str
    source: str
    target: str
    context: str = ""
    state: str = "in_progress"
    note: str = ""


@dataclass(frozen=True)
class File:
    source_language: str
    language: str
    units: list[Unit]


def _text(value: str) -> str:
    # A reader turns a bare carriage return into a line feed, so it is written as a reference.
    return escape(UNSAFE.sub("", value), {"\r": "&#13;", '"': "&quot;", "\n": "&#10;"})


def write(name: str, source_language: str, language: str, units: Iterable[Unit]) -> str:
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<xliff version="1.2" xmlns="{NAMESPACE}">',
        f'<file original="{_text(name)}" datatype="plaintext"'
        f' source-language="{_text(source_language)}" target-language="{_text(language)}"><body>',
    ]
    for u in units:
        approved = ' approved="yes"' if u.state == "approved" else ""
        out.append(
            f'<trans-unit id="{_text(u.key)}" resname="{_text(u.context)}" xml:space="preserve"'
            f"{approved}><source>{_text(u.source)}</source>"
            f'<target state="{_STATES[u.state]}">{_text(u.target)}</target>'
            + (f"<note>{_text(u.note)}</note>" if u.note else "")
            + "</trans-unit>"
        )
    out.append("</body></file></xliff>")
    return "\n".join(out) + "\n"


def read(text: str) -> File:
    try:
        root = ElementTree.fromstring(text.removeprefix("\ufeff").encode(), forbid_dtd=True)
    except (ElementTree.ParseError, DefusedXmlException, ValueError):
        raise XliffError("unreadable") from None
    space = f"{{{NAMESPACE}}}"
    file = root.find(f"{space}file")
    if root.tag != f"{space}xliff" or file is None or len(root.findall(f"{space}file")) != 1:
        raise XliffError("not_xliff_1_2")
    units = []
    for unit in file.iter(f"{space}trans-unit"):
        source, target = unit.find(f"{space}source"), unit.find(f"{space}target")
        units.append(
            Unit(
                unit.get("id") or "",
                "".join(source.itertext()) if source is not None else "",
                "".join(target.itertext()) if target is not None else "",
            )
        )
    return File(file.get("source-language") or "", file.get("target-language") or "", units)
