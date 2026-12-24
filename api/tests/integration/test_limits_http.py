from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import content_main
from app.core.errors import TooManyRequests
from app.services import limits
from tests.conftest import ENV, ORIGIN, ROOT


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_limits_hold_across_two_api_processes() -> None:
    ports = [free_port(), free_port()]
    servers = [
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app", "--port", str(p)],
            cwd=ROOT,
            env={**os.environ, **ENV},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for p in ports
    ]
    try:
        for p in ports:
            for _ in range(100):
                try:
                    httpx.get(f"http://127.0.0.1:{p}/api/health/live")
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
        # Stay inside one window, or the count could be split across two.
        time.sleep(max(0, 20 - (60 - time.time() % 60)) and 60 - time.time() % 60 + 0.1)
        codes = [
            httpx.post(
                f"http://127.0.0.1:{ports[i % 2]}/api/auth/mfa/enrol/begin",
                json={"challenge": "x"},
                headers={**ORIGIN, "X-Forwarded-For": f"192.0.2.{os.getpid() % 250}"},
            ).status_code
            for i in range(24)
        ]
    finally:
        for s in servers:
            s.terminate()
            s.wait()
    assert codes == [401] * 20 + [429] * 4


def test_the_window_slides(monkeypatch) -> None:
    rule = limits.Limit(f"slide-{os.getpid()}", 10, 60)
    clock = 6_000_000_000.0
    monkeypatch.setattr(limits.time, "time", lambda: clock)
    for _ in range(10):
        limits.hit(rule, "s")
    clock += 60  # a new window, but the last one still counts in full
    with pytest.raises(TooManyRequests):
        limits.hit(rule, "s")
    clock += 45  # a quarter of the last window is still in range
    limits.hit(rule, "s")


def test_a_client_cannot_choose_its_address(client, monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(limits, "hit", lambda rule, subject: seen.append(subject))
    c = client()
    body = {"org": "a1", "login": "x"}
    headers = {"X-Forwarded-For": "1.1.1.1, 203.0.113.9"}
    c("POST", "/api/auth/forgot", json=body, headers=headers)
    assert seen[0] == "203.0.113.9"


API_HEADERS = {
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "cache-control": "no-store",
}


@pytest.mark.parametrize("path", ["/api/health/live", "/api/me", "/nothing-here"])
def test_api_headers(path, client) -> None:
    r = client()("GET", path)
    assert {k: r.headers.get(k) for k in API_HEADERS} == API_HEADERS
    assert "server" not in r.headers


def test_content_origin_headers() -> None:
    http = TestClient(content_main.create_app(), base_url="https://pkg.content.test")
    r = http.get("/health/live")
    policy = r.headers["content-security-policy"]
    assert policy.startswith("sandbox allow-scripts allow-same-origin allow-forms allow-popups ")
    assert "allow-top-navigation" not in policy
    assert "connect-src 'self'" in policy
    assert policy.endswith("frame-ancestors 'self' https://app.test")
    assert "x-frame-options" not in r.headers
    assert http.get("/api/me").status_code == 404


def test_errors_carry_a_code_and_reference_and_no_internals(client, monkeypatch) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("SELECT secret FROM somewhere")

    monkeypatch.setattr("app.services.health.checks", broken)
    r = client()("GET", "/api/health/ready", headers={"X-Correlation-Id": "abcdef-12345"})
    assert r.status_code == 500
    assert r.json()["code"] == "internal"
    assert r.json()["correlation_id"] == r.headers["x-correlation-id"] == "abcdef-12345"
    assert "SELECT" not in r.text
    assert r.headers["x-frame-options"] == "DENY"
    bad = client()("GET", "/api/health/live", headers={"X-Correlation-Id": "x y\t<b>"})
    assert bad.headers["x-correlation-id"] != "x y\t<b>"


def test_a_large_body_is_refused(client) -> None:
    r = client()("POST", "/api/auth/forgot", content=b"x" * (1024 * 1024 + 1))
    assert (r.status_code, r.json()["code"]) == (413, "too_large")


def test_readiness(client) -> None:
    from app.jobs.tasks import heartbeat

    heartbeat(0)
    r = client()("GET", "/api/health/ready")
    assert r.json() == {
        "ready": True,
        "checks": {"database": True, "worker": True, "storage": True},
    }


def test_production_has_no_api_description(monkeypatch) -> None:
    from app import main
    from app.core.config import Settings, get_settings

    settings = get_settings().model_copy(update={"environment": "production"})
    assert isinstance(settings, Settings)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    http = TestClient(main.create_app(), base_url="https://app.test")
    for path in ("/api/openapi.json", "/docs", "/redoc", "/openapi.json"):
        assert http.get(path).status_code == 404
