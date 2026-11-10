"""Alembic environment configuration for async SQLAlchemy."""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.models.schema import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Database URL, most specific first: the caller (app.schema_sync passes the
# app's own URL), then CK_DATABASE_URL, then DATABASE_URL (what .env and the
# app use), then whatever the .ini says.
db_url = (
    config.attributes.get("database_url")
    or os.environ.get("CK_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
)
if db_url:
    config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

# Arbitrary constant: every process updating a Nexus schema takes this lock.
_SCHEMA_LOCK_KEY = 7_203_118_504


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode — generates SQL without connecting."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode with an async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        # Several app workers start at once and each tries to update the
        # schema. The session-level lock serialises them: the first does the
        # work, the others wait here and then find the database already current.
        await connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _SCHEMA_LOCK_KEY})
        await connection.commit()  # the lock outlives this; the DDL transaction starts clean
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Entry point for online migrations — runs the async loop."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
