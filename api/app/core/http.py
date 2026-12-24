"""What both web apps share: correlation ids, access logs, response headers and error bodies."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Callable, Mapping
from weakref import WeakKeyDictionary

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from opentelemetry.trace import Span, SpanKind
from sqlalchemy.orm.exc import StaleDataError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import telemetry
from app.core.errors import DomainError
from app.core.logs import correlation_id

log = logging.getLogger("swift.http")
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
MAX_BODY = 1024 * 1024  # files go straight to object storage, so requests are small


class Gate:
    """Lets a fixed number of requests in, fewer than there are threads and connections.

    A request keeps its database connection while its answer waits for a thread. Without a limit,
    every thread can end up waiting for a connection, and nobody can give one back.
    Requests that wait for another system have places of their own, so that one client's sign-in
    service that hangs does not stop the others' work.
    """

    def __init__(
        self,
        app: ASGIApp,
        at_once: int,
        slow_at_once: int = 1,
        slow: tuple[str, ...] = (),
        patience: float = 10,
    ) -> None:
        self.app, self.sizes, self.slow, self.patience = (
            app,
            (at_once, slow_at_once),
            slow,
            patience,
        )
        self.places: WeakKeyDictionary[asyncio.AbstractEventLoop, list[asyncio.Semaphore]] = (
            WeakKeyDictionary()
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Health checks stay outside: a busy process is not a broken one.
        if scope["type"] != "http" or scope["path"].startswith("/api/health/"):
            await self.app(scope, receive, send)
            return
        loop = asyncio.get_running_loop()
        if loop not in self.places:
            self.places[loop] = [asyncio.Semaphore(n) for n in self.sizes]
        places = self.places[loop][bool(self.slow) and scope["path"].startswith(self.slow)]
        try:
            async with asyncio.timeout(self.patience):
                await places.acquire()
        except TimeoutError:
            busy = _body(503, "unavailable", "Many people are here now", {"Retry-After": "5"})
            await busy(scope, receive, send)
            return
        inside = True

        def leave() -> None:
            nonlocal inside
            if inside:
                inside = False
                places.release()

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                leave()  # the work is committed; a slow phone must not keep others out
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            leave()


class Shell:
    """A plain ASGI middleware, so the context variable is visible to every handler."""

    def __init__(self, app: ASGIApp, headers: Mapping[str, str]) -> None:
        self.app, self.headers = app, headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"x-correlation-id", b"").decode("latin-1")
        cid = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid.uuid4())
        token = correlation_id.set(cid)
        started, status, replied = time.perf_counter(), 500, False

        async def wrapped(message: Message) -> None:
            nonlocal status, replied
            if message["type"] == "http.response.start":
                status, replied = message["status"], True
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers.setdefault(name, value)
                headers["X-Correlation-Id"] = cid
            await send(message)

        received = 0

        async def limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY:
                raise HTTPException(413, "The request is too large")
            return message

        try:
            with telemetry.span("request", SpanKind.SERVER) as current:
                try:
                    await self.app(scope, limited, wrapped)
                except Exception as exc:
                    # Handled here, not in an exception handler, so the reply keeps headers and
                    # its id.
                    tenant = scope.get("state", {}).get("tenant_id")
                    log.error("unhandled error", exc_info=exc, extra={"tenant_id": tenant})
                    telemetry.count_error(exc)
                    telemetry.failed(current, exc)
                    if replied:
                        raise
                    message = "Something went wrong. Quote the reference if you ask for help."
                    await _body(500, "internal", message)(scope, receive, wrapped)
                finally:
                    self._finish(scope, status, time.perf_counter() - started, current)
        finally:
            correlation_id.reset(token)

    @staticmethod
    def _finish(scope: Scope, status: int, took: float, current: Span) -> None:
        # The pattern, not the address: addresses can hold ids and search terms.
        route = getattr(scope.get("route"), "path", "unmatched")
        # A caller can invent methods, and each would become a series of its own.
        method = scope["method"] if scope["method"] in METHODS else "other"
        tenant = scope.get("state", {}).get("tenant_id")
        work = telemetry.database_work()
        log.info(
            "request",
            extra={
                "method": method,
                "route": route,
                "status": status,
                "ms": round(took * 1000),
                "queries": work.queries,
                "db_ms": round(work.seconds * 1000),
                "tenant_id": tenant,
            },
        )
        telemetry.HTTP.labels(method, route, f"{status // 100}xx").observe(took)
        current.update_name(f"{method} {route}")
        current.set_attributes({"http.route": route, "http.response.status_code": status})
        if tenant:
            current.set_attribute("tenant_id", tenant)


def _body(
    status: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
    fields: list[str] | None = None,
) -> JSONResponse:
    content = {
        "code": code,
        "message": message,
        "correlation_id": correlation_id.get(),
        "fields": fields or [],
    }
    return JSONResponse(content, status, headers=headers)


def _own_form(request: Request) -> Callable[[DomainError], Response] | None:
    """Some routes follow a standard with its own form of error (see ``ScimRoute``)."""
    return getattr(request.scope.get("route"), "tell", None)


def install(app: FastAPI, headers: Mapping[str, str]) -> None:
    @app.exception_handler(DomainError)
    async def domain(request: Request, exc: DomainError) -> Response:
        if tell := _own_form(request):
            return tell(exc)
        return _body(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(StaleDataError)
    async def stale(_: Request, exc: StaleDataError) -> JSONResponse:
        return _body(409, "stale", "Someone else changed this. Reload and try again.")

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> Response:
        if tell := _own_form(request):
            return tell(DomainError("The request is not valid"))
        # Field names only. The rejected values may be passwords.
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        return _body(422, "invalid", "Check the highlighted fields", fields=fields)

    @app.exception_handler(HTTPException)
    async def http(_: Request, exc: HTTPException) -> JSONResponse:
        codes = {404: "not_found", 405: "method_not_allowed", 413: "too_large"}
        messages = {404: "Not found", 405: "Not allowed", 413: "The request is too large"}
        return _body(
            exc.status_code,
            codes.get(exc.status_code, "http_error"),
            messages.get(exc.status_code, "The request failed"),
            exc.headers,
        )

    app.add_middleware(Shell, headers=headers)


COMMON = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
