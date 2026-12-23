"""JSON logs with a correlation id. Only named extra fields are written, so nothing leaks in."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")
EXTRA = ("tenant_id", "method", "route", "status", "ms", "error")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, object] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": correlation_id.get(),
        }
        out |= {k: getattr(record, k) for k in EXTRA if hasattr(record, k)}
        if record.exc_info and record.exc_info[0]:
            # Database errors print bound values. Keep the type and the code path only.
            trace = record.exc_info[2]
            frames = []
            while trace:
                code = trace.tb_frame.f_code
                frames.append(f"{code.co_filename}:{trace.tb_lineno}:{code.co_name}")
                trace = trace.tb_next
            out["error"] = record.exc_info[0].__name__
            out["trace"] = frames[-12:]
        return json.dumps(out, ensure_ascii=False, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for noisy in ("botocore", "boto3", "uvicorn.access", "procrastinate"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
