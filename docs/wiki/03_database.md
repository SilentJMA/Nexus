# 3. Database

PostgreSQL 17 with two extensions: **pgvector** (similarity search over embeddings) and
**pg_trgm** (fuzzy text matching).

## Schema updates happen by themselves

There is no migration step — not on install, not on upgrade. Every time the backend starts it
compares the database's schema version with the one the code expects and applies whatever is
missing.

```mermaid
flowchart TD
    A[Backend starts] --> B[Read schema version from database]
    B --> C{Same as the code expects?}
    C -->|yes| G[Serve requests]
    C -->|no| D[Take advisory lock]
    D --> E{Still behind?}
    E -->|"no — another worker did it"| G
    E -->|yes| F[Apply missing revisions in one transaction]
    F --> G
    B -->|cannot connect| H[Stop with: is PostgreSQL running, is DATABASE_URL correct?]
```

- An **empty database** gets every table. An **existing one** gets only what is new; data is
  never dropped.
- Several workers starting together are safe: one does the work, the rest wait and find nothing
  left to do.
- The ordered revision files in `backend/alembic/versions/` are how the app knows what "missing"
  means. They are an internal detail; nobody runs them by hand.
- `database.auto_migrate: false` turns this off for teams that want schema changes as a separate
  release step. `python -m app.schema_sync` then applies them on demand.

The extensions themselves need a database superuser, so they are created by the installer (or by
the Postgres container's init script), not by the app.

## What is stored

```mermaid
erDiagram
    users ||--o{ api_keys : has
    users ||--o{ conversations : owns
    users ||--o{ project_members : "belongs to"
    users ||--o{ invitations : sends
    users ||--o{ token_usage : incurs
    projects ||--o{ project_members : has
    projects ||--o{ project_sources : groups
    data_sources ||--o{ project_sources : "linked to"
    data_sources ||--o{ embeddings : produces
    data_sources ||--o{ entities : "mentions (graph)"
    entities ||--o{ relations : "subject / object"
    communities ||--o{ entities : clusters
    conversations ||--o{ conversation_messages : contains
    conversation_messages ||--o| query_evaluations : "scored by"
    query_evaluations ||--o{ guardrail_events : "may have"
    users ||--o{ audit_log : acts
```

| Table | Holds |
|---|---|
| `users` | Email, name, role (`admin` / `member` / `viewer`), preferences, optional per-user rate-limit and token-budget overrides |
| `api_keys` | SHA-256 hash of each key, a display prefix, last-used time. The key itself is shown once and never stored |
| `invitations` | Admin-issued invites with a token hash, role, status and expiry |
| `projects`, `project_members`, `project_sources` | Projects, who is in them, which sources they include |
| `data_sources` | Name, type, sync schedule and status, last error, watermark, and `config` — whose secret fields are encrypted |
| `slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings` | One row per chunk: content, summary, metadata, vector, full-text index, content hash |
| `embeddings_unified` (view) | The four tables as one, for cross-source queries |
| `entities`, `relations`, `communities` | The optional knowledge graph, with validity dates so superseded facts are ignored |
| `conversations`, `conversation_messages` | Chat history with the citations each answer used |
| `query_evaluations` | Per-answer scores, flags, the judge's verdict and the user's rating |
| `guardrail_events` | Each guardrail finding: stage, rule, action, a secret-free preview |
| `token_usage` | One row per model call: provider, model, tokens, cost in dollars |
| `audit_log` | Who did what; also the source of query analytics |
| `term_stats` | Term frequencies used by keyword ranking |

Full-text indexes over chunk content are part of the schema, so keyword search stays fast as
the index grows.

## Embedding rows

```mermaid
flowchart LR
    D[Document] --> C[Chunks]
    C --> H{Content hash changed?}
    H -->|no| S[Skip — no model call]
    H -->|yes| E[Embed]
    E --> R["Row: content, vector, tsvector, metadata, hash"]
    R --> I1[HNSW index — cosine]
    R --> I2[GIN index — full text]
    R --> I3[GIN index — trigram]
```

- The vector column's size is `providers.embedding_dim` (1536 by default, 768 for the local
  default model). Changing the embedding model to one with a different size resizes the columns
  from Settings and requires a re-sync.
- Re-syncing an unchanged document costs nothing: the hash matches and the chunk is skipped.

## Credentials at rest

Source credentials (Slack tokens, API tokens, service-account keys) are encrypted inside
`data_sources.config` with the key in `ENCRYPTION_KEY`. Non-secret fields stay readable.

```mermaid
flowchart LR
    UI[Save source] --> EN["encrypt secret fields"] --> DB[(data_sources.config)]
    DB --> RD["redact → '***'"] --> API[API response]
    DB --> DE[decrypt] --> SY[Sync / connection test]
```

- Which fields are secret is an allow-list per source type and provider.
- **Rotation:** set `ENCRYPTION_KEYS=<new>,<old>`; reads accept both, writes use the first.
- **Back up `ENCRYPTION_KEY`.** Without it, stored credentials cannot be read and each source
  has to be reconnected.

## Retention

A background task prunes hourly:

| Data | Setting | Default |
|---|---|---|
| Query log entries | `app.query_log_retention_days` | 90 |
| Other audit entries | `app.audit_log_retention_days` | 365 |
| Token usage | `cost_caps.usage_retention_days` | 90 |
| Evaluations | `evals.retention_days` | 90 |
| Guardrail events | `guardrails.retention_days` | 90 |

## Backups

`./setup.sh --prod --with-backups` runs a nightly `pg_dump` (03:00 UTC by default), optionally
encrypted with `age` and pushed to S3-compatible storage, keeping 7 daily, 4 weekly and 6 monthly
copies. `make backup` runs one now; `make restore FROM=<file>` restores.
