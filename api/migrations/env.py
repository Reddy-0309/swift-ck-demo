"""Alembic environment. Connects as the table owner, which no running service uses."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.db import driver_url
from app.models import Base

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

url = os.environ.get("SCK_MIGRATION_DATABASE_URL", "")
if not url:
    raise SystemExit("SCK_MIGRATION_DATABASE_URL is not set")


def include_name(name: str | None, type_: str, _parents: object) -> bool:
    return name == "core" if type_ == "schema" else True


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported")

with create_engine(driver_url(url), poolclass=pool.NullPool).connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=include_name,
        compare_type=True,
        version_table_schema="public",
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()
