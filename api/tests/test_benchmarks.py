"""The benchmark harnesses themselves must work (completion is a developer deliverable)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from benchmarks import b3_serving


class _FakeOpenAI(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        body = json.dumps(
            {"choices": [{"message": {"content": "{}"}}], "usage": {"completion_tokens": 12}}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


def test_b3_harness_measures_latency_and_throughput(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOpenAI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        results = b3_serving.main(
            [
                "--endpoint",
                f"stub={url}",
                "--model",
                "m",
                "--concurrency",
                "4",
                "--requests",
                "20",
                "--out",
                str(tmp_path / "b3.json"),
            ]
        )
    finally:
        server.shutdown()
    r = results[0]
    assert r.errors == 0 and r.p95_ms is not None and r.requests_per_second > 0
    assert r.completion_tokens_per_second is not None
    assert json.loads((tmp_path / "b3.json").read_text())[0]["engine"] == "stub"
