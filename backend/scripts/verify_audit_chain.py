"""Check the audit trail's hash chain.

    python -m scripts.verify_audit_chain            # the configured database
    python -m scripts.verify_audit_chain --database-url postgresql+asyncpg://...

Exit status 0 when the chain is intact from the newest retention checkpoint,
1 when it is broken (the first broken sequence number is printed), 2 when the
database cannot be reached.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine


async def run(database_url: str):
    from app import audit_chain

    engine = create_async_engine(database_url)
    try:
        async with AsyncSession(engine) as db:
            return await audit_chain.verify(db)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the audit trail's hash chain.")
    parser.add_argument("--database-url", default="")
    args = parser.parse_args()
    url = args.database_url
    if not url:
        from app.config import load_settings
        url = load_settings().database.url
    try:
        status = asyncio.run(run(url))
    except Exception as exc:
        print(f"Could not check the audit trail: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    span = f"entries {status.first_seq} to {status.last_seq}" if status.checked else "no chained entries yet"
    if status.ok:
        print(f"OK: audit chain intact ({span}; {status.checked} checked, {status.redacted} redacted by erasure).")
        return 0
    print(f"BROKEN at entry {status.broken_seq}: {status.reason} ({status.checked} entries verified before it).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
