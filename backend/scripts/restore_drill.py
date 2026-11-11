"""Restore drill: prove that the newest backup restores, and restores cleanly.

    python -m scripts.restore_drill --dump nexus-2026-...dump --database-url <scratch db> \\
        [--manifest nexus-2026-...manifest.json] [--erasures erasures.jsonl]
    python -m scripts.restore_drill --skip-restore --database-url <already restored scratch db>

Steps, each printed with its result:

1. restore the dump into the scratch database (``pg_restore``),
2. bring its schema up to this version,
3. re-apply recorded erasures,
4. verify the audit chain,
5. compare table sizes with the manifest written at backup time.

Prints PASS or FAIL and exits 0 or 1. Point it at a throwaway database only:
step 1 replaces everything in it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

# Tables an erasure never shrinks: their size must match the manifest exactly.
STABLE_TABLES = ("data_sources", "projects", "slack_embeddings", "code_embeddings",
                 "wiki_embeddings", "custom_embeddings")
# Tables an erasure may shrink: never larger than the manifest.
SHRINKABLE_TABLES = ("users", "conversations", "api_keys")


def pg_restore(dump: Path, database_url: str) -> tuple[bool, str]:
    url = make_url(database_url)
    cmd = [
        "pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
        "--host", url.host or "localhost", "--port", str(url.port or 5432),
        "--username", url.username or "", "--dbname", url.database or "", str(dump),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env={
            **__import__("os").environ, "PGPASSWORD": url.password or "",
        })
    except FileNotFoundError:
        return False, "pg_restore is not installed here"
    if proc.returncode != 0:
        errors = [line for line in proc.stderr.splitlines() if "ERROR:" in line]
        # Extensions installed by a database superuser cannot be dropped and
        # re-created by the application role. They are already there, so that
        # is not a failed restore; anything else is.
        if errors and all("must be owner of extension" in line for line in errors):
            return True, f"restored (kept {len(errors) // 2 or 1} pre-installed extension(s))"
        return False, (errors or proc.stderr.strip().splitlines() or ["pg_restore failed"])[-1]
    return True, "restored"


async def _counts(database_url: str) -> dict[str, int]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            return {
                table: int((await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())
                for table in STABLE_TABLES + SHRINKABLE_TABLES
            }
    finally:
        await engine.dispose()


def compare(manifest: dict[str, int], actual: dict[str, int]) -> list[str]:
    problems = []
    for table in STABLE_TABLES:
        if table in manifest and actual.get(table) != manifest[table]:
            problems.append(f"{table}: backup had {manifest[table]} rows, restore has {actual.get(table)}")
    for table in SHRINKABLE_TABLES:
        if table in manifest and actual.get(table, 0) > manifest[table]:
            problems.append(f"{table}: restore has more rows ({actual.get(table)}) than the backup ({manifest[table]})")
    return problems


def drill(args: argparse.Namespace) -> bool:
    from app.schema_sync import apply_schema
    from scripts import reapply_erasures, verify_audit_chain

    ok = True

    def step(name: str, passed: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and passed
        print(f"  [{'ok' if passed else 'FAIL'}] {name}: {detail}")

    if not args.skip_restore:
        passed, detail = pg_restore(args.dump, args.database_url)
        step("restore", passed, detail)
        if not passed:
            return False
    try:
        apply_schema(args.database_url)
        step("schema", True, "up to date")
    except Exception as exc:
        step("schema", False, f"{type(exc).__name__}: {exc}")
        return False

    result = asyncio.run(reapply_erasures.run(args.database_url, args.erasures))
    step("erasures", result.ok, f"{len(result.erased)} re-applied of {result.known} recorded, {len(result.failed)} failed")

    chain = asyncio.run(verify_audit_chain.run(args.database_url))
    step("audit chain", chain.ok, "intact" if chain.ok else f"broken at entry {chain.broken_seq}: {chain.reason}")

    if args.manifest and args.manifest.exists():
        manifest = json.loads(args.manifest.read_text()).get("rows", {})
        problems = compare(manifest, asyncio.run(_counts(args.database_url)))
        step("row counts", not problems, "match the backup manifest" if not problems else "; ".join(problems))
    else:
        print("  [--] row counts: no manifest for this backup (taken before manifests were written)")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore the newest backup into a scratch database and check it.")
    parser.add_argument("--dump", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--erasures", type=Path)
    parser.add_argument("--database-url", required=True, help="a THROWAWAY database; it is overwritten")
    parser.add_argument("--skip-restore", action="store_true", help="the dump is already restored there")
    args = parser.parse_args()
    if not args.skip_restore and not args.dump:
        parser.error("--dump is required unless --skip-restore is given")
    print("Restore drill")
    passed = drill(args)
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
