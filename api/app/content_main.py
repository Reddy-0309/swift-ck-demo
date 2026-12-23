"""The content gateway: a separate app on a separate origin for uploaded packages.

It serves no packages until P4.2. It exists now so that the separation is real from the start:
its own process, host, headers and database role, and no route that reads a Swift credential.
"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.http import COMMON, install
from app.core.logs import configure_logging


class ContentSettings(BaseSettings):
    """Only what this process needs. It is never given the platform's secrets."""

    model_config = SettingsConfigDict(env_prefix="SCK_", extra="ignore")

    app_origin: str


def headers(app_origin: str) -> dict[str, str]:
    return {
        **COMMON,
        "Content-Security-Policy": (
            "sandbox allow-scripts allow-same-origin allow-forms allow-popups; "
            "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'self'; "
            f"object-src 'none'; base-uri 'self'; frame-ancestors 'self' {app_origin}"
        ),
        "Cross-Origin-Resource-Policy": "same-site",
        "Cache-Control": "no-store",
    }


def create_app() -> FastAPI:
    settings = ContentSettings()
    configure_logging()
    app = FastAPI(title="Swift content gateway", openapi_url=None, docs_url=None, redoc_url=None)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    install(app, headers(settings.app_origin))
    return app
