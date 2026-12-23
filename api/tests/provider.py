"""A stand-in for another system that signs statements: an identity provider or an LMS."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from jwt.algorithms import RSAAlgorithm

from app.adapters.outbound import Answer

KEY = generate_private_key(65537, 2048)
OTHER = generate_private_key(65537, 2048)


def public_key(kid: str) -> dict[str, Any]:
    return {**json.loads(RSAAlgorithm.to_jwk(KEY.public_key())), "kid": kid, "use": "sig"}


@dataclass
class Provider:
    issuer: str = "https://idp.example.com/realms/a"
    client_id: str = "swift"
    kid: str = "k1"
    #: Changes to the next statement. None takes a claim away.
    claims: dict[str, Any] = field(default_factory=dict)
    key: Any = KEY
    head: dict[str, Any] = field(default_factory=dict)
    asked: list[tuple[str, str, dict[str, str], dict[str, str]]] = field(default_factory=list)
    challenge: str = ""
    nonce: str = ""

    def token(self, **claims: Any) -> str:
        now = int(time.time())
        said = {
            "iss": self.issuer, "aud": self.client_id, "sub": "s-1", "iat": now, "exp": now + 300,
            "auth_time": now, "nonce": self.nonce, "email": "asha@example.com",
            "email_verified": True, "name": "Asha Rani", **claims, **self.claims,
        }  # fmt: skip
        said = {k: v for k, v in said.items() if v is not None}
        return jwt.encode(said, self.key, "RS256", headers={"kid": self.kid, **self.head})

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        form: Mapping[str, str] | None = None,
        transport: object = None,
    ) -> Answer:
        self.asked.append((method, url, dict(headers or {}), dict(form or {})))
        path = urlsplit(url).path
        if path.endswith("openid-configuration"):
            body: Any = {
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/auth",
                "token_endpoint": f"{self.issuer}/token",
                "jwks_uri": f"{self.issuer}/keys",
            }
        elif path.endswith("/keys"):
            body = {"keys": [public_key(self.kid)]}
        elif path.endswith("/token"):
            proof = hashlib.sha256((form or {}).get("code_verifier", "").encode()).digest()
            if base64.urlsafe_b64encode(proof).rstrip(b"=").decode() != self.challenge:
                return Answer(400, {}, b'{"error": "invalid_grant"}')
            body = {"id_token": self.token(), "access_token": "x"}
        else:
            return Answer(404, {}, b"")
        return Answer(200, {}, json.dumps(body).encode())

    def visit(self, url: str) -> dict[str, str]:
        """What the browser brings to the provider's page."""
        sent = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.challenge, self.nonce = sent.get("code_challenge", ""), sent["nonce"]
        return sent
