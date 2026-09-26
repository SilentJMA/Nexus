<!-- PAGE_ID: diekg_04_search-pipeline -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [routes.py:1-225](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L1-L225)
- [pipeline.py](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/search/pipeline.py)
- [cache.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/cache.py)
- [synthesis_prompt.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/synthesis_prompt.py)

</details>

# Search Pipeline

> **Related Pages**: [[System Architecture|02_architecture.md]], [[LLM Provider System|05_providers.md]]

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_overview -->
## Pipeline Overview

The search pipeline transforms a user query into a synthesized answer through five stages:

```mermaid
graph TD
    A["User Query"] --> B["Query Planning"]
    B --> C["Parallel Retrieval"]
    C --> D["RRF Fusion K=60"]
    D --> E["LLM Reranking"]
    E --> F["Evidence Synthesis"]
    F --> G["SSE Stream"]

    subgraph Retrievers
        C1["Vector Similarity"]
        C2["Full-Text Search"]
        C3["Thread Summary"]
        C4["Slack FTS"]
        C5["Wiki Vector"]
        C6["Code Search"]
    end

    C --> C1
    C --> C2
    C --> C3
    C --> C4
    C --> C5
    C --> C6

    C1 --> D
    C2 --> D
    C3 --> D
    C4 --> D
    C5 --> D
    C6 --> D
```

The pipeline is instantiated per-request by the HTTP middleware, receiving a database session, the provider registry and a session factory for concurrent retrievers. The query endpoint accepts a POST with `query`, `project_ids` (empty = all projects) and an optional `conversation_id`, then streams results via Server-Sent Events.

**Query planning is rule-based, not an LLM call.** `SearchPipeline._plan()` looks up which source types exist in the selected projects and only runs matching retrievers (e.g. `wiki_vector` only when a wiki source is in scope). The query embedding is computed once and shared, and the source-type lookup runs concurrently with that embedding call; retrievers then run concurrently, each on its own database session. Per-query stage timings and cache hit-rates are logged as `search timings: embed=… retrieve=… rerank=… cache=embed h/t rerank h/t`.

The query path is cached at several layers (see [Caching & Cost Control](#caching--cost-control) below): query embeddings and LLM rerank scores are reused across requests via `app/cache.py`, the synthesis prompt is a cacheable prefix for provider prompt caching, and an opt-in per-project semantic answer cache can short-circuit the whole pipeline.

Sources: [routes.py:77-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L93)
<!-- END:AUTOGEN diekg_04_search-pipeline_overview -->

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_retrievers -->
## Retrieval Strategies

DieKG runs up to seven retrievers in parallel, each targeting a different signal:

| Retriever | Index Type | Source Tables | Signal |
|-----------|-----------|---------------|--------|
| **Vector Similarity** | HNSW (cosine) | All embedding tables | Semantic meaning via dense embeddings |
| **Full-Text Search** | none effective (seq scan over stored `content_tsv` — see note) | All embedding tables | Keyword matching with PostgreSQL `ts_rank_cd` × IDF, plus trigram `similarity` fallback |
| **Thread Summary** | HNSW | `slack_embeddings` | Conversation thread context |
| **Slack FTS** | GIN on `content_tsv` (`ix_slack_embeddings_content_fts`) | `slack_embeddings` | `ts_rank_cd` keyword matching on Slack messages |
| **Wiki Vector** | HNSW | `wiki_embeddings` | Documentation-specific semantic search |
| **Code Search** | GIN (tsvector) | `code_embeddings` | Code-aware full-text with identifier matching |
| **Graph** *(optional)* | HNSW + BFS | `entities`, `relations`, `communities` → `embeddings_unified` | Post-graph-rag entity/relation traversal; feature-flagged via `graph.enabled` |

Both full-text retrievers read the stored `content_tsv` column, which has a GIN index (`ix_<table>_content_fts`, migration 013). Slack FTS uses the index. The Full-Text Search retriever's `OR similarity(content, query) > 0.1` fallback can't be served by any index, so it still scans every row, just without re-tokenising each one; see [Indexes](03_database.md#indexes).

Each retriever returns a ranked list of `(document_id, score)` pairs. The retrievers query against project-scoped sources using the `project_sources` join table to filter embeddings to only those belonging to the active project.

Every retriever executes one async SQL query with the project filter `(:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))`, so a single query can span several projects or the whole knowledge base.

Sources: [routes.py:89-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L89-L93)
<!-- END:AUTOGEN diekg_04_search-pipeline_retrievers -->

---

### Graph retriever (optional)

When `graph.enabled` is set, `SearchPipeline._graph_search` participates in RRF fusion alongside the six always-on retrievers. It answers **connected** questions — "who works on X", "which system depends on Y", "what changed about Z after date N" — that plain vector or FTS retrievers miss because the answer requires traversing named-entity relationships, not matching prose.

The retriever runs in three phases:

1. **Seed.** The query embedding is compared against the `entities.name_embedding` HNSW index, scoped to the caller's projects via `project_sources`. The top-K entities enter the frontier at their cosine-similarity score. In parallel, the query is compared against `communities.summary_embedding`; every member entity of a strongly-matched community (similarity ≥ 0.4) is added to the frontier at a dampened score, so broad "what is X about" queries reach the graph even when no individual entity name matches directly.
2. **Expand.** BFS across up to two hops through *live* relations (`valid_to IS NULL`, so superseded facts are automatically ignored). Each hop dampens the carried score by `HOP_DECAY = 0.7`, multiplied by the relation's own `confidence`. A chunk cited by two different paths keeps the higher score.
3. **Evidence.** For every relation touched, the originating chunk is looked up by `(source_id, source_ref)` through `embeddings_unified` and returned as an `EvidenceRow` with `metadata.retriever = "graph"`.

The graph is populated during sync: `app/graph/extractor.GraphExtractor` batches changed chunks through the distill provider with a structured JSON prompt, and `app/graph/persistence.persist_extraction` dedupes by `(source_id, name, entity_type)`, embeds names/facts, and applies bi-temporal supersession when the same subject/predicate/object recurs with a different fact statement. Community detection is on-demand — `POST /api/graph/communities/rebuild` (admin) runs NetworkX greedy modularity over the current graph, asks the LLM to summarise each cluster, and atomically replaces the `communities` table.

Retrieval quality delta against the eval dataset is measured with `python -m eval.runner --compare-graph` — the runner executes the golden set twice (graph off, then on) and reports faithfulness / answer relevancy / context precision / context recall side-by-side with a per-metric delta.

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_rrf-fusion -->
## Reciprocal Rank Fusion

After all retrievers complete, their ranked lists are merged using Reciprocal Rank Fusion (RRF) with a constant `K=60`:

```
RRF_score(d) = Σ 1 / (K + rank_i(d))
```

Where:
- `K = 60` (smoothing constant, preventing top-ranked documents from dominating)
- `rank_i(d)` is the rank of document `d` in retriever `i` (1-indexed)
- Documents appearing in multiple retrievers accumulate higher scores

The fusion process:
1. Collect all ranked lists from the 6 retrievers
2. For each document, compute its RRF score across all lists it appears in
3. Deduplicate by `document_id` (a document from the same source chunk appears once)
4. Sort by descending RRF score
5. Take the top-N candidates for reranking (default: 20)

RRF is preferred over weighted linear combination because it is rank-based (not score-based), making it robust to different score distributions across retriever types.

Sources: [routes.py:89-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L89-L93)
<!-- END:AUTOGEN diekg_04_search-pipeline_rrf-fusion -->

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_reranking-synthesis -->
## Reranking and Synthesis

### LLM Reranking

The top-N candidates from RRF fusion are re-scored by the LLM provider configured for the `rerank` capability. The reranker receives the original query and candidate document contents, returning a refined ordering:

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant R as Rerank Provider
    participant S as Synthesize Provider
    participant C as Client

    P->>C: SSE event: status "searching"
    P->>R: rerank(query, candidates)
    R-->>P: reordered candidates
    P->>C: SSE event: evidence (top results)
    P->>S: complete(query, evidence)
    activate S
    loop Token streaming
        S-->>C: SSE event: token
    end
    deactivate S
    P->>C: SSE event: done
```

Reranking is prompt-based (`app/providers/rerank.py`, 0–10 relevance scores) and is deliberately bounded so it cannot dominate latency: it only runs when at least 5 fused results exist, it is wrapped in `search.rerank_timeout_s` (default 4 s) and falls back to RRF order on timeout, and it can be disabled entirely with `search.rerank_enabled: false` (Settings → Search). Scores are deterministic per `(model, query, document)`, so `_rerank` caches them and only sends the **uncached** documents to the LLM; a repeated query skips the rerank call entirely.

### Evidence Synthesis

The synthesizer receives the query and the top reranked evidence chunks, then generates a streaming answer. The SSE event stream follows this protocol ([routes.py:86-118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L86-L118)):

| Event | Data | Description |
|-------|------|-------------|
| `conversation` | `{id, title}` | Conversation the exchange is stored in (created on first question) |
| `status` | `{stage: "planning" \| "searching" \| "synthesizing"}` | Pipeline progress |
| `evidence` | `{items: [...]}` | Top results with `source_name`, `source_url`, `source_type`, `score` |
| `token` | `{text}` | Streaming synthesis tokens |
| `done` / `error` | `{}` / `{message}` | Completion or failure |

The synthesizer receives the last 6 turns of the conversation plus numbered evidence, and is prompted to answer directly, use Markdown, and cite with `[n]` markers that the UI turns into clickable chips. Both the user question and the finished answer (with its citations) are persisted to `conversation_messages`, and a `query` audit entry is recorded for Analytics.

The evidence block sent to the synthesizer is **size-budgeted** (`search.synthesis_max_chars_per_item` and `synthesis_max_total_chars`): each item is clipped at a whitespace boundary and items that no longer fit are listed header-only, keeping citations valid while bounding input tokens. The UI and stored citations always keep the full content — only the LLM input is shaped. Conversation history is budgeted the same way (`synthesis_max_history_chars`): whole question-and-answer turns are kept newest-first, the newest turn is clipped if it alone is too long, and older turns are dropped, so a long chat can't overflow a small-context model. A `synthesis timings: ttft=… stream=… total=…` line records time-to-first-token per query.

Sources: [routes.py:86-118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L86-L118)
<!-- END:AUTOGEN diekg_04_search-pipeline_reranking-synthesis -->

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_age-decay -->
## Age Decay and Weights

### Recency Scoring

DieKG applies an age decay function to retrieval scores to favor more recent documents. The decay is exponential with a configurable half-life per source type:

| Source Type | Default Half-Life | Rationale |
|-------------|-------------------|-----------|
| Slack | 30 days | Conversations become stale quickly |
| Code | 90 days | Code changes are relevant longer |
| Wiki | 180 days | Documentation has the longest shelf life |
| Custom | 60 days | Middle ground for unknown source types |

The decay formula multiplies the retriever score by `2^(-age / half_life)`, where `age` is the time since the document's `updated_at` timestamp.

### Retriever Weights

While RRF is inherently rank-based and doesn't use explicit weights, the pipeline supports optional per-retriever weight multipliers applied after fusion. Default weights are `1.0` for all retrievers, configurable via `config.yaml`:

```yaml
search:
  retriever_weights:
    vector: 1.0
    fulltext: 0.8
    thread_summary: 0.6
    slack_fts: 0.5
    wiki_vector: 0.9
    code: 0.7
```

These weights let operators tune retrieval behavior based on their corpus composition without modifying code.

Sources: [routes.py:77-128](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L128)
<!-- END:AUTOGEN diekg_04_search-pipeline_age-decay -->

---

## Caching & Cost Control

The query path is optimized for both latency and paid-provider token cost. `app/cache.py` provides a
two-layer substrate — a bounded in-process LRU (always on) plus Redis (when reachable, shared across
workers) — that degrades gracefully to process-local caching if Redis is unavailable, mirroring the
rate limiter. Every layer is provider-agnostic, so it also helps local models.

| Layer | What is cached | Key | TTL | Effect |
|-------|----------------|-----|-----|--------|
| **Query embedding** | The dense vector for a query | `emb:sha256(model ∥ normalized_query)` | 24 h | Repeated/paraphrased queries skip the paid `embed` call |
| **Rerank score** | One document's relevance score | `rr:sha256(model ∥ query ∥ content)` | 6 h | Only uncached docs go to the LLM; a repeated query skips rerank entirely |
| **Synthesis prompt prefix** | The stable system prompt | — (provider-side) | provider | Grown past ~1 k tokens so Anthropic (`cache_control`) / OpenAI / OpenRouter bill it at the cached-read rate |
| **Semantic answer** (opt-in) | Full answer + citations | `ac:sha256(model ∥ projects ∥ generations)` | 1 h | Near-identical first-turn queries return a stored answer, skipping retrieval + synthesis |

### Prompt caching

`app/synthesis_prompt.py` holds the synthesis system prompt as a **strictly query-independent** stable
prefix, deliberately grown to ~1.2 k tokens (citation/format rules and worked examples) so it clears
the ~1 k-token provider minimum for prompt caching. The Anthropic provider marks it with a
`cache_control` breakpoint; OpenAI caches it automatically; OpenRouter forwards the marker. Every
completion records `input / output / cache_read / cache_write` tokens into `cache.stats()` and logs an
`llm usage:` line.

### Semantic answer cache & invalidation

The answer cache is **off by default** and enabled per project (`search.answer_cache`). A query is
eligible only when it is the first turn of a conversation and every project in its scope is opted in.
The crux is invalidation: each project carries a **generation counter** that is part of the cache
scope key and is bumped when a sync of any linked source completes, or when a project's source links
change. Because the generation is in the key, every answer cached before the bump becomes unreachable
instantly and expires with its TTL — a stale answer can never outlive the sources it was drawn from.

### Measurement

`GET /api/analytics` returns a `cache` block with the process-wide counters — `embed_hit/miss`,
`rerank_hit/miss`, `answer_hit/miss`, and `tokens_input/output/cache_read/cache_write` — alongside the
per-query `search timings:` / `synthesis timings:` / `llm usage:` log lines.

Sources: [cache.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/cache.py), [synthesis_prompt.py](https://github.com/SilentJMA/DieKG/blob/main/cerebras-knowledge/backend/app/synthesis_prompt.py)

---
