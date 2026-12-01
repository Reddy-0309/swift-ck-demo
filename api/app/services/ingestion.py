"""Source intake: parse PDF, DOCX, Markdown and plain text into normalised text with
section offsets, so every extracted block can be traced to an exact source span."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any

from app.core.errors import ValidationFailed

SUPPORTED_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".txt": "text/plain",
}

_METADATA_KEYS = {
    "document id": "document_key",
    "document key": "document_key",
    "title": "title",
    "task id": "task_id",
    "task": "task_id",
    "roles": "roles",
    "role": "roles",
    "asset": "asset_ids",
    "assets": "asset_ids",
    "equipment model": "equipment_models",
    "situation": "situation_codes",
    "situations": "situation_codes",
    "workflow state": "workflow_states",
    "language": "language",
    "owner": "owner",
    "escalation route": "escalation_route",
}
_LIST_KEYS = {"roles", "asset_ids", "equipment_models", "situation_codes", "workflow_states"}
_META_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{1,30}):\s*(.+?)\s*$")
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}


@dataclass
class ParsedSource:
    text: str
    sections: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)
    ocr: dict[str, Any] | None = None


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return "\n".join(line.rstrip() for line in text.split("\n"))


def media_type_for(filename: str) -> str:
    ext = PurePath(filename).suffix.lower()
    if ext not in SUPPORTED_TYPES:
        raise ValidationFailed(
            f"Unsupported document type '{ext or filename}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_TYPES))}",
            code="unsupported_document",
        )
    return SUPPORTED_TYPES[ext]


def _pdf_text_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        return [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError, OSError) as exc:
        raise ValidationFailed(f"PDF could not be read: {exc}", code="corrupt_document") from exc


def _ocr_pages(images: list[bytes], language: str) -> tuple[list[str], dict[str, Any]]:
    from app.services import ocr

    result = ocr.get_ocr_engine().recognise(images, ocr.ocr_languages(language))
    if not any(p.strip() for p in result.pages):
        raise ValidationFailed("OCR found no readable text", code="ocr_no_text")
    info = {"engine": result.engine, "languages": result.languages, "pages": len(result.pages)}
    return result.pages, info


def _lines_from_docx(data: bytes) -> list[tuple[str, bool]]:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        doc = Document(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, ValueError, KeyError, OSError) as exc:
        raise ValidationFailed(f"DOCX could not be read: {exc}", code="corrupt_document") from exc
    lines: list[tuple[str, bool]] = []
    for para in doc.paragraphs:
        style = (para.style.name if para.style is not None else "") or ""
        is_heading = style.lower().startswith("heading") or style.lower() == "title"
        text = para.text
        if style.lower().startswith("list number") and text:
            text = f"1. {text}"
        elif style.lower().startswith("list bullet") and text:
            text = f"- {text}"
        lines.append((text, is_heading))
    return lines


def _lines_from_text(data: bytes) -> list[tuple[str, bool]]:
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Text file is not valid UTF-8", code="corrupt_document") from exc
    return [(line, False) for line in decoded.split("\n")]


def parse(filename: str, data: bytes, language: str = "en") -> ParsedSource:
    """Parse a source. PDFs without a text layer and image files go through OCR."""
    if not data:
        raise ValidationFailed("Uploaded file is empty", code="empty_document")
    ext = PurePath(filename).suffix.lower()
    media_type_for(filename)
    ocr_info: dict[str, Any] | None = None
    if ext == ".pdf":
        pages = _pdf_text_pages(data)
        if not any(p.strip() for p in pages):
            from app.services.ocr import render_pdf_pages

            pages, ocr_info = _ocr_pages(render_pdf_pages(data), language)
        raw = [(line, False) for page in pages for line in page.split("\n")]
    elif ext in IMAGE_TYPES:
        pages, ocr_info = _ocr_pages([data], language)
        raw = [(line, False) for page in pages for line in page.split("\n")]
    elif ext == ".docx":
        raw = _lines_from_docx(data)
    else:
        raw = _lines_from_text(data)

    out_lines: list[str] = []
    sections: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}
    offset = 0
    in_preamble = True

    def close_section() -> None:
        if sections:
            sections[-1]["end"] = offset

    for raw_line, docx_heading in raw:
        line = normalise(raw_line).strip()
        md = _MD_HEADING.match(line)
        heading = md.group(2).strip() if md else (line if docx_heading and line else None)

        if in_preamble and not heading:
            meta = _META_LINE.match(line)
            key = _METADATA_KEYS.get(meta.group(1).strip().lower()) if meta else None
            if meta and key:
                value = meta.group(2).strip()
                metadata[key] = (
                    [v.strip() for v in re.split(r"[;,]", value) if v.strip()]
                    if key in _LIST_KEYS
                    else value
                )

        if heading:
            if in_preamble and not sections and "title" not in metadata:
                metadata["title"] = heading
            in_preamble = False
            close_section()
            sections.append(
                {"id": f"s{len(sections) + 1}", "heading": heading, "start": offset, "end": offset}
            )
            line = heading

        out_lines.append(line)
        offset += len(line) + 1

    text = "\n".join(out_lines).rstrip("\n")
    offset = len(text)
    close_section()
    if not text.strip():
        raise ValidationFailed("Document contains no text", code="empty_document")
    if not sections:
        sections.append(
            {"id": "s1", "heading": metadata.get("title", "Document"), "start": 0, "end": len(text)}
        )
    for sec in sections:
        sec["end"] = min(sec["end"], len(text))
    return ParsedSource(text=text, sections=sections, metadata=metadata, ocr=ocr_info)


def section_for(sections: list[dict[str, Any]], start: int) -> dict[str, Any] | None:
    for sec in sections:
        if sec["start"] <= start < max(sec["end"], sec["start"] + 1):
            return sec
    return sections[-1] if sections else None
