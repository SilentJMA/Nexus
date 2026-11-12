"""Remove indexed content that no longer exists at its source.

A sync only ever sees what changed, so a page deleted in Confluence (or an
issue, a file, a message) would otherwise stay searchable for ever.
``reconcile`` asks the connector for everything currently in scope and deletes
the rows of documents that are no longer there.

Deleting on the strength of a listing is dangerous, so it refuses when the
listing failed, came back empty for a source that has documents, or would
remove more than a configured share of the source (unless forced). It flushes
and never commits; the caller owns the transaction.
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import document_ref
from app.models.schema import Entity, Relation

logger = logging.getLogger(__name__)

DONE = "done"
ABORTED = "aborted"
UNSUPPORTED = "unsupported"

_BATCH = 500


@dataclass
class ReconcileResult:
    status: str                  # done | aborted | unsupported
    reason: str = ""             # why it was aborted or is unsupported; safe to show
    listed: int = 0              # documents the source says exist
    documents: int = 0           # documents indexed before this run
    deleted_documents: int = 0
    deleted_rows: int = 0
    deleted_relations: int = 0
    deleted_entities: int = 0
    can_force: bool = False      # aborted only by the removal limit: an administrator may force it

    @property
    def ok(self) -> bool:
        return self.status == DONE

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status, "reason": self.reason, "listed": self.listed,
            "documents": self.documents, "deleted_documents": self.deleted_documents,
            "deleted_rows": self.deleted_rows, "deleted_relations": self.deleted_relations,
            "deleted_entities": self.deleted_entities, "can_force": self.can_force,
        }


def _slack_ts(ref: str) -> float | None:
    try:
        return float(ref.rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return None


async def _current_refs(connector: Any, sync_config: Any) -> tuple[set[str] | None, float | None, str]:
    """What the source says exists now.

    Returns ``(refs, window_start, reason)``. ``refs`` is ``None`` when this
    source cannot be listed (``reason`` says why). ``window_start`` is set for
    Slack: only documents at or after it are covered by the listing.
    """
    list_since = getattr(connector, "list_refs_since", None)
    if list_since is not None:
        days = int(getattr(sync_config, "slack_reconcile_days", 0) or 0)
        if days <= 0:
            return None, None, "Slack does not report deleted messages; set sync.slack_reconcile_days to re-check recent ones."
        start = (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()
        return set(await list_since(start)), start, ""

    list_refs = getattr(connector, "list_refs", None)
    if list_refs is None:
        return None, None, "This kind of source cannot list its documents."
    listing = list_refs()
    if inspect.isawaitable(listing):
        listing = await listing
    if listing is None:
        return None, None, "This kind of source cannot list its documents."
    return {ref async for ref in listing}, None, ""


async def reconcile(
    db: AsyncSession,
    *,
    source_id: UUID,
    connector: Any,
    embedding_cls: type,
    sync_config: Any,
    force: bool = False,
) -> ReconcileResult:
    try:
        current, window_start, reason = await _current_refs(connector, sync_config)
    except Exception as exc:
        logger.warning("Reconcile of source %s: listing failed (%s)", source_id, type(exc).__name__)
        return ReconcileResult(ABORTED, f"The source could not be listed ({type(exc).__name__}); nothing was removed.")
    if current is None:
        return ReconcileResult(UNSUPPORTED, reason)

    stored = (
        await db.execute(
            select(embedding_cls.source_ref).where(embedding_cls.source_id == source_id).distinct()
        )
    ).scalars().all()
    by_document: dict[str, list[str]] = {}
    for ref in stored:
        by_document.setdefault(document_ref(ref), []).append(ref)

    # Only documents the listing could have contained may be judged missing.
    if window_start is not None:
        covered = {d for d in by_document if (ts := _slack_ts(d)) is not None and ts >= window_start}
    else:
        covered = set(by_document)

    result = ReconcileResult(DONE, listed=len(current), documents=len(by_document))
    if not covered:
        return result
    if not current:
        result.status = ABORTED
        result.reason = "The source listed nothing although documents are indexed; nothing was removed."
        return result

    missing = sorted(covered - current)
    if not missing:
        return result

    limit = float(getattr(sync_config, "reconcile_max_delete_fraction", 0.5))
    share = len(missing) / len(by_document)
    if share > limit and not force:
        result.status = ABORTED
        result.can_force = True
        result.reason = (
            f"{len(missing)} of {len(by_document)} documents ({share:.0%}) are missing at the source, "
            f"more than the {limit:.0%} limit; nothing was removed. An administrator can force it."
        )
        return result

    deleted_refs = [ref for doc in missing for ref in by_document[doc]]
    for start in range(0, len(deleted_refs), _BATCH):
        batch = deleted_refs[start:start + _BATCH]
        gone = await db.execute(
            delete(embedding_cls)
            .where(embedding_cls.source_id == source_id, embedding_cls.source_ref.in_(batch))
            .returning(embedding_cls.id)
        )
        result.deleted_rows += len(gone.all())
    result.deleted_documents = len(missing)
    result.deleted_relations, result.deleted_entities = await _forget_graph(db, source_id, deleted_refs)
    await db.flush()
    return result


async def _forget_graph(db: AsyncSession, source_id: UUID, deleted_refs: list[str]) -> tuple[int, int]:
    """Drop relations drawn from the deleted chunks, then entities nothing cites any more."""
    touched: set[UUID] = set()
    relations = 0
    for start in range(0, len(deleted_refs), _BATCH):
        batch = deleted_refs[start:start + _BATCH]
        rows = (
            await db.execute(
                delete(Relation)
                .where(Relation.source_id == source_id, Relation.source_ref.in_(batch))
                .returning(Relation.subject_id, Relation.object_id)
            )
        ).all()
        relations += len(rows)
        for subject_id, object_id in rows:
            touched.update((subject_id, object_id))
    if not touched:
        return relations, 0

    entities = 0
    ids = list(touched)
    for start in range(0, len(ids), _BATCH):
        batch = ids[start:start + _BATCH]
        still_cited = (
            await db.execute(
                select(Entity.id)
                .join(Relation, or_(Relation.subject_id == Entity.id, Relation.object_id == Entity.id))
                .where(Entity.id.in_(batch))
                .distinct()
            )
        ).scalars().all()
        orphans = set(batch) - set(still_cited)
        if orphans:
            gone = await db.execute(
                delete(Entity).where(Entity.source_id == source_id, Entity.id.in_(orphans)).returning(Entity.id)
            )
            entities += len(gone.all())
    return relations, entities


async def document_count(db: AsyncSession, source_id: UUID, embedding_cls: type) -> int:
    return int(
        (
            await db.execute(
                select(func.count()).select_from(embedding_cls).where(embedding_cls.source_id == source_id)
            )
        ).scalar_one()
    )
