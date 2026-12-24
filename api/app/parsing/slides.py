"""PowerPoint slides made from approved blocks, on a client's template or a plain one."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from app.parsing import ParseError, office

FONTS = {
    "kn": "Noto Sans Kannada",
    "hi": "Noto Sans Devanagari",
    "mr": "Noto Sans Devanagari",
    "ta": "Noto Sans Tamil",
    "te": "Noto Sans Telugu",
    "ml": "Noto Sans Malayalam",
    "bn": "Noto Sans Bengali",
    "ar": "Noto Sans Arabic",
}
HAZARDS = ("warning", "prohibition", "escalation")
STEPS_PER_SLIDE, LETTERS_PER_SLIDE = 5, 420


def _open(data: bytes) -> Any:
    from pptx import Presentation

    package = office.Package(data)
    if package.has_macros:
        raise ParseError("has_macros")
    for name in package.names:
        if name.endswith((".xml", ".rels")):
            package.xml(next(n for n in package.zip.namelist() if n.casefold() == name))
    try:
        return Presentation(io.BytesIO(data))
    except Exception:
        raise ParseError("damaged_file") from None


def _layout(deck: Any) -> Any:
    """The first layout with a title and a body."""
    for layout in deck.slide_layouts:
        kinds = [int(p.placeholder_format.type or 0) for p in layout.placeholders]
        if any(k in (1, 3) for k in kinds) and any(k in (2, 7) for k in kinds):
            return layout
    raise ParseError("template_has_no_text_layout")


def check_template(data: bytes) -> dict[str, Any]:
    deck = _open(data)
    return {"layout": _layout(deck).name}


def _groups(blocks: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    """Each hazard gets its own slide. Other blocks share one, in order."""
    out: list[list[dict[str, str]]] = []
    for block in blocks:
        room = (
            out
            and block["type"] not in HAZARDS
            and out[-1][0]["type"] not in HAZARDS
            and len(out[-1]) < STEPS_PER_SLIDE
            and sum(len(b["text"]) for b in out[-1]) + len(block["text"]) <= LETTERS_PER_SLIDE
        )
        if room:
            out[-1].append(block)
        else:
            out.append([block])
    return out


def _write(paragraph: Any, text: str, language: str, *, bold: bool = False) -> None:
    from lxml import etree

    run = paragraph.add_run()
    run.text = text
    run.font.bold = bold or None
    props = run._r.get_or_add_rPr()
    props.set("lang", {"en": "en-IN", "ar": "ar-AE"}.get(language, f"{language}-IN"))
    if font := FONTS.get(language):
        space = "http://schemas.openxmlformats.org/drawingml/2006/main"
        for tag in ("latin", "ea", "cs"):
            etree.SubElement(props, f"{{{space}}}{tag}", typeface=font)
    if language == "ar":
        paragraph._p.get_or_add_pPr().set("rtl", "1")
        paragraph._p.get_or_add_pPr().set("algn", "r")


def build(
    data: bytes,
    *,
    language: str,
    title: str,
    footer: str,
    labels: dict[str, str],
    blocks: list[dict[str, str]],
) -> dict[str, Any]:
    from pptx import Presentation

    deck = _open(data) if data else Presentation()
    layout = _layout(deck)
    # A template arrives with sample slides. Only its design is wanted.
    ids = deck.slides._sldIdLst
    for entry in list(ids):
        deck.part.drop_rel(entry.rId)
        ids.remove(entry)

    step = 0
    for group in [[], *_groups(blocks)]:
        slide = deck.slides.add_slide(layout)
        body = next(
            p for p in slide.placeholders if int(p.placeholder_format.type or 0) in (2, 7)
        ).text_frame
        heading = slide.shapes.title.text_frame
        kind = group[0]["type"] if group else ""
        hazard = kind in HAZARDS
        _write(heading.paragraphs[0], labels[kind] if hazard else title, language, bold=hazard)
        if not group:
            _write(body.paragraphs[0], footer, "en")
        for i, block in enumerate(group):
            paragraph = body.paragraphs[0] if i == 0 else body.add_paragraph()
            label = "" if hazard else labels.get(block["type"], "")
            if block["type"] == "step":
                step += 1
                label = f"{step}."
            elif label:
                label += ":"
            _write(paragraph, f"{label} {block['text']}".strip(), language)
        slide.notes_slide.notes_text_frame.text = footer
    deck.core_properties.title = title
    deck.core_properties.comments = footer
    deck.save("slides.pptx")
    return {
        "file": "slides.pptx",
        "slides": len(deck.slides),
        "size": Path("slides.pptx").stat().st_size,
    }
