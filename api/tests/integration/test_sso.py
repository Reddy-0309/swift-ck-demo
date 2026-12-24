"""P4.10: single sign-on. Every way in which the provider's answer can be wrong is refused."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.adapters import outbound
from app.core.db import session_scope
from app.models import ExternalIdentity, SignInAttempt, SsoConnection, User
from app.services import limits, oidc
from tests.conftest import PASSWORD, Client, make_org, make_user
from tests.provider import OTHER, Provider
from tests.team import audit_of, code, ok

SETTINGS = {
    "issuer": "https://idp.example.com/realms/a", "client_id": "swift", "enabled": True,
    "client_secret": "s3cret", "domains": ["example.com"], "create_accounts": True,
}  # fmt: skip


@pytest.fixture
def idp(monkeypatch):  # type: ignore[no-untyped-def]
    provider = Provider()
    monkeypatch.setattr(outbound, "fetch", provider.fetch)
    oidc.forget()
    yield provider
    oidc.forget()


@pytest.fixture
def ready(idp, as_role, org):  # type: ignore[no-untyped-def]
    admin = as_role("client_admin")
    ok(admin("PUT", "/api/connections/sso", json=SETTINGS), 204)
    return admin


def go(c: Client, idp: Provider, org: str) -> dict[str, str]:
    return idp.visit(ok(c("POST", "/api/sso/start", json={"org": org}))["url"])


def back(c: Client, state: str, **more: str) -> str:
    query = {"state": state, "code": "c", **more}
    r = c("GET", "/api/sso/callback", params=query, follow_redirects=False)
    assert r.status_code == 303
    page: str = r.headers["location"]
    assert page.startswith("https://app.test/sso?"), page
    return page.split("?", 1)[1]


def enter(c: Client, idp: Provider, org: str) -> str:
    return back(c, go(c, idp, org)["state"])


def finish(c: Client) -> dict[str, Any]:
    out: dict[str, Any] = ok(c("POST", "/api/sso/finish"))
    if out["step"] == "done":
        c.token = out["token"]["access_token"]
    return out


def test_a_new_person_signs_in_and_starts_as_a_worker(idp, ready, client, org) -> None:
    c = client()
    sent = go(c, idp, org)
    assert (sent["response_type"], sent["code_challenge_method"]) == ("code", "S256")
    assert sent["redirect_uri"] == "https://app.test/api/sso/callback"
    idp.claims = {"roles": ["admin"], "groups": ["client_admin"]}  # the provider gives no role
    assert back(c, sent["state"]) == "result=sign_in"
    assert finish(c)["step"] == "done"
    me = ok(c("GET", "/api/me"))
    assert (me["roles"], me["login_id"]) == (["worker"], "asha@example.com")
    assert me["has_password"] is False
    # The secret went to the provider in a header, and to nobody else.
    [asked] = [a for a in idp.asked if a[1].endswith("/token")]
    assert asked[2]["Authorization"].startswith("Basic ") and "s3cret" not in str(asked[3])
    assert audit_of(org, "auth.identity_linked") == [{"kind": "sso"}]
    # The next visit finds the same person, although the address changed.
    idp.claims = {"email": "new@elsewhere.example"}
    again = client()
    assert enter(again, idp, org) == "result=sign_in"
    finish(again)
    assert ok(again("GET", "/api/me"))["id"] == me["id"]


WRONG: list[tuple[dict[str, Any], str]] = [
    ({"iss": "https://evil.example.com"}, "wrong_issuer"),
    ({"aud": "another-app"}, "wrong_audience"),
    ({"aud": ["swift", "another-app"]}, "wrong_audience"),
    ({"aud": ["swift", "x"], "azp": "x"}, "wrong_audience"),
    ({"azp": "another-app"}, "wrong_audience"),
    ({"nonce": "old"}, "wrong_nonce"),
    ({"nonce": None}, "bad_token"),
    ({"sub": None}, "bad_token"),
    ({"exp": None}, "bad_token"),
    ({"exp": int(time.time()) - 90}, "out_of_date"),
    ({"iat": int(time.time()) + 600}, "out_of_date"),
    ({"nbf": int(time.time()) + 600}, "out_of_date"),
    ({"email_verified": False}, "email_not_verified"),
    ({"email_verified": "true"}, "email_not_verified"),
    ({"email": None}, "email_not_verified"),
    ({"email": "asha@evil.example"}, "domain_not_allowed"),
    ({"email": "asha@example.com.evil.example"}, "domain_not_allowed"),
    ({"email": "asha@example.com@evil.example"}, "domain_not_allowed"),
]


@pytest.mark.parametrize(("claims", "why"), WRONG, ids=range(len(WRONG)))
def test_a_wrong_answer_opens_nothing(claims, why, idp, ready, client, org) -> None:
    idp.claims = claims
    c = client()
    assert enter(c, idp, org) == f"problem={why}"
    assert code(c("POST", "/api/sso/finish")) == (401, "sso_expired")
    with session_scope(org) as db:
        assert db.query(ExternalIdentity).count() == 0


def test_clocks_may_differ_by_a_minute(idp, ready, client, org) -> None:
    now = int(time.time())
    idp.claims = {"exp": now - 40, "iat": now + 40}
    assert enter(client(), idp, org) == "result=sign_in"


def test_a_signature_by_somebody_else(idp, ready, client, org) -> None:
    idp.key = OTHER
    assert enter(client(), idp, org) == "problem=bad_signature"
    idp.head = {"kid": "unknown"}
    assert enter(client(), idp, org) == "problem=unknown_key"


def test_a_token_without_a_signature_or_signed_with_the_public_key(
    idp, ready, client, org, monkeypatch
) -> None:
    import jwt

    for algorithm, key in (("none", None), ("HS256", "swift" * 8)):

        def forged(a: str = algorithm, k: str | None = key) -> str:
            now = int(time.time())
            said = {"iss": idp.issuer, "aud": "swift", "sub": "s", "nonce": idp.nonce}
            return jwt.encode({**said, "iat": now, "exp": now + 60}, k, a, headers={"kid": "k1"})

        monkeypatch.setattr(idp, "token", forged)
        assert enter(client(), idp, org).startswith("problem=")


def test_state_and_browser_belong_together(idp, ready, client, org) -> None:
    mine, theirs = client(), client()
    state, other = go(mine, idp, org)["state"], go(theirs, idp, org)["state"]
    # Somebody sends me the link of their own sign-in, or invents one.
    for bad in (other, "", "x", state[:-3] + "AAA", state.replace(org, "swift")):
        assert back(mine, bad) == "problem=sso_expired"
    assert back(client(), state) == "problem=sso_expired"
    idp.visit(ok(mine("POST", "/api/sso/start", json={"org": org}))["url"])


def test_a_trip_works_once(idp, ready, client, org) -> None:
    c = client()
    state = go(c, idp, org)["state"]
    cookie = c.http.cookies.get("__Host-swift_sso")
    assert back(c, state) == "result=sign_in"
    assert back(c, state) == "problem=sso_expired"
    finish(c)
    c.http.cookies.set("__Host-swift_sso", cookie, domain="app.test")
    assert code(c("POST", "/api/sso/finish")) == (401, "sso_expired")


def test_a_late_return_is_refused(idp, ready, client, org) -> None:
    from sqlalchemy import text

    c = client()
    state = go(c, idp, org)["state"]
    with session_scope(org) as db:
        db.execute(text("UPDATE core.sign_in_attempts SET expires_at = now()"))
    assert back(c, state) == "problem=sso_expired"


def test_the_answer_must_come_from_the_provider_that_was_asked(idp, ready, client, org) -> None:
    c = client()
    state = go(c, idp, org)["state"]
    assert back(c, state, iss="https://evil.example.com") == "problem=wrong_issuer"


def test_email_alone_never_opens_an_account(idp, ready, client, org) -> None:
    make_user(org, "client_admin", login_id="asha@example.com", email="asha@example.com")
    assert enter(client(), idp, org) == "problem=account_exists"
    other = make_user(org, "sme", login_id="asha", email="asha@example.com")
    with session_scope(org) as db:
        assert db.query(ExternalIdentity).filter_by(user_id=other.id).count() == 0


def test_somebody_connects_their_own_account(idp, ready, client, org) -> None:
    user = make_user(org, "learning_lead")
    c = client()
    c.sign_in(user)
    url = ok(c("POST", "/api/me/sso", json={"purpose": "link"}))["url"]
    assert back(c, idp.visit(url)["state"]) == "result=link"
    [mine] = ok(c("GET", "/api/me/sso"))
    assert mine["issuer"] == "idp.example.com"
    fresh = client()
    enter(fresh, idp, org)
    finish(fresh)
    assert ok(fresh("GET", "/api/me"))["id"] == str(user.id)
    # Nobody else can connect the same identity.
    other = client()
    other.sign_in(make_user(org))
    url = ok(other("POST", "/api/me/sso", json={"purpose": "link"}))["url"]
    assert back(other, idp.visit(url)["state"]) == "problem=identity_taken"
    assert code(other("DELETE", f"/api/me/sso/{mine['id']}")) == (404, "not_found")
    ok(c("DELETE", f"/api/me/sso/{mine['id']}"), 204)
    assert ok(c("GET", "/api/me/sso")) == []


def test_a_second_factor_is_still_asked_for(idp, ready, client, org) -> None:
    from sqlalchemy import text

    with session_scope(org) as db:
        db.execute(text("UPDATE core.organisations SET mfa_roles = '{worker}'"))
    c = client()
    enter(c, idp, org)
    assert finish(c)["step"] == "mfa_enrol"


def test_somebody_without_a_password_confirms_at_the_provider(idp, ready, client, org) -> None:
    c = client()
    idp.claims = {"auth_time": int(time.time()) - 7200}  # an old session at the provider
    enter(c, idp, org)
    finish(c)
    assert code(c("POST", "/api/me/mfa")) == (403, "reauthentication_required")

    def confirm() -> str:
        sent = idp.visit(ok(c("POST", "/api/me/sso", json={"purpose": "confirm"}))["url"])
        assert (sent["prompt"], sent["max_age"]) == ("login", "0")
        return back(c, sent["state"])

    assert confirm() == "problem=not_recent"
    idp.claims = {"auth_time": None}
    assert confirm() == "problem=not_recent"
    idp.claims = {"sub": "somebody-else"}
    assert confirm() == "problem=other_person"
    idp.claims = {}
    assert confirm() == "result=confirm"
    ok(c("POST", "/api/me/mfa"))
    # There is no password to forget, so no code goes out either.
    c("POST", "/api/auth/forgot", json={"org": org, "login": "asha@example.com"})
    assert audit_of(org, "auth.code_issued") == []


def test_only_an_open_account_and_a_connected_organisation(idp, ready, client, org) -> None:
    c = client()
    enter(c, idp, org)
    finish(c)
    with session_scope(org) as db:
        user = db.query(User).filter_by(origin="sso").one()
        user.status = "suspended"
    assert enter(client(), idp, org) == "problem=account_closed"
    assert c("GET", "/api/me").status_code == 401
    r = client()("POST", "/api/sso/start", json={"org": make_org()})
    assert code(r) == (404, "sso_not_set_up")
    r = client()("POST", "/api/sso/start", json={"org": org}, headers={"Origin": "https://x.test"})
    assert code(r) == (403, "bad_origin")


def test_settings_keep_the_secret_and_need_a_recent_sign_in(idp, ready, org) -> None:
    from sqlalchemy import text

    shown = ready("GET", "/api/connections")
    assert ok(shown)["sso"]["has_secret"] is True and "s3cret" not in shown.text
    body = {**SETTINGS, "client_secret": None, "row_version": 1}
    ok(ready("PUT", "/api/connections/sso", json=body), 204)
    assert ok(ready("GET", "/api/connections"))["sso"]["has_secret"] is True
    # A new address never receives the old secret.
    idp.issuer = "https://other.example.com"
    body |= {"issuer": idp.issuer}
    ok(ready("PUT", "/api/connections/sso", json=body), 204)
    with session_scope(org) as db:
        assert db.query(SsoConnection).one().sealed_secret is None
    r = ready("PUT", "/api/connections/sso", json={**body, "domains": [], "row_version": 2})
    assert code(r) == (422, "domain_missing")
    r = ready(
        "PUT", "/api/connections/sso", json={**body, "issuer": "https://not-that-one.example"}
    )
    assert code(r) == (422, "provider_other_issuer")
    with session_scope(org) as db:
        db.execute(text("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 h'"))
    r = ready("PUT", "/api/connections/sso", json=body)
    assert code(r) == (403, "reauthentication_required")


@pytest.mark.usefixtures("one_window")
def test_start_and_callback_are_limited(idp, ready, client, org) -> None:
    c = client()
    limit = limits.SSO_IP.count
    got = [c("POST", "/api/sso/start", json={"org": org}).status_code for _ in range(limit + 1)]
    assert got == [200] * limit + [429]


def test_two_organisations_with_one_provider_stay_apart(idp, ready, client, org) -> None:
    from sqlalchemy import insert

    other = make_org()
    with session_scope(other) as db:
        db.execute(
            insert(SsoConnection).values(
                tenant_id=other, issuer=idp.issuer, client_id="swift", domains=["example.com"],
                create_accounts=True, enabled=True,
            )
        )  # fmt: skip
    a, b = client(), client()
    for c, o in ((a, org), (b, other)):
        assert enter(c, idp, o) == "result=sign_in"
        finish(c)
        assert ok(c("GET", "/api/me"))["org"]["id"] == o
    with session_scope(other) as db:
        assert db.query(SignInAttempt).count() == 1
    assert PASSWORD
