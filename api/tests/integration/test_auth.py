from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.api.routes.auth import COOKIE
from app.core.db import session_scope
from app.core.errors import TooManyRequests
from app.core.security import code_hash, totp_at, utcnow
from app.models import OneTimeCode, UserSession
from app.services import limits
from tests.conftest import ORIGIN, PASSWORD, make_org, make_user


def last_actions(org: str, n: int = 5) -> list[str]:
    with session_scope(org) as db:
        return list(
            db.scalars(
                text("SELECT action FROM core.audit_entries ORDER BY seq DESC LIMIT :n"), {"n": n}
            )
        )


def test_a_worker_without_email_can_activate_and_sign_in(client, org) -> None:
    admin = client()
    admin.sign_in(make_user(org, "client_admin"))
    r = admin(
        "POST",
        "/api/users",
        json={
            "login_id": "EMP-1042",
            "display_name": "ಮಂಜುನಾಥ",
            "roles": ["worker"],
            "language": "kn",
        },
    )
    assert r.status_code == 201, r.text
    code = r.json()["one_time_code"]
    assert code

    worker = client()
    body = {"org": org, "login": "emp-1042", "code": code.lower(), "password": "short"}
    assert worker("POST", "/api/auth/activate", json=body).status_code == 422
    body["password"] = "a-new-worker-password"
    assert worker("POST", "/api/auth/activate", json=body).status_code == 204
    assert worker("POST", "/api/auth/activate", json=body).status_code == 401, "codes work once"
    r = worker("POST", "/api/auth/login", json={k: body[k] for k in ("org", "login", "password")})
    assert r.json()["step"] == "done"


def test_the_access_token_is_never_in_a_cookie_and_the_refresh_token_never_in_the_body(
    client, org
) -> None:
    c = client()
    r = c.sign_in(make_user(org))
    cookie = r.headers["set-cookie"]
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert flag in cookie
    assert "Domain" not in cookie
    secret = c.http.cookies[COOKIE].split(".")[2]
    assert secret not in r.text
    assert r.json()["token"]["access_token"] not in cookie
    with session_scope(org) as db:
        assert secret not in db.scalars(select(UserSession.refresh_hash)).all()


@pytest.mark.parametrize("change", [{"login": "nobody"}, {"org": "no-such-org"}, {"password": "x"}])
def test_failures_look_the_same(change, client, org) -> None:
    user = make_user(org)
    body = {"org": org, "login": user.login, "password": PASSWORD} | change
    r = client()("POST", "/api/auth/login", json=body)
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_credentials"
    assert r.json()["message"] == "The sign-in details are not correct"


def test_a_failed_sign_in_is_audited_without_the_login_name(client, org) -> None:
    client()(
        "POST", "/api/auth/login", json={"org": org, "login": "someone@x.in", "password": "no"}
    )
    with session_scope(org) as db:
        row = db.execute(text("SELECT action, entity_id, details::text FROM core.audit_entries"))
        action, entity, details = row.one()
    assert action == "auth.sign_in_failed"
    assert "someone" not in entity + details


@pytest.mark.parametrize("status", ["invited", "suspended", "deactivated"])
def test_only_active_people_sign_in(status, client, org) -> None:
    assert client().sign_in(make_user(org, status=status)).status_code == 401


def test_a_closed_organisation_cannot_sign_in(client) -> None:
    org = make_org(active=False)
    assert client().sign_in(make_user(org)).status_code == 401


# --------------------------------------------------------------------------- sessions


def test_sign_out_stops_the_access_token_at_once(client, org) -> None:
    c = client()
    c.sign_in(make_user(org))
    assert c("GET", "/api/me").status_code == 200
    assert c("POST", "/api/auth/logout").status_code == 204
    r = c("GET", "/api/me")
    assert (r.status_code, r.json()["code"]) == (401, "session_ended")


def test_suspending_someone_stops_their_token_at_once(client, org) -> None:
    c, admin, user = client(), client(), make_user(org)
    c.sign_in(user)
    admin.sign_in(make_user(org, "client_admin"))
    body = {"row_version": 1, "status": "suspended"}
    assert admin("PATCH", f"/api/users/{user.id}", json=body).status_code == 200
    assert c("GET", "/api/me").status_code == 401
    assert c("POST", "/api/auth/refresh").status_code == 401


def test_refresh_rotates_and_reuse_ends_the_session(client, org) -> None:
    c, user = client(), make_user(org)
    c.sign_in(user)
    first = c.http.cookies[COOKIE]
    r = c("POST", "/api/auth/refresh")
    assert r.status_code == 200
    second = c.http.cookies[COOKIE]
    assert first != second
    c.token = r.json()["access_token"]
    assert c("GET", "/api/me").status_code == 200

    past_the_grace_period(org)
    thief = client()
    thief.http.cookies.set(COOKIE, first, domain="app.test")
    assert thief("POST", "/api/auth/refresh").status_code == 401
    assert c("POST", "/api/auth/refresh").status_code == 401, "the real holder is signed out too"
    assert c("GET", "/api/me").status_code == 401
    assert "auth.refresh_reused" in last_actions(org)


def past_the_grace_period(org: str) -> None:
    with session_scope(org) as db:
        db.execute(text("UPDATE core.user_sessions SET rotated_at = now() - interval '1 minute'"))


def test_a_lost_answer_does_not_sign_anybody_out(client, org) -> None:
    """The connection breaks after the server has replaced the token, more than once."""
    c = client()
    c.sign_in(make_user(org))
    held = c.http.cookies[COOKIE]

    def ask_with_the_old_one():  # type: ignore[no-untyped-def]
        c.http.cookies.clear()
        c.http.cookies.set(COOKIE, held, domain="app.test")
        return c("POST", "/api/auth/refresh")

    for _ in range(3):
        r = ask_with_the_old_one()
        assert (r.status_code, "set-cookie" in r.headers) == (200, True)
        past_the_grace_period(org)
    # Within the grace period there is no new cookie, and that answer proves nothing either.
    assert ask_with_the_old_one().status_code == 200
    again = ask_with_the_old_one()
    assert (again.status_code, "set-cookie" in again.headers) == (200, False)
    c.token = again.json()["access_token"]
    assert c("GET", "/api/me").status_code == 200
    past_the_grace_period(org)
    last = ask_with_the_old_one()
    assert last.status_code == 200
    # Now an answer arrives and is used. From here on, the old token is a stolen one.
    c.token = last.json()["access_token"]
    assert c("GET", "/api/me").status_code == 200
    past_the_grace_period(org)
    assert ask_with_the_old_one().status_code == 401
    assert "auth.refresh_reused" in last_actions(org)


def test_a_lost_answer_that_turns_up_elsewhere_ends_the_session(client, org) -> None:
    c, thief = client(), client()
    c.sign_in(make_user(org))
    held = c.http.cookies[COOKIE]
    assert c("POST", "/api/auth/refresh").status_code == 200
    lost = c.http.cookies[COOKIE]
    past_the_grace_period(org)
    c.http.cookies.clear()
    c.http.cookies.set(COOKIE, held, domain="app.test")
    assert c("POST", "/api/auth/refresh").status_code == 200
    thief.http.cookies.set(COOKIE, lost, domain="app.test")
    assert thief("POST", "/api/auth/refresh").status_code == 401
    assert c("GET", "/api/me").status_code == 401


def test_two_tabs_refreshing_together_both_continue(client, org) -> None:
    c = client()
    c.sign_in(make_user(org))
    old = c.http.cookies[COOKIE]

    def tab(_: int):  # type: ignore[no-untyped-def]
        t = client()
        t.http.cookies.set(COOKIE, old, domain="app.test")
        return t("POST", "/api/auth/refresh")

    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(tab, range(4)))
    assert [r.status_code for r in replies] == [200] * 4
    assert sum("set-cookie" in r.headers for r in replies) == 1, "only one new refresh token"


@pytest.mark.parametrize("origin", [None, "https://pkg1.content.test", "null"])
@pytest.mark.parametrize("path", ["login", "refresh", "logout", "mfa/verify", "mfa/enrol/confirm"])
def test_cookie_routes_check_the_origin(origin, path, app) -> None:
    from fastapi.testclient import TestClient

    http = TestClient(app, base_url="https://app.test")
    headers = {"Origin": origin} if origin else {}
    body = (
        {"org": "a1", "login": "b", "password": "c"}
        if path == "login"
        else {"challenge": "x", "code": "1"}
    )
    r = http.post(f"/api/auth/{path}", headers=headers, json=body)
    assert (r.status_code, r.json()["code"]) == (403, "bad_origin")


def test_device_list_and_ending_another_device(client, org) -> None:
    user, a, b = make_user(org), client(), client()
    a.sign_in(user)
    b.sign_in(user)
    rows = a("GET", "/api/me/sessions").json()
    assert len(rows) == 2
    other = next(r["id"] for r in rows if not r["current"])
    assert a("DELETE", f"/api/me/sessions/{other}").status_code == 204
    assert b("GET", "/api/me").status_code == 401
    assert a("GET", "/api/me").status_code == 200

    stranger = client()
    stranger.sign_in(make_user(org))
    mine = a("GET", "/api/me/sessions").json()[0]["id"]
    assert stranger("DELETE", f"/api/me/sessions/{mine}").status_code == 404


def test_single_session_limit(client) -> None:
    org = make_org(single_session=True)
    user, a, b = make_user(org), client(), client()
    a.sign_in(user)
    b.sign_in(user)
    assert a("GET", "/api/me").status_code == 401
    assert b("GET", "/api/me").status_code == 200


def test_changing_the_password_ends_other_sessions(client, org) -> None:
    user, a, b = make_user(org), client(), client()
    a.sign_in(user)
    b.sign_in(user)
    new = "another-good-password-1"
    r = a("POST", "/api/me/password", json={"current": "wrong", "new": new})
    assert r.status_code == 403
    assert a("POST", "/api/me/password", json={"current": PASSWORD, "new": new}).status_code == 204
    assert a("GET", "/api/me").status_code == 200
    assert b("GET", "/api/me").status_code == 401


# --------------------------------------------------------------------------- second factor


def test_swift_admin_must_enrol_before_getting_a_session(client) -> None:
    user = make_user("swift", "admin")
    with session_scope("swift") as db:
        db.execute(text("DELETE FROM core.totp_devices WHERE user_id = :u"), {"u": user.id})
    c = client()
    r = c.sign_in(user)
    assert r.json()["step"] == "mfa_enrol"
    assert "set-cookie" not in r.headers
    challenge = r.json()["challenge"]
    assert c("GET", "/api/me", headers={"Authorization": f"Bearer {challenge}"}).status_code == 401

    begin = c("POST", "/api/auth/mfa/enrol/begin", json={"challenge": challenge}).json()
    assert begin["otpauth_url"].startswith("otpauth://totp/")
    wrong = c(
        "POST", "/api/auth/mfa/enrol/confirm", json={"challenge": challenge, "code": "000000"}
    )
    assert wrong.status_code == 401
    user.totp = begin["secret"]
    done = c(
        "POST",
        "/api/auth/mfa/enrol/confirm",
        json={"challenge": challenge, "code": user.next_code()},
    )
    assert done.status_code == 200, done.text
    codes = done.json()["recovery_codes"]
    assert len(set(codes)) == 10

    # A recovery code works once.
    for expected in (200, 401):
        challenge = c(
            "POST",
            "/api/auth/login",
            json={"org": "swift", "login": user.login, "password": PASSWORD},
        ).json()["challenge"]
        r = c("POST", "/api/auth/mfa/verify", json={"challenge": challenge, "code": codes[0]})
        assert r.status_code == expected


def test_a_totp_code_cannot_be_replayed(client) -> None:
    user = make_user("swift", "admin")
    c = client()
    step = int(utcnow().timestamp()) // 30
    code = totp_at(user.totp, step)
    for expected in (200, 401):
        r = c(
            "POST",
            "/api/auth/login",
            json={"org": "swift", "login": user.login, "password": PASSWORD},
        )
        challenge = r.json()["challenge"]
        r = c("POST", "/api/auth/mfa/verify", json={"challenge": challenge, "code": code})
        assert r.status_code == expected


def test_a_tenant_can_require_mfa_for_a_role(client) -> None:
    org = make_org(mfa_roles=["client_admin"])
    assert client().sign_in(make_user(org, "client_admin")).json()["step"] == "mfa_enrol"
    assert client().sign_in(make_user(org, "worker")).json()["step"] == "done"


def test_optional_mfa_needs_a_recent_sign_in(client, org) -> None:
    c, user = client(), make_user(org)
    c.sign_in(user)
    with session_scope(org) as db:
        db.execute(
            text("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 day'")
        )
    r = c("POST", "/api/me/mfa")
    assert (r.status_code, r.json()["code"]) == (403, "reauthentication_required")
    assert c("POST", "/api/me/reauth", json={"password": "nope"}).status_code == 403
    assert c("POST", "/api/me/reauth", json={"password": PASSWORD}).status_code == 204
    challenge = c("POST", "/api/me/mfa").json()["challenge"]
    user.totp = c("POST", "/api/auth/mfa/enrol/begin", json={"challenge": challenge}).json()[
        "secret"
    ]
    r = c(
        "POST",
        "/api/auth/mfa/enrol/confirm",
        json={"challenge": challenge, "code": user.next_code()},
    )
    assert r.status_code == 200
    assert "set-cookie" not in r.headers, "the open session continues"
    assert c("GET", "/api/me").json()["mfa_enrolled"] is True
    assert c("DELETE", "/api/me/mfa").status_code == 204
    assert c("GET", "/api/me").json()["mfa_enrolled"] is False


# --------------------------------------------------------------------------- lockout and codes


def test_an_account_locks_after_five_failures_and_the_right_password_waits_too(client, org) -> None:
    user = make_user(org)
    for _ in range(5):
        assert client().sign_in(user, "wrong").status_code == 401
    r = client().sign_in(user)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) <= 61
    with session_scope("") as db:  # the lock is temporary
        db.execute(text("UPDATE core.login_throttles SET locked_until = now() - interval '1 s'"))
    assert client().sign_in(user).status_code == 200


def test_unknown_accounts_lock_in_the_same_way(client, org) -> None:
    login = {"org": org, "login": f"ghost-{uuid.uuid4()}", "password": "x"}
    codes = [client()("POST", "/api/auth/login", json=login).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_parallel_guesses_cannot_pass_the_limit(client, org) -> None:
    user = make_user(org)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: client().sign_in(user, "wrong").status_code, range(16)))
    assert codes.count(401) == 5
    assert codes.count(429) == 11


def test_a_whole_shift_signs_in_from_one_address(client, org) -> None:
    one = client()
    user = make_user(org)
    assert [one.sign_in(user, PASSWORD).status_code for _ in range(40)] == [200] * 40


@pytest.mark.usefixtures("one_window")
def test_wrong_attempts_from_one_address_are_limited_across_accounts(client, org) -> None:
    """Trying one common password on many accounts, which the account lock does not see."""
    one, right = client(), make_user(org)
    codes = [one.sign_in(make_user(org), "Summer-2026").status_code for _ in range(31)]
    assert codes == [401] * 30 + [429]
    assert one.sign_in(right, PASSWORD).status_code == 429
    assert client().sign_in(right, PASSWORD).status_code == 200


def test_forgot_password_says_nothing_and_codes_expire(client, org) -> None:
    user = make_user(org, email="person@example.com")
    c = client()
    for login in (user.login, "nobody-here"):
        r = c("POST", "/api/auth/forgot", json={"org": org, "login": login})
        assert (r.status_code, r.text) == (202, "null")
    with session_scope(org) as db:
        rows = db.scalars(select(OneTimeCode).where(OneTimeCode.user_id == user.id)).all()
        assert len(rows) == 1
        rows[0].code_hash = code_hash("ABCD-EFGH-JKLM")
        rows[0].expires_at = utcnow() - timedelta(seconds=1)
    body = {
        "org": org,
        "login": user.login,
        "code": "ABCD-EFGH-JKLM",
        "password": "good-password-22",
    }
    assert c("POST", "/api/auth/activate", json=body).status_code == 401


def test_no_token_ever_appears_in_a_url(app) -> None:
    for route in app.routes:
        assert not any(w in getattr(route, "path", "") for w in ("token", "secret", "challenge"))
    assert ORIGIN


def test_signing_in_twice_at_the_same_moment(org) -> None:
    """One success clears the counter of failures while another attempt is reading it."""

    def attempts(_: int) -> None:
        for _ in range(60):
            with suppress(TooManyRequests):
                limits.reserve_attempt("password", org, "same.person")
            limits.clear_attempts("password", org, "same.person")

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(attempts, range(6)))
