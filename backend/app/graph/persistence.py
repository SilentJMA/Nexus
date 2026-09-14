"""Persist extraction drafts into the entities/relations tables.

Called by the sync scheduler after ``GraphExtractor.extract`` returns a batch of
drafts. Handles:

- Deduplication per ``(source_id, name, entity_type)`` — existing rows are
  updated (bump mention_count, refresh last_seen_at) rather than inserted.
- Embedding names and facts in a single batched call.
- Resolving relation subject/object names to entity UUIDs.
- Bi-temporal supersession: when the same (subject, predicate, object) turns up
  with a different fact statement, the older row's ``valid_to`` is stamped and
  ``superseded_by`` points at the new row (per the spec's fact-supersession
  requirement).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.extractor import EntityDraft, ExtractionResult, RelationDraft
from app.models.schema import Entity, Relation
from app.providers.base import LLMProvider

logger = logging.getLogger(__name__)


async def persist_extraction(
    db: AsyncSession,
    *,
    source_id: UUID,
    result: ExtractionResult,
    embed_provider: LLMProvider,
) -> tuple[int, int]:
    """Upsert entities and relations. Returns (entities_written, relations_written)."""
    if not result.entities and not result.relations:
        return (0, 0)

    entity_map = await _upsert_entities(db, source_id, result.entities, embed_provider)
    relations_written = await _upsert_relations(
        db, source_id, result.relations, entity_map, embed_provider
    )
    return (len(entity_map), relations_written)


async def _upsert_entities(
    db: AsyncSession,
    source_id: UUID,
    drafts: list[EntityDraft],
    embed_provider: LLMProvider,
) -> dict[str, UUID]:
    """Insert new entities, update existing ones; return name -> entity_id map."""
    if not drafts:
        return {}

    # Collapse duplicates within this batch by (name, type).
    canonical: dict[tuple[str, str], EntityDraft] = {}
    for d in drafts:
        key = (d.name, d.entity_type)
        canonical.setdefault(key, d)

    existing_rows = (
        await db.execute(
            select(Entity).where(
                Entity.source_id == source_id,
                Entity.name.in_({d.name for d in canonical.values()}),
            )
        )
    ).scalars().all()
    existing_by_key = {(e.name, e.entity_type): e for e in existing_rows}

    now = datetime.now(timezone.utc)
    new_drafts: list[EntityDraft] = []
    entity_map: dict[str, UUID] = {}

    for key, draft in canonical.items():
        existing = existing_by_key.get(key)
        if existing is not None:
            existing.mention_count = (existing.mention_count or 0) + 1
            existing.last_seen_at = now
            if draft.description and not existing.description:
                existing.description = draft.description
            entity_map[draft.name] = existing.id
        else:
            new_drafts.append(draft)

    if new_drafts:
        embeddings = await _embed_batch(
            embed_provider, [_entity_embed_text(d) for d in new_drafts]
        )
        for draft, embedding in zip(new_drafts, embeddings):
            record = Entity(
                source_id=source_id,
                name=draft.name,
                entity_type=draft.entity_type,
                description=draft.description,
                name_embedding=embedding,
                confidence=draft.confidence,
            )
            db.add(record)
            await db.flush()
            entity_map[draft.name] = record.id

    return entity_map


async def _upsert_relations(
    db: AsyncSession,
    source_id: UUID,
    drafts: list[RelationDraft],
    entity_map: dict[str, UUID],
    embed_provider: LLMProvider,
) -> int:
    resolvable = [
        d for d in drafts if d.subject in entity_map and d.object in entity_map
    ]
    if not resolvable:
        return 0

    embeddings = await _embed_batch(embed_provider, [d.fact for d in resolvable])
    now = datetime.now(timezone.utc)
    written = 0

    for draft, embedding in zip(resolvable, embeddings):
        subject_id = entity_map[draft.subject]
        object_id = entity_map[draft.object]

        # Bi-temporal supersession: an existing live relation with the same
        # (subject, predicate, object) but a different fact statement gets its
        # valid_to stamped and superseded_by set once we've inserted the new one.
        prior = (
            await db.execute(
                select(Relation).where(
                    Relation.subject_id == subject_id,
                    Relation.object_id == object_id,
                    Relation.predicate == draft.predicate,
                    Relation.valid_to.is_(None),
                )
            )
        ).scalar_one_or_none()

        if prior is not None and prior.fact == draft.fact:
            # Same fact restated — nothing to record.
            continue

        record = Relation(
            source_id=source_id,
            source_ref=draft.source_ref,
            subject_id=subject_id,
            object_id=object_id,
            predicate=draft.predicate,
            fact=draft.fact,
            fact_embedding=embedding,
            confidence=draft.confidence,
            valid_from=now,
        )
        db.add(record)
        await db.flush()

        if prior is not None:
            prior.valid_to = now
            prior.superseded_by = record.id

        written += 1

    return written


async def _embed_batch(
    provider: LLMProvider, texts: list[str]
) -> list[list[float]]:
    if not texts:
        return []
    try:
        return await provider.embed(texts)
    except Exception:
        logger.exception("Graph persistence: embedding failed")
        # Return zero-vectors of the right dimension to keep the flow going.
        from app.models.schema import _get_embedding_dim  # local to avoid cycles

        dim = _get_embedding_dim()
        return [[0.0] * dim for _ in texts]


def _entity_embed_text(draft: EntityDraft) -> str:
    if draft.description:
        return f"{draft.name} ({draft.entity_type}): {draft.description}"
    return f"{draft.name} ({draft.entity_type})"


def chunks_from_rows(rows: Iterable[tuple[str, str]], *, min_chars: int) -> list:
    """Convenience: filter (source_ref, content) tuples to those worth extracting."""
    from app.graph.extractor import ChunkInput

    return [ChunkInput(source_ref=r, content=c) for r, c in rows if len(c) >= min_chars]
