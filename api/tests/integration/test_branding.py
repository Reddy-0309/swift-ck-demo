"""P4.12: a client's own look. It reaches no other client, and hazards look the same for all."""

from __future__ import annotations

import base64
import uuid
from typing import Any

import pytest

from app.adapters import mail as smtp
from app.core.config import Settings, get_settings
from app.core.db import session_scope
from app.models import MailMessage
from app.services import mail, orgs
from tests.conftest import PASSWORD, make_org, make_user
from tests.team import Team, audit_of, code, ok, run_jobs

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
LOOK = {"brand_colour": "#14532D", "accent_colour": "#7C2D12", "row_version": 0}


@pytest.fixture
def portals(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "portal_domain", "learn.test")


@pytest.fixture
def team(client) -> Team:  # type: ignore[no-untyped-def]
    made = Team(client)
    made.admin = made.reader(None, "client_admin")  # type: ignore[attr-defined]
    return made


def save(team: Team, **change: Any) -> dict[str, Any]:
    now = ok(team.admin("GET", "/api/branding"))
    body = {**LOOK, "row_version": now["row_version"], **change}
    out: dict[str, Any] = ok(team.admin("PUT", "/api/branding", json=body))
    return out


def seen(client: Any, org: str) -> dict[str, Any]:
    out: dict[str, Any] = ok(client()("GET", f"/api/portal/{org}"))
    return out


def test_a_client_sets_its_look(team, client) -> None:
    words = {
        "en": {"heading": "Acme Academy", "welcome": "Learn here.", "help": "Ask HR."},
        "hi": {"heading": "एक्मे अकादमी", "welcome": "", "help": ""},
        "kn": {"heading": "", "welcome": "", "help": ""},
    }
    upload = team.upload(team.admin, "image", "logo.png", PNG)
    out = save(team, logo_upload_id=upload, sender_name="Acme Academy", words=words)
    assert out["sender_name"] == "Acme Academy" and out["portal_url"] is None
    page = seen(client, team.org)
    assert (page["brand_colour"], page["accent_colour"]) == ("#14532D", "#7C2D12")
    assert page["logo_url"] and set(page["words"]) == {"en", "hi"}  # empty ones are not kept
    assert "sender_name" not in page and "logo_upload_id" not in page
    assert ok(team.worker("GET", "/api/portal"))["words"]["en"]["heading"] == "Acme Academy"
    fields = audit_of(team.org, "branding.changed")[-1]["fields"]
    assert fields == ["accent_colour", "brand_colour", "logo_upload_id", "sender_name", "words"]
    r = team.admin("PUT", "/api/branding", json=LOOK)
    assert code(r) == (409, "stale")


def test_a_colour_that_is_hard_to_read_is_refused(team) -> None:
    for change in ({"brand_colour": "#FFD400"}, {"accent_colour": "#88CCEE"}):
        r = team.admin("PUT", "/api/branding", json={**LOOK, **change})
        assert code(r) == (422, "low_contrast")
        better = r.json()["message"].split("Try ")[1].strip(".")
        assert orgs.contrast_with_white(better) >= 4.5
    r = team.admin("PUT", "/api/branding", json={**LOOK, "brand_colour": "red;}"})
    assert r.status_code == 422
    assert ok(team.admin("GET", "/api/branding"))["row_version"] == 0


def test_hazard_colours_cannot_be_changed(team) -> None:
    for name in ("hazard_colour", "danger", "warning_colour", "colours", "css"):
        r = team.admin("PUT", "/api/branding", json={**LOOK, name: "#14532D"})
        assert r.status_code == 422, name


def test_one_clients_look_never_reaches_another(team, client) -> None:
    upload = team.upload(team.admin, "image", "logo.png", PNG)
    save(team, logo_upload_id=upload, sender_name="Acme", words={"en": {"heading": "Acme"}})
    other = Team(client)
    admin = other.reader(None, "client_admin")
    page = seen(client, other.org)
    assert page["words"] == {} and page["logo_url"] is None
    assert page["brand_colour"] != LOOK["brand_colour"]
    assert page["accent_colour"] == page["brand_colour"]
    assert ok(other.worker("GET", "/api/portal"))["words"] == {}
    r = admin("PUT", "/api/branding", json={**LOOK, "logo_upload_id": upload})
    assert r.status_code == 404
    unknown = seen(client, "nobody-here")
    assert (unknown["known"], unknown["name"]) == (False, "")
    assert code(other.worker("PUT", "/api/branding", json=LOOK))[0] == 403


def test_only_a_small_checked_picture_can_be_the_logo(team) -> None:
    text = team.upload(team.author, "document", "a.txt", b"hello")
    r = team.admin("PUT", "/api/branding", json={**LOOK, "logo_upload_id": text})
    assert r.status_code == 404  # somebody else's file
    big = team.upload(team.admin, "image", "big.png", PNG + b"0" * (1024 * 1024))
    r = team.admin("PUT", "/api/branding", json={**LOOK, "logo_upload_id": big})
    assert code(r) == (422, "logo_too_large")
    r = team.admin("PUT", "/api/branding", json={**LOOK, "logo_upload_id": str(uuid.uuid4())})
    assert r.status_code == 404
    r = team.admin("PUT", "/api/branding", json={**LOOK, "words": {"xx": {"heading": "a"}}})
    assert code(r) == (422, "unsupported_language")


def test_mail_carries_the_clients_name_and_our_address(team, client, monkeypatch) -> None:
    sent = []

    class Server:
        def __enter__(self) -> Server:
            return self

        def __exit__(self, *_: object) -> None: ...

        def send_message(self, message: Any) -> None:
            sent.append(message)

    monkeypatch.setattr(smtp, "_connect", Server)
    save(team, sender_name="Acme Académie")
    other = make_org()
    for org in (team.org, other):
        with session_scope(org) as db:
            mail.queue(db, to="a@example.com", template="due", org=orgs.current(db),
                       path="/learn", name="A", course="C", due="1 May")  # fmt: skip
            assert db.query(MailMessage).count() == 1
        run_jobs(org)
    ours = get_settings().smtp_from
    first, second = (str(m["From"]) for m in sent)
    assert first.startswith("Acme Académie <") and "Acme" not in second
    assert first.split("<")[1].strip(">") in ours
    for bad in ("Bank <pay@bank.example>", "pay@bank.example", 'A" B', "A\nBcc: x"):
        r = team.admin("PUT", "/api/branding", json={**LOOK, "row_version": 1, "sender_name": bad})
        assert r.status_code == 422, bad


def test_a_client_has_its_own_address(team, client, portals) -> None:
    home = f"https://{team.org}.learn.test"
    assert ok(team.admin("GET", "/api/branding"))["portal_url"] == home
    user = make_user(team.org)
    body = {"org": team.org, "login": user.login, "password": PASSWORD}
    c = client()
    path = "/api/auth/login"
    assert ok(c("POST", path, json=body, headers={"Origin": home}))["step"] == "done"
    # Another client's address, or one that only looks like ours, signs nobody in.
    other = f"https://{make_org()}.learn.test"
    assert code(c("POST", path, json=body, headers={"Origin": other})) == (403, "other_portal")
    for origin in [
        "https://learn.test", "http://" + home[8:], f"{home}.evil.example", "https://evil.learn.te",
        f"https://a.{home[8:]}", "https://swift.learn.test", f"{home}:8443", "null",
    ]:  # fmt: skip
        r = c("POST", path, json=body, headers={"Origin": origin})
        assert code(r) == (403, "bad_origin"), origin
    shown = ok(team.admin("GET", "/api/connections"))["redirect_uris"]
    assert shown == ["https://app.test/api/sso/callback", f"{home}/api/sso/callback"]


def test_an_address_says_whose_it_is(team, client, portals) -> None:  # type: ignore[no-untyped-def]
    def here(origin: str) -> dict[str, Any]:
        out: dict[str, Any] = ok(client()("GET", "/api/portal-at", params={"origin": origin}))
        return out

    save(team)
    mine = here(get_settings().portal_origin(team.org))
    assert mine["org"] == team.org and mine["portal"]["brand_colour"] == "#14532D"
    assert mine["portal"]["sso"] is False
    nobody = {"org": None, "portal": None}
    assert here(get_settings().app_origin) == nobody
    assert here(f"https://{team.org}.evil.test") == nobody
    assert here(f"https://{team.org}.learn.test.evil.test") == nobody


def test_packages_and_portals_need_different_hosts() -> None:
    from app.core import config

    s = get_settings().model_copy(
        update={"portal_domain": "learn.test", "content_domain": "content.learn.test"}
    )
    assert isinstance(s, Settings)
    assert any("PORTAL_DOMAIN" in p for p in config._problems(s))


def test_a_package_may_be_shown_by_the_portals() -> None:
    from app import content_main

    class S:
        app_origin, portal_domain = "https://app.test", "learn.test"

    assert content_main.frames(S()) == "https://app.test https://*.learn.test"  # type: ignore[arg-type]
    S.portal_domain = ""
    assert content_main.frames(S()) == "https://app.test"  # type: ignore[arg-type]
