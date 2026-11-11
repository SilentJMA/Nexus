"""The audit trail as a hash chain.

Every audit entry gets the next sequence number and two hashes:

- ``content_hash`` = SHA-256 of who, what details and from where
  (``user_id``, ``details``, ``ip_address``);
- ``entry_hash`` = SHA-256 of ``prev_hash`` followed by the canonical JSON of
  ``seq``, ``action``, ``resource``, ``created_at`` and ``content_hash``.

So changing an entry, removing one from the middle, or reordering breaks the
chain at that point. Two things are allowed to alter history, and both leave a
mark that verification understands:

- **Erasure** removes a person from their entries. Those rows get
  ``redacted_at``; their place in the chain still verifies (action, resource,
  time and the original ``content_hash`` are untouched) but their content can
  no longer be compared.
- **Retention** deletes old entries. Before it does, it writes a
  ``retention_checkpoint`` entry naming the newest sequence number it is about
  to remove and that entry's hash; verification starts after it.

Interface: ``await append(db, ...) -> AuditLog``, ``await verify(db) ->
ChainStatus``, ``await checkpoint(db, through_seq)``.

An attacker who can rewrite the whole table can also rebuild a consistent
chain. Ship entries to a sink (``audit.sink``) so a copy exists elsewhere.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import AuditLog

GENESIS = "0" * 64
CHECKPOINT_ACTION = "retention_checkpoint"


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _instant(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def content_hash(user_id: UUID | str | None, details: dict | None, ip_address: str | None) -> str:
    material = _canonical({"user_id": str(user_id) if user_id else None, "details": details or {}, "ip": ip_address})
    return hashlib.sha256(material.encode()).hexdigest()


def entry_hash(prev_hash: str, *, seq: int, action: str, resource: str, created_at: datetime, content: str) -> str:
    body = _canonical({
        "seq": seq, "action": action, "resource": resource,
        "created_at": _instant(created_at), "content_hash": content,
    })
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


async def append(
    db: AsyncSession,
    *,
    user_id: UUID | None,
    action: str,
    resource: str,
    details: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Add the next entry to the chain. Flushes; the caller commits.

    Writers are serialised on the single ``audit_chain_head`` row, held until
    the caller's transaction ends, so sequence numbers have no gaps.
    """
    head = (await db.execute(text("SELECT seq, entry_hash FROM audit_chain_head WHERE id = 1 FOR UPDATE"))).first()
    if head is None:
        await db.execute(text(
            f"INSERT INTO audit_chain_head (id, seq, entry_hash) VALUES (1, 0, '{GENESIS}') ON CONFLICT DO NOTHING"))
        head = (await db.execute(text("SELECT seq, entry_hash FROM audit_chain_head WHERE id = 1 FOR UPDATE"))).first()
    seq = int(head.seq) + 1
    created_at = datetime.now(timezone.utc)
    details = details or {}
    content = content_hash(user_id, details, ip_address)
    this_hash = entry_hash(head.entry_hash, seq=seq, action=action, resource=resource,
                           created_at=created_at, content=content)
    entry = AuditLog(
        user_id=user_id, action=action, resource=resource, details=details, ip_address=ip_address,
        created_at=created_at, seq=seq, prev_hash=head.entry_hash, content_hash=content, entry_hash=this_hash,
    )
    db.add(entry)
    await db.execute(text("UPDATE audit_chain_head SET seq = :s, entry_hash = :h WHERE id = 1"),
                     {"s": seq, "h": this_hash})
    await db.flush()
    return entry


@dataclass(frozen=True)
class ChainStatus:
    ok: bool
    checked: int                 # entries whose place in the chain was verified
    first_seq: int | None        # where verification started
    last_seq: int | None
    broken_seq: int | None = None
    reason: str | None = None
    redacted: int = 0            # entries whose content was removed by an erasure

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "checked": self.checked, "first_seq": self.first_seq, "last_seq": self.last_seq,
            "broken_seq": self.broken_seq, "reason": self.reason, "redacted": self.redacted,
        }


async def verify(db: AsyncSession) -> ChainStatus:
    """Check the chain from the newest retention checkpoint to the head."""
    start_after, expected_prev = 0, GENESIS
    checkpoint = (await db.execute(text(
        "SELECT details FROM audit_log WHERE action = :a AND seq IS NOT NULL ORDER BY seq DESC LIMIT 1"),
        {"a": CHECKPOINT_ACTION})).scalar_one_or_none()
    if checkpoint:
        start_after = int(checkpoint.get("through_seq") or 0)
        expected_prev = str(checkpoint.get("through_hash") or GENESIS)

    rows = (await db.execute(text(
        "SELECT seq, user_id, action, resource, details, ip_address, created_at, "
        "prev_hash, content_hash, entry_hash, redacted_at "
        "FROM audit_log WHERE seq > :s ORDER BY seq"), {"s": start_after})).all()

    expected_seq = start_after + 1
    checked = redacted = 0
    first = rows[0].seq if rows else None
    for row in rows:
        def broken(reason: str) -> ChainStatus:
            return ChainStatus(False, checked, first, row.seq, broken_seq=min(row.seq, expected_seq),
                               reason=reason, redacted=redacted)

        if row.seq != expected_seq:
            return broken(f"entry {expected_seq} is missing")
        if row.prev_hash != expected_prev:
            return broken("does not follow the entry before it")
        if row.redacted_at is None:
            if content_hash(row.user_id, row.details, row.ip_address) != row.content_hash:
                return broken("its content was changed")
        else:
            redacted += 1
        recomputed = entry_hash(row.prev_hash, seq=row.seq, action=row.action, resource=row.resource,
                                created_at=row.created_at, content=row.content_hash)
        if recomputed != row.entry_hash:
            return broken("its action, resource or time was changed")
        expected_prev, expected_seq, checked = row.entry_hash, expected_seq + 1, checked + 1

    head = (await db.execute(text("SELECT seq, entry_hash FROM audit_chain_head WHERE id = 1"))).first()
    if head is not None and rows and (int(head.seq) != rows[-1].seq or head.entry_hash != rows[-1].entry_hash):
        return ChainStatus(False, checked, first, rows[-1].seq, broken_seq=rows[-1].seq + 1,
                           reason="the newest entries are missing", redacted=redacted)
    return ChainStatus(True, checked, first, rows[-1].seq if rows else None, redacted=redacted)


async def checkpoint(db: AsyncSession, through_seq: int) -> AuditLog | None:
    """Record that entries up to ``through_seq`` are about to be removed by retention."""
    through_hash = (await db.execute(
        text("SELECT entry_hash FROM audit_log WHERE seq = :s"), {"s": through_seq})).scalar_one_or_none()
    if through_hash is None:
        return None
    return await append(
        db, user_id=None, action=CHECKPOINT_ACTION, resource="audit_log",
        details={"through_seq": int(through_seq), "through_hash": through_hash},
    )
