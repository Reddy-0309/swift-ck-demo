"""Word and PowerPoint files, read as plain XML. Macros and links are never opened."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from app.parsing import ParseError

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MAX_FILES, MAX_BYTES, MAX_RATIO = 10_000, 512 * 1024 * 1024, 100
MAX_PART = 64 * 1024 * 1024


class Package:
    """A zip that is checked before anything is read, and counted while it is read."""

    def __init__(self, data: bytes) -> None:
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise ParseError("damaged_file") from None
        names: set[str] = set()
        total = 0
        for item in self.zip.infolist():
            name = item.filename
            if name.startswith("/") or "\\" in name or ".." in name.split("/"):
                raise ParseError("unsafe_archive")
            if name.casefold() in names or item.flag_bits & 0x1:
                raise ParseError("unsafe_archive")
            names.add(name.casefold())
            total += item.file_size
        if len(names) > MAX_FILES or total > MAX_BYTES or total > MAX_RATIO * max(len(data), 10**5):
            raise ParseError("unsafe_archive")
        self.names = names
        self.read_bytes = 0

    @property
    def has_macros(self) -> bool:
        return any(n.endswith("vbaproject.bin") for n in self.names)

    def xml(self, name: str) -> Element | None:
        try:
            handle = self.zip.open(name)
        except KeyError:
            return None
        with handle:
            data = handle.read(MAX_PART + 1)  # the size in the header is only a claim
        self.read_bytes += len(data)
        if len(data) > MAX_PART or self.read_bytes > MAX_BYTES:
            raise ParseError("unsafe_archive")
        try:
            root: Element = fromstring(data, forbid_dtd=True)
        except DefusedXmlException:
            raise ParseError("unsafe_xml") from None
        except Exception:
            raise ParseError("damaged_file") from None
        return root


def _on(element: Element | None) -> bool:
    return element is not None and element.get(f"{W}val", "true") not in ("0", "false", "none")


def _numbering(package: Package) -> dict[str, str]:
    """List id to its marker. Word keeps the numbers outside the text."""
    root = package.xml("word/numbering.xml")
    if root is None:
        return {}
    styles = {}
    for abstract in root.iter(f"{W}abstractNum"):
        first = abstract.find(f"{W}lvl/{W}numFmt")
        kind = first.get(f"{W}val") if first is not None else "decimal"
        styles[abstract.get(f"{W}abstractNumId")] = "-" if kind == "bullet" else "1."
    out = {}
    for num in root.iter(f"{W}num"):
        ref = num.find(f"{W}abstractNumId")
        if ref is not None:
            out[num.get(f"{W}numId", "")] = styles.get(ref.get(f"{W}val"), "1.")
    return out


def _heading_styles(package: Package) -> set[str]:
    root = package.xml("word/styles.xml")
    found = {"Title"} | {f"Heading{i}" for i in range(1, 7)}
    for style in root.iter(f"{W}style") if root is not None else ():
        name = style.find(f"{W}name")
        if name is not None and re.match(r"(heading \d|title$)", name.get(f"{W}val", ""), re.I):
            found.add(style.get(f"{W}styleId", ""))
    return found


def read_docx(data: bytes) -> tuple[list[list[str]], list[dict[str, object]]]:
    """Pages of lines. Word stores page breaks only where someone, or Word itself, put them."""
    package = Package(data)
    body = package.xml("word/document.xml")
    if body is None:
        raise ParseError("damaged_file")
    lists, headings = _numbering(package), _heading_styles(package)
    pages: list[list[str]] = [[]]
    findings: list[dict[str, object]] = []
    counts: dict[str, int] = {}
    if package.has_macros:
        findings.append({"page": 1, "kind": "macros", "excerpt": ""})
    for paragraph in body.iter(f"{W}p"):
        text, hidden = "", ""
        for run in paragraph.iter(f"{W}r"):
            props = run.find(f"{W}rPr")
            unseen = props is not None and _on(props.find(f"{W}vanish"))
            for node in run:
                if node.tag == f"{W}lastRenderedPageBreak" or (
                    node.tag == f"{W}br" and node.get(f"{W}type") == "page"
                ):
                    if text.strip():
                        pages[-1].append(text)
                        text = ""
                    pages.append([])
                elif node.tag == f"{W}t":
                    if unseen:
                        hidden += node.text or ""
                    else:
                        text += node.text or ""
                elif node.tag in (f"{W}tab", f"{W}br"):
                    text += " "
        if hidden.strip():
            findings.append({"page": len(pages), "kind": "hidden_text", "excerpt": hidden[:200]})
        if not text.strip():
            continue
        props = paragraph.find(f"{W}pPr")
        style = props.find(f"{W}pStyle") if props is not None else None
        name = style.get(f"{W}val", "") if style is not None else ""
        number = props.find(f"{W}numPr/{W}numId") if props is not None else None
        if name in headings:
            text = f"# {text.strip()}"
            counts.clear()
        elif number is not None or name.startswith(("ListNumber", "ListBullet")):
            list_id = number.get(f"{W}val", "") if number is not None else name
            marker = lists.get(list_id, "-" if name.startswith("ListBullet") else "1.")
            if marker == "1.":
                counts[list_id] = counts.get(list_id, 0) + 1
                marker = f"{counts[list_id]}."
            text = f"{marker} {text.strip()}"
        pages[-1].append(text)
    return pages, findings


def read_pptx(data: bytes) -> tuple[list[list[str]], list[dict[str, object]]]:
    """One page for each slide, in the order they are shown, with the speaker notes."""
    package = Package(data)
    deck = package.xml("ppt/presentation.xml")
    links = package.xml("ppt/_rels/presentation.xml.rels")
    if deck is None or links is None:
        raise ParseError("damaged_file")
    targets = {x.get("Id"): x.get("Target", "") for x in links}
    pages: list[list[str]] = []
    findings: list[dict[str, object]] = []
    if package.has_macros:
        findings.append({"page": 1, "kind": "macros", "excerpt": ""})
    for entry in deck.iter(f"{P}sldId"):
        target = targets.get(entry.get(f"{R}id"), "").lstrip("/").removeprefix("ppt/")
        slide = package.xml(f"ppt/{target}")
        if slide is None:
            continue
        lines: list[str] = []
        for shape in slide.iter(f"{P}sp"):
            place = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
            is_title = place is not None and place.get("type") in ("title", "ctrTitle")
            number = 0
            for paragraph in shape.iter(f"{A}p"):
                text = "".join(t.text or "" for t in paragraph.iter(f"{A}t")).strip()
                if not text:
                    continue
                if is_title:
                    text = f"# {text}"
                elif paragraph.find(f"{A}pPr/{A}buAutoNum") is not None:
                    number += 1
                    text = f"{number}. {text}"
                lines.append(text)
        for table in slide.iter(f"{A}tbl"):
            for row in table.iter(f"{A}tr"):
                cells = [
                    "".join(t.text or "" for t in c.iter(f"{A}t")).strip()
                    for c in row.iter(f"{A}tc")
                ]
                lines.append(" | ".join(cells))
        pages.append(lines)
        if slide.get("show") == "0":
            findings.append(
                {"page": len(pages), "kind": "hidden_text", "excerpt": " ".join(lines)[:200]}
            )
    return pages, findings
