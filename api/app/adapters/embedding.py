"""Optional text embeddings from a local Ollama server. They only reorder; they never answer."""

from __future__ import annotations

import logging
import time

import httpx

from app.core.config import get_settings

log = logging.getLogger("swift.embedding")
#: After a failure, questions do not wait for the service again until this many seconds passed.
PAUSE = 30.0
_paused_until = 0.0


def model() -> str | None:
    s = get_settings()
    return s.embed_model if s.embed_url and s.embed_model else None


def embed(texts: list[str], *, timeout: float) -> list[list[float]] | None:
    """None when it is off, slow or broken. The caller goes on without it."""
    global _paused_until
    name = model()
    if name is None or time.monotonic() < _paused_until:
        return None
    try:
        reply = httpx.post(
            f"{get_settings().embed_url.rstrip('/')}/api/embed",
            json={"model": name, "input": texts},
            timeout=timeout,
        )
        reply.raise_for_status()
        out = [[float(x) for x in v] for v in reply.json()["embeddings"]]
        if len(out) != len(texts) or not all(out):
            raise ValueError("wrong number of embeddings")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        log.warning("embedding service unavailable", extra={"reason": type(exc).__name__})
        _paused_until = time.monotonic() + PAUSE
        return None
    _paused_until = 0.0
    return out
