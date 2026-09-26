<!-- PAGE_ID: diekg_03_database -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [schema.py:1-215](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L1-L215)
- [001_initial_schema.py:1-169](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L1-L169)
- [init.sql:1-3](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker/postgres/init.sql#L1-L3)

</details>

# Database Schema

> **Related Pages**: [[System Architecture|02_architecture.md]], [[Data Connectors|06_connectors.md]]

---

<!-- BEGIN:AUTOGEN diekg_03_database_overview -->
## Overview

DieKG uses PostgreSQL 17 with two extensions enabled at startup via `init.sql` ([init.sql:1-3](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker/postgres/init.sql#L1-L3)):

- **pgvector**: Provides the `vector` type and HNSW/IVFFlat indexes for embedding similarity search
- **pg_trgm**: Provides trigram-based fuzzy text matching via GIN indexes

The schema defines 12 tables across 3 categories: identity/access, project organization, and embeddings. Four enums constrain key fields ([schema.py:12-18](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L12-L18)):

```mermaid
erDiagram
    users ||--o{ project_members : "has"
    users ||--o{ api_keys : "owns"
    projects ||--o{ project_members : "has"
    projects ||--o{ project_sources : "has"
    data_sources ||--o{ project_sources : "linked via"
    data_sources ||--o{ slack_embeddings : "produces"
    data_sources ||--o{ code_embeddings : "produces"
    data_sources ||--o{ wiki_embeddings : "produces"
    data_sources ||--o{ custom_embeddings : "produces"
    projects ||--o{ audit_log : "has"
    users ||--o{ audit_log : "has"

    users {
        uuid id PK
        string email UK
        string name
        string auth_provider
        string auth_provider_id
        string role
        timestamp created_at
    }

    projects {
        uuid id PK
        string name UK
        string description
        timestamp created_at
    }

    data_sources {
        uuid id PK
        string name
        enum source_type
        jsonb config
        jsonb watermark
        enum sync_status
        timestamp last_sync_at
        timestamp created_at
    }
```

Sources: [schema.py:1-30](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L1-L30), [init.sql:1-3](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker/postgres/init.sql#L1-L3)
<!-- END:AUTOGEN diekg_03_database_overview -->

---

<!-- BEGIN:AUTOGEN diekg_03_database_core-tables -->
## Core Tables

### users

Stores authenticated user accounts with OIDC provider binding ([schema.py:21-33](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L21-L33)).

| Column | Type | Description |
|--------|------|-------------|
| `id` | UUID (PK) | Auto-generated |
| `email` | String (unique) | User email |
| `name` | String | Display name |
| `auth_provider` | String | OIDC provider (google, okta, azure) |
| `auth_provider_id` | String | External identity ID |
| `role` | UserRole enum | `admin` or `member` ([schema.py:12](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L12)) |

### projects

Organizes knowledge into isolated scopes ([schema.py:35-43](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L35-L43)). Each project has its own set of data sources and members.

### project_members

Join table linking users to projects with roles: `admin`, `member`, or `viewer` ([schema.py:45-56](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L45-L56)). The `ProjectRole` enum is defined at [schema.py:13](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L13).

### data_sources

Represents external data connectors with sync state ([schema.py:70-132](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L70-L132)):

| Column | Type | Description |
|--------|------|-------------|
| `source_type` | SourceType enum | `slack`, `github`, `confluence`, `notion`, `gdocs`, `custom` ([schema.py:14-15](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L14-L15)) |
| `config` | JSONB | Connector-specific configuration (credentials, URLs, channels) |
| `watermark` | JSONB | Incremental sync cursor (opaque to the system) |
| `sync_status` | SyncStatus enum | `idle`, `running`, `error` ([schema.py:16](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L16)) |

### api_keys

Stores SHA-256 hashed API keys for programmatic access ([schema.py:95-108](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L95-L108)). The `key_hash` column stores the hash, never the raw key. Keys are scoped to a user and optionally to a project.

### invitations

Stores pending, accepted, revoked, and expired member invitations ([schema.py:201-224](https://github.com/SilentJMA/DieKG/blob/5682bb4ef8ed6d142d60c8865bdc9139eb39791c/cerebras-knowledge/backend/app/models/schema.py#L201-L224)). Each invite carries a unique `token` used to build the public accept link (`/invite/<token>`), an `InviteStatus` (`pending`, `accepted`, `revoked`, `expired` — [schema.py:55-59](https://github.com/SilentJMA/DieKG/blob/5682bb4ef8ed6d142d60c8865bdc9139eb39791c/cerebras-knowledge/backend/app/models/schema.py#L55-L59)), and an optional `expires_at` derived from `auth.invite_expiry_days`.

| Column | Type | Description |
|--------|------|-------------|
| `id` | UUID (PK) | Auto-generated |
| `email` | String(320) | Invitee email (indexed) |
| `name` | String(256) | Optional display name |
| `role` | UserRole enum | Role granted on accept (`admin`, `member`, `viewer`) |
| `token` | String(128, unique) | Random token embedded in the accept link |
| `status` | InviteStatus enum | `pending`, `accepted`, `revoked`, `expired` (indexed) |
| `invited_by` | UUID (FK → users.id) | Admin who issued the invite |
| `created_at` | Timestamp | Issue time |
| `expires_at` | Timestamp \| null | Link expiry (from `auth.invite_expiry_days`) |
| `accepted_at` | Timestamp \| null | When the invite was accepted |
| `accepted_user_id` | UUID (FK → users.id) \| null | User provisioned on accept |

### audit_log

Records user actions with JSONB `details` for traceability ([schema.py:110-125](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L110-L125)).

### term_stats

Stores IDF (inverse document frequency) statistics for the full-text retriever ([schema.py:127-133](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L127-L133)). Updated periodically to reflect corpus-wide term frequencies.

Sources: [schema.py:21-133](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L21-L133)
<!-- END:AUTOGEN diekg_03_database_core-tables -->

---

<!-- BEGIN:AUTOGEN diekg_03_database_embedding-tables -->
## Embedding Tables

### Per-Source Table Design

DieKG creates four embedding tables with identical schemas using a factory function `_embedding_table()` ([schema.py:135-166](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L135-L166)):

| Table | Source Type |
|-------|-------------|
| `slack_embeddings` | Slack messages and threads |
| `code_embeddings` | GitHub/Git code files |
| `wiki_embeddings` | Confluence/Notion pages |
| `custom_embeddings` | Custom connector data |

Each table shares this schema:

| Column | Type | Description |
|--------|------|-------------|
| `id` | UUID (PK) | Auto-generated |
| `source_id` | UUID (FK) | Reference to `data_sources.id` |
| `content` | Text | Raw document text |
| `content_tsv` | tsvector | `GENERATED ALWAYS AS (to_tsvector('english', content)) STORED` — maintained by Postgres (migration 013), read by the full-text retrievers; never written by the app |
| `embedding` | Vector(1536) | Dense embedding vector |
| `metadata` | JSONB | Source-specific metadata (author, channel, path) |
| `document_id` | String | External document identifier |
| `chunk_index` | Integer | Position within a chunked document |
| `created_at` | Timestamp | Insertion time |
| `updated_at` | Timestamp | Last update time |

### Indexes

The initial migration creates three indexes per embedding table ([001_initial_schema.py:116-139](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L116-L139)):

1. **HNSW index** on `embedding` column using cosine distance (`vector_cosine_ops`) with `m=16, ef_construction=64` for approximate nearest neighbor search
2. **GIN index** on the `metadata` JSONB column

Migration 013 adds a third:

3. **GIN full-text index** `ix_<table>_content_fts` on the stored `content_tsv` column

Retriever SQL must reference `content_tsv` (never `to_tsvector('english', content)`)
to use the index and skip per-row tokenising. Postgres pushes the predicate
through the `embeddings_unified` VIEW into each `UNION ALL` branch, so queries
against the view use the per-table indexes too.

> **Note:** `slack_fts` and any pure `@@` predicate use the index (bitmap
> index scan, ~100× faster at 40k rows/table). The cross-source `fulltext`
> retriever still scans every row: its `WHERE` is `content_tsv @@ q OR similarity(content, q) > 0.1`,
> and no index is selective for the trigram arm at that threshold (a
> `gin_trgm_ops` pre-check passes essentially every prose chunk). The stored
> column halves its per-row cost (no re-tokenising); making it index-driven
> would require changing the fallback, which changes ranking. It also sets
> `SET LOCAL parallel_setup_cost = 0` for its one statement — with `content`
> TOASTed next to the tsvector the heap looks small and the planner otherwise
> drops the parallel scan. The only trigram index is `ix_entities_name_trgm`
> (migration 009).

### Unified VIEW

A `UNION ALL` VIEW named `embeddings_unified` combines all four tables, adding a `source_type` discriminator column ([001_initial_schema.py:141-150](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L141-L150)). This allows cross-source queries while maintaining per-source index tuning and data lifecycle management.

Sources: [schema.py:135-166](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/models/schema.py#L135-L166), [001_initial_schema.py:116-150](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L116-L150)
<!-- END:AUTOGEN diekg_03_database_embedding-tables -->

---

<!-- BEGIN:AUTOGEN diekg_03_database_migrations -->
## Migrations

DieKG uses Alembic for database schema migrations, configured in `backend/alembic/` ([001_initial_schema.py:1-10](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L1-L10)).

### Running Migrations

```bash
# Run all pending migrations
make migrate

# Or directly via Alembic
cd backend && alembic upgrade head

# Cross-platform (Windows included); reads DATABASE_URL from .env
npm run migrate
```

`alembic/env.py` uses `CK_DATABASE_URL` when set and otherwise `DATABASE_URL`
(the app's own variable), so local runs need no extra export. Containers run
`alembic upgrade head` on every boot (`backend/entrypoint.sh`).

Migrations create the extensions they depend on (`vector` in 001, `pg_trgm` in
009), so a native PostgreSQL 17 + pgvector works without
`docker/postgres/init.sql`; the database user needs permission to create
extensions.

### Initial Migration (001)

The initial migration ([001_initial_schema.py:12-169](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L12-L169)) creates:

1. All enum types (`user_role`, `project_role`, `source_type`, `sync_status`)
2. Core tables: `users`, `projects`, `project_members`, `project_sources`, `data_sources`, `api_keys`, `audit_log`, `term_stats`
   (later migrations add `conversations`, `conversation_messages`, and `invitations`)
3. Four embedding tables via `_create_embedding_table()` helper
4. HNSW (vector) and metadata-JSONB GIN indexes on each embedding table
5. The `embeddings_unified` VIEW

### Migration 006 — invitations

Migration `006_invitations` ([006_invitations.py](https://github.com/SilentJMA/DieKG/blob/5682bb4ef8ed6d142d60c8865bdc9139eb39791c/cerebras-knowledge/backend/alembic/versions/006_invitations.py)) adds the member-invitation system: it creates the `invite_status` enum, the `invitations` table, and indexes on `email` and `status`. It reuses the existing `user_role` enum (`create_type=False`) rather than redefining it.

### Migration 007 — configurable embedding dimension

Migration `007_configurable_embedding_dim` resizes every `embedding` column on the four embedding tables to `vector(<embedding_dim>)` from config (defaulting to 1536), rebuilds the HNSW indexes, and recreates the `embeddings_unified` VIEW. Rows whose stored vector doesn't match the configured dimension are deleted rather than left silently mismatched.

### Migration 008 — content-hash deduplication

Migration `008_content_hash_dedup` adds a `content_hash` column and a unique `(source_id, source_ref)` index to every embedding table, and switches the `source_id` foreign key to `ON DELETE CASCADE`. The sync scheduler compares SHA-256 hashes to skip unchanged documents, replace changed ones in place, and clean up rows that have disappeared from their source.

### Migration 009 — graph-augmented retrieval

Migration `009_graph_retrieval` adds three tables that back the optional post-graph-rag pipeline:

It first runs `CREATE EXTENSION IF NOT EXISTS pg_trgm` (the trigram index on `entities.name` needs it; previously only the Docker init script enabled it, so migrations failed on a native Postgres).

- **`entities`** — canonical named entities extracted from documents. Columns include `name`, `entity_type`, `description`, `attributes` (JSONB), `mention_count`, `first_seen_at`, `last_seen_at`, and a `name_embedding` `vector(<dim>)` column. HNSW cosine index on `name_embedding`, GIN on `attributes`, trigram GIN on `name`, unique on `(source_id, name, entity_type)`.
- **`relations`** — subject-predicate-object edges. `subject_id` / `object_id` FK into `entities` (cascade); `predicate` is a short snake_case verb; `fact` carries the natural-language statement; `fact_embedding` is HNSW-indexed. **Bi-temporal**: `valid_from` and `valid_to` bracket the fact's validity, and `superseded_by` (self-FK on `relations`) points at the newer row when the same subject/predicate/object recurs with a different fact — old rows are kept as history, not deleted.
- **`communities`** — Louvain-style community detection output. `entity_ids` (UUID[]) lists members; `title` and `summary` are LLM-generated; `summary_embedding` is HNSW-indexed for community-boosted retrieval. Hierarchical via `parent_id` self-FK.

The tables are populated during sync (`app/graph/extractor.py` + `persistence.py`) when `graph.enabled` is set; community rebuild is admin-triggered via `POST /api/graph/communities/rebuild` (guarded by `pg_try_advisory_lock` so two concurrent admin clicks can't race the table).

### Migration 010 — encrypt source credentials at rest

Migration `010_encrypt_source_credentials` walks every existing `data_sources` row and Fernet-encrypts the per-`(source_type, provider)` secret fields (Slack `bot_token`/`user_token`, GitHub `token`, Wiki `token`/`api_key`, Jira `api_token`, Linear `api_key`, Google Drive `service_account_json`) in place. Idempotent — rows already carrying the `{"__nx__": "v1", "c": "..."}` marker are skipped. Fails loudly if `ENCRYPTION_KEY` (or `ENCRYPTION_KEYS` for `MultiFernet` rotation) is unset — a silent plaintext migration would give operators false confidence. `downgrade()` decrypts (requires the same key).

### Migration 011 — per-user rate-limit + token-budget overrides

Migration `011_user_rate_limit_overrides` adds two nullable integer columns to `users`: `rate_limit_override` and `token_budget_override`. NULL means "fall back to the role tier in `config.rate_limits`"; a positive int replaces the tier for that row. Set from the admin PATCH `/api/users/{id}` endpoint — Pydantic's `model_fields_set` distinguishes "not sent" (leave stored) from "sent as null" (clear).

### Migration 012 — durable token usage table

Migration `012_token_usage` adds `token_usage` — one row per LLM call, with `provider`, `model`, `user_id` (FK to users, `ON DELETE SET NULL` so history survives user deletion), token totals by kind (`input`, `output`, `cache_read`, `cache_write`), and derived `cost_usd` as `Numeric(12,6)`. Indexed on `occurred_at`, `user_id`, `provider`. Written by a fire-and-forget task from the query handler using a `contextvars`-based per-request accumulator (`app/usage.py`). Backs the instance-wide daily $ ceiling check + `GET /api/analytics/cost` dashboard. Purged by the hourly retention loop per `cost_caps.usage_retention_days` (default 90).

### Migration 013 — stored tsvector + full-text indexes on embedding content

Migration `013_content_fts_indexes` adds `content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED` and a GIN index `ix_<table>_content_fts` on it to all four embedding tables, and recreates `embeddings_unified` with `content_tsv` appended (downgrade reverses all three). The retrievers' results are unchanged — the stored value is exactly what the old per-row expression computed.

- **Lock impact:** adding a STORED generated column rewrites the table under an **ACCESS EXCLUSIVE** lock, so both searches and sync writes on that table block. Alembic runs the upgrade in one transaction, so the locks stay held on every table until the migration commits; neither the rewrite nor the index build can run `CONCURRENTLY`. Measured: 18 s rewrite for 70 MB of embedding tables. On a large corpus, run it in a maintenance window.
- **Storage:** tables grow ~50% (the stored tsvector), plus the GIN indexes (~70% of the pre-migration table size).
- **Ongoing cost:** Postgres computes `content_tsv` on every insert/update of `content`, plus GIN maintenance (buffered by the `fastupdate` pending list).
- **Keeping the view in sync:** `_resize_embedding_columns` in `app/api/routes.py` rebuilds `embeddings_unified` and must keep `content_tsv` in it, or the full-text retrievers fail.

### Creating New Migrations

```bash
cd backend
alembic revision --autogenerate -m "description of change"
alembic upgrade head
```

Alembic auto-detects SQLAlchemy model changes and generates migration scripts. Always review generated migrations before applying, especially for index changes that may require `CONCURRENTLY` for production use.

Sources: [001_initial_schema.py:1-169](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/alembic/versions/001_initial_schema.py#L1-L169)
<!-- END:AUTOGEN diekg_03_database_migrations -->

---
