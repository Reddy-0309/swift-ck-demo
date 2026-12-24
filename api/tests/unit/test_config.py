from __future__ import annotations

import ast
import base64
import os
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from app.core.config import ConfigError, Settings
from tests.conftest import ENV

STRONG = {
    **ENV,
    "SCK_ENVIRONMENT": "production",
    "SCK_S3_ENDPOINT": "https://s3.example.com",
    "SCK_SMTP_HOST": "smtp.example.com",
    "SCK_SMTP_USER": "mailer",
    "SCK_SMTP_PASSWORD": "a-mail-password",
}


def boot(monkeypatch: pytest.MonkeyPatch, **change: str | None) -> Settings:
    for name in list(os.environ):
        if name.startswith("SCK_"):
            monkeypatch.delenv(name)
    for name, value in {**STRONG, **change}.items():
        if value is not None:
            monkeypatch.setenv(name, value)
    return Settings()


def test_a_complete_production_environment_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    assert boot(monkeypatch).is_production


def test_environment_defaults_to_production(monkeypatch: pytest.MonkeyPatch) -> None:
    assert boot(monkeypatch, SCK_ENVIRONMENT=None).is_production


RSA = generate_private_key(65537, 2048).private_bytes(
    Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
)
REJECTED = {
    "missing jwt": {"SCK_JWT_SECRET": None},
    "missing fernet": {"SCK_FERNET_KEY": None},
    "missing signing key": {"SCK_PACKAGE_SIGNING_PRIVATE_KEY": None},
    "missing pepper": {"SCK_HOST_KEY_PEPPER": None},
    "missing database": {"SCK_DATABASE_URL": None},
    "missing storage key": {"SCK_S3_SECRET_KEY": None},
    "missing mail": {"SCK_SMTP_PASSWORD": None},
    "short jwt": {"SCK_JWT_SECRET": "sh0rt-s3cret-value"},
    "repeated jwt": {"SCK_JWT_SECRET": "ab" * 32},
    "short previous jwt": {"SCK_JWT_SECRET_PREVIOUS": "sh0rt-s3cret-value"},
    "short pepper": {"SCK_HOST_KEY_PEPPER": "sh0rt-s3cret-value"},
    "bad fernet": {"SCK_FERNET_KEY": "not-a-fernet-key-but-long-enough-to-try"},
    "bad second fernet": {"SCK_FERNET_KEY": f"{Fernet.generate_key().decode()},n0t-a-key"},
    "wrong key type": {"SCK_PACKAGE_SIGNING_PRIVATE_KEY": base64.b64encode(RSA).decode()},
    "known jwt": {"SCK_JWT_SECRET": "dev-only-jwt-secret-0123456789-abcdefghij"},
    "http origin": {"SCK_APP_ORIGIN": "http://app.example.com"},
    "http extra origin": {"SCK_ALLOWED_ORIGINS": "http://other.example.com"},
    "same hosts": {"SCK_CONTENT_DOMAIN": "app.test"},
    "http storage": {"SCK_S3_ENDPOINT": "http://s3.example.com"},
    "mail without tls": {"SCK_SMTP_STARTTLS": "false"},
}


@pytest.mark.parametrize("change", REJECTED.values(), ids=REJECTED.keys())
def test_production_refuses(change: dict[str, str | None], monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError) as caught:
        boot(monkeypatch, **change)
    message = str(caught.value)
    name = next(iter(change))
    assert name in message or "SCK_APP_ORIGIN" in message
    for value in change.values():
        if value and "://" not in value and value not in ("app.test", "false"):
            assert value not in message, "the message must never contain a value"


def test_reused_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError, match="different from each other"):
        boot(monkeypatch, SCK_HOST_KEY_PEPPER=ENV["SCK_JWT_SECRET"])


def test_every_problem_is_reported_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError) as caught:
        boot(monkeypatch, SCK_JWT_SECRET=None, SCK_FERNET_KEY=None)
    assert "SCK_JWT_SECRET" in str(caught.value)
    assert "SCK_FERNET_KEY" in str(caught.value)


def test_values_are_hidden_when_settings_are_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    shown = repr(boot(monkeypatch))
    for name in ("SCK_JWT_SECRET", "SCK_FERNET_KEY", "SCK_DATABASE_URL", "SCK_SMTP_PASSWORD"):
        assert STRONG[name] not in shown


def test_no_code_derives_a_secret_from_another_setting() -> None:
    """Hashing functions may not be used at all where settings are read."""
    tree = ast.parse((Path(__file__).parents[2] / "app/core/config.py").read_text())
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not names & {"hashlib", "hmac", "secrets", "random"}
