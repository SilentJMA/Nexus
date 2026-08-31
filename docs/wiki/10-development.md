# Development Guide

## Prerequisites

- **Python 3.12+** — Backend runtime
- **Node.js 18+** — Frontend runtime
- **Docker & Docker Compose** — For PostgreSQL (pgvector) and Redis
- **Git** — Version control

## Local Setup

```bash
# 1. Clone the repository
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge

# 2. Run the setup command (installs deps, copies config templates)
make setup

# 3. Edit your configuration
#    .env          — Database credentials, API keys
#    config.yaml   — Provider routing, search tuning

# 4. Start infrastructure services
docker compose up -d postgres redis

# 5. Run database migrations
make migrate

# 6. Start the backend (hot-reload)
make backend-dev
# Runs: uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 7. Start the frontend (hot-reload) in another terminal
make frontend-dev
# Runs: cd frontend && npm run dev (port 3000)
```

## Make Commands

| Command | Description |
|---------|-------------|
| `make up` | Start all services (Docker Compose) |
| `make down` | Stop all services |
| `make build` | Build Docker images |
| `make logs` | Tail all service logs |
| `make logs-backend` | Tail backend logs only |
| `make logs-frontend` | Tail frontend logs only |
| `make db-shell` | Open psql shell to the database |
| `make migrate` | Run Alembic migrations (`alembic upgrade head`) |
| `make migrate-new name="..."` | Create a new Alembic migration |
| `make backend-dev` | Backend with hot reload (port 8000) |
| `make frontend-dev` | Frontend with hot reload (port 3000) |
| `make setup` | First-time setup (copy configs, install deps) |
| `make clean` | Stop services, remove volumes and caches |

## Project Structure

```
cerebras-knowledge/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app, lifespan, middleware
│   │   ├── config.py            # Pydantic settings, YAML loader
│   │   ├── api/
│   │   │   ├── routes.py        # REST endpoints
│   │   │   └── auth.py          # Auth middleware (API key + OIDC)
│   │   ├── models/
│   │   │   └── schema.py        # SQLAlchemy models (12 tables)
│   │   ├── providers/
│   │   │   ├── base.py          # LLMProvider protocol
│   │   │   ├── registry.py      # ProviderRegistry (capability routing)
│   │   │   ├── anthropic.py     # Anthropic Claude provider
│   │   │   ├── openai_provider.py  # OpenAI provider
│   │   │   └── ollama.py        # Ollama local provider
│   │   ├── connectors/
│   │   │   └── base.py          # Connector protocol, RawDocument, EmbeddingRow
│   │   └── search/
│   │       └── pipeline.py      # SearchPipeline, RRF fusion, retrievers
│   ├── alembic/                 # Database migrations
│   ├── requirements.txt         # Python dependencies
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/                 # Next.js App Router pages
│   │   ├── components/          # Shared React components
│   │   └── lib/                 # Types, mock data, API functions
│   ├── package.json
│   └── Dockerfile
├── docker/
│   └── postgres/
│       └── init.sql             # pgvector + pg_trgm extension setup
├── docs/
│   ├── wiki/                    # Project wiki (you're reading it)
│   └── research/                # Architecture decision records
├── config.yaml                  # Provider and app configuration
├── config.example.yaml          # Template config
├── .env.example                 # Template environment variables
├── docker-compose.yml           # Full-stack Docker setup
├── Makefile                     # Developer commands
└── README.md                    # Project overview
```

## Coding Conventions

### Python (Backend)

- **Async everywhere** — All database queries and HTTP calls use `async/await`
- **Type hints** — All function signatures include type hints
- **Pydantic models** — For request/response validation and settings
- **SQLAlchemy 2.0** — Use `select()` style queries, not legacy `session.query()`
- **Protocol classes** — Use `@runtime_checkable` protocols for interfaces (providers, connectors)
- **httpx** — For HTTP clients (not `requests`), with `AsyncClient` and streaming
- **File naming** — `openai_provider.py` not `openai.py` (avoid stdlib conflicts)

### TypeScript (Frontend)

- **App Router** — All pages in `src/app/`, use `"use client"` directive for interactive pages
- **CSS variables** — Use `var(--token)` via Tailwind classes, not hardcoded colors
- **localStorage** — Prefix keys with `diekg-` (e.g., `diekg-sidebar-collapsed`)
- **Source status** — Always `"healthy" | "warning" | "error"`, never `"ok"` or `"syncing"`
- **Document counts** — Field is `documentCount`, never `embeddings`
- **Suspense boundaries** — Wrap `useSearchParams()` usage in `<Suspense>`
- **Mock data** — Defined in `lib/api.ts`, not duplicated in page files

### Database

- **UUID primary keys** — All tables use `gen_random_uuid()` defaults
- **TIMESTAMPTZ** — All timestamps use timezone-aware type
- **Separate embedding tables** — Per source type, unified via VIEW
- **HNSW indexes** — For vector similarity (m=16, ef_construction=64)
- **GIN indexes** — For JSONB metadata queries

## Adding Features

### New API Endpoint

1. Add request/response Pydantic models in `routes.py`
2. Add the route function with `@router.get/post/put/delete`
3. Use `Depends(get_current_user)` for auth
4. Use `request.state.db` for database access

### New Provider

See [Provider System](04-providers.md#adding-a-new-provider).

### New Connector

See [Data Connectors](05-connectors.md#building-a-custom-connector).

### New Frontend Page

1. Create `frontend/src/app/your-page/page.tsx`
2. Add `"use client"` directive at the top
3. Add navigation link in `Sidebar.tsx`
4. Use CSS variables and `.form-input` class for consistent styling
5. Follow the existing page patterns for layout structure

### New Database Table

1. Add the SQLAlchemy model in `backend/app/models/schema.py`
2. Create a migration: `make migrate-new name="add_your_table"`
3. Review the generated migration in `backend/alembic/versions/`
4. Run it: `make migrate`

## Validation

```bash
# Frontend type checking + build
cd frontend && npm run build

# Backend module validation
cd backend && python -c "from app.models.schema import *; from app.config import load_settings; print('OK')"

# Backend import check (all modules)
cd backend && python -c "
from app.main import app
from app.providers.registry import ProviderRegistry
from app.search.pipeline import SearchPipeline
from app.connectors.base import Connector, RawDocument, EmbeddingRow
print('All imports OK')
"
```

## Key Areas Needing Work

See the "Stubbed / TODO" section in the agent instructions (CLAUDE.md or AGENTS.md) for a current list. The main areas are:

1. **Search retrievers** — SQL queries against pgvector/full-text indexes
2. **Concrete connectors** — Slack, GitHub, Confluence implementations
3. **OIDC validation** — Real JWT verification
4. **Sync scheduler** — Background task runner for periodic ingestion
5. **Frontend API integration** — Replace mock data with live API calls
6. **MCP server** — Model Context Protocol server implementation
