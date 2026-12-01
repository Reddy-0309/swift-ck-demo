"""OCR adapter (A-02): one interface, replaceable engines.

OCR output is never trusted silently. Text read by OCR is marked on the source, and
every block extracted from it starts flagged for SME verification against the original.
Per-script accuracy must be benchmarked before any language is relied on (CN §6).
"""

from __future__ import annotations

import io
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import ValidationFailed

# ISO 639-1 → Tesseract language pack names.
TESSERACT_LANGS = {
    "en": "eng",
    "hi": "hin",
    "mr": "mar",
    "kn": "kan",
    "ta": "tam",
    "te": "tel",
    "ml": "mal",
    "bn": "ben",
}
RENDER_DPI = 300
MAX_OCR_PAGES = 50


@dataclass
class OcrResult:
    pages: list[str]
    engine: str
    languages: list[str]
    warnings: list[str] = field(default_factory=list)


class OcrEngine(Protocol):
    name: str

    def available_languages(self) -> set[str]: ...

    def recognise(self, images: list[bytes], languages: list[str]) -> OcrResult: ...


class NoOcr:
    name = "none"

    def available_languages(self) -> set[str]:
        return set()

    def recognise(self, images: list[bytes], languages: list[str]) -> OcrResult:
        raise ValidationFailed(
            "This document has no text layer and no OCR engine is configured "
            "(set SCK_OCR_ENGINE=tesseract)",
            code="ocr_not_configured",
        )


class TesseractOcr:
    name = "tesseract"

    def __init__(self, binary: str = "tesseract", timeout: float = 120.0) -> None:
        self.binary = binary
        self.timeout = timeout

    def available_languages(self) -> set[str]:
        try:
            out = subprocess.run(
                [self.binary, "--list-langs"],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return set()
        installed = {line.strip() for line in out.splitlines()[1:] if line.strip()}
        return {iso for iso, pack in TESSERACT_LANGS.items() if pack in installed}

    def recognise(self, images: list[bytes], languages: list[str]) -> OcrResult:
        missing = [lang for lang in languages if lang not in self.available_languages()]
        if missing:
            raise ValidationFailed(
                f"OCR language pack not installed for: {', '.join(missing)}",
                code="ocr_language_unavailable",
                details={"missing": missing},
            )
        lang_arg = "+".join(TESSERACT_LANGS[lang] for lang in languages)
        pages: list[str] = []
        for image in images:
            try:
                result = subprocess.run(
                    [self.binary, "stdin", "stdout", "-l", lang_arg, "--psm", "4"],
                    input=image,
                    capture_output=True,
                    timeout=self.timeout,
                    check=True,
                )
            except subprocess.TimeoutExpired as exc:
                raise ValidationFailed("OCR timed out", code="ocr_failed") from exc
            except (OSError, subprocess.CalledProcessError) as exc:
                raise ValidationFailed(f"OCR failed: {exc}", code="ocr_failed") from exc
            pages.append(result.stdout.decode("utf-8", errors="replace"))
        return OcrResult(pages=pages, engine=self.name, languages=languages)


@lru_cache(maxsize=1)
def get_ocr_engine() -> OcrEngine:
    choice = get_settings().ocr_engine
    if choice == "tesseract" or (choice == "auto" and shutil.which("tesseract")):
        return TesseractOcr()
    return NoOcr()


def render_pdf_pages(data: bytes) -> list[bytes]:
    """Rasterise PDF pages to PNG for OCR."""
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ValidationFailed(
            f"PDF could not be rendered: {exc}", code="corrupt_document"
        ) from exc
    if len(pdf) > MAX_OCR_PAGES:
        raise ValidationFailed(f"OCR is limited to {MAX_OCR_PAGES} pages per document")
    images: list[bytes] = []
    for index in range(len(pdf)):
        bitmap = pdf[index].render(scale=RENDER_DPI / 72).to_pil()
        buffer = io.BytesIO()
        bitmap.save(buffer, format="PNG")
        images.append(buffer.getvalue())
    pdf.close()
    return images


def ocr_languages(document_language: str) -> list[str]:
    """English plus the document language: SOPs commonly mix scripts and English terms."""
    langs = ["en"]
    if document_language and document_language != "en":
        langs.append(document_language)
    return langs
