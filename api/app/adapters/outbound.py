"""Requests to addresses that a client typed in: identity providers, learning systems, webhooks.

Such an address could point back into our own network (docs/SECURITY.md T14). So: HTTPS only, every
address the name resolves to must be public, the connection goes to the address that was checked,
redirects are not followed, and the answer is limited in size and time.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings

MAX_ANSWER = 1024 * 1024
SECONDS = 10.0
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class OutboundError(RuntimeError):
    """``reason`` is a stable word. It never holds the address or what the other side said."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Mapping[str, str]
    body: bytes

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError as exc:
            raise OutboundError("not_json") from exc


@dataclass(frozen=True)
class Target:
    """Where to connect, and the name to ask for there."""

    connect: str
    host_header: str
    server_name: str


def public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return public(str(inner))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _addresses(host: str, port: int) -> list[str]:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise OutboundError("unknown_host") from exc
    return list(dict.fromkeys(str(f[4][0]) for f in found))


def check_url(url: str) -> None:
    """The shape only. Used when an address is saved; names can change later."""
    parts = urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}" in get_settings().private_origins:
        return
    if parts.scheme != "https":
        raise OutboundError("https_only")
    if not parts.hostname or parts.username or parts.password or parts.fragment:
        raise OutboundError("bad_address")


def resolve(url: str) -> Target:
    check_url(url)
    parts = urlsplit(url)
    origin, rest = (
        f"{parts.scheme}://{parts.netloc}",
        url[len(f"{parts.scheme}://{parts.netloc}") :],
    )
    rest = rest if rest.startswith("/") else f"/{rest}"
    # Development only: a stand-in on this computer, under the name its own pages use.
    if instead := get_settings().private_origins.get(origin):
        return Target(f"{instead}{rest}", parts.netloc, "")
    assert parts.hostname
    try:
        port = parts.port or 443
    except ValueError as exc:
        raise OutboundError("bad_address") from exc
    addresses = _addresses(parts.hostname, port)
    if not addresses or not all(public(a) for a in addresses):
        raise OutboundError("private_address")
    first = f"[{addresses[0]}]" if ":" in addresses[0] else addresses[0]
    return Target(f"https://{first}:{port}{rest}", parts.netloc, parts.hostname)


def fetch(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    content: bytes | None = None,
    form: Mapping[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Answer:
    target = resolve(url)
    deadline = time.monotonic() + SECONDS
    extensions = {"sni_hostname": target.server_name} if target.server_name else {}
    try:
        with (
            httpx.Client(
                trust_env=False, follow_redirects=False, timeout=SECONDS, transport=transport
            ) as client,
            client.stream(
                method,
                target.connect,
                headers={
                    "User-Agent": "swift-platform",
                    **(headers or {}),
                    "Host": target.host_header,
                    "Accept-Encoding": "identity",
                },
                content=content,
                data=form,
                extensions=extensions,
            ) as reply,
        ):
            if 300 <= reply.status_code < 400:
                raise OutboundError("redirected")
            body = bytearray()
            for piece in reply.iter_raw():
                body += piece
                if len(body) > MAX_ANSWER:
                    raise OutboundError("too_large")
                if time.monotonic() > deadline:
                    raise OutboundError("too_slow")
            return Answer(reply.status_code, dict(reply.headers), bytes(body))
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise OutboundError("unreachable") from exc


def get_json(url: str, headers: Mapping[str, str] | None = None) -> Any:
    answer = fetch("GET", url, headers={"Accept": "application/json", **(headers or {})})
    if not answer.ok:
        raise OutboundError("refused")
    return answer.json()
