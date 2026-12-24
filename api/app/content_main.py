"""The content gateway: a separate app on a separate origin for uploaded packages.

Each package has its own host name, so one package cannot reach another, the app or the API.
This process has its own database role and its own storage key, and holds no platform secret.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy import Engine

from app.adapters.storage import S3Storage
from app.core import telemetry
from app.core.config import DEV_MARKER, ConfigError, StorageSettings, portal_address
from app.core.db import TenantSession, build_engine, session_scope
from app.core.errors import Forbidden, Invalid, NotFound, Unauthenticated
from app.core.http import COMMON, install
from app.core.logs import configure_logging
from app.repositories import learn as repo
from app.services.learn import tracking
from app.services.learn.tracking import Opened

COOKIE = "__Host-launch"
SHELL = Path(__file__).parent / "player"


class ContentSettings(StorageSettings):
    """Only what this process needs. It is never given the platform's secrets."""

    environment: str = "production"
    app_origin: str
    portal_domain: str = ""
    content_database_url: SecretStr
    #: Reads the content bucket and nothing else.
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _check(self) -> ContentSettings:
        if self.environment == "production":
            values = {
                "SCK_CONTENT_DATABASE_URL": self.content_database_url,
                "SCK_S3_ACCESS_KEY": self.s3_access_key,
                "SCK_S3_SECRET_KEY": self.s3_secret_key,
            }
            wrong = [
                n
                for n, v in values.items()
                if not v.get_secret_value() or DEV_MARKER in v.get_secret_value()
            ]
            if not self.app_origin.startswith("https://"):
                wrong.append("SCK_APP_ORIGIN")
            if wrong:
                raise ConfigError("Refusing to start. Missing or weak: " + ", ".join(wrong))
        return self


def frames(settings: ContentSettings) -> str:
    """The sites that may show a package: the app, and the portals of the clients."""
    any_portal = portal_address(settings.app_origin, settings.portal_domain, "*")
    return " ".join(dict.fromkeys([settings.app_origin, any_portal]))


def headers(around: str) -> dict[str, str]:
    return {
        **COMMON,
        # Authoring tools need inline script and eval. What protects us is the separate origin.
        "Content-Security-Policy": (
            "sandbox allow-scripts allow-same-origin allow-forms allow-popups allow-modals "
            "allow-downloads; "
            "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; connect-src 'self'; "
            f"object-src 'none'; base-uri 'self'; frame-ancestors 'self' {around}"
        ),
        "Cross-Origin-Resource-Policy": "same-origin",
        "Cache-Control": "no-store",
    }


# ---------------------------------------------------------------------------- one request


class Gateway:
    """The pieces that every request shares."""

    def __init__(self, settings: ContentSettings) -> None:
        self.settings = settings
        self.engine: Engine = build_engine(settings.content_database_url.get_secret_value())
        self.storage = S3Storage(settings.s3_bucket_content, settings)

    @contextmanager
    def session(self, request: Request) -> Iterator[tuple[TenantSession, Opened]]:
        found = tracking.split_secret(request.cookies.get(COOKIE, ""))
        if found is None:
            raise Unauthenticated("This package is closed. Open it again from the course.")
        tenant, launch_id, digest = found
        with session_scope(tenant, self.engine) as db:
            request.state.tenant_id = tenant
            yield db, tracking.opened(db, launch_id, digest, label(request))


def label(request: Request) -> str:
    return request.headers.get("host", "").split(".", 1)[0].lower()


def _gateway(request: Request) -> Gateway:
    gateway: Gateway = request.app.state.gateway
    return gateway


def same_origin(request: Request) -> None:
    """The cookie is sent from other sites too, so every write must come from this host."""
    origin = request.headers.get("origin", "")
    if origin.split("://", 1)[-1].lower() != request.headers.get("host", "").lower():
        raise Forbidden("This request came from an unexpected address", code="bad_origin")


type Call = Iterator[tuple[TenantSession, Opened]]


def _reading(request: Request, g: Annotated[Gateway, Depends(_gateway)]) -> Call:
    with g.session(request) as found:
        yield found


def _writing(request: Request, g: Annotated[Gateway, Depends(_gateway)]) -> Call:
    same_origin(request)
    with g.session(request) as found:
        yield found


Gate = Annotated[Gateway, Depends(_gateway)]
Reading = Annotated[tuple[TenantSession, Opened], Depends(_reading, scope="function")]
Writing = Annotated[tuple[TenantSession, Opened], Depends(_writing, scope="function")]
router = APIRouter()


@router.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------- the player


@router.get("/launch")
def launch(request: Request, g: Gate, code: str = "") -> Response:
    found = tracking.split_secret(code)
    if found is None:
        raise Unauthenticated("This package is closed. Open it again from the course.")
    tenant, launch_id, digest = found
    with session_scope(tenant, g.engine) as db:
        cookie = tracking.redeem(db, launch_id, digest, label(request))
    reply = RedirectResponse("/player", 303)
    # The frame can count as third-party. Partitioned ties the cookie to the app around it.
    reply.headers["Set-Cookie"] = (
        f"{COOKIE}={cookie}; Path=/; HttpOnly; Secure; SameSite=None; Partitioned"
    )
    return reply


@router.get("/player")
def player(at: Reading, g: Gate) -> Response:
    policy = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        f"frame-src 'self'; base-uri 'none'; frame-ancestors {frames(g.settings)}"
    )
    return Response(
        (SHELL / "index.html").read_bytes(),
        headers={"Content-Security-Policy": policy},
        media_type="text/html",
    )


@router.get("/player.js")
def player_script() -> Response:
    return Response((SHELL / "player.js").read_bytes(), media_type="text/javascript")


@router.get("/player.css")
def player_style() -> Response:
    return Response((SHELL / "player.css").read_bytes(), media_type="text/css")


@router.get("/player/data")
def player_data(request: Request, at: Reading, g: Gate) -> dict[str, Any]:
    db, here = at
    ware, session = here.ware, here.launch
    states = (
        {x.item_id: x for x in repo.package_states(db, session.attempt_id)}
        if session.attempt_id
        else {}
    )
    items = []
    for i, item in enumerate(ware.items):
        state = states.get(item["id"])
        query = item["query"]
        if ware.standard in ("xapi", "cmi5"):
            query = _xapi_query(request, here, item, i, query)
        items.append(
            {
                "title": item["title"],
                "src": f"/pkg/{quote(item['path'])}{query}",
                "tracked": item["tracked"],
                "data": item["data"],
                "mastery": item["mastery"],
                "threshold": item["threshold"],
                "completed": bool(state and state.completed),
                "seconds": state.seconds if state else 0,
                "values": state.values
                if state and ware.standard in ("scorm12", "scorm2004")
                else {},
            }
        )
    return {
        "standard": ware.standard,
        "title": ware.title,
        "language": session.language,
        "app_origins": [
            g.settings.app_origin,
            portal_address(g.settings.app_origin, g.settings.portal_domain, session.tenant_id),
        ],
        "learner": {"id": session.viewer_ref, "name": session.viewer_name},
        "items": items,
    }


def _xapi_query(request: Request, here: Opened, item: dict[str, Any], i: int, query: str) -> str:
    """No secret and no name: the cookie is what counts, and the account is a pseudonym."""
    # TLS ends at a proxy in front, so the request itself always looks like plain HTTP.
    scheme = urlsplit(request.app.state.gateway.settings.app_origin).scheme
    origin = f"{scheme}://{request.headers['host']}"
    actor = {
        "objectType": "Agent",
        "account": {"homePage": request.app.state.gateway.settings.app_origin,
                    "name": here.launch.viewer_ref},
    }  # fmt: skip
    values = {
        "endpoint": f"{origin}/xapi/{i}/",
        "actor": json.dumps(actor),
        "registration": str(here.launch.attempt_id or here.launch.id),
    }
    if here.ware.standard == "cmi5":
        values |= {"fetch": f"{origin}/xapi/{i}/fetch", "activityId": item["id"]}
    else:
        values |= {"auth": "Basic cGxhY2Vob2xkZXI=", "activity_id": item["id"]}
    path, _, fragment = query.partition("#")
    joined = f"{path}&{urlencode(values)}" if path else f"?{urlencode(values)}"
    return joined + (f"#{fragment}" if fragment else "")


class CommitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: int = Field(ge=0, le=1000)
    seq: int = Field(ge=1, le=10_000_000)
    values: dict[str, str]


def _item(at: Opened, index: int) -> dict[str, Any]:
    if not 0 <= index < len(at.ware.items):
        raise NotFound("Not part of this package")
    return dict(at.ware.items[index])


@router.post("/player/commit")
def commit(body: CommitIn, at: Writing) -> dict[str, bool]:
    db, here = at
    if here.ware.standard not in ("scorm12", "scorm2004"):
        raise Invalid("This package reports in another way", code="wrong_standard")
    return {
        "saved": tracking.commit(
            db, here, _item(here, body.item), seq=body.seq, values=body.values
        )
    }  # fmt: skip


# ---------------------------------------------------------------------------- package files


@router.api_route("/pkg/{path:path}", methods=["GET", "HEAD"])
def package_file(path: str, request: Request, g: Gate) -> Response:
    if request.headers.get("service-worker"):
        raise Forbidden("Service workers are not allowed", code="no_service_workers")
    with g.session(request) as (db, at):
        row = repo.file(db, at.ware.id, path)
        if row is None:
            raise NotFound("Not found")
        key = f"{db.tenant_id}/packages/{at.ware.id}/{row.path}"
        size, kind = row.size, row.media_type
    # The connection is back in the pool before the first byte leaves.
    head = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=600"}
    start, end, status = 0, size - 1, 200
    if span := re.fullmatch(r"bytes=(\d{0,15})-(\d{0,15})", request.headers.get("range", "")):
        if span[1]:
            start, end = int(span[1]), min(int(span[2] or size - 1), size - 1)
        elif span[2]:
            start = max(0, size - int(span[2]))
        if start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        head["Content-Range"], status = f"bytes {start}-{end}/{size}", 206
    head["Content-Length"] = str(max(0, end - start + 1))
    if request.method == "HEAD" or size == 0:
        return Response(status_code=status, headers=head, media_type=kind)
    chunks = g.storage.read(key, start, end) if status == 206 else g.storage.read(key)
    return StreamingResponse(chunks, status, headers=head, media_type=kind)


# ---------------------------------------------------------------------------- xAPI and cmi5

XAPI = {"X-Experience-API-Version": "1.0.3"}


def _json(value: object, status: int = 200) -> Response:
    return Response(
        json.dumps(value, ensure_ascii=False), status, headers=XAPI, media_type="application/json"
    )


async def _raw(request: Request) -> bytes:
    return await request.body()


Raw = Annotated[bytes, Depends(_raw)]


@router.get("/xapi/{index}/about")
def about(index: int, at: Reading) -> Response:
    return _json({"version": ["1.0.3"]})


@router.post("/xapi/{index}/fetch")
def fetch(index: int, at: Writing) -> Response:
    """cmi5 asks for a token here. This one opens nothing."""
    return _json({"auth-token": "cGxhY2Vob2xkZXI="})


@router.api_route("/xapi/{index}/statements", methods=["POST", "PUT"])
def statements(index: int, request: Request, raw: Raw, at: Writing) -> Response:
    db, here = at
    try:
        given = json.loads(raw)
    except ValueError:
        raise Invalid("Send statements as JSON", code="bad_statement") from None
    rows = given if isinstance(given, list) else [given]
    if len(rows) > 200 or not all(isinstance(x, dict) for x in rows):
        raise Invalid("Send statements as JSON", code="bad_statement")
    tracking.record(db, here, _item(here, index), rows)
    if request.method == "PUT":
        return Response(status_code=204, headers=XAPI)
    return _json([str(x.get("id") or uuid.uuid4()) for x in rows])


@router.get("/xapi/{index}/statements")
def no_statements(index: int, at: Reading) -> Response:
    """Statements are not kept, so there are none to read back."""
    return _json({"statements": [], "more": ""})


DOCUMENTS = ("activities/state", "activities/profile", "agents/profile")


def _name(kind: str, request: Request) -> str:
    if kind not in DOCUMENTS:
        raise NotFound("Not found")
    given = request.query_params.get("stateId") or request.query_params.get("profileId") or ""
    if len(given) > 300:
        raise Invalid("The name is too long", code="bad_name")
    return f"{kind}:{given}"


@router.get("/xapi/{index}/{kind:path}")
def read_document(index: int, kind: str, request: Request, at: Reading) -> Response:
    db, here = at
    item, name = _item(here, index), _name(kind, request)
    held = tracking.documents(db, here, item)
    if name.endswith(":"):
        return _json([n.split(":", 1)[1] for n in held if n.startswith(name)])
    if name == "activities/state:LMS.LaunchData" and here.ware.standard == "cmi5":
        return _json(_launch_data(here, item))
    if name not in held:
        return Response(status_code=404, headers=XAPI)
    # Always plain data: a package must not be able to store a page and open it.
    kind_ = held[name]["type"]
    safe = kind_ if kind_.startswith(("application/json", "text/plain")) else "text/plain"
    return Response(held[name]["body"], headers=XAPI, media_type=safe)


def _launch_data(here: Opened, item: dict[str, Any]) -> dict[str, Any]:
    data = {
        "contextTemplate": {
            "extensions": {
                "https://w3id.org/xapi/cmi5/context/extensions/sessionid": str(here.launch.id)
            }
        },
        "launchMode": "Normal" if here.launch.attempt_id else "Browse",
        "moveOn": item["move_on"] or "NotApplicable",
        "launchParameters": item["data"],
    }
    if item["mastery"] is not None:
        data["masteryScore"] = item["mastery"]
    return data


@router.api_route("/xapi/{index}/{kind:path}", methods=["PUT", "POST", "DELETE"])
def write_document(index: int, kind: str, request: Request, raw: Raw, at: Writing) -> Response:
    db, here = at
    item, name = _item(here, index), _name(kind, request)
    if name.endswith(":"):
        raise Invalid("Name the document", code="bad_name")
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid("Send text", code="bad_document") from None
    kept = None if request.method == "DELETE" else body
    kind_ = request.headers.get("content-type", "text/plain")
    if request.method == "POST":  # xAPI merges the top level of two JSON documents
        old = tracking.documents(db, here, item).get(name)
        try:
            before, now = json.loads(old["body"]) if old else {}, json.loads(body)
        except ValueError:
            before, now = None, None
        if isinstance(before, dict) and isinstance(now, dict):
            kept = json.dumps(before | now, ensure_ascii=False)
    tracking.save_document(db, here, item, name, kept, kind_)
    return Response(status_code=204, headers=XAPI)


def create_app() -> FastAPI:
    settings = ContentSettings()
    configure_logging()
    telemetry.configure("content")
    app = FastAPI(title="Swift content gateway", openapi_url=None, docs_url=None, redoc_url=None)
    app.state.gateway = Gateway(settings)
    app.include_router(router)
    install(app, headers(frames(settings)))
    return app
