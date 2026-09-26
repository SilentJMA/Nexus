<!-- PAGE_ID: diekg_01_overview -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [README.md:1-236](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L1-L236)
- [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L1-L46)
- [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/docker-compose.yml#L1-L62)
- [config.example.yaml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/config.example.yaml#L1-L62)
- [frontend/package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/frontend/package.json#L1-L24)

</details>

# Project Overview

> **Related Pages**: [[System Architecture|02_architecture.md]], [[Configuration and Deployment|09_configuration.md]]

---

<!-- BEGIN:AUTOGEN diekg_01_overview_introduction -->
## Introduction

DieKG (DieKnowledgeBase) is a self-hosted enterprise knowledge base that unifies Slack conversations, code repositories, wikis, and custom sources into a single searchable interface with AI-powered answers ([README.md:3](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L3)).

The project is built on the architecture described in Cerebras's blog post on building their internal knowledge base. It implements hybrid search with Reciprocal Rank Fusion across six parallel retrieval strategies, pluggable LLM providers, and real-time source ingestion ([README.md:5](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L5)).

The system follows a three-tier architecture with a Next.js 15 frontend, a Python FastAPI backend, and a PostgreSQL 17 database enhanced with pgvector for vector similarity search, all orchestrated via Docker Compose ([README.md:18-28](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L18-L28)).

Sources: [README.md:1-5](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L1-L5), [README.md:18-28](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L18-L28)
<!-- END:AUTOGEN diekg_01_overview_introduction -->

---

<!-- BEGIN:AUTOGEN diekg_01_overview_features -->
## Key Features

DieKG provides six core capabilities that differentiate it from conventional knowledge management systems.

| Feature | Description |
|---------|-------------|
| Hybrid Search | Combines vector similarity (pgvector HNSW), full-text search (GIN/tsvector), IDF scoring, and configurable age decay into a single ranked result set via RRF fusion with K=60 ([README.md:9](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L9)) |
| Pluggable LLM Providers | Four capabilities (embed, distill, rerank, synthesize) independently routable to Anthropic, OpenAI, or local models through YAML configuration ([README.md:10](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L10)) |
| Multi-Source Ingestion | Built-in connectors for Slack, GitHub, Confluence, Notion, Google Drive, Jira Cloud, Linear and arbitrary URLs, a unified web ingestion pipeline (trafilatura / crawl4ai auto-routing), plus a `Connector` protocol for custom sources |
| Graph-Augmented Retrieval *(optional)* | Post-graph-rag pipeline: LLM extracts entities and relations during sync into Postgres tables (`entities`, `relations`, `communities`) with bi-temporal supersession; a `_graph_search` retriever with 1-2 hop traversal joins RRF fusion. Feature-flagged via `graph.enabled`, A/B measurable with `python -m eval.runner --compare-graph` |
| Conversational Chat | Persisted conversations with history-aware follow-ups, multi-project scope, Markdown answers with clickable numbered citations |
| Self-service Operations | Every setting editable in the UI with live provider tests, per-user notifications, retention purge and a stale-sync watchdog |
| One-click Production (`setup.sh --prod`) | Writes a production `config.yaml`, un-publishes the postgres/redis/backend/frontend ports, fronts everything with Caddy on 80/443 (auto-Let's-Encrypt), refuses to boot without a hostname + cloud LLM key. See `09_configuration.md` |
| Secret Vault at Rest | Fernet-encrypted source credentials in `data_sources.config` JSONB with per-`(source_type, provider)` allow-list, `MultiFernet` rotation via `ENCRYPTION_KEYS`, and API-response redaction to `"***"`. Migration 010 seals existing rows |
| Retry + Backoff | Every httpx client (providers + connectors) wired through a `RetryingTransport` that retries `408/429/500/502/503/504` and transient httpx errors with exponential backoff, honouring `Retry-After` |
| Rate Limits + Quotas | Per-role tiers (admin/member/viewer) with per-user overrides, sliding-window Redis counters, `X-RateLimit-*` response headers, and a per-IP bucket on anonymous endpoints (setup/status, invitations lookup + accept) |
| LLM Cost Caps | Per-user daily token budgets + instance-wide daily $ ceiling. `contextvars`-based per-request accumulator captures exact provider tokens; static price table in `app/pricing.py` converts to USD (Ollama free). Durable `token_usage` table + `GET /api/analytics/cost` admin endpoint |
| Web-tier Hardening | `SecurityHeadersMiddleware` stamps CSP/X-Frame-Options/Permissions-Policy on every response; HSTS gated on `X-Forwarded-Proto`. `SessionMiddleware` for OIDC callback state |
| Sync Durability | Two `asyncio.Semaphore`s bound scheduled polls (N=3) and manual clicks (N=2) so a sync wave can't starve the query path. Community rebuild guarded by `pg_try_advisory_lock` + fire-and-forget so the handler doesn't park a worker |
| Backups | `docker compose --profile backup up -d` runs pg_dump on a cron, optional `age` encryption + optional S3-compatible push via rclone, GFS retention (7/4/6). `make backup` / `make restore FROM=<file>` for on-demand |
| Observability | `docker compose --profile observability up` spins up Prometheus + Grafana pre-wired against `/metrics`. 9 `nexus_`-prefixed metrics, pre-provisioned dashboard, 5 baked-in alerts (query p95, LLM 429 rate, DB pool, community rebuild). JSON logs via `LOG_FORMAT=json` |
| Load-Test Harness | k6 script under `backend/tests/load/` with a 300-VU ramp + hold + burst scenario, workload drawn from the golden QA dataset. `make load-test` |
| Guided First Run | Onboarding wizard: project → source with real connection details (repos + token, Slack token + channels, or URLs), linked to the project → first sync. Every step is skippable; the full add-source form is one click away |
| Provider Readiness | `GET /api/providers/status` reports which capabilities (embed, distill, rerank, synthesize) can't run yet. An in-app banner links to Settings → LLM Providers, the wizard disables its sync button, and `POST /api/sources/{id}/sync` returns 409 with the reason instead of failing mid-sync |
| Cross-platform Dev Scripts | `npm run setup / db:up / migrate / dev` (dependency-free `scripts/nexus.mjs`) replace `make` + `dev.sh` on Windows, macOS and Linux; `dev` migrates first and stops both process trees on exit |
| Three Interfaces | Web UI, REST API, and MCP server (`python -m app.mcp`) for integration with Claude Code, Cursor, or any MCP-compatible client ([README.md:12](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L12)) |
| Ingestion Guardrails | `app/ingest_policy.py` limits sources to public `http(s)` URLs (redirects re-checked, cloud metadata always blocked) unless hosts are listed in `ingestion.allowed_internal_hosts`; local-file ingestion only inside `ingestion.local_path_roots` |
| Structure-Aware Chunking | `chunk_markdown` splits along headings and prefixes each chunk with its heading path; tables and code fences stay whole (oversized tables split by rows, header repeated) |
| Project Scoping | Organize sources into projects with role-based access (admin/member/viewer) and per-project API keys; members change only projects they belong to, viewers are read-only ([README.md:13](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L13)) |
| SSE Streaming | Real-time query pipeline streams search results and synthesized answers token by token ([README.md:14](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L14)) |

The following diagram illustrates how a user query flows through the key feature areas of the system:

```mermaid
graph TD
    A["User Query"] --> B["Authentication"]
    B --> C["Search Pipeline"]
    C --> D["Vector Retriever"]
    C --> E["Full-Text Retriever"]
    C --> F["4 Other Retrievers"]
    D --> G["RRF Fusion"]
    E --> G
    F --> G
    G --> H["LLM Reranking"]
    H --> I["LLM Synthesis"]
    I --> J["SSE Stream Response"]
```

Sources: [README.md:7-14](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L7-L14)
<!-- END:AUTOGEN diekg_01_overview_features -->

---

<!-- BEGIN:AUTOGEN diekg_01_overview_tech-stack -->
## Technology Stack

DieKG is composed of four main service layers, each running as a separate Docker container.

| Layer | Technology | Details |
|-------|-----------|---------|
| Frontend | Next.js 15, React 19, Tailwind CSS v4, TypeScript | Single-page application on port 3000 ([frontend/package.json:12-14](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/frontend/package.json#L12-L14)) |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic | API server on port 8000 ([README.md:33](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L33)) |
| Database | PostgreSQL 17 + pgvector + pg_trgm | Vector similarity search with HNSW indexes ([docker-compose.yml:3](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/docker-compose.yml#L3)) |
| Cache | Redis 7 | In-memory caching layer ([docker-compose.yml:19-20](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/docker-compose.yml#L19-L20)) |
| Search | 6 retriever strategies, RRF fusion, LLM reranking | Hybrid retrieval pipeline ([README.md:36](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L36)) |
| Auth | OIDC (Google, Okta, Azure AD) + API key authentication | Dual authentication strategy ([README.md:37](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L37)) |

### Project Structure

The repository is organized into the following top-level directories ([README.md:194-217](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L194-L217)):

| Directory | Purpose |
|-----------|---------|
| `backend/app/api/` | FastAPI routes and auth middleware |
| `backend/app/connectors/` | Source connector protocol and implementations |
| `backend/app/models/` | SQLAlchemy models (users, projects, sources, embeddings) |
| `backend/app/providers/` | LLM provider abstraction (Anthropic, OpenAI, Ollama) |
| `backend/app/search/` | Hybrid search pipeline (RRF fusion, reranking) |
| `backend/alembic/` | Database migrations |
| `frontend/src/app/` | Next.js pages (dashboard, sources, projects, query) |
| `frontend/src/components/` | UI components (Sidebar, Header, StatsCard, SearchBar) |
| `frontend/src/lib/` | API client and TypeScript types |
| `docker/postgres/` | PostgreSQL init script (pgvector + pg_trgm extensions) |

Sources: [README.md:30-37](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L30-L37), [README.md:194-217](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L194-L217), [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/docker-compose.yml#L1-L62), [frontend/package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/frontend/package.json#L1-L24)
<!-- END:AUTOGEN diekg_01_overview_tech-stack -->

---

<!-- BEGIN:AUTOGEN diekg_01_overview_getting-started -->
## Getting Started

### Prerequisites

The following tools are required to run DieKG ([README.md:41-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L41-L46)):

- Docker and Docker Compose (container stack; for local dev only Postgres, and a native PostgreSQL 17 + pgvector works too)
- Node.js 18+ (frontend and the cross-platform `npm run …` scripts)
- Python 3.12 recommended (3.11+) for backend development
- An LLM: a hosted key (Anthropic, OpenAI, OpenRouter) or a local server (Ollama, LM Studio)

### Quick Start

Clone the repository, copy the configuration templates, set your API keys, and start all services ([README.md:48-72](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L48-L72)):

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

# Copy configuration templates
cp .env.example .env
cp config.example.yaml config.yaml

# Configure your API keys in .env:
#   ANTHROPIC_API_KEY=sk-ant-...
#   OPENAI_API_KEY=sk-...

# Configure provider routing in config.yaml

# Start all services
make up

# Run database migrations
make migrate

# Open the UI
open http://localhost:3000
```

The `make setup` command automates the initial configuration by copying template files and installing dependencies for both frontend and backend ([Makefile:36-41](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L36-L41)).

### Development Mode

For active development with hot reload, run the backend and frontend outside of Docker. On any OS (including Windows, which has no `make`):

```bash
npm run setup   # configs, secrets, backend venv + deps, frontend deps
npm run db:up   # Postgres + Redis in Docker (or use a native Postgres + pgvector)
npm run dev     # migrate, then backend :8000 + frontend :3000
```

Or with `make` ([README.md:74-86](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L74-L86)):

```bash
# Install dependencies
cd frontend && npm install && cd ..
cd backend && pip install -r requirements.txt && cd ..

# Run backend with hot reload (port 8000)
make backend-dev

# Run frontend with hot reload (port 3000)
make frontend-dev
```

The backend dev server uses `uvicorn` with the `--reload` flag ([Makefile:31](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L31)), while the frontend uses Next.js's built-in dev server ([Makefile:34](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L34)).

### Common Make Commands

| Command | Description |
|---------|-------------|
| `make up` | Start all services via Docker Compose ([Makefile:3-4](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L3-L4)) |
| `make down` | Stop all services ([Makefile:6-7](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L6-L7)) |
| `make build` | Rebuild Docker images ([Makefile:9-10](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L9-L10)) |
| `make logs` | Tail logs from all services ([Makefile:12-13](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L12-L13)) |
| `make db-shell` | Open a psql shell to the database ([Makefile:21-22](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L21-L22)) |
| `make migrate` | Run Alembic migrations ([Makefile:24-25](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L24-L25)) |
| `make clean` | Stop services and remove volumes ([Makefile:43-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L43-L46)) |

Sources: [README.md:39-86](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/README.md#L39-L86), [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/Makefile#L1-L46)
<!-- END:AUTOGEN diekg_01_overview_getting-started -->

---
