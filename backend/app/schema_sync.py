"""Schema sync — the database brings itself up to date when the app starts.

There is no migration step for whoever installs or upgrades Nexus: no
``alembic upgrade head``, no ``make migrate``. On startup the app compares the
database's schema revision with the one this code expects and applies whatever
is missing — creating every table on a brand-new database, adding only the new
ones on an upgrade. Existing data is never dropped.

Interface:

- ``await ensure_schema(engine, database_url)`` — call once at startup.
- ``python -m app.schema_sync`` — the same thing from a shell (used by the
  container entrypoint before first-run bootstrap).

The revision files under ``backend/alembic/versions`` are how the app knows
what "missing" means; they are an implementation detail, not a procedure.
Several workers starting at once are safe: the first takes a Postgres advisory
lock (see ``alembic/env.py``), the rest wait and find nothing left to do.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_ALEMBIC_DIR = Path(__file__).resolve().parent.parent / "alembic"


def _alembic_config(database_url: str) -> Any:
    from alembic.config import Config

    cfg = Config()  # no .ini file: nothing to keep in sync with .env
    cfg.set_main_option("script_location", str(_ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    cfg.attributes["database_url"] = database_url
    return cfg


def expected_revision() -> str | None:
    """The schema revision this build of the code needs."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_alembic_config("postgresql+asyncpg://")).get_current_head()


async def current_revision(engine: Any) -> str | None:
    """The schema revision the database is at; None for an empty database."""
    from alembic.runtime.migration import MigrationContext

    async with engine.connect() as conn:
        return await conn.run_sync(lambda c: MigrationContext.configure(c).get_current_revision())


def apply_schema(database_url: str) -> None:
    """Bring the database to the expected revision. Blocking; no running event loop."""
    from alembic import command

    command.upgrade(_alembic_config(database_url), "head")


async def ensure_schema(engine: Any, database_url: str, *, enabled: bool = True) -> None:
    """Make sure the database matches the code. No-op when already current."""
    want = expected_revision()
    try:
        have = await current_revision(engine)
    except Exception as exc:
        raise RuntimeError(
            "Cannot reach the database to check its schema. Is PostgreSQL running and is "
            f"DATABASE_URL correct? ({type(exc).__name__}: {exc})"
        ) from exc

    if have == want:
        return
    if not enabled:
        logger.warning(
            "Database schema is at %s but this version needs %s, and database.auto_migrate "
            "is off. Run `python -m app.schema_sync` before serving traffic.", have, want,
        )
        return

    logger.info("Updating database schema: %s -> %s", have or "empty", want)
    # Alembic's async environment starts its own event loop, so it runs in a thread.
    await asyncio.to_thread(apply_schema, database_url)
    logger.info("Database schema is up to date (%s)", want)


def _main() -> int:
    logging.basicConfig(level=logging.INFO, format="[schema] %(message)s")
    url = os.environ.get("CK_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        from app.config import load_settings
        url = load_settings().database.url

    async def _run() -> None:
        from sqlalchemy.ext.asyncio import create_async_engine
        from sqlalchemy.pool import NullPool

        engine = create_async_engine(url, poolclass=NullPool)
        try:
            await ensure_schema(engine, url)
        finally:
            await engine.dispose()

    try:
        asyncio.run(_run())
    except Exception as exc:
        print(f"[schema] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main())
