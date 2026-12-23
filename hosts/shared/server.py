"""The small web server behind both demo hosts. For demonstration only, not a template for one.

What matters here: the browser talks to this server only. The Swift key and the signing secret stay
in this process, and the page never receives them.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from swift_client import SwiftClient, SwiftError
from swift_package import Package, PackageError, open_package

PAGE = Path(__file__).with_name("page")
FILES = {
    "/": ("index.html", "text/html"),
    "/page.js": ("page.js", "text/javascript"),
    "/page.css": ("page.css", "text/css"),
}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self';"
    " connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
VERSION = "demo-1"
LANGUAGES = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिन्दी", "ta": "தமிழ்"}
#: The demonstration can load an old package, to show what happens.
PACKAGES = ("current", "expired")
CHECK_EVERY = 5.0


@dataclass(frozen=True)
class Host:
    key: str
    name: str
    #: Fictional signed-in people: id to (label, work roles). A real host uses its own sign-in.
    users: dict[str, tuple[str, list[str]]]
    #: Button label to the context it sends.
    tasks: dict[str, dict[str, str]]
    _checked: dict[str, tuple[float, dict[str, Any]]] = field(default_factory=dict)

    @property
    def folder(self) -> Path:
        return Path(os.environ.get("DEMO_HOSTS_DIR", "/run/demo-hosts")) / self.key

    def client(self) -> SwiftClient:
        try:
            saved = json.loads((self.folder / "credentials.json").read_text())
        except (OSError, ValueError) as exc:
            raise SwiftError("demo_data_missing") from exc
        url = os.environ.get("SWIFT_API_URL", "http://api:8000")
        return SwiftClient(url, version=VERSION, **saved)

    # ------------------------------------------------------------ the two modes

    def live(self, user: str, language: str, context: dict[str, str]) -> dict[str, Any]:
        """Model B: ask Swift each time."""
        return self.client().ask(f"{self.key}-{user}", self.users[user][1], language, **context)

    def offline(self, which: str, language: str, context: dict[str, str]) -> dict[str, Any]:
        """Model A: read the package on this server, after every check has passed."""
        client = self.client()
        try:
            data = (self.folder / f"{which}.zip").read_bytes()
            trusted = json.loads((self.folder / "trusted-keys.json").read_text())
        except (OSError, ValueError) as exc:
            raise SwiftError("demo_data_missing") from exc
        package = open_package(data, trusted, client.tenant)
        status = self._status(client, package)
        if not status.get("usable", True):
            raise PackageError("key_revoked" if status["key_revoked"] else status["status"])
        reply = package.find(language, **context)
        return reply | {"package": {"expires_at": package.manifest["expires_at"],
                                    "status": status.get("status", "unknown")}}  # fmt: skip

    def _status(self, client: SwiftClient, package: Package) -> dict[str, Any]:
        """Ask Swift whether the package may still be used. Without a connection, the last answer
        counts, and the expiry in the package is the limit."""
        at, last = self._checked.get(package.id, (0.0, {}))
        if time.monotonic() - at > CHECK_EVERY or not last:
            try:
                last = client.report_package(package.id)
            except SwiftError as exc:
                print(f"{self.key}: package status not checked: {exc.code}", file=sys.stderr)
            self._checked[package.id] = (time.monotonic(), last)
        return last

    # ------------------------------------------------------------ what the page may ask

    def settings(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "users": {k: label for k, (label, _) in self.users.items()},
            "tasks": list(self.tasks),
            "languages": LANGUAGES,
        }

    def answer(self, body: dict[str, Any]) -> dict[str, Any]:
        user, language, which = body.get("user"), body.get("language"), body.get("package")
        question = str(body.get("question") or "").strip()[:500]
        task = body.get("task")
        if user not in self.users or language not in LANGUAGES or which not in (None, *PACKAGES):
            return {"error": "bad_request"}
        if not question and task not in self.tasks:
            return {"error": "bad_request"}
        context = {"query": question} if question else self.tasks[str(task)]
        try:
            if which:
                if question:  # a package has no search
                    return {"error": "no_search_in_package"}
                return self.offline(str(which), language, context)
            return self.live(str(user), language, context)
        except (SwiftError, PackageError) as exc:
            print(f"{self.key}: refused: {exc.code}", file=sys.stderr)
            return {"error": exc.code}


def serve(host: Host) -> None:
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "demo", ""

        def _send(self, status: int, kind: str, data: bytes) -> None:
            self.send_response(status)
            for name, value in HEADERS.items():
                self.send_header(name, value)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, value: object, status: int = 200) -> None:
            self._send(status, "application/json", json.dumps(value).encode())

        def do_GET(self) -> None:
            if self.path == "/settings":
                self._json(host.settings())
            elif self.path in FILES:
                name, kind = FILES[self.path]
                self._send(200, kind, (PAGE / name).read_bytes())
            else:
                self._json({"error": "not_found"}, 404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            json_body = self.headers.get("Content-Type", "").startswith("application/json")
            if self.path != "/ask" or not json_body or not 0 < length <= 10_000:
                self._json({"error": "bad_request"}, 400)
                return
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._json({"error": "bad_request"}, 400)
                return
            self._json(host.answer(body))

        def log_message(self, *_: object) -> None:
            """Requests are not logged: questions may hold anything."""

    port = int(os.environ.get("PORT", "8090"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104  in a container
