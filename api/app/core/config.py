"""Application settings, read from environment variables prefixed ``SCK_``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CONTRACT_VERSION = "0.1-demo"
_DEFAULT_SECRET = "change-me-in-production-0123456789abcdef"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCK_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./data/sck.db"
    storage_dir: Path = Path("./data/storage")
    # "fs" keeps files on disk (Docker volume); "db" keeps them in PostgreSQL so the API can
    # run on stateless hosts such as serverless containers.
    storage_backend: Literal["fs", "db"] = "fs"
    swift_org: str = "swift"
    host_claim_max_age_seconds: int = Field(default=300, ge=30)
    languages: list[str] = ["en", "kn", "ta", "te", "hi", "ml", "mr", "bn"]

    jwt_secret: str = Field(default=_DEFAULT_SECRET, min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 480
    bcrypt_rounds: int = Field(default=12, ge=4, le=16)

    cors_origins: list[str] = ["http://localhost:5173"]
    cors_origin_regex: str | None = None

    source_language: str = "en"
    indic_language: str = "kn"

    extractor: Literal["heuristic", "ollama"] = "heuristic"
    ocr_engine: Literal["auto", "tesseract", "none"] = "auto"
    embedder: Literal["none", "ollama"] = "none"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5"
    ollama_embedding_model: str = "embeddinggemma"
    ollama_timeout_seconds: float = 120.0

    retrieval_min_score: float = Field(default=0.35, ge=0.0, le=1.0)
    min_cell_size: int = Field(default=5, ge=1)
    event_retention_days: int = Field(default=365, ge=1)
    max_upload_bytes: int = 20 * 1024 * 1024
    # Packages and videos sent in pieces (so each request stays small enough for a serverless host).
    max_chunked_upload_bytes: int = 200 * 1024 * 1024
    upload_chunk_bytes: int = 3 * 1024 * 1024

    # Email. "outbox" only records messages (the console shows them); "smtp" also sends them.
    mail_backend: Literal["outbox", "smtp"] = "outbox"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Swift Knowledge <no-reply@example.invalid>"
    smtp_starttls: bool = True
    # Links in emails point here. Defaults to the first allowed web origin.
    public_url: str = ""
    # Lets a scheduler call POST /api/jobs/run. Open without it only while demo login is on.
    cron_secret: str | None = Field(
        default=None,
        min_length=16,
        validation_alias=AliasChoices(
            "SCK_CRON_SECRET", "CRON_SECRET"
        ),  # Vercel Cron sets the latter
    )

    synthetic_mode: bool = True
    # Lists the synthetic sign-in personas. Off by default in production; the hosted
    # demonstration enables it because every account there is fictional.
    demo_login: bool = False
    slide_template: Path | None = None
    seed_demo_data: bool = True
    # Serverless hosts cannot run a migration or seed step before starting. When set, this token
    # lets POST /api/admin/bootstrap create the schema and seed the synthetic demo data once.
    bootstrap_token: str | None = Field(default=None, min_length=16)
    frontend_dist: Path | None = None

    @model_validator(mode="before")
    @classmethod
    def _platform_database_url(cls, values: dict) -> dict:
        """Accept the connection string a managed host injects (``DATABASE_URL``/``POSTGRES_URL``)
        when ``SCK_DATABASE_URL`` is not set, and select the psycopg 3 driver."""
        import os

        if not os.environ.get("SCK_DATABASE_URL") and "database_url" not in values:
            raw = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
            if raw:
                for old in ("postgresql://", "postgres://"):
                    if raw.startswith(old):
                        raw = "postgresql+psycopg://" + raw[len(old) :]
                values["database_url"] = raw
                # A managed-database demo deployment may have no signing secret configured.
                # Derive a stable, private one from the connection string (which carries the
                # database password and is unique per deployment).
                if not os.environ.get("SCK_JWT_SECRET") and "jwt_secret" not in values:
                    import hashlib

                    values["jwt_secret"] = hashlib.sha256(f"sck-jwt:{raw}".encode()).hexdigest()
        return values

    @model_validator(mode="after")
    def _production_safety(self) -> Settings:
        if self.environment == "production" and self.jwt_secret == _DEFAULT_SECRET:
            raise ValueError("SCK_JWT_SECRET must be set to a unique secret in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
