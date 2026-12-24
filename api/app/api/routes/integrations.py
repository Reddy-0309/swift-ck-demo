"""LTI 1.3 launches from a client's learning system, and webhooks to its other systems."""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import uuid
from html import escape
from typing import Annotated, Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.deps import DB, CurrentUser, client_ip, needs, public, require_origin
from app.api.routes.auth import agent, sign_in_out
from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import DomainError, Invalid
from app.schemas import integrations as i
from app.schemas.learn import Made
from app.services import auth, limits, lti, webhooks

router = APIRouter(prefix="/api", tags=["integrations"])
COOKIE = "__Host-swift_lti"
Held = Annotated[str | None, Cookie(alias=COOKIE)]
ADMIN = needs(Cap.SSO_MANAGE)


# ---------------------------------------------------------------------------- LTI settings


@router.get("/lti", dependencies=ADMIN)
def lti_setup(db: DB) -> i.LtiSetup:
    return lti.shown(db)


@router.post("/lti", status_code=201, dependencies=ADMIN)
def new_platform(body: i.PlatformIn, who: CurrentUser) -> Made:
    auth.require_recent(who)
    lti.check_addresses(body)
    with session_scope(who.tenant_id) as db:
        return Made(id=lti.save(db, who, None, body))


@router.put("/lti/{platform_id}", dependencies=ADMIN)
def change_platform(platform_id: uuid.UUID, body: i.PlatformIn, who: CurrentUser) -> Made:
    auth.require_recent(who)
    lti.check_addresses(body)
    with session_scope(who.tenant_id) as db:
        return Made(id=lti.save(db, who, platform_id, body))


@router.post(
    "/lti-classes/{roster_id}/people", status_code=202, dependencies=needs(Cap.ENROLMENT_MANAGE)
)
def read_people(roster_id: uuid.UUID, db: DB) -> None:
    lti.ask_people(db, roster_id)


# ---------------------------------------------------------------------------- launches


async def _form(request: Request) -> dict[str, str]:
    """A posted form. These routes take no files, so no parser for them is needed."""
    body = (await request.body()).decode("utf-8", "replace")
    try:
        return dict(parse_qsl(body, keep_blank_values=True, max_num_fields=50))
    except ValueError as exc:
        raise Invalid("The form is not valid") from exc


Posted = Annotated[dict[str, str], Depends(_form)]
SENT = ("iss", "login_hint", "client_id", "lti_message_hint", "target_link_uri")


def _framed(request: Request) -> bool:
    return request.headers.get("sec-fetch-dest") in ("iframe", "frame", "embed", "object")


def _site(url: str) -> str:
    """The origin, for a security policy. Nothing that could add to the policy gets through."""
    place = urlsplit(url)
    origin = f"{place.scheme}://{place.netloc}"
    return origin if re.fullmatch(r"https?://[A-Za-z0-9.-]+(:[0-9]+)?", origin) else "'none'"


def _page(title: str, body: str, *, frame: str, policy: str = "") -> HTMLResponse:
    """A page without the application, because a learning system may show it in a frame."""
    look = "body{font:1rem/1.6 system-ui,sans-serif;margin:1.5rem;color:#1c2430;background:#fff}h1{font-size:1.25rem}a,button{display:inline-block;font:inherit;padding:.6rem 1rem;border:1px solid #1c4e80;border-radius:.375rem;background:#1c4e80;color:#fff}label{display:flex;gap:.75rem;align-items:center;min-height:2.75rem}input{width:1.25rem;height:1.25rem}"  # noqa: E501
    digest = base64.b64encode(hashlib.sha256(look.encode()).digest()).decode()
    rules = f"default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; {policy}"
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{look}</style></head>"
        f"<body><main><h1>{escape(title)}</h1>{body}</main></body></html>",
        headers={
            "Content-Security-Policy": f"{rules}frame-ancestors {frame}",
            # frame-ancestors says it precisely; the older header can only say no.
            "X-Frame-Options": "",
            # With no-referrer a browser sends "Origin: null" with the form of this page, and
            # require_origin would refuse it.
            "Referrer-Policy": "same-origin",
        },
    )


def _go(org: str, request: Request, sent: dict[str, str]) -> Response:
    limits.hit(limits.LAUNCH_IP, client_ip(request))
    selecting = urlsplit(sent["target_link_uri"]).path.endswith("/select")
    if _framed(request) and not selecting:
        # Browsers may not keep our cookies in a frame, so the course opens in its own window.
        again = escape(f"{request.url.path}?{urlencode(sent)}")
        link = f'<p><a href="{again}" target="_blank" rel="noopener">Open the course</a></p>'
        return _page("The course opens in its own window", link, frame=_site(sent["iss"]))
    url, cookie = lti.login(
        org, issuer=sent["iss"], client_id=sent["client_id"] or None,
        login_hint=sent["login_hint"], message_hint=sent["lti_message_hint"],
    )  # fmt: skip
    response = RedirectResponse(url, 303)
    # The learning system sends the browser back with a form from its own site, so a cookie that
    # is limited to our site would not come along. In a frame it is kept for that site alone.
    kept = f"{COOKIE}={cookie}; Max-Age=600; Path=/; Secure; HttpOnly; SameSite=None"
    response.headers.append("set-cookie", kept + ("; Partitioned" if _framed(request) else ""))
    return response


def _forget(response: Response, request: Request) -> None:
    gone = f'{COOKIE}=""; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=None'
    response.headers.append("set-cookie", gone + ("; Partitioned" if _framed(request) else ""))


@router.get("/lti/{org}/login", dependencies=public("The learning system announces a launch"))
def lti_login_get(org: str, request: Request) -> Response:
    return _go(org, request, {n: request.query_params.get(n, "")[:4000] for n in SENT})


@router.post("/lti/{org}/login", dependencies=public("The learning system announces a launch"))
def lti_login(org: str, request: Request, form: Posted) -> Response:
    return _go(org, request, {n: form.get(n, "")[:4000] for n in SENT})


@router.post(
    "/lti/{org}/launch",
    status_code=303,
    dependencies=public("The signed statement, the state and the cookie are the proof"),
)
def lti_launch(org: str, request: Request, form: Posted, cookie: Held = None) -> Response:
    try:
        limits.hit(limits.LAUNCH_IP, client_ip(request))
        token, state = form.get("id_token", ""), form.get("state", "")
        chooses = lti.launch(org, token=token, state=state, cookie=cookie or "")
    except DomainError as exc:
        if _framed(request):
            text = f"<p>{escape(exc.message)}. Code: {escape(exc.code)}</p>"
            return _page("This did not open", text, frame=_site(request.headers.get("origin", "")))
        problem = urlencode({"problem": exc.code})
        return RedirectResponse(f"{get_settings().app_origin}/lti?{problem}", 303)
    page = f"/api/lti/{org}/select" if chooses else "/lti"
    return RedirectResponse(get_settings().app_origin + page, 303)


@router.get("/lti/{org}/select", dependencies=public("The cookie of the launch is the proof"))
def lti_select(org: str, cookie: Held = None) -> HTMLResponse:
    site, courses = lti.choices(org, cookie or "")
    listed = "".join(
        f'<label><input type="radio" name="course" value="{c.id}" required>'
        f'<span lang="{escape(c.language)}" dir="auto">{escape(c.title)}</span></label>'
        for c in courses
    )
    form = f'<form method="post">{listed}<p><button>Use this course</button></p></form>'
    body = form if courses else "<p>No course is published yet.</p>"
    return _page("Choose a course", body, frame=_site(site), policy="form-action 'self'; ")


@router.post(
    "/lti/{org}/select",
    dependencies=[*public("The cookie of the launch is the proof"), Depends(require_origin)],
)
def lti_choose(org: str, request: Request, form: Posted, cookie: Held = None) -> HTMLResponse:
    try:
        course = uuid.UUID(form.get("course", ""))
    except ValueError as exc:
        raise Invalid("Choose a course") from exc
    site, _ = lti.choices(org, cookie or "")
    url, signed = lti.choose(org, cookie or "", course)
    once = secrets.token_urlsafe(16)
    body = (
        f'<form id="f" method="post" action="{escape(url)}">'
        f'<input type="hidden" name="JWT" value="{escape(signed)}">'
        "<p><button>Go back to the learning system</button></p></form>"
        f"<script nonce=\"{once}\">document.getElementById('f').submit()</script>"
    )
    policy = f"script-src 'nonce-{once}'; form-action {_site(url)}; "
    page = _page("The course was chosen", body, frame=_site(site), policy=policy)
    _forget(page, request)
    return page


@router.get("/lti/{org}/keys", dependencies=public("Public keys, for learning systems"))
def lti_keys(org: str) -> dict[str, Any]:
    return lti.keys(org)


@router.post("/lti/finish", dependencies=[*public("Uses the cookie"), Depends(require_origin)])
def lti_finish(request: Request, response: Response, cookie: Held = None) -> i.LtiFinish:
    limits.hit(limits.SIGN_IN_IP, client_ip(request))
    course_id, entered = lti.finish(cookie or "", user_agent=agent(request))
    _forget(response, request)
    return i.LtiFinish(course_id=course_id, sign_in=sign_in_out(response, entered))


# ---------------------------------------------------------------------------- webhooks


@router.get("/webhooks", dependencies=ADMIN)
def hooks(db: DB) -> list[i.WebhookOut]:
    return webhooks.listing(db)


@router.post("/webhooks", status_code=201, dependencies=ADMIN)
def new_hook(body: i.WebhookIn, who: CurrentUser) -> i.WebhookMade:
    webhooks.check_address(body.url)
    with session_scope(who.tenant_id) as db:
        return webhooks.create(db, who, body)


@router.put("/webhooks/{webhook_id}", status_code=204, dependencies=ADMIN)
def change_hook(webhook_id: uuid.UUID, body: i.WebhookIn, who: CurrentUser) -> None:
    webhooks.check_address(body.url)
    with session_scope(who.tenant_id) as db:
        webhooks.change(db, who, webhook_id, body)


@router.delete("/webhooks/{webhook_id}", status_code=204, dependencies=ADMIN)
def remove_hook(webhook_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    webhooks.remove(db, who, webhook_id)


@router.post("/webhooks/{webhook_id}/secret", dependencies=ADMIN)
def new_secret(webhook_id: uuid.UUID, who: CurrentUser, db: DB) -> i.WebhookMade:
    return webhooks.new_secret(db, who, webhook_id)


@router.post("/webhooks/{webhook_id}/test", status_code=202, dependencies=ADMIN)
def test_hook(webhook_id: uuid.UUID, db: DB) -> None:
    webhooks.test(db, webhook_id)


@router.post("/webhook-deliveries/{delivery_id}/again", status_code=202, dependencies=ADMIN)
def send_again(delivery_id: uuid.UUID, db: DB) -> None:
    webhooks.again(db, delivery_id)
