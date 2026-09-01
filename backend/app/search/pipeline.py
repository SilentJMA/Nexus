"""Search pipeline with multiple retrieval strategies and fusion."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.registry import ProviderRegistry

logger = logging.getLogger(__name__)

TOP_K = 20


@dataclass
class EvidenceRow:
    """A single piece of evidence returned by the search pipeline."""

    content: str
    source_url: str
    source_type: str
    source_name: str
    score: float
    recency: float
    metadata: dict[str, Any] = field(default_factory=dict)


class SearchPipeline:
    """Orchestrates multi-strategy retrieval, fusion, and reranking."""

    def __init__(self, db: AsyncSession, registry: ProviderRegistry) -> None:
        self._db = db
        self._registry = registry

    async def search(
        self,
        query: str,
        project_id: str,
        tools: list[str] | None = None,
    ) -> list[EvidenceRow]:
        """Run the full search pipeline: retrieve, fuse, rerank.

        Args:
            query: The user's natural language query.
            project_id: Scope results to sources linked to this project.
            tools: Optional list of retriever names to use. If None, uses all.

        Returns:
            Ranked list of evidence rows.
        """
        available_retrievers = {
            "vector": self._vector_search,
            "fulltext": self._fulltext_search,
            "code": self._code_search,
        }

        active = tools if tools else list(available_retrievers.keys())
        all_results: list[list[EvidenceRow]] = []

        for name in active:
            retriever = available_retrievers.get(name)
            if retriever is not None:
                try:
                    results = await retriever(query, project_id)
                    all_results.append(results)
                except Exception:
                    logger.exception("Retriever %s failed", name)

        fused = self._rrf_fusion(all_results)

        if fused:
            fused = await self._rerank(query, fused)

        return fused

    async def _embed_query(self, query: str) -> list[float]:
        """Embed the query text using the configured embedding provider."""
        provider = self._registry.get_embed_provider()
        embeddings = await provider.embed([query])
        return embeddings[0]

    async def _vector_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve results via pgvector cosine similarity across the unified view."""
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

        result = await self._db.execute(
            text("""
                SELECT
                    eu.content,
                    eu.source_ref,
                    eu.source_type,
                    ds.name AS source_name,
                    1 - (eu.embedding <=> :embedding::vector) AS similarity,
                    eu.metadata,
                    eu.created_at
                FROM embeddings_unified eu
                JOIN data_sources ds ON ds.id = eu.source_id
                JOIN project_sources ps ON ps.source_id = ds.id
                WHERE ps.project_id = :project_id::uuid
                ORDER BY eu.embedding <=> :embedding::vector
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_id": project_id,
                "top_k": TOP_K,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.content,
                source_url=row.source_ref,
                source_type=row.source_type,
                source_name=row.source_name,
                score=float(row.similarity),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    async def _fulltext_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve results via PostgreSQL full-text search with ts_rank and trigram similarity."""
        result = await self._db.execute(
            text("""
                SELECT
                    eu.content,
                    eu.source_ref,
                    eu.source_type,
                    ds.name AS source_name,
                    ts_rank_cd(
                        to_tsvector('english', eu.content),
                        plainto_tsquery('english', :query)
                    ) + similarity(eu.content, :query) * 0.5 AS rank_score,
                    eu.metadata,
                    eu.created_at
                FROM embeddings_unified eu
                JOIN data_sources ds ON ds.id = eu.source_id
                JOIN project_sources ps ON ps.source_id = ds.id
                WHERE ps.project_id = :project_id::uuid
                  AND (
                      to_tsvector('english', eu.content) @@ plainto_tsquery('english', :query)
                      OR similarity(eu.content, :query) > 0.1
                  )
                ORDER BY rank_score DESC
                LIMIT :top_k
            """),
            {
                "query": query,
                "project_id": project_id,
                "top_k": TOP_K,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.content,
                source_url=row.source_ref,
                source_type=row.source_type,
                source_name=row.source_name,
                score=float(row.rank_score),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    async def _code_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve code snippets via vector similarity scoped to code_embeddings."""
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

        result = await self._db.execute(
            text("""
                SELECT
                    ce.content,
                    ce.source_ref,
                    ds.name AS source_name,
                    1 - (ce.embedding <=> :embedding::vector) AS similarity,
                    ce.metadata,
                    ce.created_at
                FROM code_embeddings ce
                JOIN data_sources ds ON ds.id = ce.source_id
                JOIN project_sources ps ON ps.source_id = ds.id
                WHERE ps.project_id = :project_id::uuid
                ORDER BY ce.embedding <=> :embedding::vector
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_id": project_id,
                "top_k": TOP_K,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.content,
                source_url=row.source_ref,
                source_type="code",
                source_name=row.source_name,
                score=float(row.similarity),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    def _rrf_fusion(
        self,
        result_lists: list[list[EvidenceRow]],
        k: int = 60,
    ) -> list[EvidenceRow]:
        """Reciprocal Rank Fusion across multiple result lists.

        Each document's fused score = sum(1 / (k + rank)) across all lists
        where it appears.
        """
        scores: dict[str, float] = {}
        evidence_map: dict[str, EvidenceRow] = {}

        for results in result_lists:
            for rank, row in enumerate(results):
                doc_key = f"{row.source_type}:{row.source_url}"
                scores[doc_key] = scores.get(doc_key, 0.0) + 1.0 / (k + rank + 1)
                if doc_key not in evidence_map:
                    evidence_map[doc_key] = row

        sorted_keys = sorted(scores, key=lambda x: scores[x], reverse=True)
        fused: list[EvidenceRow] = []
        for key in sorted_keys:
            row = evidence_map[key]
            row.score = scores[key]
            fused.append(row)
        return fused

    async def _rerank(self, query: str, rows: list[EvidenceRow]) -> list[EvidenceRow]:
        """Rerank fused results using the configured reranking provider."""
        provider = self._registry.get_rerank_provider()
        documents = [row.content for row in rows]
        ranked = await provider.rerank(query, documents)
        reordered: list[EvidenceRow] = []
        for item in ranked:
            idx = item["index"]
            row = rows[idx]
            row.score = item["score"]
            reordered.append(row)
        return reordered
