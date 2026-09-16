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

### Container Quick Start (one command)

For a full containerised stack, `setup.sh` takes a fresh clone all the way to a
running, migrated instance. It is idempotent and non-interactive, so a human or an
agent can run it unattended. See [[Configuration and Deployment|09_configuration.md]]
and the top-level `DEPLOYMENT.md` for details.

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge

./setup.sh --seed        # create config, generate secrets, build, start, migrate, seed
open http://localhost:3000
```

Database migrations run automatically each time the backend container boots
(`backend/entrypoint.sh` runs `alembic upgrade head` before uvicorn), so there is
no separate migrate step for the containerised stack.

### Quick Start (local hot-reload dev)

```bash
# Clone the repository
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge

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
| Database schema | Complete | 14 tables (incl. `conversations`, `conversation_messages`), 4 enums, 4 embedding tables, unified VIEW; migrations 001–005 |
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
| MCP server | Complete | search, search_slack, search_code, search_wiki, who_knows, recent_prs, ripgrep_code |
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
| Test suite | Medium | Playwright E2E for the frontend exists; backend needs pytest coverage |

Sources: [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46), [package.json:1-24](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/frontend/package.json#L1-L24)
<!-- END:AUTOGEN diekg_10_development_project-status -->

---
