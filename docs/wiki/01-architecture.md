# Architecture Overview

## System Design

DieKG follows a three-tier architecture inspired by [How Cerebras Built Its Knowledge Base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base):

```
┌─────────────────────────────────────────────────────────────────┐
│                        Clients                                   │
│   Web UI (Next.js)  │  CLI  │  MCP Server  │  Direct API         │
└──────────┬──────────┴───┬───┴──────┬───────┴──────┬──────────────┘
           │              │          │              │
           ▼              ▼          ▼              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FastAPI Backend                                │
│                                                                   │
│  ┌──────────┐  ┌──────────────┐  ┌───────────────────────────┐  │
│  │ Auth     │  │ API Routes   │  │ Search Pipeline            │  │
│  │ (OIDC +  │  │ (REST + SSE) │  │                            │  │
│  │  API Key)│  │              │  │  Planner → Retrievers →    │  │
│  └──────────┘  └──────────────┘  │  RRF Fusion → Reranker →  │  │
│                                   │  Synthesizer              │  │
│  ┌──────────┐  ┌──────────────┐  └───────────────────────────┘  │
│  │ Provider │  │ Connector    │                                   │
│  │ Registry │  │ Manager      │                                   │
│  └──────────┘  └──────────────┘                                   │
└────────┬───────────────┬──────────────────────┬──────────────────┘
         │               │                      │
         ▼               ▼                      ▼
┌──────────────┐ ┌──────────────┐    ┌──────────────────┐
│   LLM APIs   │ │ Data Sources │    │   PostgreSQL 17   │
│              │ │              │    │   + pgvector       │
│ - Anthropic  │ │ - Slack      │    │   + pg_trgm        │
│ - OpenAI     │ │ - GitHub     │    │                    │
│ - Ollama     │ │ - Confluence │    │   Redis 7 (cache)  │
└──────────────┘ │ - Notion     │    └──────────────────┘
                 │ - Custom     │
                 └──────────────┘
```

## Data Flow

### Query Flow (read path)

1. **Client** sends a query to `POST /api/query` with `project_id`
2. **Auth middleware** validates the API key or OIDC token
3. **Search Pipeline** runs 6 parallel retrievers scoped to the project's sources:
   - Vector search (pgvector cosine similarity via HNSW)
   - Full-text search (PostgreSQL tsvector + ts_rank)
   - Thread summary search (Slack thread summaries)
   - Slack FTS (dedicated Slack full-text search)
   - Wiki vector search (wiki-specific vector similarity)
   - Code search (code snippet matching)
4. **RRF Fusion** merges all result lists using Reciprocal Rank Fusion (K=60)
5. **LLM Reranker** re-scores the top candidates using the configured reranking provider
6. **Synthesizer** generates a natural-language answer from the evidence via streaming
7. Results are streamed back as **Server-Sent Events** (SSE): `status → evidence → token* → done`

### Ingestion Flow (write path)

1. **Connector** fetches new/updated documents from a source using its watermark
2. **Transformer** converts raw documents into `EmbeddingRow` with metadata
3. **Embedding Provider** generates vector embeddings for the content
4. Embeddings are stored in the source-type-specific table (e.g., `slack_embeddings`)
5. Full-text search indexes (GIN) are automatically updated by PostgreSQL
6. The connector's watermark is updated for incremental sync

## Technology Choices

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Language (backend) | Python 3.12 | Async ecosystem, ML library compatibility |
| Framework | FastAPI | Async-native, OpenAPI docs, Pydantic validation |
| ORM | SQLAlchemy 2.0 (async) | Mature, excellent PostgreSQL support |
| Migrations | Alembic | SQLAlchemy's official migration tool |
| Database | PostgreSQL 17 | Reliability, pgvector for vectors, GIN for full-text |
| Vector search | pgvector (HNSW) | Sub-linear ANN search, no separate vector DB needed |
| Cache | Redis 7 | Fast caching, pub/sub for future real-time features |
| HTTP client | httpx | Async, streaming support for LLM APIs |
| Frontend | Next.js 15 | App Router, React Server Components, SSR |
| CSS | Tailwind CSS v4 | Utility-first, `@theme inline` for custom tokens |
| Design system | Metronic KTUI | Enterprise-grade component patterns |
| Containerization | Docker Compose | Single-command full-stack development |

## Key Design Decisions

### Separate embedding tables per source type

Instead of one giant embeddings table, DieKG creates four tables (`slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`) with identical schemas. This allows:
- Source-specific HNSW index tuning (different `m` and `ef_construction` per table)
- Independent vacuuming and maintenance
- Easier data lifecycle management (drop all slack embeddings without touching code)

A Postgres VIEW (`embeddings_unified`) provides cross-source queries when needed.

### Provider capability independence

Each LLM capability (embed, distill, rerank, synthesize) is independently routable to any provider. This allows mixing the best model for each job:
- OpenAI `text-embedding-3-large` for embeddings (best quality)
- Anthropic Claude for synthesis (best reasoning)
- A smaller model for reranking (cost-effective)

### Watermark-based incremental sync

Connectors track their position in the source using an opaque `watermark` dict. This enables:
- Resumable sync after failures
- Incremental updates (only fetch new/changed documents)
- Source-specific cursor semantics (timestamp for Slack, commit SHA for Git, page token for APIs)
