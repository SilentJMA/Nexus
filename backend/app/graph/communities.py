"""Community detection over the entity/relation graph.

Runs on-demand (admin endpoint or cron) — not on every sync, since it's a
global structure. Reads all *live* relations, builds a NetworkX graph, detects
communities with greedy modularity maximisation (Louvain-adjacent, no extra
deps), asks an LLM to summarise each one, embeds the summaries, and upserts
into ``communities``.

Deep module behind a small interface: ``CommunityBuilder.rebuild(...)``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Community, Entity, Relation
from app.providers.base import LLMProvider
from app.providers.rerank import collect_completion

logger = logging.getLogger(__name__)


SUMMARY_PROMPT = """You are summarising a cluster of related entities and facts from a knowledge base.

Entities in this cluster:
{entities}

Facts connecting them:
{facts}

Produce a short summary (2-4 sentences) capturing what this cluster is about — the theme, the main actors, and the key relationships. Then produce a short title (3-6 words) for the cluster.

Respond with ONLY a JSON object of this exact shape:
{{"title": "...", "summary": "..."}}
No prose, no explanation, no markdown fences."""


@dataclass
class CommunityDraft:
    entity_ids: list[UUID]
    title: str
    summary: str


@dataclass
class RebuildStats:
    entities: int
    relations: int
    communities: int
    skipped_small: int


class CommunityBuilder:
    """Rebuilds the ``communities`` table from the current entity/relation graph."""

    def __init__(
        self,
        db: AsyncSession,
        distill: LLMProvider,
        embed: LLMProvider,
        *,
        min_size: int = 3,
        max_communities: int = 50,
        max_facts_per_prompt: int = 20,
    ) -> None:
        self._db = db
        self._distill = distill
        self._embed = embed
        self._min_size = min_size
        self._max_communities = max_communities
        self._max_facts_per_prompt = max_facts_per_prompt

    async def rebuild(self) -> RebuildStats:
        """Detect communities, summarise them, and replace the ``communities`` rows.

        A full rebuild — the caller is expected to run this behind a lock. The
        old rows are removed atomically at the end within the same transaction.
        """
        entities, entity_names = await self._load_entities()
        relations = await self._load_live_relations()

        if not entities or not relations:
            logger.info("Community rebuild: graph is empty (entities=%d relations=%d)",
                        len(entities), len(relations))
            return RebuildStats(len(entities), len(relations), 0, 0)

        clusters = self._detect_communities(entities, relations)
        eligible = [c for c in clusters if len(c) >= self._min_size]
        skipped_small = len(clusters) - len(eligible)
        eligible = eligible[: self._max_communities]

        drafts: list[CommunityDraft] = []
        for cluster in eligible:
            draft = await self._summarise_cluster(cluster, entity_names, relations)
            if draft is not None:
                drafts.append(draft)

        await self._replace_communities(drafts)
        return RebuildStats(
            entities=len(entities),
            relations=len(relations),
            communities=len(drafts),
            skipped_small=skipped_small,
        )

    async def _load_entities(self) -> tuple[list[UUID], dict[UUID, str]]:
        rows = (
            await self._db.execute(select(Entity.id, Entity.name, Entity.entity_type))
        ).all()
        ids = [r[0] for r in rows]
        names = {r[0]: f"{r[1]} ({r[2]})" for r in rows}
        return ids, names

    async def _load_live_relations(self) -> list[tuple[UUID, UUID, str, str]]:
        rows = (
            await self._db.execute(
                select(Relation.subject_id, Relation.object_id, Relation.predicate, Relation.fact)
                .where(Relation.valid_to.is_(None))
            )
        ).all()
        return [(r[0], r[1], r[2], r[3]) for r in rows]

    def _detect_communities(
        self,
        entities: list[UUID],
        relations: list[tuple[UUID, UUID, str, str]],
    ) -> list[list[UUID]]:
        try:
            import networkx as nx
            from networkx.algorithms.community import greedy_modularity_communities
        except ImportError:
            logger.warning("networkx not installed — skipping community detection")
            return []

        graph = nx.Graph()
        graph.add_nodes_from(entities)
        for subj, obj, _, _ in relations:
            if subj == obj:
                continue
            # Multi-edge → weight bump; a heavily-related pair sits deeper in the
            # same community than a one-relation pair.
            if graph.has_edge(subj, obj):
                graph[subj][obj]["weight"] += 1
            else:
                graph.add_edge(subj, obj, weight=1)

        try:
            clusters = greedy_modularity_communities(graph, weight="weight")
        except Exception:
            logger.exception("Community detection failed")
            return []

        # Sort communities by size, descending — the biggest are most likely
        # worth summarising within max_communities budget.
        return sorted((list(c) for c in clusters), key=len, reverse=True)

    async def _summarise_cluster(
        self,
        cluster: list[UUID],
        entity_names: dict[UUID, str],
        relations: list[tuple[UUID, UUID, str, str]],
    ) -> CommunityDraft | None:
        member_set = set(cluster)
        member_facts = [
            fact for subj, obj, _, fact in relations
            if subj in member_set and obj in member_set
        ][: self._max_facts_per_prompt]

        entity_lines = "\n".join(f"- {entity_names.get(eid, str(eid))}" for eid in cluster[:40])
        fact_lines = "\n".join(f"- {fact}" for fact in member_facts)

        prompt = SUMMARY_PROMPT.format(entities=entity_lines, facts=fact_lines or "(none)")
        try:
            response = await collect_completion(
                self._distill.complete([{"role": "user", "content": prompt}], temperature=0.0)
            )
        except Exception:
            logger.exception("Community summary LLM call failed")
            return None

        title, summary = _parse_summary_response(response)
        if not title or not summary:
            return None
        return CommunityDraft(entity_ids=list(cluster), title=title, summary=summary)

    async def _replace_communities(self, drafts: list[CommunityDraft]) -> None:
        # Embed all summaries in one batched call.
        if drafts:
            try:
                embeddings = await self._embed.embed([d.summary for d in drafts])
            except Exception:
                logger.exception("Community embedding failed")
                embeddings = [[0.0] * _embedding_dim() for _ in drafts]
        else:
            embeddings = []

        await self._db.execute(delete(Community))
        now = datetime.now(timezone.utc)
        for draft, embedding in zip(drafts, embeddings):
            self._db.add(
                Community(
                    level=0,
                    title=draft.title,
                    summary=draft.summary,
                    summary_embedding=embedding,
                    entity_ids=draft.entity_ids,
                    size=len(draft.entity_ids),
                    rebuilt_at=now,
                )
            )
        await self._db.flush()


def _parse_summary_response(response_text: str) -> tuple[str, str]:
    import json
    import re

    stripped = re.sub(r"```(?:json)?\s*|\s*```", "", response_text.strip())
    match = re.search(r"\{.*\}", stripped, re.DOTALL)
    if not match:
        return ("", "")
    try:
        payload = json.loads(match.group())
        title = str(payload.get("title", "")).strip()
        summary = str(payload.get("summary", "")).strip()
        return title, summary
    except (json.JSONDecodeError, TypeError):
        return ("", "")


def _embedding_dim() -> int:
    from app.models.schema import _get_embedding_dim
    return _get_embedding_dim()
