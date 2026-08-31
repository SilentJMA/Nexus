# Database Schema

## Overview

DieKG uses PostgreSQL 17 with two extensions:
- **pgvector** — Vector similarity search with HNSW indexes
- **pg_trgm** — Trigram-based fuzzy text matching

All tables use UUID primary keys with `gen_random_uuid()` defaults.

## Entity-Relationship Diagram

```
users ────────────────────── api_keys
  │                              │
  ├── project_members ── projects ── project_sources ── data_sources
  │                                                         │
  └── audit_log                                  ┌──────────┼──────────┐──────────┐
                                                  │          │          │          │
                                            slack_emb   code_emb   wiki_emb   custom_emb
                                                  │          │          │          │
                                                  └──────────┴──────────┴──────────┘
                                                              │
                                                     embeddings_unified (VIEW)
```

## Tables

### `users`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK, default gen_random_uuid() |
| `email` | VARCHAR(320) | UNIQUE, NOT NULL |
| `name` | VARCHAR(256) | NOT NULL |
| `role` | ENUM(admin, member, viewer) | DEFAULT 'member' |
| `oidc_sub` | VARCHAR(512) | UNIQUE, nullable |
| `created_at` | TIMESTAMPTZ | DEFAULT now() |

### `projects`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK |
| `name` | VARCHAR(256) | NOT NULL |
| `description` | TEXT | DEFAULT '' |
| `created_by` | UUID | FK → users.id, NOT NULL |
| `created_at` | TIMESTAMPTZ | DEFAULT now() |

### `project_members` (join table)

| Column | Type | Constraints |
|--------|------|-------------|
| `user_id` | UUID | PK, FK → users.id |
| `project_id` | UUID | PK, FK → projects.id |
| `role` | ENUM(admin, member, viewer) | DEFAULT 'member' |

### `project_sources` (join table)

| Column | Type | Constraints |
|--------|------|-------------|
| `project_id` | UUID | PK, FK → projects.id |
| `source_id` | UUID | PK, FK → data_sources.id |

### `data_sources`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK |
| `type` | ENUM(slack, code, wiki, custom) | NOT NULL |
| `name` | VARCHAR(256) | NOT NULL |
| `config` | JSONB | DEFAULT '{}' (encrypted credentials) |
| `sync_schedule` | VARCHAR(128) | nullable (cron expression) |
| `watermark` | JSONB | nullable (connector cursor) |
| `last_sync_at` | TIMESTAMPTZ | nullable |
| `last_error` | TEXT | nullable |
| `sync_status` | ENUM(idle, running, error) | DEFAULT 'idle' |

### `api_keys`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK |
| `user_id` | UUID | FK → users.id, NOT NULL |
| `key_hash` | VARCHAR(512) | UNIQUE, NOT NULL (SHA-256) |
| `project_id` | UUID | FK → projects.id, nullable (scope) |
| `created_at` | TIMESTAMPTZ | DEFAULT now() |

### `audit_log`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK |
| `user_id` | UUID | FK → users.id, NOT NULL |
| `action` | VARCHAR(128) | NOT NULL |
| `resource` | VARCHAR(256) | NOT NULL |
| `details` | JSONB | DEFAULT '{}' |
| `ip_address` | VARCHAR(45) | nullable |
| `created_at` | TIMESTAMPTZ | DEFAULT now() |

Indexes: `ix_audit_log_user_id`, `ix_audit_log_created_at`

### `term_stats` (BM25/IDF scoring)

| Column | Type | Constraints |
|--------|------|-------------|
| `term` | TEXT | PK |
| `df` | INTEGER | NOT NULL, DEFAULT 0 (document frequency) |
| `total_docs` | INTEGER | NOT NULL, DEFAULT 0 |

### Embedding Tables

Four tables with identical schemas: `slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | UUID | PK |
| `source_id` | UUID | FK → data_sources.id, NOT NULL |
| `source_ref` | TEXT | NOT NULL (unique ID within the source) |
| `embedding` | vector(1536) | pgvector column |
| `content` | TEXT | NOT NULL (the document text) |
| `raw_summary` | TEXT | DEFAULT '' (LLM-generated summary) |
| `metadata` | JSONB | DEFAULT '{}' (source-specific metadata) |
| `created_at` | TIMESTAMPTZ | DEFAULT now() |
| `updated_at` | TIMESTAMPTZ | DEFAULT now() |

Indexes per table:
- `ix_{table}_embedding_hnsw` — HNSW index with `vector_cosine_ops` (m=16, ef_construction=64)
- `ix_{table}_metadata_gin` — GIN index on JSONB metadata
- `ix_{table}_source_id` — B-tree on source_id
- `ix_{table}_source_ref` — B-tree on source_ref

### `embeddings_unified` (VIEW)

A `UNION ALL` view across all four embedding tables, adding a `source_type` discriminator column. Used for cross-source queries in the search pipeline.

## Migrations

Migrations are managed by Alembic in `backend/alembic/`:
- `alembic.ini` — Configuration (points to app config for database URL)
- `alembic/env.py` — Migration environment setup
- `alembic/versions/001_initial_schema.py` — Full schema creation

Run migrations: `make migrate` or `cd backend && alembic upgrade head`  
Create new migration: `make migrate-new name="add_new_table"`
