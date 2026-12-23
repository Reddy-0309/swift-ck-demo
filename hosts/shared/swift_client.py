"""How a client application asks Swift for guidance (Model B). Runs on the server, never in a browser.

Standard library only, so it can be copied into another project.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any


class SwiftError(Exception):
    """Swift could not be reached or refused the request. ``code`` is safe to show and to log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def user_claim(host_id: str, secret: str, user: str, roles: list[str], seconds: int = 60) -> str:
    """A signed statement about who is asking. Make a new one for each request: it works once."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "iss": host_id,
        "aud": "swift-knowledge",
        "sub": user,  # your own stable id for this person, never a name or an address
        "roles": roles,
        "iat": now,
        "exp": now + seconds,
        "jti": uuid.uuid4().hex,
    }
    body = ".".join(_b64(json.dumps(x, separators=(",", ":")).encode()) for x in (header, claims))
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(signature)}"


@dataclass(frozen=True)
class SwiftClient:
    base_url: str
    tenant: str
    host_id: str
    api_key: str
    claim_secret: str
    version: str
    timeout: float = 5

    def __repr__(self) -> str:  # the secrets must not end up in a log
        return f"SwiftClient({self.base_url}, {self.tenant}, {self.host_id})"

    def ask(self, user: str, roles: list[str], language: str, **context: str) -> dict[str, Any]:
        """``context`` holds task_id, situation_code, equipment_model, query and so on."""
        body = {
            "contract_version": "1.0",
            "tenant_id": self.tenant,
            "request_id": uuid.uuid4().hex,
            "language": language,
            "host_app_id": self.host_id,
            "host_version": self.version,
            **{k: v for k, v in context.items() if v},
        }
        claim = user_claim(self.host_id, self.claim_secret, user, roles)
        return self._post("/api/host/knowledge", body, {"X-Swift-User": claim})

    def report_package(self, package_id: str) -> dict[str, Any]:
        """Tell Swift which package is in use, and learn whether it may still be used."""
        body = {"package_id": package_id, "host_version": self.version}
        return self._post("/api/host/deployments", body, {})

    def _post(self, path: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310  the address comes from the operator
            self.base_url + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Swift-Key": self.api_key, **headers},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as reply:  # noqa: S310
                out: dict[str, Any] = json.load(reply)
                return out
        except urllib.error.HTTPError as exc:
            try:
                code = str(json.load(exc)["code"])
            except (ValueError, KeyError, TypeError):
                code = f"http_{exc.code}"
            raise SwiftError(code) from exc
        except (OSError, ValueError) as exc:
            raise SwiftError("swift_unreachable") from exc
