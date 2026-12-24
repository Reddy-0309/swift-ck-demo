"""One reference from a request to its jobs, and no personal data in logs, traces or reports."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest
import sentry_sdk
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY, CollectorRegistry, generate_latest
from sentry_sdk.transport import Transport

from app.core import telemetry
from app.core.logs import JsonFormatter, scrub
from app.jobs import tasks, watch
from app.services import mail
from tests.conftest import DB, SUPER, Client, make_org, make_user
from tests.team import run_jobs

MakeClient = Callable[[], Client]

SECRETS = {
    "email": "asha.rao@client.example",
    "phone": "+91 98450 12345",
    "token": "eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl",
    "key": "sck_host_9f8e7d6c5b4a",
}


class Kept(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def lines() -> Iterator[list[dict[str, Any]]]:
    kept, root = Kept(), logging.getLogger()
    before = root.level, logging.getLogger("swift").level
    root.addHandler(kept)
    logging.getLogger("swift").setLevel(logging.INFO)
    yield kept.lines
    root.removeHandler(kept)
    root.setLevel(before[0])
    logging.getLogger("swift").setLevel(before[1])


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    out = InMemorySpanExporter()
    telemetry.trace_to(
        SimpleSpanProcessor(out),
        "test",
        telemetry.TelemetrySettings(environment="test", trace_sample=1),
    )
    yield out
    telemetry._tracer = trace.NoOpTracer()


@pytest.fixture
def reports() -> Iterator[list[str]]:
    sent: list[str] = []

    class Box(Transport):
        def capture_envelope(self, envelope: Any) -> None:
            sent.append(envelope.serialize().decode())

    settings = telemetry.TelemetrySettings(environment="test", release="r1")
    telemetry.report_to("https://k@sentry.invalid/1", "test", settings, Box)
    yield sent
    logger = logging.getLogger("swift")
    for h in [h for h in logger.handlers if isinstance(h, telemetry.Reporter)]:
        logger.removeHandler(h)
    sentry_sdk.init()


def number(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0


def ask_for_mail(client: MakeClient, cid: str) -> tuple[str, str]:
    """Asking for a new password sends mail through a job."""
    org = make_org()
    person = make_user(org, "learner", email="a.person@client.example")
    r = client()(
        "POST",
        "/api/auth/forgot",
        json={"org": org, "login": person.login},
        headers={"X-Correlation-Id": cid},
    )
    assert r.status_code == 202, r.text
    return org, str(person.login)


def test_the_reference_goes_from_the_request_to_its_job(
    client: MakeClient,
    lines: list[dict[str, Any]],
    spans: InMemorySpanExporter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mail, "send", lambda *_: None)
    org, _ = ask_for_mail(client, "ref-from-browser-1")
    assert "mail.send" in run_jobs(org)
    mine = [x for x in lines if x["correlation_id"] == "ref-from-browser-1"]
    assert {x["message"] for x in mine} >= {"request", "job"}
    [job] = [x for x in mine if x["message"] == "job"]
    assert (job["task"], job["status"], job["tenant_id"]) == ("mail.send", "done", org)

    done = spans.get_finished_spans()
    [request] = [s for s in done if s.name == "POST /api/auth/forgot"]
    [sent] = [s for s in done if s.name == "job mail.send"]
    assert sent.context.trace_id == request.context.trace_id
    assert sent.parent and sent.parent.span_id == request.context.span_id
    assert request.attributes and request.attributes["db.queries"] > 0  # type: ignore[operator]


def test_a_failed_job_tells_nobody_what_was_in_it(
    client: MakeClient,
    lines: list[dict[str, Any]],
    spans: InMemorySpanExporter,
    reports: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, login = ask_for_mail(client, "ref-from-browser-2")

    def fails(*_: Any) -> None:
        answer = "the answer of a learner"  # a variable of the frame
        try:
            raise ValueError(f"{answer} {SECRETS}")
        except ValueError as exc:
            raise RuntimeError(f"cannot send to {login} {SECRETS}") from exc

    monkeypatch.setattr(mail, "send", fails)
    failed = number("swift_jobs_total", task="mail.send", outcome="failed")
    with pytest.raises(RuntimeError):
        run_jobs(org)
    assert number("swift_jobs_total", task="mail.send", outcome="failed") == failed + 1

    assert len(reports) == 1
    assert "RuntimeError" in reports[0] and "ref-from-browser-2" in reports[0]
    assert "test_telemetry.py" in reports[0]  # the place in the code is there
    traces = " ".join(s.to_json() for s in spans.get_finished_spans())
    assert "RuntimeError" in traces
    everything = " ".join([json.dumps(lines), traces, *reports])
    for secret in (*SECRETS.values(), "answer of a learner", login):
        assert secret not in everything


def test_a_failed_request_is_reported_without_its_content(
    client: MakeClient,
    lines: list[dict[str, Any]],
    reports: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import auth

    def fails(*_: Any, **given: Any) -> None:
        raise psycopg.errors.InsufficientPrivilege(f"refused {SECRETS} {given}")

    monkeypatch.setattr(auth, "sign_in", fails)
    before = number("swift_errors_total", kind="permission")
    r = client()(
        "POST",
        "/api/auth/login?next=" + SECRETS["email"],
        json={"org": make_org(), "login": SECRETS["email"], "password": "Correct-horse-9"},
        headers={"X-Correlation-Id": "ref-from-browser-3"},
    )
    assert r.status_code == 500 and r.json()["correlation_id"] == "ref-from-browser-3"
    assert number("swift_errors_total", kind="permission") == before + 1
    assert len(reports) == 1 and "ref-from-browser-3" in reports[0]
    everything = " ".join([json.dumps(lines), *reports])
    for secret in (*SECRETS.values(), "Correct-horse-9"):
        assert secret not in everything


def test_lines_of_libraries_are_cleaned() -> None:
    for secret in SECRETS.values():
        assert secret not in scrub(f"GET https://idp.example/cb with {secret} failed")
    line = scrub('HTTP Request: GET https://idp.example/token?code=abc123&state=x "200 OK"')
    assert "abc123" not in line and "200 OK" in line
    assert scrub("audit chain is broken: entry 12 was changed") == (
        "audit chain is broken: entry 12 was changed"
    )


def test_an_unknown_part_of_a_report_is_left_out() -> None:
    report = {
        "event_id": "1",
        "user": {"email": SECRETS["email"]},
        "request": {"data": SECRETS["key"]},
        "breadcrumbs": [SECRETS["phone"]],
        "extra": {"x": SECRETS["token"]},
        "tags": {"task": "mail.send", "mine": SECRETS["email"]},
        "exception": {
            "values": [
                {
                    "type": "E",
                    "value": SECRETS["email"],
                    "stacktrace": {"frames": [{"lineno": 1, "vars": {"a": SECRETS["phone"]}}]},
                }
            ]
        },
    }
    cleaned = telemetry.clean(report)
    assert set(cleaned) == {"event_id", "exception", "tags"}
    for secret in SECRETS.values():
        assert secret not in json.dumps(cleaned)
    assert telemetry.clean({"message": SECRETS["email"]}) is None


def test_the_queue_is_measured_when_it_is_read(client: MakeClient) -> None:
    ask_for_mail(client, "ref-from-browser-4")
    registry = CollectorRegistry()
    registry.register(watch.Queue())
    assert (registry.get_sample_value("swift_queue_waiting", {"queue": "default"}) or 0) >= 1
    assert registry.get_sample_value("swift_database_up") == 1
    age = registry.get_sample_value("swift_queue_oldest_seconds", {"queue": "default"})
    assert age is not None and age >= 0


def test_a_changed_audit_entry_is_found_at_night(reports: list[str]) -> None:
    org = make_org()
    make_user(org, "client_admin")
    from app.core import audit
    from app.core.db import session_scope

    with session_scope(org) as db:
        audit.record(db, "auth.signed_out", entity_type="user", entity_id="x", actor_ref=None)
    with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
        c.execute("UPDATE core.audit_entries SET entity_id = 'y' WHERE tenant_id = %s", (org,))
    broken = number("swift_audit_checks_total", outcome="broken")
    with pytest.raises(RuntimeError, match="audit chains"):
        tasks.verify_audit(timestamp=0)
    assert number("swift_audit_checks_total", outcome="broken") >= broken + 1


def test_names_in_metrics_come_from_the_code(client: MakeClient) -> None:
    client()("GET", f"/api/{SECRETS['email']}")
    client()("ASHA", "/api/auth/me")
    text = generate_latest(REGISTRY).decode()
    assert 'route="unmatched"' in text and 'method="other"' in text
    assert SECRETS["email"] not in text and "ASHA" not in text
