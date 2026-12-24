from __future__ import annotations

import json
import logging
import sys
import time

import jwt
import pytest

from app.core import security as sec
from app.core.capabilities import ALLOWED_ROLES, ROLE_CAPS, SWIFT_ROLES, capabilities
from app.core.logs import JsonFormatter
from app.services.orgs import contrast_with_white, darker_until_readable
from app.services.uploads import content_matches
from tests.conftest import ENV


def test_password_hash_round_trip() -> None:
    stored = sec.hash_password("a-long-enough-password")
    assert stored.startswith("$argon2id$")
    assert sec.verify_password("a-long-enough-password", stored)
    assert not sec.verify_password("another-password-here", stored)
    assert not sec.verify_password("anything", None)


@pytest.mark.parametrize("bad", ["short", "passwordpassword", "manjunath-2026", "aaaaaaaaaaaaaaa"])
def test_weak_passwords_are_refused(bad: str) -> None:
    assert sec.password_problem(bad, "manjunath", "Manjunath K")


def test_tokens_for_one_purpose_do_not_work_for_another() -> None:
    challenge = sec.issue_challenge("enrol", "u", "t")
    assert sec.read_access(challenge) is None
    assert sec.read_challenge("verify", challenge) is None
    access, _ = sec.issue_access(sec.AccessClaims("u", "t", "s"))
    assert sec.read_challenge("enrol", access) is None


@pytest.mark.parametrize("alg", ["none", "HS512"])
def test_other_algorithms_are_refused(alg: str) -> None:
    good, _ = sec.issue_access(sec.AccessClaims("u", "t", "s"))
    claims = jwt.decode(good, options={"verify_signature": False})
    key = None if alg == "none" else ENV["SCK_JWT_SECRET"] * 2
    assert sec.read_access(jwt.encode(claims, key, algorithm=alg)) is None


def test_expired_access_token_is_refused() -> None:
    good, _ = sec.issue_access(sec.AccessClaims("u", "t", "s"))
    claims = jwt.decode(good, options={"verify_signature": False})
    claims["exp"] = int(time.time()) - 120
    assert sec.read_access(jwt.encode(claims, ENV["SCK_JWT_SECRET"], algorithm="HS256")) is None


def test_totp_matches_the_rfc_6238_vector() -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert sec.totp_at(secret, 59 // 30) == "287082"
    assert sec.totp_at(secret, 1111111109 // 30) == "081804"


def test_a_totp_step_is_accepted_once() -> None:
    secret, now = sec.new_totp_secret(), 1_800_000_000.0
    code = sec.totp_at(secret, int(now) // 30)
    step = sec.match_totp(secret, code, after_step=0, now=now)
    assert step
    assert sec.match_totp(secret, code, after_step=step, now=now) is None


def test_swift_and_client_roles_only_share_governance() -> None:
    assert ALLOWED_ROLES["swift"] == SWIFT_ROLES
    assert ALLOWED_ROLES["client"] & SWIFT_ROLES == {
        "sme",
        "bilingual_reviewer",
        "hazard_reviewer",
    }
    assert capabilities(["unknown"]) == capabilities([])
    assert set(ROLE_CAPS) == ALLOWED_ROLES["swift"] | ALLOWED_ROLES["client"]


def test_suggested_brand_colour_is_readable() -> None:
    assert contrast_with_white("#FFD700") < 4.5
    assert contrast_with_white(darker_until_readable("#FFD700")) >= 4.5


@pytest.mark.parametrize(
    ("media", "head", "ok"),
    [
        ("application/pdf", b"%PDF-1.7", True),
        ("application/pdf", b"MZ\x90\x00", False),
        ("image/png", b"\x89PNG\r\n\x1a\n", True),
        ("image/png", b"<svg onload=alert(1)>", False),
        ("text/plain", "ಸುರಕ್ಷತೆ".encode(), True),
        ("text/plain", "ಸುರಕ್ಷತೆ".encode()[:-1], True),
        ("text/plain", b"a\x00b", False),
        ("text/plain", b"\xff\xfe not utf-8 text", False),
        ("application/x-unknown", b"anything", False),
    ],
)
def test_content_is_checked_not_the_name(media: str, head: bytes, ok: bool) -> None:
    assert content_matches(media, head) is ok


def test_logged_errors_do_not_contain_their_message() -> None:
    try:
        raise ValueError("password=hunter2")
    except ValueError:
        record = logging.LogRecord("x", 40, "f", 1, "failed", (), sys.exc_info())
    line = JsonFormatter().format(record)
    assert "hunter2" not in line
    assert json.loads(line)["error"] == "ValueError"
