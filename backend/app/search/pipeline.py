"""Search pipeline with multiple retrieval strategies, fusion, and reranking."""

from __future__ import annotations

import asyncio
import json as _json
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import cache as embed_cache
from app.config import SearchConfig
from app.providers.registry import ProviderRegistry
from app.search.planner import plan_query

logger = logging.getLogger(__name__)

TOP_K = 20
MIN_RESULTS_FOR_RERANK = 5


@dataclass
class SearchFilters:
    """Optional filters applied to every retriever's SQL query."""

    source_types: list[str] | None = None
    source_ids: list[str] | None = None
    date_after: datetime | None = None
    date_before: datetime | None = None
    metadata_filters: dict[str, Any] | None = None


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


@dataclass
class SearchResult:
    """Pipeline output with metadata for the UI step telemetry."""

    evidence: list[EvidenceRow]
    active_tools: list[str]
    fused_count: int
    rerank_ran: bool


_SOURCE_TYPE_HALF_LIFE_KEY = {
    "slack": "slack_half_life_days",
    "code": "code_half_life_days",
    "wiki": "wiki_half_life_days",
    "custom": "custom_half_life_days",
    "document": "custom_half_life_days",
}


_RETRIEVER_SOURCE_TYPES: dict[str, str | None] = {
    "vector": None,
    "fulltext": None,
    "code": "code",
    "thread_summary": "slack",
    "slack_fts": "slack",
    "wiki_vector": "wiki",
    "graph": None,
}


def _has_source_type(retriever: str, source_types: set[str]) -> bool:
    """Return True if the retriever's required source type exists in scope."""
    required = _RETRIEVER_SOURCE_TYPES.get(retriever)
    return required is None or required in source_types


def _build_filter_clauses(
    filters: SearchFilters | None,
    table_alias: str = "eu",
    source_table_alias: str = "ds",
) -> tuple[str, dict[str, Any]]:
    """Build SQL WHERE fragments and params from SearchFilters.

    Returns (sql_fragment, params) where sql_fragment can be appended after
    existing WHERE clauses with ``AND``.
    """
    if filters is None:
        return "", {}

    clauses: list[str] = []
    params: dict[str, Any] = {}

    if filters.source_types:
        clauses.append(f"{source_table_alias}.type::text = ANY(:_f_source_types)")
        params["_f_source_types"] = filters.source_types

    if filters.source_ids:
        clauses.append(f"{table_alias}.source_id = ANY(CAST(:_f_source_ids AS uuid[]))")
        params["_f_source_ids"] = filters.source_ids

    if filters.date_after:
        clauses.append(f"{table_alias}.created_at > :_f_date_after")
        params["_f_date_after"] = filters.date_after

    if filters.date_before:
        clauses.append(f"{table_alias}.created_at < :_f_date_before")
        params["_f_date_before"] = filters.date_before

    if filters.metadata_filters:
        clauses.append(f"{table_alias}.metadata_ @> CAST(:_f_metadata AS jsonb)")
        params["_f_metadata"] = _json.dumps(filters.metadata_filters)

    sql = ""
    if clauses:
        sql = " AND " + " AND ".join(clauses)
    return sql, params


class SearchPipeline:
    """Orchestrates multi-strategy retrieval, fusion, and reranking."""

    def __init__(
        self,
        db: AsyncSession,
        registry: ProviderRegistry,
        search_config: SearchConfig | None = None,
        session_factory: Callable[[], AsyncSession] | None = None,
        graph_enabled: bool = False,
    ) -> None:
        self._db = db
        self._registry = registry
        self._config = search_config or SearchConfig()
        self._session_factory = session_factory
        self._graph_enabled = graph_enabled

    async def search(
        self,
        query: str,
        project_ids: list[str] | None = None,
        tools: list[str] | None = None,
        filters: SearchFilters | None = None,
        *,
        restricted: bool = False,
    ) -> SearchResult:
        """Search the listed projects.

        ``restricted`` decides what an empty ``project_ids`` means. False (the
        default, for callers that are not acting for a scoped user): search
        every source. True: search exactly the listed projects, so an empty
        list finds nothing. Routes acting for a user pass the scope computed
        by ``app.access`` and never rely on the empty-means-everything rule.
        """
        if restricted and not project_ids:
            return SearchResult(evidence=[], active_tools=[], fused_count=0, rerank_ran=False)
        available_retrievers = {
            "vector": self._vector_search,
            "fulltext": self._fulltext_search,
            "code": self._code_search,
            "thread_summary": self._thread_summary_search,
            "slack_fts": self._slack_fts_search,
            "wiki_vector": self._wiki_vector_search,
            "graph": self._graph_search,
        }

        t0 = time.perf_counter()
        pids = project_ids or []

        # Embed once up front so concurrent retrievers share the vector. The embed
        # call (external, ~100-300ms on a cache miss) is independent of the source-type
        # lookup that drives planning, so overlap the two. If the caller pinned a tool
        # list without any vector retriever we skip embedding entirely.
        vector_tools = ("vector", "code", "thread_summary", "wiki_vector", "graph")
        needs_embed = tools is None or not tools or any(n in vector_tools for n in tools)
        if needs_embed:
            # Both must finish before an error leaves this function: a failed
            # embed otherwise abandons the source-type query mid-flight on the
            # request's session, which then sits idle in transaction after the
            # caller has already rolled back.
            source_types, embed_result = await asyncio.gather(
                self._available_source_types(pids), self._embed_query(query),
                return_exceptions=True,
            )
            for outcome in (source_types, embed_result):
                if isinstance(outcome, BaseException):
                    raise outcome
        else:
            source_types = await self._available_source_types(pids)
        active = tools if tools else await self._plan(query, source_types)
        active = [n for n in active if n in available_retrievers]
        t_embed = time.perf_counter()

        async def run(name: str) -> tuple[str, list[EvidenceRow]]:
            fn = available_retrievers[name]
            try:
                if self._session_factory is not None:
                    async with self._session_factory() as db:
                        return name, await fn(query, pids, db, filters)
                return name, await fn(query, pids, self._db, filters)
            except Exception as exc:
                logger.exception("Retriever %s failed: %s", name, exc)
                return name, []

        if self._session_factory is not None:
            all_results = list(await asyncio.gather(*(run(n) for n in active)))
        else:
            all_results = [await run(n) for n in active]

        t_retrieve = time.perf_counter()
        fused = self._rrf_fusion(all_results)
        self._apply_age_decay(fused)
        fused = self._enforce_source_diversity(fused)
        fused_count = len(fused)

        rerank_ran = False
        rerank_n = self._config.rerank_top_n
        if self._config.rerank_enabled and len(fused) >= MIN_RESULTS_FOR_RERANK:
            rerank_ran = True
            top = fused[:rerank_n]
            rest = fused[rerank_n:]
            try:
                top = await asyncio.wait_for(self._rerank(query, top), timeout=self._config.rerank_timeout_s)
            except Exception as exc:
                logger.warning("Rerank skipped (%s); keeping fusion order", exc)
                rerank_ran = False
            fused = top + rest

        t_rerank = time.perf_counter()
        if self._config.context_expansion_chunks > 0:
            fused = await self._expand_context(fused)
        t_end = time.perf_counter()
        cs = embed_cache.stats()
        logger.info(
            "search timings: embed=%.2fs retrieve=%.2fs rerank=%.2fs expand=%.2fs total=%.2fs "
            "tools=%s results=%d cache=embed %d/%d rerank %d/%d",
            t_embed - t0, t_retrieve - t_embed, t_rerank - t_retrieve, t_end - t_rerank, t_end - t0,
            active, len(fused),
            cs["embed_hit"], cs["embed_hit"] + cs["embed_miss"],
            cs["rerank_hit"], cs["rerank_hit"] + cs["rerank_miss"],
        )

        return SearchResult(
            evidence=fused,
            active_tools=active,
            fused_count=fused_count,
            rerank_ran=rerank_ran,
        )

    async def _available_source_types(self, project_ids: list[str]) -> set[str]:
        result = await self._db.execute(
            text("""
                SELECT DISTINCT ds.type::text AS t
                FROM data_sources ds
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))
            """),
            {"project_ids": project_ids, "no_filter": not project_ids},
        )
        return {row[0] for row in result.fetchall()}

    async def _plan(self, query: str, source_types: set[str]) -> list[str]:
        """Pick retrievers for this query.

        When ``use_llm_planner`` is enabled, delegates to the LLM-based planner
        in ``search.planner`` which selects tools based on query semantics.
        Falls back to the heuristic (source-type based) on failure or when
        the flag is off.
        """
        if self._config.use_llm_planner:
            try:
                provider = self._registry.get_synth_provider()
                tools = await plan_query(query, provider)
                valid = [t for t in tools if _has_source_type(t, source_types)]
                if valid:
                    logger.info("LLM planner selected: %s", valid)
                    return valid
            except Exception:
                logger.warning("LLM planner failed, falling back to heuristic")

        return self._heuristic_plan(source_types)

    def _heuristic_plan(self, source_types: set[str]) -> list[str]:
        """Pick retrievers based on which source types actually exist in scope."""
        tools = ["vector", "fulltext"]
        if "code" in source_types:
            tools.append("code")
        if "slack" in source_types:
            tools.extend(["slack_fts", "thread_summary"])
        if "wiki" in source_types:
            tools.append("wiki_vector")
        if self._graph_enabled:
            tools.append("graph")
        return tools

    # ------------------------------------------------------------------
    # Embedding helper
    # ------------------------------------------------------------------

    async def embed_query(self, query: str) -> list[float]:
        """Public access to the (cached) query embedding, e.g. for the answer cache."""
        return await self._embed_query(query)

    async def _embed_query(self, query: str) -> list[float]:
        key = embed_cache.embedding_key(self._registry.embed_model_id(), query)
        cached = await embed_cache.get_embedding(key)
        if cached is not None:
            return cached
        provider = self._registry.get_embed_provider()
        embeddings = await provider.embed([query])
        vec = embeddings[0]
        await embed_cache.set_embedding(key, vec)
        return vec

    # ------------------------------------------------------------------
    # Retrievers
    # ------------------------------------------------------------------

    async def _vector_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"
        f_sql, f_params = _build_filter_clauses(filters, "eu", "ds")

        result = await db.execute(
            text(f"""
                SELECT
                    eu.content,
                    eu.source_ref,
                    eu.source_type,
                    ds.name AS source_name,
                    1 - (eu.embedding <=> CAST(:embedding AS vector)) AS similarity,
                    eu.metadata,
                    eu.created_at
                FROM embeddings_unified eu
                JOIN data_sources ds ON ds.id = eu.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[]))){f_sql}
                ORDER BY eu.embedding <=> CAST(:embedding AS vector)
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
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

    async def _fulltext_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        # Scans every row: the `OR similarity(...) > 0.1` fallback has no selective
        # index at that threshold (dropping/replacing it would change ranking).
        # `content_tsv` (migration 013) at least removes per-row tokenising. With
        # `content` TOASTed next to the stored tsvector the heap looks small, so the
        # planner stops choosing a parallel scan; zero the setup cost for this one
        # statement (min_parallel_table_scan_size still keeps small tables serial).
        f_sql, f_params = _build_filter_clauses(filters, "eu", "ds")
        await db.execute(text("SET LOCAL parallel_setup_cost = 0"))
        result = await db.execute(
            text(f"""
                WITH query_idf AS (
                    SELECT
                        word,
                        COALESCE(
                            ln((SELECT GREATEST(total_docs, 1) FROM term_stats LIMIT 1)::float
                               / GREATEST(ts.df, 1)),
                            1.0
                        ) AS idf
                    FROM unnest(
                        regexp_split_to_array(lower(:query), '\\s+')
                    ) AS word
                    LEFT JOIN term_stats ts ON ts.term = word
                )
                SELECT
                    eu.content,
                    eu.source_ref,
                    eu.source_type,
                    ds.name AS source_name,
                    (
                        ts_rank_cd(
                            eu.content_tsv,
                            plainto_tsquery('english', :query)
                        )
                        * COALESCE((SELECT AVG(idf) FROM query_idf), 1.0)
                        + similarity(eu.content, :query) * 0.3
                    ) AS rank_score,
                    eu.metadata,
                    eu.created_at
                FROM embeddings_unified eu
                JOIN data_sources ds ON ds.id = eu.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))
                  AND (
                      eu.content_tsv @@ plainto_tsquery('english', :query)
                      OR similarity(eu.content, :query) > 0.1
                  ){f_sql}
                ORDER BY rank_score DESC
                LIMIT :top_k
            """),
            {
                "query": query,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
            },
        )
        rows = result.fetchall()
        # A failed query aborts the transaction, and the rollback discards SET LOCAL.
        await db.execute(text("SET LOCAL parallel_setup_cost TO DEFAULT"))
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

    async def _code_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"
        f_sql, f_params = _build_filter_clauses(filters, "ce", "ds")

        result = await db.execute(
            text(f"""
                SELECT
                    ce.content,
                    ce.source_ref,
                    ds.name AS source_name,
                    1 - (ce.embedding <=> CAST(:embedding AS vector)) AS similarity,
                    ce.metadata,
                    ce.created_at
                FROM code_embeddings ce
                JOIN data_sources ds ON ds.id = ce.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[]))){f_sql}
                ORDER BY ce.embedding <=> CAST(:embedding AS vector)
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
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

    async def _thread_summary_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        """Search over distilled Slack thread summaries stored in raw_summary."""
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"
        f_sql, f_params = _build_filter_clauses(filters, "se", "ds")

        result = await db.execute(
            text(f"""
                SELECT
                    se.content,
                    se.source_ref,
                    se.raw_summary,
                    ds.name AS source_name,
                    1 - (se.embedding <=> CAST(:embedding AS vector)) AS similarity,
                    se.metadata,
                    se.created_at
                FROM slack_embeddings se
                JOIN data_sources ds ON ds.id = se.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))
                  AND se.raw_summary != ''{f_sql}
                ORDER BY se.embedding <=> CAST(:embedding AS vector)
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.raw_summary if row.raw_summary else row.content,
                source_url=row.source_ref,
                source_type="slack",
                source_name=row.source_name,
                score=float(row.similarity),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    async def _slack_fts_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        """Slack-specific full-text search optimized for message content."""
        f_sql, f_params = _build_filter_clauses(filters, "se", "ds")
        result = await db.execute(
            text(f"""
                SELECT
                    se.content,
                    se.source_ref,
                    ds.name AS source_name,
                    ts_rank_cd(
                        se.content_tsv,
                        plainto_tsquery('english', :query)
                    ) AS rank_score,
                    se.metadata,
                    se.created_at
                FROM slack_embeddings se
                JOIN data_sources ds ON ds.id = se.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))
                  AND se.content_tsv @@ plainto_tsquery('english', :query){f_sql}
                ORDER BY rank_score DESC
                LIMIT :top_k
            """),
            {
                "query": query,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.content,
                source_url=row.source_ref,
                source_type="slack",
                source_name=row.source_name,
                score=float(row.rank_score),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    async def _wiki_vector_search(self, query: str, project_ids: list[str], db: AsyncSession, filters: SearchFilters | None = None) -> list[EvidenceRow]:
        """Vector search scoped to wiki_embeddings table."""
        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"
        f_sql, f_params = _build_filter_clauses(filters, "we", "ds")

        result = await db.execute(
            text(f"""
                SELECT
                    we.content,
                    we.source_ref,
                    ds.name AS source_name,
                    1 - (we.embedding <=> CAST(:embedding AS vector)) AS similarity,
                    we.metadata,
                    we.created_at
                FROM wiki_embeddings we
                JOIN data_sources ds ON ds.id = we.source_id
                LEFT JOIN project_sources ps ON ps.source_id = ds.id
                WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[]))){f_sql}
                ORDER BY we.embedding <=> CAST(:embedding AS vector)
                LIMIT :top_k
            """),
            {
                "embedding": embedding_literal,
                "project_ids": project_ids, "no_filter": not project_ids,
                "top_k": TOP_K,
                **f_params,
            },
        )

        rows = result.fetchall()
        return [
            EvidenceRow(
                content=row.content,
                source_url=row.source_ref,
                source_type="wiki",
                source_name=row.source_name,
                score=float(row.similarity),
                recency=row.created_at.timestamp() if row.created_at else 0.0,
                metadata=row.metadata or {},
            )
            for row in rows
        ]

    async def _graph_search(
        self,
        query: str,
        project_ids: list[str],
        db: AsyncSession,
        filters: SearchFilters | None = None,
    ) -> list[EvidenceRow]:
        """Graph-augmented retrieval.

        1. Seed: top-K entities by ``name_embedding`` similarity to the query,
           scoped to the caller's projects.
        2. Expand: 1-hop then 2-hop neighbours through live (``valid_to IS NULL``)
           relations. Each hop dampens the seed score by ``HOP_DECAY``.
        3. Evidence: for each relation touched, fetch the originating chunk
           via ``embeddings_unified`` on (``source_id``, ``source_ref``).
        4. Score: max seed-similarity × hop-decay across every path that
           reached the chunk. A chunk cited by two paths keeps the higher score.

        The retriever is a no-op when the entities table is empty, so RRF fusion
        degrades gracefully when the graph hasn't been populated yet.
        """
        SEED_LIMIT = 8
        HOP_DECAY = 0.7
        MAX_HOPS = 2

        query_embedding = await self._embed_query(query)
        embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

        seed_rows = (
            await db.execute(
                text("""
                    SELECT
                        e.id AS entity_id,
                        1 - (e.name_embedding <=> CAST(:embedding AS vector)) AS similarity
                    FROM entities e
                    JOIN data_sources ds ON ds.id = e.source_id
                    LEFT JOIN project_sources ps ON ps.source_id = ds.id
                    WHERE (:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))
                    ORDER BY e.name_embedding <=> CAST(:embedding AS vector)
                    LIMIT :seed_limit
                """),
                {
                    "embedding": embedding_literal,
                    "project_ids": project_ids,
                    "no_filter": not project_ids,
                    "seed_limit": SEED_LIMIT,
                },
            )
        ).fetchall()

        # entity_id -> best score reached so far (across hops)
        frontier: dict[str, float] = {
            str(row.entity_id): float(row.similarity) for row in seed_rows
        }

        # Community boost: if a community summary strongly matches the query,
        # seed every member entity into the frontier at the community score
        # (dampened). This gives broad "what is X about" queries a way in even
        # when no individual entity name matches directly.
        community_rows = (
            await db.execute(
                text("""
                    SELECT
                        c.entity_ids,
                        1 - (c.summary_embedding <=> CAST(:embedding AS vector)) AS similarity
                    FROM communities c
                    ORDER BY c.summary_embedding <=> CAST(:embedding AS vector)
                    LIMIT 3
                """),
                {"embedding": embedding_literal},
            )
        ).fetchall()

        for row in community_rows:
            if float(row.similarity) < 0.4:
                continue
            score = float(row.similarity) * HOP_DECAY  # community-derived seed is weaker
            for eid in (row.entity_ids or []):
                key = str(eid)
                if score > frontier.get(key, 0.0):
                    frontier[key] = score

        if not frontier:
            return []
        # (source_id, source_ref) -> best score across all paths that hit it
        evidence_scores: dict[tuple[str, str], float] = {}
        visited: set[str] = set(frontier)

        for hop in range(MAX_HOPS):
            if not frontier:
                break

            rel_rows = (
                await db.execute(
                    text("""
                        SELECT
                            r.subject_id AS subject_id,
                            r.object_id AS object_id,
                            r.source_id AS source_id,
                            r.source_ref AS source_ref,
                            r.confidence AS confidence
                        FROM relations r
                        WHERE r.valid_to IS NULL
                          AND (
                            r.subject_id = ANY(CAST(:frontier AS uuid[]))
                            OR r.object_id = ANY(CAST(:frontier AS uuid[]))
                          )
                    """),
                    {"frontier": list(frontier.keys())},
                )
            ).fetchall()

            next_frontier: dict[str, float] = {}
            for rel in rel_rows:
                subj, obj = str(rel.subject_id), str(rel.object_id)
                confidence = float(rel.confidence or 1.0)
                # An edge inherits the highest score of its two endpoints in
                # the current frontier — the relation "carries" that reach.
                edge_score = max(
                    frontier.get(subj, 0.0), frontier.get(obj, 0.0)
                ) * confidence

                ev_key = (str(rel.source_id), rel.source_ref)
                if edge_score > evidence_scores.get(ev_key, 0.0):
                    evidence_scores[ev_key] = edge_score

                # Push the other endpoint into the next frontier at decayed score.
                for neighbour in (subj, obj):
                    if neighbour in visited:
                        continue
                    decayed = edge_score * HOP_DECAY
                    if decayed > next_frontier.get(neighbour, 0.0):
                        next_frontier[neighbour] = decayed

            visited.update(next_frontier)
            frontier = next_frontier

        if not evidence_scores:
            return []

        # Fetch content + source_type + name for the top-K evidence keys.
        top_keys = sorted(
            evidence_scores.items(), key=lambda kv: kv[1], reverse=True
        )[:TOP_K]
        source_ids = [k[0][0] for k in top_keys]
        source_refs = [k[0][1] for k in top_keys]

        content_rows = (
            await db.execute(
                text("""
                    SELECT
                        eu.source_id::text AS source_id,
                        eu.source_ref AS source_ref,
                        eu.source_type AS source_type,
                        eu.content AS content,
                        eu.metadata AS metadata,
                        eu.created_at AS created_at,
                        ds.name AS source_name
                    FROM embeddings_unified eu
                    JOIN data_sources ds ON ds.id = eu.source_id
                    WHERE (eu.source_id, eu.source_ref) IN (
                        SELECT UNNEST(CAST(:source_ids AS uuid[])),
                               UNNEST(CAST(:source_refs AS text[]))
                    )
                """),
                {"source_ids": source_ids, "source_refs": source_refs},
            )
        ).fetchall()

        by_key = {(r.source_id, r.source_ref): r for r in content_rows}
        evidence: list[EvidenceRow] = []
        for (key, score) in top_keys:
            row = by_key.get(key)
            if row is None:
                continue
            evidence.append(
                EvidenceRow(
                    content=row.content,
                    source_url=row.source_ref,
                    source_type=row.source_type,
                    source_name=row.source_name,
                    score=score,
                    recency=row.created_at.timestamp() if row.created_at else 0.0,
                    metadata={**(row.metadata or {}), "retriever": "graph"},
                )
            )
        return evidence

    # ------------------------------------------------------------------
    # Fusion
    # ------------------------------------------------------------------

    def _rrf_fusion(
        self,
        result_lists: list[tuple[str, list[EvidenceRow]]],
    ) -> list[EvidenceRow]:
        """Reciprocal Rank Fusion with per-retriever weights."""
        k = self._config.rrf_k
        weights = self._config.retriever_weights
        scores: dict[str, float] = {}
        evidence_map: dict[str, EvidenceRow] = {}

        for retriever_name, results in result_lists:
            w = weights.get(retriever_name, 1.0)
            for rank, row in enumerate(results):
                doc_key = f"{row.source_type}:{row.source_url}"
                scores[doc_key] = scores.get(doc_key, 0.0) + w / (k + rank + 1)
                if doc_key not in evidence_map:
                    evidence_map[doc_key] = row

        sorted_keys = sorted(scores, key=lambda x: scores[x], reverse=True)
        fused: list[EvidenceRow] = []
        for key in sorted_keys:
            row = evidence_map[key]
            row.score = scores[key]
            fused.append(row)
        return fused

    # ------------------------------------------------------------------
    # Age decay
    # ------------------------------------------------------------------

    def _apply_age_decay(self, rows: list[EvidenceRow]) -> None:
        """Apply exponential age decay: score *= 2^(-age_days / half_life)."""
        now_ts = datetime.now(timezone.utc).timestamp()
        decay_cfg = self._config.age_decay

        for row in rows:
            if row.recency <= 0:
                continue
            age_days = (now_ts - row.recency) / 86400.0
            half_life_key = _SOURCE_TYPE_HALF_LIFE_KEY.get(row.source_type, "custom_half_life_days")
            half_life = getattr(decay_cfg, half_life_key, 365)
            if half_life > 0:
                decay = math.pow(2.0, -age_days / half_life)
                row.score *= decay

    # ------------------------------------------------------------------
    # Source diversity
    # ------------------------------------------------------------------

    def _enforce_source_diversity(self, rows: list[EvidenceRow]) -> list[EvidenceRow]:
        """Cap results per source name to ensure diversity."""
        max_per = self._config.max_results_per_source
        if max_per <= 0:
            return rows

        counts: dict[str, int] = {}
        diverse: list[EvidenceRow] = []
        overflow: list[EvidenceRow] = []

        for row in rows:
            key = row.source_name
            counts[key] = counts.get(key, 0) + 1
            if counts[key] <= max_per:
                diverse.append(row)
            else:
                overflow.append(row)

        return diverse + overflow

    # ------------------------------------------------------------------
    # Reranking
    # ------------------------------------------------------------------

    async def _rerank(self, query: str, rows: list[EvidenceRow]) -> list[EvidenceRow]:
        # Rerank scores are deterministic per (model, query, document): reuse cached
        # scores and only ask the LLM about the documents we haven't scored yet. When
        # every top-N document is cached (e.g. a repeated query) the LLM call is skipped.
        model_id = self._registry.rerank_model_id()
        keys = [embed_cache.rerank_key(model_id, query, r.content) for r in rows]
        scores: list[float | None] = [await embed_cache.get_rerank_score(k) for k in keys]

        miss_idx = [i for i, s in enumerate(scores) if s is None]
        if miss_idx:
            provider = self._registry.get_rerank_provider()
            ranked = await provider.rerank(query, [rows[i].content for i in miss_idx])
            for item in ranked:
                j = item["index"]
                if j < len(miss_idx):
                    row_i = miss_idx[j]
                    scores[row_i] = item["score"]
                    await embed_cache.set_rerank_score(keys[row_i], item["score"])

        for row, score in zip(rows, scores):
            row.score = score if score is not None else 0.0
        rows.sort(key=lambda r: r.score, reverse=True)
        return rows

    # ------------------------------------------------------------------
    # Context expansion
    # ------------------------------------------------------------------

    async def _expand_context(self, rows: list[EvidenceRow]) -> list[EvidenceRow]:
        """Expand the top results with neighbouring chunks from the same document.

        Only the top ``context_expansion_top_n`` rows are expanded (the rest never reach
        the synthesizer), and all neighbours are fetched in a **single** query instead of
        one round-trip per row.
        """
        n = self._config.context_expansion_chunks
        if n <= 0:
            return rows

        top_n = self._config.context_expansion_top_n
        head = rows[:top_n] if top_n > 0 else rows
        tail = rows[top_n:] if top_n > 0 else []

        # Work out, per row, which neighbour chunk indices we want.
        wanted: dict[int, tuple[str, int, set[int]]] = {}
        for i, row in enumerate(head):
            chunk_index = row.metadata.get("chunk_index")
            total_chunks = row.metadata.get("total_chunks")
            if chunk_index is None or total_chunks is None:
                continue
            neighbours = {
                chunk_index + off
                for off in range(-n, n + 1)
                if off != 0 and 0 <= chunk_index + off < total_chunks
            }
            if neighbours:
                wanted[i] = (row.source_url, chunk_index, neighbours)

        if not wanted:
            return rows

        refs = sorted({ref for ref, _, _ in wanted.values()})
        indices = sorted({idx for _, _, nb in wanted.values() for idx in nb})
        try:
            result = await self._db.execute(
                text("""
                    SELECT source_ref, content, metadata
                    FROM embeddings_unified
                    WHERE source_ref = ANY(:refs)
                      AND (metadata->>'chunk_index')::int = ANY(:indices)
                """),
                {"refs": refs, "indices": indices},
            )
            fetched = result.fetchall()
        except Exception:
            logger.debug("Context expansion query failed", exc_info=True)
            return rows

        by_ref: dict[str, list[tuple[int, str]]] = {}
        for rec in fetched:
            ci = (rec.metadata or {}).get("chunk_index")
            if ci is None:
                continue
            by_ref.setdefault(rec.source_ref, []).append((int(ci), rec.content))

        for i, (ref, chunk_index, neighbours) in wanted.items():
            chunks = sorted(c for c in by_ref.get(ref, []) if c[0] in neighbours)
            if not chunks:
                continue
            before = [c for ci, c in chunks if ci < chunk_index]
            after = [c for ci, c in chunks if ci > chunk_index]
            head[i].content = "\n".join(before + [head[i].content] + after)

        return head + tail
