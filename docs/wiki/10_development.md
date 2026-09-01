<!-- PAGE_ID: diekg_10_development -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46)
- [package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/package.json#L1-L24)

</details>

# Development Guide

> **Related Pages**: [[Project Overview|01_overview.md]], [[Configuration and Deployment|09_configuration.md]]

---

<!-- BEGIN:AUTOGEN diekg_10_development_local-setup -->
## Local Setup

### Prerequisites

| Tool | Version | Purpose |
|------|---------|---------|
| Docker + Docker Compose | Latest | Run PostgreSQL, Redis, and production builds |
| Node.js | 18+ | Frontend development |
| Python | 3.12+ | Backend development |
| Make | Any | Task runner |

### Quick Start

```bash
# Clone the repository
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

# Copy configuration templates
cp .env.example .env
cp config.example.yaml config.yaml

# Set API keys in .env
# ANTHROPIC_API_KEY=sk-ant-...
# OPENAI_API_KEY=sk-...

# Start infrastructure (PostgreSQL + Redis)
make up

# Run database migrations
make migrate

# Start backend with hot reload (port 8000)
make backend-dev

# In another terminal: start frontend with hot reload (port 3000)
make frontend-dev
```

### First-Time Setup

The `make setup` command automates initial configuration ([Makefile:36-41](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L36-L41)):

```bash
make setup
```

This copies `.env.example` to `.env`, `config.example.yaml` to `config.yaml`, and installs dependencies for both frontend and backend.

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46)
<!-- END:AUTOGEN diekg_10_development_local-setup -->

---

<!-- BEGIN:AUTOGEN diekg_10_development_commands -->
## Make Commands

| Command | Description | Reference |
|---------|-------------|-----------|
| `make up` | Start all services via Docker Compose | [Makefile:3-4](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L3-L4) |
| `make down` | Stop all services | [Makefile:6-7](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L6-L7) |
| `make build` | Rebuild Docker images | [Makefile:9-10](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L9-L10) |
| `make logs` | Tail logs from all services | [Makefile:12-13](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L12-L13) |
| `make ps` | Show running container status | [Makefile:15-16](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L15-L16) |
| `make shell` | Open bash shell in backend container | [Makefile:18-19](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L18-L19) |
| `make db-shell` | Open psql shell to PostgreSQL | [Makefile:21-22](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L21-L22) |
| `make migrate` | Run Alembic migrations | [Makefile:24-25](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L24-L25) |
| `make migrate-new` | Create new migration (`name="..."`) | [Makefile:27-28](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L27-L28) |
| `make backend-dev` | Backend with uvicorn hot reload | [Makefile:30-31](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L30-L31) |
| `make frontend-dev` | Frontend with Next.js hot reload | [Makefile:33-34](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L33-L34) |
| `make setup` | First-time setup (copy configs, install deps) | [Makefile:36-41](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L36-L41) |
| `make clean` | Stop services and remove volumes | [Makefile:43-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L43-L46) |

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46)
<!-- END:AUTOGEN diekg_10_development_commands -->

---

<!-- BEGIN:AUTOGEN diekg_10_development_conventions -->
## Coding Conventions

### Python / Backend

- **Async everywhere**: All database operations and HTTP calls use `async`/`await` with SQLAlchemy 2.0 async sessions and `httpx.AsyncClient`
- **Protocol-based abstractions**: Use `typing.Protocol` for interfaces (e.g., `LLMProvider`, `Connector`), not ABC classes
- **Pydantic for config**: All configuration is loaded into Pydantic models with validation
- **Provider file naming**: Provider modules avoid stdlib name conflicts (e.g., `openai_provider.py`, not `openai.py`)
- **Factory pattern for tables**: Embedding tables use `_embedding_table()` factory to avoid schema duplication

### TypeScript / Frontend

- **Client components**: All pages use `"use client"` directive (no server components currently)
- **Type definitions in `api.ts`**: All shared types and mock data are centralized in `frontend/src/lib/api.ts`
- **Status types**: Source status is always `"healthy" | "warning" | "error"` (never `"ok"` or `"syncing"`)
- **Count field naming**: Use `documentCount` (not `embeddings` or `embeddingCount`)
- **CSS variables**: All colors are CSS custom properties, mapped to Tailwind via `@theme inline`
- **localStorage prefix**: All localStorage keys use the `diekg-` prefix

### Database Patterns

- **UUIDs for primary keys**: All tables use `UUID` primary keys with `server_default=func.gen_random_uuid()`
- **JSONB for flexible data**: Connector configs, watermarks, and audit details use JSONB columns
- **Enum types**: Use PostgreSQL enum types (not string columns) for constrained fields
- **Per-source embedding tables**: Never create a single monolithic embeddings table
- **Indexes**: Every embedding table gets HNSW (cosine), GIN (trgm), and GIN (tsvector) indexes

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46)
<!-- END:AUTOGEN diekg_10_development_conventions -->

---

<!-- BEGIN:AUTOGEN diekg_10_development_project-status -->
## Implementation Status

### Implemented

| Component | Status | Details |
|-----------|--------|---------|
| Database schema | Complete | 12 tables, 4 enums, 4 embedding tables, unified VIEW |
| Alembic migrations | Complete | Initial migration with all tables and indexes |
| FastAPI application | Complete | Lifespan, middleware, CORS, 6 endpoints |
| Provider abstraction | Complete | Protocol + 3 implementations (Anthropic, OpenAI, Ollama) |
| Search pipeline structure | Complete | RRF fusion framework with 6 retriever slots |
| SSE streaming | Complete | Token-by-token streaming via `/api/query` |
| API key auth | Complete | SHA-256 hashing, database lookup, role checking |
| Frontend pages | Complete | Dashboard, Knowledge Base, Sources, Projects, Settings, Profile |
| Component library | Complete | Sidebar, Header, StatsCard, SourcesTable, SearchBar, AnswerPanel, CitationPanel, ProjectSelector |
| Dark mode | Complete | CSS variables, class-based toggle, localStorage persistence |
| Responsive layout | Complete | Collapsible sidebar, mobile-friendly components |

### Stubbed / Planned

| Component | Priority | Details |
|-----------|----------|---------|
| Search retrievers | High | All 6 retrievers return empty results — need SQL queries against pgvector/GIN indexes |
| Reranking | High | All providers return original order — need Cohere Rerank or cross-encoder implementation |
| OIDC JWT validation | High | `_validate_oidc_token()` returns `None` — need real JWT verification |
| Source connectors | High | Only protocol defined — need Slack, GitHub, Confluence, Notion, Google Docs implementations |
| Sync scheduler | Medium | No background task runner — need APScheduler or Celery integration |
| Frontend live API | Medium | Pages use mock data — need live API integration |
| MCP server | Medium | Not started — need MCP protocol implementation for Claude Code/Cursor integration |
| CLI tool | Low | Not started — need Click/Typer CLI for terminal-based queries |
| Test suite | Medium | No tests — need pytest for backend, Jest for frontend |

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46), [package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/package.json#L1-L24)
<!-- END:AUTOGEN diekg_10_development_project-status -->

---
