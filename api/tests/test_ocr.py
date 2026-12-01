"""A-02 OCR adapter: scanned sources are read, flagged and never trusted silently."""

from __future__ import annotations

import io
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.core.errors import ValidationFailed
from app.services import governance, ingestion, ocr
from app.services.extraction import HeuristicExtractor
from tests.conftest import principal

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
needs_tesseract = pytest.mark.skipif(
    not shutil.which("tesseract")
    or "en" not in ocr.TesseractOcr().available_languages()
    or not FONT.exists(),
    reason="Tesseract with the English pack and a TTF font are required",
)

SCANNED_LINES = [
    "Task ID: T-SCAN",
    "Roles: delivery_associate",
    "# Locker drop-off",
    "1. Open the locker with the one-time code.",
    "2. Place the parcel inside and close the door.",
    "Warning: Never force a locker door.",
]


def _scan(fmt: str) -> bytes:
    font = ImageFont.truetype(str(FONT), 34)
    image = Image.new("RGB", (1700, 80 + 70 * len(SCANNED_LINES)), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(SCANNED_LINES):
        draw.text((60, 40 + 70 * i), line, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, resolution=300)
    return buffer.getvalue()


@needs_tesseract
def test_scanned_pdf_is_read_by_ocr():
    parsed = ingestion.parse("scan.pdf", _scan("PDF"))
    assert parsed.ocr == {"engine": "tesseract", "languages": ["en"], "pages": 1}
    assert "Place the parcel inside and close the door." in parsed.text
    assert parsed.metadata.get("task_id") == "T-SCAN"


@needs_tesseract
def test_ocr_blocks_start_flagged_for_verification(seeded):
    author = principal(seeded, "asha.author")
    source = governance.upload_source(
        seeded,
        author,
        filename="scan.png",
        data=_scan("PNG"),
        rights_cleared=True,
        rights_note="synthetic",
        synthetic=True,
    )
    assert source.metadata_fields["ocr"]["engine"] == "tesseract"
    report = governance.extract_drafts(seeded, author, source, HeuristicExtractor())
    blocks = report.created_versions[0].source_variant.blocks
    assert [b["type"] for b in blocks] == ["step", "step", "warning"]
    assert all(b["uncertain"] and "OCR" in b["uncertainty_note"] for b in blocks)


@needs_tesseract
def test_missing_language_pack_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(ocr.TesseractOcr, "available_languages", lambda self: {"en"})
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda: ocr.TesseractOcr())
    with pytest.raises(ValidationFailed) as exc:
        ingestion.parse("scan.png", _scan("PNG"), language="kn")
    assert exc.value.code == "ocr_language_unavailable"


def test_without_ocr_engine_scans_are_rejected_clearly(monkeypatch):
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda: ocr.NoOcr())
    image = Image.new("RGB", (200, 100), "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    with pytest.raises(ValidationFailed) as exc:
        ingestion.parse("blank.pdf", buffer.getvalue())
    assert exc.value.code == "ocr_not_configured"


def test_language_mapping_covers_the_target_portfolio():
    assert set(ocr.TESSERACT_LANGS) == {"en", "hi", "mr", "kn", "ta", "te", "ml", "bn"}
    assert ocr.ocr_languages("kn") == ["en", "kn"]
