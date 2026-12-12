"""Serving hosted learning content and receiving its progress.

These endpoints are called by the content itself (inside a sandboxed frame), so they cannot use
the learner's session. They authenticate with the short-lived launch token in the address.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.api.deps import DB
from app.core.errors import Forbidden, NotFound
from app.models import LmsAttempt, LmsItem, LmsPackage, User
from app.services.lms import packages, runtime, tracking

router = APIRouter(tags=["learning-player"], include_in_schema=False)

CONTENT_HEADERS = {
    # An opaque origin: the content cannot read the learner's session or call the API as them.
    "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-popups allow-modals",
    "X-Frame-Options": "SAMEORIGIN",
    "Access-Control-Allow-Origin": "*",
    "Cache-Control": "private, max-age=3600",
}
CORS_OPEN = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": (
        "Authorization, Content-Type, X-Experience-API-Version, If-Match, If-None-Match"
    ),
    "Access-Control-Max-Age": "600",
}
MAX_CMI_BYTES = 256 * 1024


def _attempt(db: DB, token: str) -> tuple[LmsAttempt, dict]:
    claims = runtime.read_launch_token(token)
    att = db.get(LmsAttempt, claims["att"])
    if att is None or att.user_id != claims["sub"] or att.tenant_id != claims["tenant"]:
        raise Forbidden("This launch link is no longer valid")
    return att, claims


def _package(db: DB, att: LmsAttempt) -> LmsPackage:
    item = db.get(LmsItem, att.item_id)
    pkg = db.get(LmsPackage, item.package_id) if item and item.package_id else None
    if pkg is None:
        raise NotFound("Package missing")
    return pkg


def _stored_cmi(att: LmsAttempt) -> dict[str, str]:
    return dict(att.data.get("cmi", {}))


@router.get("/lms/play/{token}/{path:path}")
def play(token: str, path: str, db: DB) -> Response:
    att, claims = _attempt(db, token)
    pkg = _package(db, att)
    body, media = packages.read_file(pkg, path or pkg.launch_path)
    if media in {"text/html", "application/xhtml+xml"} or path.lower().endswith((".htm", ".html")):
        user = db.get(User, att.user_id)
        cmi = runtime.initial_cmi(
            _stored_cmi(att),
            learner_id=att.user_id,
            learner_name=user.display_name if user else "Learner",
        )
        body = runtime.inject_shim(body, track_url=f"/api/lms/play/{token}/__track", cmi=cmi)
        media = "text/html"
    return Response(body, media_type=media, headers=CONTENT_HEADERS)


@router.post("/lms/play/{token}/__track")
async def track(token: str, request: Request, db: DB) -> JSONResponse:
    att, _ = _attempt(db, token)
    raw = await request.body()
    if len(raw) > MAX_CMI_BYTES:
        return JSONResponse({"ok": False}, status_code=413, headers=CORS_OPEN)
    try:
        payload = json.loads(raw or b"{}")
        posted = {
            str(k): str(v)
            for k, v in (payload.get("cmi") or {}).items()
            if str(k).startswith("cmi.")
        }
    except (ValueError, AttributeError):
        return JSONResponse({"ok": False}, status_code=400, headers=CORS_OPEN)
    merged = {**_stored_cmi(att), **posted}
    outcome = runtime.outcome_from_cmi(merged)
    att.data = {**att.data, "cmi": merged}
    status = outcome["status"]
    if att.status in tracking.DONE and status == "incomplete":
        status = att.status  # reopening finished content must not undo the result
    tracking.apply_outcome(
        db,
        att,
        status=status,
        score=outcome["score"],
        seconds=max(att.seconds, outcome["seconds"]),
    )
    db.commit()
    return JSONResponse({"ok": True, "status": status}, headers=CORS_OPEN)


# ---------------------------------------------------------------------------- xAPI / cmi5


def _statements(body: Any) -> list[dict]:
    items = body if isinstance(body, list) else [body]
    return [s for s in items if isinstance(s, dict)]


@router.get("/lms/xapi/{token}/about")
def xapi_about(token: str) -> JSONResponse:
    return JSONResponse({"version": ["1.0.3"]}, headers=CORS_OPEN)


@router.api_route("/lms/xapi/{token}/statements", methods=["POST", "PUT"])
async def xapi_statements(token: str, request: Request, db: DB) -> JSONResponse:
    att, _ = _attempt(db, token)
    try:
        body = json.loads(await request.body() or b"[]")
    except ValueError:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400, headers=CORS_OPEN)
    ids = []
    for stmt in _statements(body):
        stmt.setdefault("id", str(uuid4()))
        ids.append(stmt["id"])
        tracking.record_statement(db, att, stmt)
    db.commit()
    return JSONResponse(ids, headers=CORS_OPEN)


@router.get("/lms/xapi/{token}/statements")
def xapi_read_statements(token: str, db: DB) -> JSONResponse:
    _attempt(db, token)
    return JSONResponse({"statements": [], "more": ""}, headers=CORS_OPEN)


@router.api_route("/lms/xapi/{token}/activities/state", methods=["GET", "PUT", "POST", "DELETE"])
async def xapi_state(token: str, request: Request, db: DB) -> Response:
    att, _ = _attempt(db, token)
    state = dict(att.data.get("xapi_state", {}))
    key = request.query_params.get("stateId")
    if request.method == "GET":
        if key is None:
            return JSONResponse(list(state), headers=CORS_OPEN)
        if key not in state:
            return Response(status_code=404, headers=CORS_OPEN)
        return Response(state[key], media_type="application/json", headers=CORS_OPEN)
    if request.method == "DELETE":
        state.pop(key, None) if key else state.clear()
    elif key:
        value = (await request.body()).decode("utf-8", "replace")
        if len(value) > MAX_CMI_BYTES:
            return Response(status_code=413, headers=CORS_OPEN)
        state[key] = value
    att.data = {**att.data, "xapi_state": state}
    db.commit()
    return Response(status_code=204, headers=CORS_OPEN)


@router.post("/lms/cmi5/{token}/fetch")
def cmi5_fetch(token: str, db: DB) -> JSONResponse:
    _attempt(db, token)
    # The launch token already authenticates every call, so the value is only a placeholder
    # for content that insists on sending an Authorization header.
    return JSONResponse({"auth-token": "c3dpZnQ6bG1z"}, headers=CORS_OPEN)
