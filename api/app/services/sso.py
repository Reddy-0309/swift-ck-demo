"""Sign in with an organisation's own identity provider (OpenID Connect, authorisation code
flow with PKCE). The provider proves who the person is; this platform decides what they can do."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Forbidden, ValidationFailed
from app.core.security import AuthError, Principal, hash_password
from app.models import Organisation, SsoConnection, User, utcnow

STATE_TTL = 600
CLIENT_ROLES = {"worker", "learning_lead", "client_admin"}
_discovery_cache: dict[str, tuple[float, dict[str, Any]]] = {}


# --------------------------------------------------------------------------- small helpers


def _fernet() -> Fernet:
    key = hashlib.sha256(f"sck-sso:{get_settings().jwt_secret}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def unseal(token: str | None) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


def _safe_url(url: str) -> str:
    u = urlparse(url)
    local = u.hostname in {"localhost", "127.0.0.1", "::1"} or (u.hostname or "").endswith(
        (".localhost", ".test")
    )
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise ValidationFailed("The identity provider address must start with https://")
    return url


def get_json(url: str) -> dict[str, Any]:
    """Fetch JSON from the identity provider. Separate so tests can stand in for it."""
    try:
        r = httpx.get(_safe_url(url), timeout=8.0, follow_redirects=False)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ValidationFailed(f"Could not read {url}: {exc}") from exc


def post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        r = httpx.post(_safe_url(url), data=data, timeout=10.0, follow_redirects=False)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise AuthError("The identity provider did not accept the sign-in") from exc


def discover(issuer: str) -> dict[str, Any]:
    issuer = issuer.rstrip("/")
    hit = _discovery_cache.get(issuer)
    if hit and hit[0] > time.time():
        return hit[1]
    doc = get_json(f"{issuer}/.well-known/openid-configuration")
    for key in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not doc.get(key):
            raise ValidationFailed(f"The provider's configuration has no {key}")
    if doc["issuer"].rstrip("/") != issuer:
        raise ValidationFailed("The provider reports a different issuer than the one you entered")
    _discovery_cache[issuer] = (time.time() + 600, doc)
    return doc


def connection(db: Session, tenant_id: str) -> SsoConnection | None:
    return db.get(SsoConnection, tenant_id)


def is_ready(c: SsoConnection | None) -> bool:
    return bool(c and c.enabled and c.issuer and c.client_id)


# --------------------------------------------------------------------------- the flow


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


def begin(c: SsoConnection, redirect_uri: str) -> str:
    doc = discover(c.issuer)
    verifier, challenge = _pkce()
    nonce = secrets.token_urlsafe(16)
    s = get_settings()
    state = jwt.encode(
        {
            "t": c.tenant_id,
            "n": nonce,
            "v": verifier,
            "r": redirect_uri,
            "exp": int(time.time()) + STATE_TTL,
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": c.client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{doc['authorization_endpoint']}?{query}"


def read_state(state: str) -> dict[str, Any]:
    s = get_settings()
    try:
        return jwt.decode(state, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise AuthError("The sign-in took too long or was not started here. Try again.") from exc


def _verify_id_token(c: SsoConnection, doc: dict[str, Any], id_token: str, nonce: str) -> dict:
    try:
        header = jwt.get_unverified_header(id_token)
        keys = jwt.PyJWKSet.from_dict(get_json(doc["jwks_uri"]))
        key = next((k for k in keys.keys if k.key_id == header.get("kid")), None)
        if key is None and len(keys.keys) == 1:
            key = keys.keys[0]
        if key is None:
            raise AuthError("The sign-in could not be verified")
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=["RS256", "RS384", "RS512", "ES256", "ES384"],
            audience=c.client_id,
            issuer=doc["issuer"],
            options={"require": ["exp", "iat", "sub"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise AuthError("The sign-in could not be verified") from exc
    if claims.get("nonce") != nonce:
        raise AuthError("The sign-in could not be verified")
    return claims


def complete(db: Session, code: str, state: str) -> tuple[User, str]:
    """Finish the sign-in. Returns the user and the organisation key."""
    st = read_state(state)
    c = connection(db, st["t"])
    if not is_ready(c):
        raise Forbidden("Single sign-on is not switched on for this organisation")
    assert c is not None
    doc = discover(c.issuer)
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": st["r"],
        "client_id": c.client_id,
        "code_verifier": st["v"],
    }
    secret = unseal(c.client_secret_enc)
    if secret:
        form["client_secret"] = secret
    tokens = post_form(doc["token_endpoint"], form)
    if not tokens.get("id_token"):
        raise AuthError("The identity provider returned no identity")
    claims = _verify_id_token(c, doc, tokens["id_token"], st["n"])
    return _user_for(db, c, claims), c.tenant_id


def _user_for(db: Session, c: SsoConnection, claims: dict[str, Any]) -> User:
    email = str(claims.get("email", "")).strip().lower()
    if not email or claims.get("email_verified") is False:
        raise Forbidden("Your account has no verified email address")
    domain = email.rsplit("@", 1)[-1]
    allowed = [d.lower().lstrip("@") for d in (c.email_domains or [])]
    if allowed and domain not in allowed:
        raise Forbidden(f"Email addresses ending in @{domain} cannot sign in here")
    external = f"{claims['iss']}|{claims['sub']}"
    user = db.scalar(
        select(User).where(User.tenant_id == c.tenant_id, User.external_id == external)
    ) or db.scalar(select(User).where(User.tenant_id == c.tenant_id, User.email == email))
    if user is None:
        if not c.auto_provision:
            raise Forbidden(
                "You have not been added to this organisation yet. Ask your administrator."
            )
        role = c.default_role if c.default_role in CLIENT_ROLES else "worker"
        name = str(claims.get("name") or email.split("@")[0])[:128]
        base = "".join(
            ch if ch.isalnum() or ch in "._-" else "." for ch in email.split("@")[0].lower()
        )
        username, n = base[:60] or "user", 1
        while db.scalar(
            select(User.id).where(User.tenant_id == c.tenant_id, User.username == username)
        ):
            n += 1
            username = f"{base[:56]}{n}"
        user = User(
            tenant_id=c.tenant_id,
            username=username,
            display_name=name,
            # No password exists for this account; signing in is only possible through the provider.
            password_hash=hash_password(secrets.token_urlsafe(32)),
            roles=[role],
            work_role=c.default_work_role if role == "worker" else None,
            email=email,
        )
        db.add(user)
        db.flush()
    if not user.active:
        raise Forbidden("This account has been switched off")
    user.external_id = external
    if not user.email:
        user.email = email
    return user


def principal_for(user: User) -> Principal:
    return Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        home_org=user.tenant_id,
        display_name=user.display_name,
        roles=tuple(user.roles),
        work_role=user.work_role,
    )


def org_name(db: Session, tenant_id: str) -> str:
    org = db.get(Organisation, tenant_id)
    return org.name if org else tenant_id


def stamp(c: SsoConnection) -> None:
    c.updated_at = utcnow()
