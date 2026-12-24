"""T14: addresses that a client types in never reach our own network."""

from __future__ import annotations

import socket

import httpx
import pytest

from app.adapters import outbound
from app.adapters.outbound import OutboundError, public
from app.core.config import ConfigError, Settings, get_settings
from tests.conftest import ENV


def names(monkeypatch, *answers: list[str]) -> list[str]:  # type: ignore[no-untyped-def]
    """Each look-up gives the next answer, as a name server under an attacker's control could."""
    asked: list[str] = []

    def look_up(host: str, port: int, **_: object) -> list[object]:
        asked.append(host)
        found = answers[min(len(asked), len(answers)) - 1]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in found]

    monkeypatch.setattr(socket, "getaddrinfo", look_up)
    return asked


def why(url: str, **kw: object) -> str:
    with pytest.raises(OutboundError) as caught:
        outbound.fetch("GET", url, **kw)  # type: ignore[arg-type]
    assert "example" not in str(caught.value)
    return caught.value.reason


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "224.0.0.1", "255.255.255.255", "192.0.2.1", "::1", "::", "fe80::1%eth0",
        "fc00::1",
        "fd00:ec2::254", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::a9fe:a9fe",
        "2002:7f00:1::", "ff02::1",
    ],
)  # fmt: skip
def test_private_and_metadata_addresses(address: str, monkeypatch) -> None:
    assert not public(address)
    names(monkeypatch, [address])
    assert why("https://idp.example.com/x") == "private_address"


def test_public_addresses() -> None:
    assert public("93.184.215.14") and public("2606:4700::1111") and public("::ffff:8.8.8.8")


def test_one_private_address_among_public_ones_is_enough(monkeypatch) -> None:
    names(monkeypatch, ["93.184.215.14", "10.0.0.1"])
    assert why("https://idp.example.com/") == "private_address"


def test_the_connection_goes_to_the_address_that_was_checked(monkeypatch) -> None:
    """DNS rebinding: the second look-up would give a private address. There is no second one."""
    asked = names(monkeypatch, ["93.184.215.14"], ["127.0.0.1"])
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, stream=httpx.ByteStream(b'{"ok": true}'))

    mock = httpx.MockTransport(answer)
    got = outbound.fetch("GET", "https://idp.example.com/a?b=1", transport=mock)
    assert got.json() == {"ok": True}
    assert asked == ["idp.example.com"]
    assert str(seen[0].url) == "https://93.184.215.14/a?b=1"
    assert seen[0].headers["host"] == "idp.example.com"
    assert seen[0].extensions["sni_hostname"] == "idp.example.com"


def test_redirects_are_not_followed(monkeypatch) -> None:
    names(monkeypatch, ["93.184.215.14"])
    sent = httpx.MockTransport(
        lambda _: httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
    )
    assert why("https://idp.example.com/", transport=sent) == "redirected"


def test_only_https_without_credentials(monkeypatch) -> None:
    names(monkeypatch, ["93.184.215.14"])
    assert why("http://idp.example.com/") == "https_only"
    assert why("file:///etc/passwd") == "https_only"
    assert why("https://u:p@idp.example.com/") == "bad_address"
    assert why("https:///x") == "bad_address"


def test_an_answer_that_never_ends(monkeypatch) -> None:
    names(monkeypatch, ["93.184.215.14"])
    body = httpx.ByteStream(b"x" * (outbound.MAX_ANSWER + 1))
    big = httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    assert why("https://idp.example.com/", transport=big) == "too_large"


def test_a_name_with_a_number_that_means_localhost() -> None:
    # The system's own look-up turns these into 127.0.0.1.
    for host in ("localhost", "127.1", "2130706433", "0x7f000001", "[::1]"):
        assert why(f"https://{host}/") in ("private_address", "unknown_host")


def test_the_stand_in_map_is_for_development_only(monkeypatch) -> None:
    for name, value in {**ENV, "SCK_PRIVATE_ORIGIN_MAP": "http://a=http://b"}.items():
        monkeypatch.setenv(name, value)
    assert Settings().private_origins == {"http://a": "http://b"}
    for environment in ("staging", "production"):
        monkeypatch.setenv("SCK_ENVIRONMENT", environment)
        with pytest.raises(ConfigError, match="PRIVATE_ORIGIN_MAP is for development only"):
            Settings()
    assert get_settings().private_origins == {}
