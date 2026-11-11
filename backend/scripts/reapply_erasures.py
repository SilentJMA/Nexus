"""Erase again every account in the erasure ledger that exists in this database.

Run after restoring a backup: the dump may contain people who were erased
after it was taken.

    python -m scripts.reapply_erasures
    python -m scripts.reapply_erasures --from-file /backups/erasures.jsonl
    python -m scripts.reapply_erasures --database-url postgresql+asyncpg://...

Reads the ``erasure_ledger`` table and, with ``--from-file`` (or
``backup.erasure_file``), the append-only ledger file kept next to the
backups — needed when the restored database is older than the ledger rows.
Exit status 0 on success, 1 if any erasure could not be re-applied.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


async def run(database_url: str, from_file: Path | None = None):
    from app import erasure_ledger
    from app.config import load_settings

    engine = create_async_engine(database_url)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        return await erasure_ledger.reapply(factory, load_settings(), from_file)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Re-apply recorded erasures after a restore.")
    parser.add_argument("--from-file", type=Path, default=None, help="append-only ledger file (erasures.jsonl)")
    parser.add_argument("--database-url", default="")
    args = parser.parse_args()
    url = args.database_url
    if not url:
        from app.config import load_settings
        url = load_settings().database.url
    result = asyncio.run(run(url, args.from_file))
    print(
        f"Ledger holds {result.known} erased account(s); {len(result.erased)} were present here and "
        f"have been erased again; {len(result.failed)} failed."
    )
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
