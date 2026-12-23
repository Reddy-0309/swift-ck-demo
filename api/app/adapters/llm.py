"""A local model behind Ollama. Used only in the worker, only to propose drafts."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings


class ModelError(RuntimeError):
    """The model is off, unreachable or answered with something else than asked."""


def configured() -> bool:
    s = get_settings()
    return bool(s.llm_url and s.llm_model)


def ask(system: str, document: str, schema: dict[str, Any]) -> str:
    """One question, one JSON answer. No tools, no history and no other tenant's data."""
    s = get_settings()
    if not configured():
        raise ModelError("no model is configured")
    try:
        reply = httpx.post(
            f"{s.llm_url.rstrip('/')}/api/chat",
            json={
                "model": s.llm_model,
                "stream": False,
                "format": schema,
                "options": {"temperature": 0, "seed": 1},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": document},
                ],
            },
            timeout=s.llm_timeout_seconds,
        )
        reply.raise_for_status()
        return str(reply.json()["message"]["content"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise ModelError(type(exc).__name__) from exc
