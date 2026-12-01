"""Replaceable extraction adapters."""

from __future__ import annotations

from app.core.config import get_settings
from app.services.extraction.base import (
    ExtractedBlock,
    ExtractedObject,
    ExtractionError,
    ExtractionOutput,
    Extractor,
)
from app.services.extraction.heuristic import HeuristicExtractor
from app.services.extraction.ollama import OllamaExtractor

__all__ = [
    "ExtractedBlock",
    "ExtractedObject",
    "ExtractionError",
    "ExtractionOutput",
    "Extractor",
    "HeuristicExtractor",
    "OllamaExtractor",
    "get_extractor",
]


def get_extractor(name: str | None = None) -> Extractor:
    settings = get_settings()
    choice = name or settings.extractor
    if choice == "ollama":
        return OllamaExtractor(
            settings.ollama_url, settings.ollama_model, settings.ollama_timeout_seconds
        )
    return HeuristicExtractor()
