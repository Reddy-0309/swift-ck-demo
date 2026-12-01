"""Extractor backed by a local model served through Ollama (e.g. Qwen 3.5 or Gemma 4).

The model is asked for JSON matching ``ExtractionOutput``; anything that fails schema
validation is rejected rather than repaired. The model never publishes anything.
"""

from __future__ import annotations

import json

import httpx
from pydantic import ValidationError

from app.services.extraction.base import ExtractionError, ExtractionOutput
from app.services.ingestion import ParsedSource

_PROMPT = """You convert a standard operating procedure into structured draft knowledge.
Rules:
- Use only text that appears in the document. Copy each block's text exactly into
  "source_quote" (verbatim substring of the document). Do not invent steps.
- Block types: step, warning, prohibition, condition, exception, escalation, note.
- Keep warnings, prohibitions, numerical limits and escalations exactly as written.
- One object per procedure section. Use the section heading as "section_heading".
- Set "uncertain": true with a short "uncertainty_note" when wording is ambiguous.
- Copy task, role, asset, equipment model and situation codes from the document metadata.
Return JSON only.

Document metadata: {metadata}

Document:
<<<
{text}
>>>"""


class OllamaExtractor:
    def __init__(self, base_url: str, model: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.name = f"ollama:{model}"

    def extract(self, source: ParsedSource) -> ExtractionOutput:
        body = {
            "model": self.model,
            "stream": False,
            "format": ExtractionOutput.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [
                {
                    "role": "user",
                    "content": _PROMPT.format(
                        metadata=json.dumps(source.metadata, ensure_ascii=False),
                        text=source.text,
                    ),
                }
            ],
        }
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
            response.raise_for_status()
            content = response.json()["message"]["content"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ExtractionError(f"Model server error: {exc}") from exc
        try:
            return ExtractionOutput.model_validate_json(content)
        except ValidationError as exc:
            raise ExtractionError(
                f"Model output rejected: not schema-valid ({exc.error_count()} errors)"
            ) from exc
