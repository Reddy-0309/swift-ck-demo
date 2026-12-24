"""Metrics, traces and error reports.

Three rules keep personal data out: a label or an attribute only ever holds a name from our own
code or an id, an error report is built again from a short list of fields, and messages are never
sent. Everything here is off until its setting is present.
"""

from __future__ import annotations

import logging
import os
import re
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.logs import correlation_id

# The API runs in several processes, which add up their numbers in this folder. The library reads
# the variable when it is imported.
if _shared := os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
    os.makedirs(_shared, exist_ok=True)

import sentry_sdk
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)
from prometheus_client import (
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    start_http_server,
)
from prometheus_client.multiprocess import MultiProcessCollector
from prometheus_client.registry import Collector
from sqlalchemy import Engine, event

log = logging.getLogger("swift.telemetry")

HTTP = Histogram(
    "swift_http_seconds",
    "Time to answer a request",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
RESOLVED = Counter("swift_resolve", "Answers of the knowledge service", ["outcome", "reason"])
JOBS = Counter("swift_jobs", "Attempts of background jobs", ["task", "outcome"])
JOB_SECONDS = Histogram(
    "swift_job_seconds",
    "Time a background job took",
    ["task"],
    buckets=(0.05, 0.25, 1, 5, 15, 60, 300, 1200, 3600),
)
ERRORS = Counter("swift_errors", "Errors nobody handled", ["kind"])
AUDITED = Counter("swift_audit_events", "Audit entries by action", ["action", "reason"])
CHAINS = Counter("swift_audit_checks", "Nightly checks of audit chains", ["outcome"])
STORED = Gauge("swift_storage_gigabytes", "Files kept for an organisation", ["tenant"])

# Monitoring sees a first event only if the series was there before, at zero.
for _kind in ("permission", "other"):
    ERRORS.labels(_kind)
for _outcome in ("sound", "broken", "unchecked"):
    CHAINS.labels(_outcome)
for _action in ("auth.refresh_reused", "grievance.missed"):
    AUDITED.labels(_action, "")


class TelemetrySettings(BaseSettings):
    """Shared by the API, the worker and the content gateway."""

    model_config = SettingsConfigDict(env_prefix="SCK_", extra="ignore")

    environment: str = "production"
    #: The version that is running, for example a commit id.
    release: str = ""
    #: 0 is off. Only the monitoring system may reach this port; never publish it.
    metrics_port: int = Field(default=0, ge=0, le=65535)
    #: The address of an OpenTelemetry collector (OTLP over HTTP), without /v1/traces.
    otlp_endpoint: str = ""
    trace_sample: float = Field(default=0.1, ge=0, le=1)
    sentry_dsn: SecretStr = SecretStr("")


# ---------------------------------------------------------------------------- traces

_tracer: trace.Tracer = trace.NoOpTracer()
_parents = TraceContextTextMapPropagator()


@dataclass
class Work:
    """What one request or job asked of the database."""

    queries: int = 0
    seconds: float = 0


_work: ContextVar[Work | None] = ContextVar("work", default=None)


def _before(conn: Any, *_: Any) -> None:
    conn.info["swift_started"] = time.perf_counter()


def _after(conn: Any, *_: Any) -> None:
    if work := _work.get():
        work.queries += 1
        work.seconds += time.perf_counter() - conn.info.get("swift_started", time.perf_counter())


event.listen(Engine, "before_cursor_execute", _before)
event.listen(Engine, "after_cursor_execute", _after)


def trace_to(processor: SpanProcessor, service: str, settings: TelemetrySettings) -> TracerProvider:
    global _tracer
    provider = TracerProvider(
        sampler=ParentBased(TraceIdRatioBased(settings.trace_sample)),
        resource=Resource(
            {
                "service.name": f"swift-{service}",
                "service.version": settings.release,
                "deployment.environment.name": settings.environment,
            }
        ),
    )
    provider.add_span_processor(processor)
    _tracer = provider.get_tracer("swift")
    return provider


@contextmanager
def span(name: str, kind: SpanKind, parent: str = "", **about: str | None) -> Iterator[Span]:
    """A span for a request or a job. An error leaves its type here, never its message."""
    work = Work()
    token = _work.set(work)
    context = _parents.extract({"traceparent": parent}) if parent else None
    try:
        with _tracer.start_as_current_span(
            name,
            kind=kind,
            context=context,
            attributes={"correlation_id": correlation_id.get()},
            record_exception=False,
            set_status_on_exception=False,
        ) as current:
            current.set_attributes({k: v for k, v in about.items() if v})
            try:
                yield current
            except Exception as exc:
                failed(current, exc)
                raise
            finally:
                current.set_attribute("db.queries", work.queries)
                current.set_attribute("db.ms", round(work.seconds * 1000))
    finally:
        _work.reset(token)


def failed(current: Span, exc: BaseException) -> None:
    current.set_attribute("error.type", type(exc).__name__)
    current.set_status(Status(StatusCode.ERROR))


def database_work() -> Work:
    return _work.get() or Work()


# ---------------------------------------------------------------------------- from request to job

_CID = re.compile(r"[A-Za-z0-9-]{8,64}")


def carry() -> str:
    """Goes with a job, so its logs and its span point back to the request that asked for it."""
    headers: dict[str, str] = {}
    _parents.inject(headers)
    return f"{correlation_id.get()};{headers.get('traceparent', '')}"


@contextmanager
def job(name: str, carried: str, tenant_id: str | None) -> Iterator[None]:
    cid, _, parent = carried.partition(";")
    token = correlation_id.set(cid if _CID.fullmatch(cid) else str(uuid.uuid4()))
    started, outcome = time.perf_counter(), "failed"
    try:
        with span(f"job {name}", SpanKind.CONSUMER, parent, task=name, tenant_id=tenant_id):
            yield
        outcome = "done"
    except Exception as exc:
        count_error(exc)
        logging.getLogger("swift.jobs").exception(
            "job failed", extra={"task": name, "tenant_id": tenant_id}
        )
        raise
    finally:
        took = time.perf_counter() - started
        JOBS.labels(name, outcome).inc()
        JOB_SECONDS.labels(name).observe(took)
        logging.getLogger("swift.jobs").info(
            "job",
            extra={
                "task": name,
                "status": outcome,
                "ms": round(took * 1000),
                "tenant_id": tenant_id,
            },
        )
        correlation_id.reset(token)


# ---------------------------------------------------------------------------- errors


def count_error(exc: BaseException) -> None:
    """ "permission" is a refused table, column or row: a fault in our code, or an attack."""
    seen: BaseException | None = exc
    kind = "other"
    while seen is not None:
        if getattr(seen, "sqlstate", None) == "42501":
            kind = "permission"
        seen = seen.__cause__ or seen.__context__
    ERRORS.labels(kind).inc()


_FRAME = ("filename", "function", "module", "lineno", "in_app")


def clean(report: Any, _hint: Any = None) -> Any:
    """A new report with the listed fields only. A field nobody thought of is left out."""
    values = (report.get("exception") or {}).get("values") or []
    if not values:
        return None
    out = {
        k: report[k]
        for k in ("event_id", "timestamp", "platform", "level", "release", "environment")
        if k in report
    }
    out["exception"] = {
        "values": [
            {
                "type": v.get("type"),
                "module": v.get("module"),
                "stacktrace": {
                    "frames": [
                        {k: f[k] for k in _FRAME if k in f}
                        for f in (v.get("stacktrace") or {}).get("frames") or []
                    ]
                },
            }
            for v in values
        ]
    }
    tags = report.get("tags") or {}
    out["tags"] = {
        k: tags[k] for k in ("service", "correlation_id", "tenant_id", "task") if tags.get(k)
    }
    return out


class Reporter(logging.Handler):
    """Every logged error with a stack goes to Sentry, so there is one place that decides."""

    def __init__(self, service: str) -> None:
        super().__init__(logging.ERROR)
        self.service = service

    def emit(self, record: logging.LogRecord) -> None:
        if not record.exc_info or not record.exc_info[1]:
            return
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("service", self.service)
            scope.set_tag("correlation_id", correlation_id.get())
            for name in ("tenant_id", "task"):
                if value := getattr(record, name, None):
                    scope.set_tag(name, value)
            sentry_sdk.capture_exception(record.exc_info[1])


def report_to(dsn: str, service: str, settings: TelemetrySettings, transport: Any = None) -> None:
    sentry_sdk.init(
        dsn=dsn,
        release=settings.release or None,
        environment=settings.environment,
        server_name="",
        # No integration reads requests, headers, queries, log lines or variables.
        default_integrations=False,
        auto_enabling_integrations=False,
        integrations=[],
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "database_query_data": False,
            "queues": False,
            "stack_frame_variables": False,
            "frame_context_lines": 0,
        },
        max_breadcrumbs=0,
        auto_session_tracking=False,
        send_client_reports=False,
        before_send=clean,
        transport=transport,
    )
    logger = logging.getLogger("swift")
    for old in [h for h in logger.handlers if isinstance(h, Reporter)]:
        logger.removeHandler(old)
    logger.addHandler(Reporter(service))


# ---------------------------------------------------------------------------- start


def configure(service: str, *collectors: Collector) -> None:
    settings = TelemetrySettings()
    if settings.otlp_endpoint:
        exporter = OTLPSpanExporter(endpoint=settings.otlp_endpoint.rstrip("/") + "/v1/traces")
        trace_to(BatchSpanProcessor(exporter), service, settings)
    if dsn := settings.sentry_dsn.get_secret_value():
        report_to(dsn, service, settings)
    if settings.metrics_port:
        _serve(settings.metrics_port, collectors)


def _serve(port: int, collectors: tuple[Collector, ...]) -> None:
    registry = REGISTRY
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
    for collector in collectors:
        registry.register(collector)
    try:
        start_http_server(port, registry=registry)
    except OSError:
        # Another process of this container answers for all of them. When it dies, the one that
        # takes its place opens the port again.
        log.info("metrics are served by another process")


def audited(action: str, details: Mapping[str, Any]) -> None:
    told = action in ("auth.sign_in_failed", "host.claim_refused")
    AUDITED.labels(action, str(details.get("reason", "")) if told else "").inc()
