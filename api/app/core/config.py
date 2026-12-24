"""Settings from ``SCK_*`` environment variables. Production refuses weak values."""

from __future__ import annotations

import base64
import binascii
import re
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

SUPPORTED_LANGUAGES = ("en", "kn", "ta", "te", "hi", "ml", "mr", "bn", "ar", "fr", "es", "de")
SWIFT_TENANT = "swift"
ORG_ID = r"[a-z0-9][a-z0-9-]{1,62}"
#: Marker carried by every development value, so production can recognise one that was copied.
DEV_MARKER = "dev-only"


def portal_address(app_origin: str, domain: str, org_id: str) -> str:
    """Where the people of this organisation sign in: at their own address, if there is one."""
    if not domain or org_id == SWIFT_TENANT:
        return app_origin
    return f"{app_origin.partition('://')[0]}://{org_id}.{domain}"


class ConfigError(RuntimeError):
    """Raised at start-up. Messages name variables and never include their values."""


class StorageSettings(BaseSettings):
    """Shared with the content gateway, which has its own narrower key."""

    model_config = SettingsConfigDict(env_prefix="SCK_", extra="ignore")

    s3_endpoint: str = ""
    s3_public_endpoint: str = ""  # what browsers use; defaults to s3_endpoint
    s3_region: str = "ap-south-1"
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    s3_bucket_content: str = "swift-content"
    presign_ttl_seconds: int = Field(default=900, ge=60, le=3600)


class Settings(StorageSettings):
    environment: Literal["development", "test", "staging", "production"] = "production"
    region: str = "ap-south-1"

    database_url: SecretStr = SecretStr("")
    worker_database_url: SecretStr = SecretStr("")
    #: Reads the views of the portfolio console and nothing else. Empty turns the console off.
    portfolio_database_url: SecretStr = SecretStr("")
    migration_database_url: SecretStr = SecretStr("")

    jwt_secret: SecretStr = SecretStr("")
    jwt_secret_previous: SecretStr = SecretStr("")
    fernet_key: SecretStr = SecretStr("")  # comma-separated, newest first
    package_signing_private_key: SecretStr = SecretStr("")  # Ed25519 PEM, or its base64
    host_key_pepper: SecretStr = SecretStr("")

    app_origin: str = "http://localhost:8080"
    #: With "learn.example.com", the client "acme" also has https://acme.learn.example.com.
    portal_domain: str = ""
    content_domain: str = "content.localhost:8081"
    allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Reverse proxies in front of the API whose X-Forwarded-For entry is trusted. 0 = none.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    s3_bucket_private: str = "swift-private"
    s3_bucket_audit: str = "swift-audit"

    #: Development only: pairs such as http://localhost:8180=http://keycloak:8180. Requests to the
    #: first address go to the second, although it is private and has no certificate.
    private_origin_map: str = ""

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = "Swift Platform <no-reply@example.invalid>"
    smtp_starttls: bool = True

    #: A local Ollama server that may propose drafts. Empty: only the built-in rules are used.
    llm_url: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = Field(default=300, ge=5, le=1200)

    #: Optional embeddings from Ollama, used only to choose between guides that match equally.
    embed_url: str = ""
    embed_model: str = ""

    access_token_minutes: int = Field(default=15, ge=1, le=15)
    session_days: int = Field(default=14, ge=1, le=30)
    min_cell_size: int = Field(default=5, ge=2)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def portal_origin(self, org_id: str) -> str:
        return portal_address(self.app_origin, self.portal_domain, org_id)

    def portal_org(self, origin: str) -> str | None:
        """The organisation of a portal address, or None if it is not one."""
        name, dot, rest = origin.partition("://")[2].partition(".")
        ours = bool(dot) and rest == self.portal_domain and re.fullmatch(ORG_ID, name)
        return name if ours and self.portal_origin(name) == origin else None

    def allows(self, origin: str) -> bool:
        return origin in self.origins or self.portal_org(origin) is not None

    @property
    def origins(self) -> set[str]:
        return {self.app_origin, *self.allowed_origins}

    @property
    def private_origins(self) -> dict[str, str]:
        pairs = [p.partition("=") for p in self.private_origin_map.split(",") if p.strip()]
        return {a.strip(): (b or a).strip() for a, _, b in pairs}

    @property
    def fernet_keys(self) -> list[str]:
        return [k.strip() for k in self.fernet_key.get_secret_value().split(",") if k.strip()]

    @property
    def signing_key(self) -> Ed25519PrivateKey:
        return _load_signing_key(self.package_signing_private_key.get_secret_value())

    @model_validator(mode="after")
    def _check(self) -> Settings:
        problems = _problems(self)
        if problems:
            raise ConfigError("Refusing to start:\n- " + "\n- ".join(problems))
        return self


def _load_signing_key(raw: str) -> Ed25519PrivateKey:
    data = raw.encode()
    if b"BEGIN" not in data:
        data = base64.b64decode(data, validate=True)
    key = load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 key")
    return key


def _weak(value: str) -> str | None:
    if len(value.encode()) < 32:
        return "must be at least 32 random bytes"
    if len(set(value)) < 12:
        return "is not random enough"
    return None


def _under(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _host(url: str) -> str:
    return (urlsplit(url if "//" in url else f"//{url}").hostname or "").lower()


def _problems(s: Settings) -> list[str]:
    """Every rule, so an operator sees all the problems at once."""
    out: list[str] = []
    secrets = {
        "SCK_JWT_SECRET": s.jwt_secret.get_secret_value(),
        "SCK_HOST_KEY_PEPPER": s.host_key_pepper.get_secret_value(),
        "SCK_FERNET_KEY": s.fernet_key.get_secret_value(),
        "SCK_PACKAGE_SIGNING_PRIVATE_KEY": s.package_signing_private_key.get_secret_value(),
    }
    missing = {name for name, value in secrets.items() if not value}
    out += [f"{name} is not set" for name in sorted(missing)]

    for name in ("SCK_JWT_SECRET", "SCK_HOST_KEY_PEPPER"):
        if name not in missing and (why := _weak(secrets[name])):
            out.append(f"{name} {why}")
    previous = s.jwt_secret_previous.get_secret_value()
    if previous and (why := _weak(previous)):
        out.append(f"SCK_JWT_SECRET_PREVIOUS {why}")
    if "SCK_FERNET_KEY" not in missing:
        try:
            for key in s.fernet_keys:
                Fernet(key)
        except ValueError:
            out.append("SCK_FERNET_KEY must hold valid Fernet keys")
    if "SCK_PACKAGE_SIGNING_PRIVATE_KEY" not in missing:
        try:
            _load_signing_key(secrets["SCK_PACKAGE_SIGNING_PRIVATE_KEY"])
        except (ValueError, TypeError, binascii.Error):
            out.append("SCK_PACKAGE_SIGNING_PRIVATE_KEY must be an Ed25519 private key")

    present = [v for n, v in secrets.items() if n not in missing]
    if len(set(present)) != len(present):
        out.append("Secrets must all be different from each other")
    if not s.database_url.get_secret_value():
        out.append("SCK_DATABASE_URL is not set")
    if _host(s.app_origin) == _host(s.content_domain):
        out.append("SCK_CONTENT_DOMAIN must be a different host from SCK_APP_ORIGIN")
    if s.portal_domain and _under(_host(s.content_domain), _host(s.portal_domain)):
        out.append("SCK_CONTENT_DOMAIN must not be under SCK_PORTAL_DOMAIN")
    if s.private_origin_map and s.environment not in ("development", "test"):
        out.append("SCK_PRIVATE_ORIGIN_MAP is for development only")
    if not s.is_production:
        return out

    everything = {
        **secrets,
        "SCK_JWT_SECRET_PREVIOUS": previous,
        "SCK_S3_SECRET_KEY": s.s3_secret_key.get_secret_value(),
        "SCK_DATABASE_URL": s.database_url.get_secret_value(),
        "SCK_PORTFOLIO_DATABASE_URL": s.portfolio_database_url.get_secret_value(),
    }
    out += [f"{n} is a development value" for n, v in everything.items() if DEV_MARKER in v]
    for name, value in {
        "SCK_S3_ACCESS_KEY": s.s3_access_key.get_secret_value(),
        "SCK_S3_SECRET_KEY": s.s3_secret_key.get_secret_value(),
        "SCK_SMTP_HOST": s.smtp_host,
        "SCK_SMTP_USER": s.smtp_user,
        "SCK_SMTP_PASSWORD": s.smtp_password.get_secret_value(),
    }.items():
        if not value:
            out.append(f"{name} is not set")
    if not s.smtp_starttls:
        out.append("SCK_SMTP_STARTTLS must be on")
    for origin in sorted(s.origins):
        if not origin.startswith("https://"):
            out.append("SCK_APP_ORIGIN and SCK_ALLOWED_ORIGINS must use https")
            break
    for name, url in {
        "SCK_S3_ENDPOINT": s.s3_endpoint,
        "SCK_S3_PUBLIC_ENDPOINT": s.s3_public_endpoint,
    }.items():
        if url and not url.startswith("https://"):
            out.append(f"{name} must use https")
    return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
