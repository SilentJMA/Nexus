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
| Node.js | 18+ | Frontend development and the cross-platform `npm run …` scripts |
| Python | 3.12 recommended (3.11+) | Backend development |
| Docker + Docker Compose | Latest | Container stack; for local dev only Postgres + Redis (optional with a native PostgreSQL 17 + pgvector) |
| Make | Any | Optional — the `npm run …` scripts cover the same workflow on every OS |

### Container Quick Start (one command)

For a full containerised stack, `setup.sh` takes a fresh clone all the way to a
running, migrated instance. It is idempotent and non-interactive, so a human or an
agent can run it unattended. See [[Configuration and Deployment|09_configuration.md]]
and the top-level `DEPLOYMENT.md` for details.

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

./setup.sh --seed        # create config, generate secrets, build, start, migrate, seed
open http://localhost:3000
```

Database migrations run automatically each time the backend container boots
(`backend/entrypoint.sh` runs `alembic upgrade head` before uvicorn), so there is
no separate migrate step for the containerised stack.

### Quick Start (npm — Windows, macOS, Linux)

The repo root has a dependency-free Node runner (`scripts/nexus.mjs`, wired
into `package.json`). It needs no `make` and no Bash, so it is the easiest
path on Windows:

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

npm run setup     # .env + config.yaml from the templates, secrets, backend/.venv + pip install, frontend npm install
npm run db:up     # Postgres + Redis in Docker (skip when using a native Postgres)
npm run dev       # alembic upgrade head, then backend :8000 + frontend :3000
```

`npm run setup` never overwrites an existing `.env` or `config.yaml`; it only
fills in `SESSION_SECRET` / `ENCRYPTION_KEY` when they are missing, and
replaces the placeholder `POSTGRES_PASSWORD` only on a freshly created `.env`.
It bootstraps pip into venvs created by `uv`.

`npm run dev` applies migrations first and prints a targeted hint when that
fails (Postgres unreachable, wrong password / another Postgres on the port,
pgvector missing). On Ctrl+C, or when either service exits, it stops both
services' whole process trees (`taskkill /T` on Windows, process groups
elsewhere), so no orphaned uvicorn workers keep serving old code.

### Running without Docker

Only PostgreSQL 17 with the [pgvector](https://github.com/pgvector/pgvector)
extension is required. Point `DATABASE_URL` in `.env` at it and skip
`npm run db:up`. Migrations create both extensions they need (`vector` in
001, `pg_trgm` in 009), so the database user must be allowed to create
extensions. pgvector is packaged for Homebrew and apt
(`postgresql-17-pgvector`); on Windows it must be built from source.

Redis is optional. Without it the query caches are per-process and rate
limits / token budgets are not enforced. When it is available, set
`REDIS_URL` (defaults to `redis://localhost:6379/0`).

### Quick Start (make — macOS / Linux)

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

# Run database migrations (local dev only; containers migrate on boot)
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

`make migrate` loads `.env` before running Alembic, and `alembic/env.py` reads
`CK_DATABASE_URL` or, failing that, `DATABASE_URL` (the same variable the app
uses), so migrations target the database in `.env` without extra setup.

After first login the dashboard shows the **onboarding wizard** (project →
source with its connection details → first sync; every step can be skipped).
Until every LLM capability is usable, a banner links to **Settings → LLM
Providers** and syncs are refused with an explanation. See
[[LLM Provider System|05_providers.md]].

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

### npm scripts (cross-platform)

| Command | Description |
|---------|-------------|
| `npm run setup` | Create `.env` + `config.yaml`, generate secrets, create `backend/.venv`, install backend + frontend deps |
| `npm run db:up` / `npm run db:down` | Start / stop Postgres + Redis via Docker Compose |
| `npm run migrate` | `alembic upgrade head` against `DATABASE_URL` from `.env` |
| `npm run dev` | Migrate, then backend (:8000) + frontend (:3000) with prefixed logs |
| `npm run dev:backend` / `npm run dev:frontend` | Migrate, then start only one service |

### Troubleshooting local installs

| Symptom | Cause and fix |
|---------|---------------|
| Banner "LLM providers aren't set up yet" / *No API key configured for openai embed provider* | A capability still points at a hosted provider without a key. Configure every capability in Settings → LLM Providers; `GET /api/providers/status` lists what's missing |
| Vector dimension error after switching the embed model | `providers.embedding_dim` must match the model (1536 `text-embedding-3-small`, 768 `nomic-embed-text`). Change it in Settings, which resizes the columns and clears embeddings |
| *password authentication failed* for `ck_user` | Another Postgres answers on the port (on Windows `localhost` may resolve to `::1`). Set `POSTGRES_PORT` to a free port and use `127.0.0.1:<port>` in `DATABASE_URL` |
| UI says *Cannot reach the backend* while `/api/health` is OK | The request failed server-side (check the backend log for a 500) or `NEXT_PUBLIC_API_URL` doesn't match the backend origin |
| Old code still answers after a restart (Windows) | A previous backend is still listening on :8000; `npm run dev` / `./dev.sh` now stop their whole process trees |
| *cached statement plan is invalid* | The schema changed under a running backend (e.g. an embedding-dim resize); restart the backend |
| Sync or *Test connection* fails with *resolves to internal address …* | The source points at a private or loopback host; list it in `ingestion.allowed_internal_hosts` (see `09_configuration.md`) |
| FastAPI / Starlette version error after installing the optional extras | `requirements-optional.txt` installed on its own lets pip upgrade Starlette past FastAPI's pin. Install both files in one command: `pip install -r requirements.txt -r requirements-optional.txt` |

### Running the tests

The backend suite (`backend/tests/`, ~270 tests) runs against a real Postgres with
pgvector and a migrated schema. It truncates `users`, `projects` and
`data_sources` (cascading), so use a throwaway database:

```bash
docker run -d --name nexus-testdb -p 5433:5432 \
  -e POSTGRES_USER=ck_user -e POSTGRES_PASSWORD=ck_password -e POSTGRES_DB=nexus \
  pgvector/pgvector:pg17

cd backend
export TEST_DB=postgresql+asyncpg://ck_user:ck_password@localhost:5433/nexus
.venv/bin/python -m pip install "pytest>=8.0" "pytest-asyncio>=0.24"   # Windows: .venv\Scripts\python.exe
DATABASE_URL=$TEST_DB .venv/bin/python -m alembic upgrade head
TEST_DATABASE_URL=$TEST_DB .venv/bin/python -m pytest -q
```

- `TEST_DATABASE_URL` defaults to `postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus`; `DK_CONFIG_PATH` defaults to the repo's `config.yaml` (only its `embedding_dim` matters — tests read the column dimension from the schema).
- No LLM keys are needed: tests that reach the query pipeline stub the embedder.
- Every async test and fixture runs on one session-scoped event loop (`pytest_collection_modifyitems` in `conftest.py`), because asyncpg connections are bound to the loop that opened them.
- Skips: `test_mcp_server.py` without the optional `mcp` package, `tests/eval/` without `deepeval`.
- Frontend: `cd frontend && npx tsc --noEmit && npm run build`; Playwright E2E via `npx playwright test`.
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
| Database schema | Complete | 14 tables (incl. `conversations`, `conversation_messages`), 4 enums, 4 embedding tables, unified VIEW; migrations 001–013 |
| FastAPI application | Complete | Lifespan, per-request session middleware, CORS, rate limiting, hourly retention purge |
| Provider abstraction | Complete | Protocol + Anthropic, OpenAI, OpenRouter, Ollama, LM Studio; live connection test endpoint |
| Search pipeline | Complete | Source-type-aware planning, cached query embedding, concurrent retrievers, RRF fusion, age decay, diversity cap, bounded LLM rerank, context expansion |
| Chat | Complete | Persisted conversations with history-aware follow-ups, rename/delete, multi-project scope, Markdown answers with citation chips |
| SSE streaming | Complete | `conversation` / `status` / `evidence` / `token` / `done` events via `/api/query` |
| Source connectors | Complete | Slack, GitHub, Confluence/Notion/URL wiki, custom files + unified web ingestion pipeline (trafilatura / crawl4ai, frameset resolution) |
| Sync scheduler | Complete | Interval polling, on-demand sync, orphan reset on start-up, stale-sync watchdog |
| Settings | Complete | Every config section editable from the UI and persisted to `config.yaml`; per-user notification prefs |
| Users | Complete | `/api/me` profile + JSONB preferences, derived notifications with read tracking |
| API key auth | Complete | SHA-256 hashing, database lookup, role checking, admin-configurable policy |
| Frontend pages | Complete | Dashboard, Knowledge Base, Sources, Projects, Analytics, Settings, Profile — all on live data |
| MCP server | Complete | `python -m app.mcp` (stdio): search, search_slack, search_code, search_wiki, who_knows, recent_prs, ripgrep_code. Connects straight to Postgres — no API-key auth or project scoping |
| Ingestion policy | Complete | `app/ingest_policy.py`: public-only URLs by default, per-hop redirect checks, `ingestion.allowed_internal_hosts`, local paths confined to `ingestion.local_path_roots` |
| Project permissions | Complete | Members change only projects they belong to; `can_edit` per project drives the UI; viewer UI is read-only |
| Dark mode / responsive | Complete | CSS variables, class-based toggle, collapsible sidebar |

### Stubbed / Planned

| Component | Priority | Details |
|-----------|----------|---------|
| Load-test threshold sharpening | HITL | The k6 harness lives at `backend/tests/load/`. Thresholds baked in as placeholders (p95 < 8s, p99 < 15s, error < 0.5%) — the wayfinder ticket [#121](https://github.com/SilentJMA/DieKG/issues/121) waits on a real run against a prod-mode box to sharpen them into acceptance gates |
| Admin cost dashboard UI widget | Low | API surface is complete (`GET /api/analytics/cost` returns today's spend + top users + provider split + ceiling). A frontend Analytics-page widget is the last mile |
| Frontend admin-page rate-limit-override input | Low | API surface complete (PATCH `/api/users/{id}` accepts nullable `rate_limit_override` / `token_budget_override`). Small UI follow-up when operators need to change an override without curl |
| Nonce-based CSP | Medium | Current CSP uses `'unsafe-inline'` on styles (Next.js hydration) + `'unsafe-eval'` (Fast Refresh in dev). A strict nonce-based CSP is a frontend refactor |
| Bulk re-encrypt CLI | Low | `MultiFernet` rotation is supported (`ENCRYPTION_KEYS=<new>,<old>`); natural writes re-seal rows with the new key. A `python -m app.secrets.rotate` CLI for bulk re-encrypt would speed a rotation cutover |
| OpenTelemetry traces | Low | Metrics (`/metrics`) + JSON logs cover 90% of "why is this slow?" Traces would help distinguish per-request stalls from stage-aggregate slowdowns |
| WAL streaming for RPO<24h | Low | Backup baseline is nightly `pg_dump` (RPO ≈ 24h). WAL streaming to a hot standby is out of scope for the single-box target; documented as an appendix in `DEPLOYMENT.md` |
| Notification delivery | Medium | Notifications are in-app only; email/Slack delivery and the weekly report are not sent |
| CLI tool | Low | Not started — need Click/Typer CLI for terminal-based queries |
| Test suite | Low | Backend pytest suite (~270 tests, real Postgres) and frontend Playwright E2E exist; no CI workflow runs them yet |
| Project member management UI | Medium | Project roles are enforced, but there is no API or UI to add or remove project members — creators and instance admins are the only editors until one lands |

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46), [package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/package.json#L1-L24)
<!-- END:AUTOGEN diekg_10_development_project-status -->

---
