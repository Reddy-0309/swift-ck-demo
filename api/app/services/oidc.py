"""Signed statements from other systems: shared by single sign-on and LTI launches."""

from __future__ import annotations

import threading
import time
from typing import Any
from urllib.parse import urlsplit

import jwt

from app.adapters import outbound
from app.adapters.outbound import OutboundError
from app.core.errors import Unauthenticated

CLOCK = 60
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384", "EdDSA"]
KEEP = 600
#: Somebody who sends unknown key ids must not make us ask the other system again and again.
ASK_AGAIN = 30

_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()


def _cached(url: str, *, max_age: float = KEEP) -> Any:
    now = time.monotonic()
    with _lock:
        found = _cache.get(url)
    if found and now - found[0] < max_age:
        return found[1]
    value = outbound.get_json(url)
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[url] = (now, value)
    return value


def forget() -> None:
    with _lock:
        _cache.clear()


def describe(issuer: str) -> dict[str, Any]:
    """The provider's own description. It must say that it is this issuer."""
    said = _cached(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
    if not isinstance(said, dict) or said.get("issuer") != issuer:
        raise OutboundError("other_issuer")
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(said.get(name), str):
            raise OutboundError("incomplete")
        outbound.check_url(said[name])
    return said


def _find(url: str, kid: str | None, max_age: float) -> jwt.PyJWK | None:
    answer = _cached(url, max_age=max_age)
    listed = answer.get("keys") if isinstance(answer, dict) else None
    usable = []
    for item in listed if isinstance(listed, list) else []:
        if not isinstance(item, dict) or item.get("use", "sig") != "sig":
            continue
        # A key that others can compute, or one of a kind we do not know, is left out.
        if item.get("kty") not in ("RSA", "EC", "OKP"):
            continue
        try:
            usable.append(jwt.PyJWK(item, item.get("alg") or _algorithm(item)))
        except (jwt.PyJWTError, KeyError, ValueError):
            continue
    if kid is None:
        return usable[0] if len(usable) == 1 else None
    return next((k for k in usable if k.key_id == kid), None)


def _algorithm(item: dict[str, Any]) -> str:
    if item["kty"] == "RSA":
        return "RS256"
    return {"P-256": "ES256", "P-384": "ES384"}.get(str(item.get("crv")), "EdDSA")


def read(token: str, *, keys_url: str, issuer: str, client_id: str, nonce: str) -> dict[str, Any]:
    """The claims, after the signature, issuer, audience, times and nonce were all right."""
    try:
        head = jwt.get_unverified_header(token)
        kid = head.get("kid")
        key = _find(keys_url, kid, KEEP) or _find(keys_url, kid, ASK_AGAIN)
        if key is None or key.algorithm_name not in ALGORITHMS:
            raise _refused("unknown_key")
        claims: dict[str, Any] = jwt.decode(
            token,
            key.key,
            algorithms=[key.algorithm_name],
            audience=client_id,
            issuer=issuer,
            leeway=CLOCK,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
        )
    except jwt.PyJWTError as exc:
        raise _refused(_WHY.get(type(exc), "bad_token")) from exc
    others = claims["aud"] if isinstance(claims["aud"], list) else []
    if (len(others) > 1 or "azp" in claims) and claims.get("azp") != client_id:
        raise _refused("wrong_audience")
    if claims["nonce"] != nonce:
        raise _refused("wrong_nonce")
    return claims


_WHY: dict[type[Exception], str] = {
    jwt.InvalidSignatureError: "bad_signature",
    jwt.InvalidIssuerError: "wrong_issuer",
    jwt.InvalidAudienceError: "wrong_audience",
    jwt.ExpiredSignatureError: "out_of_date",
    jwt.ImmatureSignatureError: "out_of_date",
}


def _refused(reason: str) -> Unauthenticated:
    return Unauthenticated("The other system's answer was not accepted", code=reason)


def host_of(url: str) -> str:
    return urlsplit(url).netloc
