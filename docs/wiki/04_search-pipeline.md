<!-- PAGE_ID: diekg_04_search-pipeline -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [routes.py:1-225](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L1-L225)
- [pipeline.py](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/search/pipeline.py)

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

**Query planning is rule-based, not an LLM call.** `SearchPipeline._plan()` looks up which source types exist in the selected projects and only runs matching retrievers (e.g. `wiki_vector` only when a wiki source is in scope). The query embedding is computed once and shared; retrievers then run concurrently, each on its own database session. Per-query stage timings are logged as `search timings: embed=… retrieve=… rerank=…`.

Sources: [routes.py:77-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L93)
<!-- END:AUTOGEN diekg_04_search-pipeline_overview -->

---

<!-- BEGIN:AUTOGEN diekg_04_search-pipeline_retrievers -->
## Retrieval Strategies

DieKG runs six retrievers in parallel, each targeting a different signal:

| Retriever | Index Type | Source Tables | Signal |
|-----------|-----------|---------------|--------|
| **Vector Similarity** | HNSW (cosine) | All embedding tables | Semantic meaning via dense embeddings |
| **Full-Text Search** | GIN (tsvector) | All embedding tables | Keyword matching with PostgreSQL `ts_rank` |
| **Thread Summary** | HNSW | `slack_embeddings` | Conversation thread context |
| **Slack FTS** | GIN (trgm) | `slack_embeddings` | Fuzzy trigram matching on Slack messages |
| **Wiki Vector** | HNSW | `wiki_embeddings` | Documentation-specific semantic search |
| **Code Search** | GIN (tsvector) | `code_embeddings` | Code-aware full-text with identifier matching |

Each retriever returns a ranked list of `(document_id, score)` pairs. The retrievers query against project-scoped sources using the `project_sources` join table to filter embeddings to only those belonging to the active project.

Every retriever executes one async SQL query with the project filter `(:no_filter OR ps.project_id = ANY(CAST(:project_ids AS uuid[])))`, so a single query can span several projects or the whole knowledge base.

Sources: [routes.py:89-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L89-L93)
<!-- END:AUTOGEN diekg_04_search-pipeline_retrievers -->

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

Reranking is prompt-based (`app/providers/rerank.py`, 0–10 relevance scores) and is deliberately bounded so it cannot dominate latency: it only runs when at least 5 fused results exist, it is wrapped in `search.rerank_timeout_s` (default 4 s) and falls back to RRF order on timeout, and it can be disabled entirely with `search.rerank_enabled: false` (Settings → Search).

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
