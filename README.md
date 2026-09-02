# Nexus

**Nexus** — A self-hosted enterprise knowledge base that unifies Slack conversations, code repositories, wikis, and custom sources into a single searchable interface with AI-powered answers.

Nexus implements hybrid search with Reciprocal Rank Fusion across six parallel retrieval strategies, pluggable LLM providers, and real-time source ingestion.

## Key Features

- **Hybrid Search** — Combines vector similarity (pgvector HNSW), full-text search (GIN/tsvector), IDF scoring, and configurable age decay into a single ranked result set via RRF fusion (K=60)
- **Pluggable LLM Providers** — Four capabilities (embed, distill, rerank, synthesize) independently routable to Anthropic, OpenAI, or local models (Ollama/vLLM) through YAML configuration
- **Multi-Source Ingestion** — Built-in connectors for Slack (Socket Mode), GitHub, Confluence, Notion, and arbitrary URLs, plus a unified web ingestion pipeline that auto-routes to the best extraction engine (trafilatura for static HTML/feeds/sitemaps, crawl4ai for JS-heavy pages/PDFs/deep crawls)
- **Three Interfaces** — Web UI, CLI, and MCP server for integration with Claude Code, Cursor, or any MCP-compatible client
- **Project Scoping** — Organize sources into projects with role-based access (admin/member/viewer) and per-project API keys
- **SSE Streaming** — Real-time query pipeline streams search results and synthesized answers token by token

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────────────────────┐
│   Next.js    │────▶│   FastAPI    │────▶│  Postgres + pgvector (pg17)  │
│   Frontend   │     │   Backend    │     │  + GIN full-text indexes     │
└─────────────┘     └──────┬──────┘     └──────────────────────────────┘
                           │
                    ┌──────┴──────┐
                    │    Redis     │
                    │   (cache)    │
                    └─────────────┘
```

| Layer | Stack |
|-------|-------|
| Frontend | Next.js 15, Tailwind CSS v4, Inter font, TypeScript |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic |
| Database | PostgreSQL 17 + pgvector (HNSW indexes) |
| Cache | Redis 7 |
| Search | 6 retriever strategies → RRF fusion → LLM reranking |
| Auth | OIDC (Google, Okta, Azure AD) + API key authentication |

## Getting Started

### Prerequisites

- Docker and Docker Compose
- Node.js 18+ (for frontend development)
- Python 3.12+ (for backend development)
- At least one LLM provider API key (Anthropic or OpenAI)

### Quick Start

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

# Copy configuration templates
cp .env.example .env
cp config.example.yaml config.yaml

# Configure your API keys in .env:
#   ANTHROPIC_API_KEY=sk-ant-...
#   OPENAI_API_KEY=sk-...

# Configure provider routing in config.yaml (which model handles embed/rerank/synthesize)

# Start all services
make up

# Run database migrations
make migrate

# Open the UI
open http://localhost:3000
```

### Development Mode

```bash
# Install dependencies
cd frontend && npm install && cd ..
cd backend && pip install -r requirements.txt && cd ..

# Run backend with hot reload (port 8000)
make backend-dev

# Run frontend with hot reload (port 3000)
make frontend-dev
```

## Configuration

### Provider Routing (`config.yaml`)

Each LLM capability is independently routed to a provider and model:

```yaml
providers:
  embed:
    provider: openai
    model: text-embedding-3-large
    dimensions: 3072
  distill:
    provider: anthropic
    model: claude-sonnet-5
  rerank:
    provider: openai
    model: gpt-4o-mini
  synthesize:
    provider: anthropic
    model: claude-sonnet-5
```

### Search Tuning (`config.yaml`)

Fine-tune the hybrid search pipeline:

```yaml
search:
  rrf_k: 60                    # RRF smoothing parameter
  retriever_weights:            # Per-retriever weights for fusion
    vector: 1.0
    fulltext: 1.0
    thread_summary: 1.0
    slack_fts: 1.0
    wiki_vector: 1.0
    code: 1.0
  rerank_top_n: 10              # Documents sent to LLM reranker
  age_decay:
    slack_half_life_days: 90    # Slack messages lose relevance faster
    wiki_half_life_days: 365    # Wiki pages stay relevant longer
    code_half_life_days: 180
```

### Environment Variables (`.env`)

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude models |
| `OPENAI_API_KEY` | OpenAI API key for embeddings/reranking |
| `OIDC_CLIENT_ID` | OAuth client ID for SSO |
| `OIDC_CLIENT_SECRET` | OAuth client secret |
| `SESSION_SECRET` | Session signing secret |
| `ENCRYPTION_KEY` | Fernet key for encrypting source credentials |
| `SLACK_APP_TOKEN` | Slack app-level token (for Socket Mode) |
| `SLACK_BOT_TOKEN` | Slack bot token |

## MCP Server

Use Nexus as a tool from Claude Code, Cursor, or any MCP client:

```json
{
  "mcpServers": {
    "nexus": {
      "command": "nexus",
      "args": ["mcp"],
      "env": { "DK_API_KEY": "dk_..." }
    }
  }
}
```

**Available tools:** `search`, `search_slack`, `search_code`, `recent_prs`, `who_knows`, `subsystem_index`

## Web Ingestion Pipeline

The unified web pipeline (`backend/app/connectors/web_pipeline.py`) auto-detects URL types and routes to the best extraction engine:

| Content Type | Engine | How it's detected |
|---|---|---|
| Static HTML | trafilatura | Default — higher quality text extraction with metadata |
| JS-rendered SPA | crawl4ai | `force_browser: true` in source config, or trafilatura fallback |
| PDF | crawl4ai | `.pdf` extension or `application/pdf` content-type |
| RSS/ATOM feed | trafilatura | `.rss`/`.atom`/`.xml` extension or feed XML |
| Sitemap | trafilatura | `sitemap` in path or sitemap XML |
| Deep crawl | crawl4ai | `deep_crawl: true` in source config (BFS/DFS strategies) |

Source config keys: `deep_crawl`, `max_pages`, `crawl_strategy` (bfs/dfs), `force_browser`, `allowed_domains`.

## Custom Connectors

Add a data source by implementing the `Connector` protocol:

```python
from app.connectors.base import Connector, RawDocument, EmbeddingRow

class MyConnector(Connector):
    async def configure(self, config: dict) -> None:
        """Initialize with source-specific config (API keys, endpoints)."""
        ...

    async def fetch(self, watermark: dict | None) -> AsyncIterator[RawDocument]:
        """Yield documents from the source, resuming from watermark."""
        ...

    async def transform(self, doc: RawDocument) -> EmbeddingRow:
        """Transform raw document into embedding-ready row."""
        ...
```

You can also use the web pipeline directly for URL-based ingestion:

```python
from app.connectors.web_pipeline import CrawlConfig, ingest_url

config = CrawlConfig(deep_crawl=True, max_pages=100)
async for doc in ingest_url("https://docs.example.com", config=config):
    print(doc.source_ref, len(doc.content))
```

## Database Schema

Nexus uses separate embedding tables per source type (`slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`) with identical schemas, unified via a Postgres VIEW for cross-source queries. Each table uses pgvector with HNSW indexes for sub-linear similarity search.

Key tables: `users`, `projects`, `project_members`, `data_sources`, `api_keys`, `audit_log`, `term_stats` (for BM25/IDF scoring).

## Project Structure

```
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes + auth middleware
│   │   ├── connectors/     # Source connectors + web ingestion pipeline
│   │   ├── models/         # SQLAlchemy models (users, projects, sources, embeddings)
│   │   ├── providers/      # LLM provider abstraction (Anthropic, OpenAI, Ollama)
│   │   └── search/         # Hybrid search pipeline (RRF fusion, reranking)
│   ├── alembic/            # Database migrations
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/            # Next.js pages (dashboard, sources, projects, query)
│   │   ├── components/     # Sidebar, Header, StatsCard, SourcesTable, SearchBar
│   │   └── lib/            # API client + types
│   └── Dockerfile
├── docker/
│   └── postgres/init.sql   # pgvector + pg_trgm extensions
├── docs/
│   └── research/           # Architecture decision records
├── docker-compose.yml      # Full stack: Postgres, Redis, backend, frontend
├── config.example.yaml     # Provider routing + search parameters
└── Makefile                # Development and deployment shortcuts
```

## Make Commands

| Command | Description |
|---------|-------------|
| `make up` | Start all services via Docker Compose |
| `make down` | Stop all services |
| `make build` | Rebuild Docker images |
| `make logs` | Tail logs from all services |
| `make backend-dev` | Run backend with hot reload |
| `make frontend-dev` | Run frontend with hot reload |
| `make db-shell` | Open a psql shell to the database |
| `make migrate` | Run Alembic migrations |
| `make migrate-new name="..."` | Create a new migration |
| `make clean` | Stop services and remove volumes |

## License

MIT
