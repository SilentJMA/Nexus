# 2. Architecture

Two paths matter: the **read path** (a question becomes an answer) and the **write path** (a
source becomes searchable rows).

## Components

```mermaid
flowchart TB
    subgraph Browser
        UI[Web UI]
    end
    subgraph Frontend [Next.js server]
        RW["rewrite /api/* → backend"]
    end
    subgraph Backend [FastAPI]
        MW[Middleware: security headers, session, DB session]
        RT[Routes — thin adapters]
        GR[Guardrails]
        QO[Query orchestrator]
        SP[Search pipeline]
        EV[Eval service]
        RP[Repositories]
        SC[Sync scheduler]
        CN[Connectors]
        PR[Provider registry]
        SS[Schema sync]
    end
    PG[(PostgreSQL + pgvector)]
    RD[(Redis)]
    LLM[LLM providers]
    EXT[Slack / Jira / Confluence / …]

    UI --> RW --> MW --> RT
    RT --> GR --> QO --> SP --> PG
    QO --> PR --> LLM
    RT --> EV --> PG
    RT --> RP --> PG
    RT --> RD
    SC --> CN --> EXT
    SC --> PR
    SC --> PG
    SS --> PG
```

- **Routes are thin.** Each parses the request, makes one call into a deeper module, and shapes
  the response.
- **Repositories own the SQL and the rules** for users, sources, projects, invitations,
  conversations, analytics and quality. They flush but never commit; the route commits once.
  A broken rule raises a `DomainError`, mapped to an HTTP status in one place.
- **One database session per request**, injected by middleware.
- **Schema sync** runs at startup and brings the database up to the version the code needs. See
  [3. Database](03_database.md).

## Read path: a question

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant R as /api/query
    participant G as Guardrails
    participant O as Orchestrator
    participant S as Search pipeline
    participant M as Model
    participant E as Eval service

    B->>R: question + project ids
    R->>R: rate limit, token budget, cost ceiling
    R->>R: scope: requested projects ∩ projects the user can read (403 if outside)
    R->>G: check the question
    alt blocked
        G-->>B: error event (guardrail_blocked)
    else allowed (secrets redacted)
        R->>O: run
        O->>S: retrieve
        S-->>O: ranked evidence
        O->>G: scan evidence for planted instructions
        O-->>B: evidence event
        O->>M: system prompt + history + evidence + question
        loop streaming
            M-->>B: token events
        end
        O-->>B: related questions, done
        R->>E: score answer (citations) and store
        R-->>B: evaluation event (id for feedback)
        E-)M: sampled: judge groundedness + relevance (background)
    end
```

The response is a Server-Sent Events stream, so the answer appears word by word. The steps
inside "retrieve" are covered in [4. Search pipeline](04_search-pipeline.md).

## Write path: a sync

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler
    participant C as Connector
    participant E as Embedding model
    participant D as Database

    S->>D: which sources are due?
    S->>D: mark source "running"
    S->>C: configure(decrypted credentials)
    S->>C: fetch(watermark)
    loop each document
        C-->>S: RawDocument
        S->>C: transform → chunks
        S->>S: hash chunk, skip if unchanged
        S->>E: embed changed chunks
        S->>D: upsert rows
    end
    opt knowledge graph enabled
        S->>E: extract entities and relations
        S->>D: store graph
    end
    S->>D: save new watermark, mark "idle" or "error"
    S->>D: bump project cache generation
    opt every 24th successful sync
        S->>C: list_refs() — everything that exists now
        S->>D: delete documents no longer listed (refused if the listing failed or too much is missing)
        S->>D: audit "source_reconciled", bump project cache generation
    end
```

- The **watermark** is a small JSON value each connector defines (a timestamp, a cursor) so the
  next sync only fetches what changed.
- **Concurrency is bounded**: at most three scheduled and two manual syncs at once, so a wave of
  scheduled syncs cannot starve a user's "Sync now".
- **Deletions are a separate pass.** A sync only removes chunks of documents it re-fetched (a page
  that got shorter). Documents deleted at the source are found by a reconcile, which compares the
  index with a full listing — see [Connectors](06_connectors.md#what-happens-when-something-is-deleted-at-the-source).
- A sync stuck in "running" past `app.stale_sync_timeout_minutes` is reset by a watchdog.

## Request lifecycle and limits

```mermaid
flowchart LR
    A[Request] --> H[Security headers]
    H --> AU{API key, bearer token or session cookie?}
    AU -->|no| X1[401]
    AU -->|yes| RL{Within hourly request limit?}
    RL -->|no| X2[429]
    RL -->|yes| TB{Within daily token budget?}
    TB -->|no| X3[429]
    TB -->|yes| CC{Instance under daily cost ceiling?}
    CC -->|no| X4[429]
    CC -->|yes| SC{Projects in the request readable by this user?}
    SC -->|no| X5[403]
    SC -->|yes| OK[Handle request within that scope]
```

The scope step applies when `access.scope_by_project` is on; see
[Read access](09_configuration.md#read-access).

Limits live in Redis. If Redis is unreachable the app keeps working and logs a warning that
limits are not being enforced.

## Design choices worth knowing

| Choice | Why |
|---|---|
| One embedding table per source type (`slack_`, `code_`, `wiki_`, `custom_embeddings`) with a unified view | Each can be indexed, vacuumed and deleted independently |
| Capabilities routed independently (embed / distill / rerank / synthesize) | Use a cheap model to summarise and a strong one to answer, or mix local and hosted |
| Rank fusion instead of score blending | Retrievers produce scores on incomparable scales; ranks are comparable |
| Same-origin UI (`/api/*` forwarded by the frontend) | No API address to configure, no CORS, works from any machine that can reach the UI |
| The app updates its own schema | Nobody installing or upgrading has to run a migration |
| Deterministic guardrails, sampled model-based evaluation | Safety checks cost no latency; the expensive check runs in the background on a fraction of answers |
