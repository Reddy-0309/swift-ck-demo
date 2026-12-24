"""A local model behind Ollama. Used only in the worker, only to propose drafts."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from app.core.config import get_settings


class ModelError(RuntimeError):
    """The model is off, unreachable or answered with something else than asked."""


class Used:
    """Tokens of the answers in one job."""

    tokens = 0


_used: ContextVar[Used | None] = ContextVar("llm_used", default=None)


@contextmanager
def counted() -> Iterator[Used]:
    used = Used()
    token = _used.set(used)
    try:
        yield used
    finally:
        _used.reset(token)


def _count(reply: dict[str, Any], asked: int) -> None:
    """Also counts an answer that turns out to be useless. A model leaves out the number of a
    prompt it had in its cache; then four characters stand for one token."""
    used = _used.get()
    if used is None:
        return
    read = reply.get("prompt_eval_count")
    used.tokens += int(read if read is not None else asked / 4) + int(reply.get("eval_count") or 0)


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
        answer = reply.json()
        _count(answer, len(system) + len(document))
        return str(answer["message"]["content"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise ModelError(type(exc).__name__) from exc
