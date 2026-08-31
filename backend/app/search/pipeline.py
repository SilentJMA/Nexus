"""Search pipeline with multiple retrieval strategies and fusion."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.registry import ProviderRegistry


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
            "thread_summary": self._thread_summary_search,
            "slack_fts": self._slack_fts,
            "wiki_vector": self._wiki_vector_search,
            "code": self._code_search,
        }

        active = tools if tools else list(available_retrievers.keys())
        all_results: list[list[EvidenceRow]] = []

        for name in active:
            retriever = available_retrievers.get(name)
            if retriever is not None:
                results = await retriever(query, project_id)
                all_results.append(results)

        fused = self._rrf_fusion(all_results)

        if fused:
            fused = await self._rerank(query, fused)

        return fused

    async def _vector_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve results via pgvector cosine similarity across the unified view."""
        return []

    async def _fulltext_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve results via PostgreSQL full-text search with ts_rank."""
        return []

    async def _thread_summary_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve Slack thread summaries matching the query."""
        return []

    async def _slack_fts(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve Slack messages via dedicated full-text search."""
        return []

    async def _wiki_vector_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve wiki pages via vector similarity."""
        return []

    async def _code_search(self, query: str, project_id: str) -> list[EvidenceRow]:
        """Retrieve code snippets matching the query."""
        return []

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
