"""A-02 source intake and A-03 AI-assisted structured drafts (adapter behaviour)."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationFailed
from app.seed import FIXTURES, conveyor_docx
from app.services import governance, ingestion
from app.services.extraction import ExtractionError, HeuristicExtractor, OllamaExtractor
from app.services.extraction.base import ExtractionOutput
from app.services.indic import missing_protected_terms, romanise
from tests.conftest import principal


def test_markdown_sections_and_metadata():
    parsed = ingestion.parse("sop.md", (FIXTURES / "sop-dl-014-parcel-pickup.md").read_bytes())
    assert parsed.metadata["document_key"] == "SOP-DL-014"
    assert parsed.metadata["roles"] == ["delivery_associate"]
    headings = [s["heading"] for s in parsed.sections]
    assert headings[:2] == ["Purpose", "Standard parcel pickup"]
    for sec in parsed.sections:
        assert parsed.text[sec["start"] :].startswith(sec["heading"])


def test_docx_headings_and_numbered_lists():
    parsed = ingestion.parse("sop.docx", conveyor_docx())
    assert parsed.metadata["equipment_models"] == ["CV-1000"]
    assert "Daily inspection of conveyor CV-1000" in [s["heading"] for s in parsed.sections]
    output = HeuristicExtractor().extract(parsed)
    blocks = output.objects[0].blocks
    assert [b.type for b in blocks].count("step") == 5
    assert blocks[0].type == "condition" and blocks[1].type == "warning"


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("x.exe", b"MZ", "unsupported_document"),
        ("x.md", b"", "empty_document"),
        ("x.pdf", b"%PDF-1.4 not really a pdf", "corrupt_document"),
        ("x.docx", b"PK\x03\x04 broken", "corrupt_document"),
        ("x.txt", b"\xff\xfe\x00bad", "corrupt_document"),
    ],
)
def test_bad_documents_fail_clearly(name, data, code):
    with pytest.raises(ValidationFailed) as exc:
        ingestion.parse(name, data)
    assert exc.value.code == code


class _FakeResponse:
    def __init__(self, content: str) -> None:
        self._content = content

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"message": {"content": self._content}}


def test_ollama_output_must_be_schema_valid(monkeypatch):
    monkeypatch.setattr("httpx.post", lambda *a, **k: _FakeResponse('{"objects": [{"bad": 1}]}'))
    parsed = ingestion.parse("sop.md", b"# T\n1. Step one")
    with pytest.raises(ExtractionError, match="not schema-valid"):
        OllamaExtractor("http://x", "m").extract(parsed)


def test_model_blocks_not_found_in_source_are_rejected(seeded, monkeypatch):
    author = principal(seeded, "asha.author")
    source = governance.upload_source(
        seeded,
        author,
        filename="mini.md",
        data=b"Task ID: T-MINI\nRoles: delivery_associate\n# Mini\n1. Real step.",
        rights_cleared=True,
        rights_note="synthetic",
        synthetic=True,
    )
    output = ExtractionOutput.model_validate(
        {
            "objects": [
                {
                    "title": "Mini",
                    "section_heading": "Mini",
                    "task_ids": ["T-MINI"],
                    "roles": ["delivery_associate"],
                    "blocks": [
                        {"type": "step", "text": "Real step.", "source_quote": "Real step."},
                        {
                            "type": "step",
                            "text": "Invented step.",
                            "source_quote": "Invented step.",
                        },
                    ],
                }
            ]
        }
    )

    class Fake:
        name = "fake-model"

        def extract(self, _source):
            return output

    report = governance.extract_drafts(seeded, author, source, Fake())
    assert len(report.created_versions) == 1
    assert [b["text"] for b in report.created_versions[0].source_variant.blocks] == ["Real step."]
    assert report.rejected_blocks[0]["reason"] == "quote_not_in_source"


def test_extraction_error_is_recorded_not_published(seeded):
    author = principal(seeded, "asha.author")
    source = governance.upload_source(
        seeded,
        author,
        filename="mini2.md",
        data=b"# Mini\n1. Step.",
        rights_cleared=True,
        rights_note="",
        synthetic=True,
    )

    class Broken:
        name = "broken"

        def extract(self, _source):
            raise ExtractionError("Model output rejected: not schema-valid (3 errors)")

    report = governance.extract_drafts(seeded, author, source, Broken())
    assert report.error and not report.created_versions


def test_protected_terms_and_romanisation():
    assert missing_protected_terms("Keep 1 m away from EST-1", "1 m ದೂರ EST-1") == []
    assert missing_protected_terms("Keep 1 m away from EST-1", "೧ ಮೀ ದೂರ EST-2") == ["1 m", "EST-1"]
    assert romanise("ಹರಿದಿದ್ದರೆ", "kn") == "harididdare"
