"""Print the compliance report.

    python -m scripts.compliance_report               # JSON
    python -m scripts.compliance_report --format md   # Markdown, for a record of processing
    python -m scripts.compliance_report --strict      # also exit 1 when a strict-profile check fails
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


async def run(database_url: str = "") -> dict:
    from app import audit_sink, compliance
    from app.config import load_settings
    from app.providers import policy as provider_policy

    settings = load_settings()
    provider_policy.configure(settings.compliance)
    audit_sink.configure(settings)
    engine = create_async_engine(database_url or settings.database.url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            return await compliance.build_report(db, settings)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the compliance report.")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--database-url", default="")
    parser.add_argument("--strict", action="store_true", help="exit 1 when a strict-profile check fails")
    args = parser.parse_args()

    from app import compliance

    report = asyncio.run(run(args.database_url))
    print(compliance.render_markdown(report) if args.format == "md" else json.dumps(report, indent=2, default=str))
    return 1 if args.strict and not report["strict_ready"] else 0


if __name__ == "__main__":
    sys.exit(main())
