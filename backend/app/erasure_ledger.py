"""The erasure ledger: remember who was erased, so they stay erased.

A backup taken before an erasure still contains the person. Restoring it would
bring them back. The ledger records the id of every erased account (and
nothing else about them) in three places: the ``erasure_ledger`` table, the
audit sink, and — because the restored database may itself predate the ledger
row — an append-only file next to the backups.

Interface:

- ``await record(db, subject_id, actor_pseudonym, settings)`` — called by the
  erasure, in its transaction.
- ``await reapply(session_factory, settings, from_file=None) -> ReapplyResult``
  — erase again every ledger subject that exists in this database. Safe to
  run any number of times; the app runs it at startup.
- ``await prune(db, settings)`` — drop ledger rows older than the longest
  backup can be.

The subject id is pseudonymous personal data kept for this one purpose, and
only for ``backup.ledger_retention_days`` (default 210: longer than the
oldest monthly backup, 6 x 31 days, plus a margin).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


def ledger_file(settings: Any) -> Path | None:
    path = (getattr(getattr(settings, "backup", None), "erasure_file", "") or "").strip()
    return Path(path) if path else None


async def record(db: AsyncSession, subject_id: UUID, actor_pseudonym: str, settings: Any = None) -> None:
    now = datetime.now(timezone.utc)
    await db.execute(
        text(
            "INSERT INTO erasure_ledger (subject_id, erased_at, actor_pseudonym) VALUES (:s, :t, :a) "
            "ON CONFLICT (subject_id) DO NOTHING"
        ),
        {"s": subject_id, "t": now, "a": actor_pseudonym[:32]},
    )
    entry = {"subject_id": str(subject_id), "erased_at": now.isoformat(), "actor": actor_pseudonym}
    try:
        from app import audit_sink
        audit_sink.emit({
            "ts": entry["erased_at"], "seq": None, "action": "erasure_ledger", "actor": actor_pseudonym,
            "resource": "erasure_ledger", "details": {"subject_id": entry["subject_id"]}, "entry_hash": None,
        })
    except Exception:
        logger.debug("erasure ledger sink emit failed", exc_info=True)
    path = ledger_file(settings) if settings is not None else None
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except OSError as exc:
            # The table and the sink still hold it; say so rather than fail the erasure.
            logger.warning("Could not append to the erasure ledger file %s: %s", path, exc)


def read_file(path: Path) -> list[UUID]:
    subjects: list[UUID] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                subjects.append(UUID(json.loads(line)["subject_id"]))
            except (ValueError, KeyError, TypeError):
                logger.warning("Skipping an unreadable line in %s", path)
    except FileNotFoundError:
        pass
    return subjects


@dataclass
class ReapplyResult:
    known: int = 0                     # subjects in the ledger (table and file)
    erased: list[str] = field(default_factory=list)   # pseudonyms erased again now
    failed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed


async def reapply(session_factory: Any, settings: Any, from_file: Path | None = None) -> ReapplyResult:
    """Erase every ledger subject that is present in this database."""
    from app.repositories.users import UsersRepository, user_pseudonym

    result = ReapplyResult()
    subjects: set[UUID] = set()
    path = from_file or ledger_file(settings)
    if path is not None:
        subjects.update(read_file(path))
    async with session_factory() as db:
        subjects.update((await db.execute(text("SELECT subject_id FROM erasure_ledger"))).scalars().all())
        result.known = len(subjects)
        if not subjects:
            return result
        present = (await db.execute(
            text("SELECT id FROM users WHERE id = ANY(:ids)"), {"ids": list(subjects)},
        )).scalars().all()
    for subject in present:
        pseudonym = user_pseudonym(subject)
        try:
            async with session_factory() as db:
                await UsersRepository(db).erase(subject, acting_user_id=None, system=True, settings=settings)
                from app.repositories.audit import AuditRepository
                await AuditRepository(db).record(
                    None, "erase_user", f"users/{pseudonym}", {"reason": "reapplied_after_restore"},
                )
                await db.commit()
            result.erased.append(pseudonym)
        except Exception:
            logger.exception("Could not re-apply the erasure of %s", pseudonym)
            result.failed.append(pseudonym)
    return result


async def prune(db: AsyncSession, settings: Any) -> int:
    days = int(getattr(getattr(settings, "backup", None), "ledger_retention_days", 210) or 0)
    if days <= 0:
        return 0
    gone = await db.execute(
        text("DELETE FROM erasure_ledger WHERE erased_at < now() - make_interval(days => :d)"), {"d": days},
    )
    return int(gone.rowcount or 0)
