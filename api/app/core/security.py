"""Cryptographic helpers. No policy lives here."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings

ISSUER = "swift-platform"
_hasher = PasswordHasher()  # Argon2id
MIN_PASSWORD = 12


def utcnow() -> datetime:
    return datetime.now(UTC)


def sha256_hex(value: str | bytes) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def constant_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


# --------------------------------------------------------------------------- passwords


def hash_password(password: str) -> str:
    return _hasher.hash(password)


@lru_cache(maxsize=1)
def _decoy_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(24))


def verify_password(password: str, stored: str | None) -> bool:
    """Always does the same amount of work, so timing does not reveal whether a user exists."""
    try:
        ok = _hasher.verify(stored or _decoy_hash(), password)
    except (VerificationError, InvalidHashError):
        return False
    return ok and stored is not None


def needs_rehash(stored: str) -> bool:
    return _hasher.check_needs_rehash(stored)


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    path = Path(__file__).with_name("common_passwords.txt")
    return frozenset(
        line.strip() for line in path.read_text().splitlines() if line and not line.startswith("#")
    )


def password_problem(password: str, *personal: str | None) -> str | None:
    if len(password) < MIN_PASSWORD:
        return "password_too_short"
    if len(password) > 256:
        return "password_too_long"
    lowered = password.lower()
    core = "".join(c for c in lowered if c.isalpha())
    if lowered in _common_passwords() or core in _common_passwords() or len(set(lowered)) < 5:
        return "password_too_common"
    if any(p and len(p) >= 4 and p.lower() in lowered for p in personal):
        return "password_contains_name"
    return None


# --------------------------------------------------------------------------- sealed values


def _fernet() -> MultiFernet:
    return MultiFernet([Fernet(k) for k in get_settings().fernet_keys])


def seal(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def unseal(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("A sealed value cannot be opened with the configured keys") from exc


def reseal(value: str) -> str:
    return _fernet().rotate(value.encode()).decode()


# --------------------------------------------------------------------------- signed tokens


@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    tenant_id: str
    session_id: str
    #: The start of the hash of the refresh token that came in the same answer, if one did.
    rotation: str | None = None


def _encode(audience: str, claims: dict[str, Any], ttl: timedelta) -> str:
    now = utcnow()
    return jwt.encode(
        {"iss": ISSUER, "aud": audience, "iat": now, "exp": now + ttl, **claims},
        get_settings().jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


def _decode(audience: str, token: str) -> dict[str, Any] | None:
    s = get_settings()
    for secret in (s.jwt_secret, s.jwt_secret_previous):
        if not secret.get_secret_value():
            continue
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                secret.get_secret_value(),
                algorithms=["HS256"],
                audience=audience,
                issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "aud", "iss", "tid"]},
            )
            return claims
        except jwt.InvalidSignatureError:
            continue
        except jwt.PyJWTError:
            return None
    return None


def issue_access(claims: AccessClaims) -> tuple[str, int]:
    ttl = timedelta(minutes=get_settings().access_token_minutes)
    token = _encode(
        "access",
        {
            "sub": claims.user_id,
            "tid": claims.tenant_id,
            "sid": claims.session_id,
            **({"rot": claims.rotation} if claims.rotation else {}),
        },
        ttl,
    )
    return token, int(ttl.total_seconds())


def read_access(token: str) -> AccessClaims | None:
    c = _decode("access", token)
    if c is None or "sid" not in c:
        return None
    return AccessClaims(str(c["sub"]), str(c["tid"]), str(c["sid"]), c.get("rot"))


def issue_challenge(kind: str, user_id: str, tenant_id: str, session_id: str | None = None) -> str:
    return _encode(
        f"mfa:{kind}",
        {"sub": user_id, "tid": tenant_id, "sid": session_id},
        timedelta(minutes=10),
    )


def read_challenge(kind: str, token: str) -> tuple[str, str, str | None] | None:
    c = _decode(f"mfa:{kind}", token)
    return (str(c["sub"]), str(c["tid"]), c.get("sid")) if c else None


# ------------------------------------------------------------------------ one-time codes and TOTP

_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def human_code(length: int = 12) -> str:
    """A code people can read aloud: no 0/O or 1/I. Twelve characters carry 60 bits."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))
    return "-".join(raw[i : i + 4] for i in range(0, length, 4))


def normalise_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def code_hash(code: str) -> str:
    return sha256_hex(normalise_code(code))


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def match_totp(secret: str, code: str, *, after_step: int, now: float | None = None) -> int | None:
    """The matching time step, or None. Steps at or before ``after_step`` were already used."""
    current = int((time.time() if now is None else now) // 30)
    for step in (current - 1, current, current + 1):
        if step > after_step and constant_equal(totp_at(secret, step), code):
            return step
    return None
