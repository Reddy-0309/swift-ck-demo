"""Hybrid retrieval over *already-filtered* approved candidates.

Retrieval only ranks; it never decides applicability. Lexical scoring handles native
script, loose romanisation (transliterated and code-mixed queries) and exact codes.
Semantic similarity is fused in only when an embedder is configured.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.services import indic

_STOPWORDS = {
    "a",
    "an",
    "the",
    "is",
    "are",
    "am",
    "to",
    "of",
    "in",
    "on",
    "at",
    "for",
    "and",
    "or",
    "what",
    "how",
    "do",
    "does",
    "i",
    "my",
    "me",
    "we",
    "should",
    "can",
    "with",
    "this",
    "that",
    "it",
    "if",
    "when",
    "be",
    "by",
    "from",
    "as",
    "about",
    "please",
    "need",
    "help",
}
_CODE = re.compile(r"^[a-z]{1,8}(?:-[a-z0-9]{1,12})+$")


@dataclass
class Candidate:
    key: str
    texts: dict[str, str]  # language -> searchable text


@dataclass
class Ranked:
    key: str
    score: float
    lexical: float
    semantic: float | None


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class NullEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return []


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = httpx.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
                timeout=self.timeout,
            )
            response.raise_for_status()
            return response.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError):
            return []  # degrade to lexical-only; never fail the request


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embedder == "ollama":
        return OllamaEmbedder(settings.ollama_url, settings.ollama_embedding_model)
    return NullEmbedder()


def _query_terms(query: str) -> tuple[set[str], set[str]]:
    native = {t for t in indic.tokens(query) if t not in _STOPWORDS and len(t) > 1}
    codes = {t for t in native if _CODE.match(t)}
    return native, codes


def _roman(term: str) -> str:
    folded = indic.roman_tokens(term, "en")
    return folded[0] if folded else term


def _doc_terms(texts: dict[str, str]) -> tuple[set[str], set[str]]:
    native: set[str] = set()
    roman: set[str] = set()
    for language, text in texts.items():
        native |= set(indic.tokens(text))
        roman |= set(indic.roman_tokens(text, language))
    return native, roman


def _prefix_hit(term: str, vocabulary: set[str]) -> bool:
    if term in vocabulary:
        return True
    return len(term) >= 4 and any(
        v.startswith(term) or term.startswith(v) for v in vocabulary if len(v) >= 4
    )


def lexical_score(query: str, texts: dict[str, str]) -> float:
    native_q, codes = _query_terms(query)
    if not native_q:
        return 0.0
    native_d, roman_d = _doc_terms(texts)
    if codes and not codes <= native_d:
        return 0.0  # an exact identifier was asked for and is absent: never a match
    total = 0.0
    hit = 0.0
    for term in native_q:
        weight = 2.0 if term in codes else 1.0
        total += weight
        if term in codes or _prefix_hit(term, native_d) or _prefix_hit(_roman(term), roman_d):
            hit += weight
    return hit / total


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def rank(query: str, candidates: list[Candidate], embedder: Embedder | None = None) -> list[Ranked]:
    embedder = embedder or get_embedder()
    lexical = {c.key: lexical_score(query, c.texts) for c in candidates}
    semantic: dict[str, float] = {}
    vectors = embedder.embed([query] + [" ".join(c.texts.values()) for c in candidates])
    if len(vectors) == len(candidates) + 1:
        q = vectors[0]
        semantic = {
            c.key: max(0.0, _cosine(q, v)) for c, v in zip(candidates, vectors[1:], strict=True)
        }
    results = []
    for c in candidates:
        lex = lexical[c.key]
        sem = semantic.get(c.key)
        score = lex if sem is None else 0.6 * lex + 0.4 * sem
        results.append(
            Ranked(
                key=c.key,
                score=round(score, 4),
                lexical=round(lex, 4),
                semantic=None if sem is None else round(sem, 4),
            )
        )
    return sorted(results, key=lambda r: r.score, reverse=True)
