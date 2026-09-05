<!-- PAGE_ID: diekg_02_architecture -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [main.py:1-89](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L1-L89)
- [config.py:1-84](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L1-L84)
- [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)

</details>

# System Architecture

> **Related Pages**: [[Project Overview|01_overview.md]], [[Search Pipeline|04_search-pipeline.md]], [[LLM Provider System|05_providers.md]]

---

<!-- BEGIN:AUTOGEN diekg_02_architecture_system-design -->
## System Design

DieKG follows a three-tier architecture with a Next.js frontend, a Python FastAPI backend, and a PostgreSQL database enhanced with pgvector for vector similarity search ([main.py:57-61](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L57-L61)).

All four services are orchestrated via Docker Compose ([docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)):

```mermaid
graph TD
    subgraph Clients
        A["Web UI"]
        B["CLI"]
        C["MCP Server"]
    end

    subgraph Backend
        D["FastAPI App"]
        E["Auth Middleware"]
        F["Search Pipeline"]
        G["Provider Registry"]
        H["Connector Manager"]
    end

    subgraph DataLayer
        I["PostgreSQL 17 + pgvector"]
        J["Redis 7"]
    end

    subgraph External
        K["LLM APIs"]
        L["Data Sources"]
    end

    A --> D
    B --> D
    C --> D
    D --> E
    E --> F
    D --> G
    D --> H
    F --> I
    D --> J
    G --> K
    H --> L
```

The FastAPI app initializes via a lifespan context manager that creates the database engine, session factory, provider registry, and search pipeline factory ([main.py:18-53](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L18-L53)). A per-request HTTP middleware injects a database session and scoped search pipeline into each request ([main.py:74-83](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L74-L83)).

Sources: [main.py:1-89](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L1-L89), [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)
<!-- END:AUTOGEN diekg_02_architecture_system-design -->

---

<!-- BEGIN:AUTOGEN diekg_02_architecture_query-flow -->
## Query Flow

The read path handles user queries via SSE streaming:

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Auth
    participant P as Pipeline
    participant R as Retrievers
    participant S as Synthesizer

    C->>A: POST /api/query
    activate A
    A->>A: Validate DK-API-Key or OIDC token
    deactivate A
    A->>P: Forward query + project_id
    activate P
    P->>R: Run 6 parallel retrievers
    activate R
    R-->>P: Ranked result lists
    deactivate R
    P->>P: RRF Fusion (K=60)
    P->>P: LLM Reranking
    deactivate P
    P->>S: Top evidence + query
    activate S
    S-->>C: SSE: status, evidence, tokens, done
    deactivate S
```

1. Client sends `POST /api/query` with query string and project_id ([routes.py:77-82](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L82))
2. Auth middleware validates credentials via `get_current_user()` ([auth.py:24-65](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L24-L65))
3. Search pipeline runs 6 parallel retrievers scoped to the project's sources ([routes.py:89-93](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L89-L93))
4. RRF fusion merges result lists, LLM reranker re-scores top candidates
5. Synthesizer generates a streaming answer from evidence ([routes.py:109-116](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L109-L116))
6. Results stream back as SSE events: `status → evidence → token* → done` ([routes.py:86-118](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L86-L118))

Sources: [routes.py:77-128](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/routes.py#L77-L128), [auth.py:24-65](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/api/auth.py#L24-L65)
<!-- END:AUTOGEN diekg_02_architecture_query-flow -->

---

<!-- BEGIN:AUTOGEN diekg_02_architecture_ingestion-flow -->
## Ingestion Flow

The write path ingests documents from external sources into the embedding tables:

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant C as Connector
    participant E as Embed Provider
    participant D as Database

    S->>D: Set sync_status = running
    S->>C: configure(source.config)
    S->>C: fetch(source.watermark)
    activate C
    C-->>S: yield RawDocument
    deactivate C
    S->>C: transform(doc)
    C-->>S: EmbeddingRow
    S->>E: embed(content)
    E-->>S: vector
    S->>D: Upsert into source_type_embeddings
    S->>D: Update watermark, sync_status = idle
```

1. Scheduler triggers sync for a data source
2. Connector is initialized with source configuration ([base.py:37-39](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L37-L39))
3. `fetch(watermark)` yields `RawDocument` objects incrementally ([base.py:41-47](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L41-L47))
4. `transform()` converts raw documents to `EmbeddingRow` ([base.py:49-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L49-L51))
5. Embedding provider generates vectors, rows are upserted into the per-source embedding table
6. Watermark is updated for incremental sync on next run

Sources: [base.py:1-51](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/connectors/base.py#L1-L51)
<!-- END:AUTOGEN diekg_02_architecture_ingestion-flow -->

---

<!-- BEGIN:AUTOGEN diekg_02_architecture_design-decisions -->
## Key Design Decisions

### Per-Source Embedding Tables

Instead of one monolithic embeddings table, DieKG uses four tables with identical schemas (`slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`), created via a factory function ([schema.py:135-166](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L135-L166)). A `UNION ALL` VIEW (`embeddings_unified`) provides cross-source queries ([001_initial_schema.py:141-150](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L141-L150)).

Benefits: source-specific HNSW index tuning, independent vacuuming, and clean data lifecycle management.

### Provider Capability Independence

Each LLM capability (embed, distill, rerank, synthesize) is independently routable to any provider via `ProviderRegistry` ([registry.py:21-64](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L21-L64)). Instances are cached by `{provider}:{model}:{base_url}` key, so identical configurations share a single HTTP client ([registry.py:28-39](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L28-L39)).

### Watermark-Based Incremental Sync

Connectors track their position using an opaque `watermark` dict stored in `data_sources.watermark` ([schema.py:123](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L123)). This enables resumable, incremental updates with source-specific cursor semantics (timestamp for Slack, commit SHA for Git, page token for APIs).

### Per-Request Database Sessions

The HTTP middleware creates a new `AsyncSession` per request and injects it along with a scoped `SearchPipeline` instance ([main.py:74-83](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L74-L83)). This ensures each request has its own transaction boundary.

### Repository Layer for Data Access

Persistence for each aggregate lives in a **repository module** under `backend/app/repositories/` (`UsersRepository`, `SourcesRepository`, `ProjectsRepository`, `InvitationsRepository`, `ConversationsRepository`). A repository is a *deep module*: it hides the SQL and the aggregate's domain invariants behind a small interface, so route handlers become thin adapters (parse request → one repository call → shape response).

The seam has three rules that keep concerns from leaking across it:

- **Repositories flush but never commit.** The per-request session (above) is the unit of work; the handler commits once after the repository call(s). Tests reuse the same session with a rollback, so they exercise real SQL in isolation.
- **Invariants raise domain errors.** Violations (last-admin protection, invite expiry, unknown id, …) raise a `DomainError` subclass from `repositories/errors.py`. A single `@app.exception_handler(DomainError)` in `main.py` maps `status_code` + `detail` to the HTTP response, so repositories never import HTTP concepts.
- **Cross-cutting side effects stay in the adapter.** Audit logging and cache-generation bumps live in the handler, not the repository.

Because the interface (not the endpoint) is the test surface, the highest-risk rules are unit-testable without FastAPI — see `backend/tests/test_*_repository.py`.

```mermaid
flowchart LR
  H["Route handler<br/>(thin adapter)"] -->|"one call"| R["Repository<br/>(SQL + invariants)"]
  R -->|"raises"| E["DomainError"]
  E -->|"mapped once in main.py"| HTTP["HTTP status + detail"]
  R -->|"flush (no commit)"| DB[("Postgres")]
  H -->|"commit once"| DB
```

Sources: [schema.py:135-166](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L135-L166), [registry.py:21-64](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L21-L64), [main.py:74-83](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/main.py#L74-L83)
<!-- END:AUTOGEN diekg_02_architecture_design-decisions -->

---
