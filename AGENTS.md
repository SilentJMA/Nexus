# Nexus — AI Agent Instructions

> This file provides context for AI coding agents (Claude Code, Cursor, GitHub Copilot, Windsurf, Cody, Aider, etc.) working on this codebase. For tool-specific config files, see `.cursorrules`, `.github/copilot-instructions.md`, and `CLAUDE.md`.

## Project Overview

Nexus is a self-hosted enterprise knowledge base with hybrid search, pluggable LLM providers, and multi-source ingestion. It unifies Slack, code repos, wikis, and custom sources into a single searchable interface with AI-powered answers.

**Repo**: `SilentJMA/DieKG` (private)
**Stack**: Python 3.12 (FastAPI) + Next.js 15 (Tailwind CSS v4) + PostgreSQL 17 (pgvector) + Redis 7

## Architecture

```
frontend/     → Next.js 15, Tailwind v4, TypeScript (port 3000)
backend/      → FastAPI, SQLAlchemy 2.0 async, Alembic (port 8000)
docker/       → Postgres init script (pgvector + pg_trgm extensions)
docs/wiki/    → Comprehensive project wiki (10 pages)
docs/research → Architecture decision records
```

### Key Design Patterns

1. **Provider Abstraction** — 4 LLM capabilities (embed, distill, rerank, synthesize) independently routed to providers (Anthropic, OpenAI, Ollama) via `ProviderRegistry`. All providers implement the `LLMProvider` protocol in `backend/app/providers/base.py`.

2. **Hybrid Search Pipeline** — 6 parallel retrievers (vector, fulltext, thread_summary, slack_fts, wiki_vector, code) fused via Reciprocal Rank Fusion (K=60), then LLM-reranked. See `backend/app/search/pipeline.py`.

3. **Per-Source Embedding Tables** — Separate tables (`slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`) with identical schemas, unified via a Postgres VIEW (`embeddings_unified`). Each has HNSW + GIN indexes.

4. **Connector Protocol** — Data sources implement `Connector` in `backend/app/connectors/base.py` with `configure()`, `fetch(watermark)`, `transform()` methods. Watermark-based incremental sync.

5. **Web Ingestion Pipeline** — Unified pipeline in `backend/app/connectors/web_pipeline.py` auto-routes URLs to the best extraction engine: trafilatura for static HTML/feeds/sitemaps, crawl4ai (headless browser) for JS-heavy pages/PDFs/deep crawls. Configurable via `CrawlConfig` dataclass.

6. **Metronic Design System** — Frontend uses CSS custom properties mapped to Tailwind tokens via `@theme inline`. Dark mode via `.dark` class on `<html>`. Sidebar collapses from 280px → 80px with hover-expand.

7. **Client-side i18n** — The entire UI is localized into 5 languages (English, French, Spanish, German, Arabic) via a lightweight React context (`frontend/src/lib/i18n.tsx`), not `next-intl` routing. `useI18n()` gives `t(key, vars?)` + `locale`/`dir`; dictionaries live one-file-per-locale under `frontend/src/lib/locales/`. Locale persists to `localStorage` (`nexus-locale`) and is mirrored onto `<html lang>`/`<html dir>`; Arabic drives full RTL through CSS logical properties.

## Commands

```bash
make quickstart      # One command: build, start, migrate, wait for health (runs ./setup.sh)
make seed            # Load showcase demo data into the running stack
make up              # Start all services (Docker Compose)
make down            # Stop all services
make backend-dev     # Backend with hot reload (uvicorn, port 8000)
make frontend-dev    # Frontend with hot reload (next dev, port 3000)
make migrate         # Run Alembic migrations (local dev; containers migrate on boot)
make migrate-new name="..."  # Create new migration
make db-shell        # Open psql shell
make logs            # Tail all service logs
make setup           # Local (non-Docker) dev setup (install deps, copy configs)
make clean           # Stop services + remove volumes
```

### Zero-to-running (non-interactive)

```bash
cd cerebras-knowledge
./setup.sh --seed                         # idempotent: creates .env + config.yaml,
                                          # generates SESSION_SECRET + ENCRYPTION_KEY,
                                          # builds, starts, migrates on boot, seeds demo data
curl -fsS http://localhost:8000/health    # -> {"status":"ok"}
```

**Deployment guardrails:**

- **Never commit `.env` or `config.yaml`** (both git-ignored). Provider keys and
  Slack tokens live only in `.env` or the DB via the UI, never in tracked files.
- `setup.sh` is safe to re-run; it never overwrites existing secrets or config.
- Migrations run automatically on backend boot via `backend/entrypoint.sh` — no
  manual `make migrate` in Docker.
- Full production guide: [DEPLOYMENT.md](DEPLOYMENT.md).

### Automated Agent Setup

AI agents can bootstrap and configure Nexus end-to-end without human intervention.
The entire setup is non-interactive by design.

**Full automated setup script:**

```bash
#!/usr/bin/env bash
set -euo pipefail

# 1. Bootstrap the stack (idempotent, non-interactive)
cd cerebras-knowledge
./setup.sh --seed

# 2. Wait for backend health
echo "Waiting for backend..."
until curl -fsS http://localhost:8000/health >/dev/null 2>&1; do sleep 2; done
echo "Backend healthy."

# 3. Configure LLM providers (edit config.yaml programmatically)
# Example: set OpenAI for embeddings and Anthropic for synthesis
# The agent should edit config.yaml with the user's API keys, then:
docker compose restart backend

# 4. Wait for restart
sleep 5
until curl -fsS http://localhost:8000/health >/dev/null 2>&1; do sleep 2; done

# 5. Verify
curl -s http://localhost:8000/health
curl -s http://localhost:3000 -o /dev/null -w "Frontend: HTTP %{http_code}\n"
echo "Nexus is ready at http://localhost:3000"
```

**API-driven source management (after setup):**

```bash
# Create a source via API
curl -X POST http://localhost:8000/api/sources \
  -H "DK-API-Key: dk_..." \
  -H "Content-Type: application/json" \
  -d '{"name": "My Docs", "type": "custom", "config": {"urls": ["https://docs.example.com"]}}'

# Trigger sync
curl -X POST http://localhost:8000/api/sources/{id}/sync \
  -H "DK-API-Key: dk_..."

# Query the knowledge base
curl -N -X POST http://localhost:8000/api/query \
  -H "DK-API-Key: dk_..." \
  -H "Content-Type: application/json" \
  -d '{"query": "How does authentication work?", "project_ids": []}'
```

**Key facts for agents:**
- `setup.sh` auto-generates secrets — never create them manually
- Never commit `.env` or `config.yaml` — they are gitignored
- Provider API keys go in `.env`, routing config in `config.yaml`
- The backend runs 4 uvicorn workers by default (`UVICORN_WORKERS` env var)
- Database pool: 40 connections + 60 overflow per worker, with `pool_pre_ping`
- All dependencies (crawl4ai, trafilatura, etc.) are pre-packaged in Docker images
- Migrations run automatically on boot — never run `make migrate` in Docker
- Admin account is auto-bootstrapped on first boot

## Frontend Structure

### Pages (all in `frontend/src/app/`)

| Route | File | Description |
|-------|------|-------------|
| `/` | `page.tsx` | Dashboard — stats cards, recent queries, source health |
| `/query` | `query/page.tsx` | Knowledge Base — search bar, SSE streaming answers, citations |
| `/sources` | `sources/page.tsx` | Data sources — project-grouped table with bulk sync/delete, inline error expansion, status badges |
| `/sources/add` | `sources/add/page.tsx` | Full add-source page — sectioned cards (basic info, type selection, connector config, sync schedule), breadcrumb nav |
| `/projects` | `projects/page.tsx` | Project list view with member/source counts and bulk actions |
| `/settings` | `settings/page.tsx` | 6-tab settings (General, LLM Providers, Search, Auth, Notifications, Language) |
| `/profile` | `profile/page.tsx` | 3-tab profile (Info, API Keys, Activity). Supports `?tab=api-keys` deep link |
| `/admin` | `admin/page.tsx` | Members & roles — user CRUD + email invitations (invite/resend/revoke, pending panel) |
| `/invite/[token]` | `invite/[token]/page.tsx` | PUBLIC accept page — redeems an invite token and provisions the account |

### Components (all in `frontend/src/components/`)

| Component | Purpose |
|-----------|---------|
| `Sidebar.tsx` | Collapsible nav sidebar (280px → 80px) with hover-expand, dark mode toggle |
| `Header.tsx` | Fixed header — search, ProjectSelector, notifications, user dropdown |
| `StatsCard.tsx` | Dashboard metric card with icon, value, change indicator |
| `SourcesTable.tsx` | Data table for sources — project grouping, bulk sync/delete, inline error expansion, type badges, status dots |
| `SearchBar.tsx` | Query input for the Knowledge Base page |
| `AnswerPanel.tsx` | Streaming answer display with token-by-token rendering |
| `CitationPanel.tsx` | Evidence panel showing source citations |
| `ProjectSelector.tsx` | Dropdown to switch active project context |
| `UpdateBanner.tsx` | Dismissible admin banner for new version notifications (polls GitHub Releases API) |

### Type System (`frontend/src/lib/api.ts`)

- `Source` — `status: "healthy" | "warning" | "error"`, `documentCount` (NOT "ok"/"syncing", NOT "embeddings")
- `Project` — `memberCount`, `sourceCount`
- Mock data: `MOCK_SOURCES`, `MOCK_PROJECTS`, `MOCK_RECENT_QUERIES`, `MOCK_STATS`
- `VersionInfo` — `currentVersion`, `latestVersion`, `updateAvailable`, `releaseName`, `releaseUrl`
- API functions: `fetchProjects()`, `queryKnowledgeBase()` (SSE stream), `checkVersion()`

### Internationalization (`frontend/src/lib/i18n.tsx` + `frontend/src/lib/locales/`)

- `useI18n()` → `{ t, locale, setLocale, dir }`. `t(key, vars?)` resolves active-locale → English → key (English fallback), with `{name}` interpolation.
- Dictionaries: `locales/{en,fr,es,de,ar}.ts`, ~615 keys each; `en.ts` is the source of truth. Every user-facing string in every page/component goes through `t()`.
- Set language in Settings → Language (available to all users, outside the admin-gated fieldset) or the header user menu; saved to `localStorage` (`nexus-locale`).

### Styling Conventions

- CSS variables defined in `globals.css` (`:root` for light, `.dark` for dark)
- Tailwind tokens mapped via `@theme inline` block
- Custom font sizes: `text-2sm` (0.8125rem), `text-2xs` (0.6875rem)
- Form inputs use `.form-input` class (defined in `globals.css`)
- Sidebar variables: `--sidebar-bg`, `--sidebar-foreground`, `--sidebar-active`, `--sidebar-hover-bg`, `--sidebar-border`
- localStorage keys prefixed with `nexus-` (e.g., `nexus-sidebar-collapsed`, `nexus-dark-mode`, `nexus-locale`)
- Use CSS **logical properties** (`ps-`/`pe-`, `ms-`/`me-`, `start-`/`end-`, `border-s`/`border-e`), never physical `left`/`right` — this is what makes Arabic RTL work without per-component code

## Backend Structure

### Repository Layer (`backend/app/repositories/`)

Data access lives in **repository modules**, one per aggregate — a deep module
hiding the SQL and the domain invariants behind a small interface. Handlers are
thin adapters (parse → one repository call → shape response), which makes the
invariants unit-testable without HTTP (`backend/tests/test_*_repository.py`).

- `UsersRepository` (`users.py`) — last-admin protection, self-delete guard, unique email, API-key stats.
- `SourcesRepository` (`sources.py`) — document-count fan-out across the 4 embedding tables, project associations, delete cascade.
- `ProjectsRepository` (`projects.py`) — member/source counts, creator-becomes-member, delete cascade, source links.
- `InvitationsRepository` (`invitations.py`) — invite lifecycle (TTL + domain allow-list + dedupe + refresh, resend, revoke, accept); takes an `InvitePolicy`; `invitation_is_valid()` is the shared validity rule.
- `ConversationsRepository` (`conversations.py`) — user-scoped ownership (a conversation owned by someone else reads as absent), message counts, delete cascade.

**Rules when adding/using them:**
- Methods **`flush` but never `commit`** — the handler owns the transaction and commits once after the call(s).
- Raise a **`DomainError`** subclass from `repositories/errors.py` for invariant violations; a single `@app.exception_handler(DomainError)` in `main.py` maps it to HTTP. Never raise `HTTPException` inside a repository.
- Return ORM objects / small dataclasses; map to Pydantic response models in the API layer.
- Keep `_record_audit(...)` and cache bumps in the handler, not the repository.

### API Routes (`backend/app/api/routes.py`)

| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/api/health` | GET | No | Health check |
| `/api/query` | POST | Yes | SSE streaming search + synthesis. Body: `query`, `project_ids[]` (empty = all), `conversation_id?` |
| `/api/conversations` | GET | Yes | List the user's chat conversations |
| `/api/conversations/{id}` | GET / PATCH / DELETE | Yes | Fetch, rename (`{title}`), or delete a conversation |
| `/api/me` | GET / PUT | Yes | Current user profile + JSONB `preferences` |
| `/api/notifications` | GET | Yes | Derived notifications; `POST /api/notifications/read` marks all read |
| `/api/settings` | GET / PUT | Yes | Instance config (app/server/providers/search/auth → config.yaml, admin only) + per-user notification prefs |
| `/api/settings/test-provider` | POST | Yes | Live connectivity check for a provider/model/capability |
| `/api/sources` | GET | Yes | List all data sources |
| `/api/sources` | POST | Yes | Create a new data source |
| `/api/projects` | GET | Yes | List all projects |
| `/api/projects` | POST | Yes | Create a new project |
| `/api/users` | GET / POST | Admin | List users; create a member (`{email, name, role}`) |
| `/api/users/{id}` | PUT / DELETE | Admin | Edit role/name (last-admin guarded); delete user |
| `/api/invitations` | GET / POST | Admin | List invites; create `{invites:[{email,name?,role?}]}` (domain allow-list + expiry) |
| `/api/invitations/{id}/resend` | POST | Admin | Re-issue link and reset expiry |
| `/api/invitations/{id}` | DELETE | Admin | Revoke (status → revoked) |
| `/api/invitations/lookup/{token}` | GET | No | PUBLIC — invite details for the accept page |
| `/api/invitations/accept` | POST | No | PUBLIC — `{token, name?}` provisions the user |
| `/api/version` | GET | Admin | Version check — polls GitHub Releases API (1h cache), returns current/latest version and update availability |

### Auth (`backend/app/api/auth.py`)

- Dual auth: `DK-API-Key` header (SHA-256 hashed) or `Authorization: Bearer` (OIDC JWT)
- `get_current_user()` dependency resolves authenticated user
- `require_role(*roles)` dependency for role-based authorization
- OIDC validation is stubbed — needs real JWT verification

### Database Models (`backend/app/models/schema.py`)

15 tables: `users`, `projects`, `project_sources`, `project_members`, `data_sources`, `api_keys`, `invitations`, `conversations`, `conversation_messages`, `audit_log`, `term_stats`, `slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`

Enums: `SourceType` (slack/code/wiki/custom), `UserRole` (admin/member/viewer), `SyncStatus` (idle/running/error), `ProjectMemberRole` (admin/member/viewer)

### Configuration (`backend/app/config.py`)

- Loads from `config.yaml` with `${VAR:-default}` environment variable substitution
- Pydantic models: `Settings` → `ProvidersConfig`, `AuthConfig`, `DatabaseConfig` (pool_size=40, max_overflow=60, pool_pre_ping=True), `ServerConfig`, `SearchConfig` (incl. `AnswerCacheConfig`: enabled=True, similarity_threshold=0.95)
- `DK_CONFIG_PATH` env var controls config file location (default: `../config.yaml`)

### Provider System (`backend/app/providers/`)

| File | Provider | Embed | Complete | Rerank |
|------|----------|-------|----------|--------|
| `anthropic.py` | Anthropic Claude | NotImplementedError | Streaming Messages API | LLM rerank |
| `openai_provider.py` | OpenAI | Embeddings API | Streaming Chat Completions | LLM rerank |
| `ollama.py` | Ollama (local) | `/api/embeddings` | Streaming `/api/chat` | LLM rerank |

All use `httpx.AsyncClient` with streaming and connection pooling (`max_connections=200`, `max_keepalive_connections=50`). Reranking uses LLM-based scoring via `app/providers/rerank.py`.

## What's Implemented vs Stubbed

### Implemented
- Full database schema with migrations (15 tables, HNSW + GIN indexes, content-hash dedup)
- FastAPI app with lifespan, middleware, CORS
- Provider abstraction with 3 providers (Anthropic, OpenAI, Ollama), connection-pooled httpx clients
- Search pipeline with RRF fusion, IDF-boosted fulltext, age decay, context expansion
- SSE streaming query endpoint with client disconnect detection
- API key auth (SHA-256 hash + lookup)
- Complete frontend with 10 pages + 9 components
- Dark mode, collapsible sidebar, responsive layout, i18n (5 languages incl. RTL Arabic)

### Also Implemented
- Persisted chat (`conversations`, `conversation_messages`), history-aware follow-ups, rename/delete, multi-project search
- Search: source-type-aware planning, cached query embedding, concurrent retrievers, bounded LLM rerank (`rerank_enabled` / `rerank_timeout_s`)
- Settings UI persisting `app`/`server`/`providers`/`search`/`auth` to `config.yaml` with hot reload; `POST /api/settings/test-provider`
- Users: `/api/me` + JSONB `preferences`; derived notifications with read tracking; analytics from `audit_log` `query` rows
- `SyncScheduler`: interval polling, on-demand sync, orphan reset on start-up, stale-sync watchdog, content-hash dedup (skip unchanged, update changed, clean stale)
- Hourly retention purge of audit/query logs; MCP server with 7 tools
- Production scaling: multi-worker uvicorn (4 default), DB pool (40+60), httpx limits (200/50), Redis pool (50), SSE disconnect detection
- Update notifications: admin banner polling GitHub Releases API (1h cache)
- Full add-source page (`/sources/add`) with sectioned card layout, connector-specific config
- Sources table with project grouping, bulk sync/delete, inline error expansion
- Semantic answer cache enabled by default (threshold 0.95, auto-invalidated on sync)

### Stubbed / TODO
- OIDC JWT validation (`_validate_oidc_token` returns None — issuer/audience/JWKS are configurable but not verified)
- Notification delivery outside the app (email/Slack, weekly report)
- No CLI implementation; backend test suite

## Important Conventions

- **Never use `status: "ok"` for sources** — the type is `"healthy" | "warning" | "error"`
- **Never use `embeddings` field** — it's `documentCount`
- **Config file is `config.yaml`**, not `.env` for provider settings
- **Data access goes through a repository** (`backend/app/repositories/`), not raw SQL in the handler; repositories **flush, never commit** (the handler commits once); invariant violations raise a **`DomainError`**, never `HTTPException` inside a repository
- **All embedding tables have identical schemas** — use the factory function pattern
- **Frontend mock data lives in `@/lib/api`** — don't duplicate it in page files
- **Provider model files are named differently**: `openai_provider.py` (not `openai.py`, avoids stdlib conflict)
- **Async everywhere** — All backend database queries and HTTP calls use `async/await`
- **SQLAlchemy 2.0 style** — Use `select()` queries, not legacy `session.query()`
- **Suspense boundaries** — Wrap `useSearchParams()` usage in `<Suspense>` for Next.js
- **i18n** — Route every user-facing string through `t()` and add the key to all five `locales/*.ts` files (`en.ts` is source of truth). Don't call `t()` inside a `useCallback([])` and stash the result in state — it captures a stale-locale `t`; translate at render time or add `t` to deps

### Connectors (`backend/app/connectors/`)

| File | Connector | Description |
|------|-----------|-------------|
| `custom.py` | `CustomConnector` | URLs (via web pipeline) + local files/directories |
| `github.py` | `GitHubConnector` | GitHub repos via REST API |
| `wiki.py` | `WikiConnector` | Confluence, Notion, or URL-based wiki crawl |
| `slack.py` | `SlackConnector` | Slack workspace via Socket Mode |
| `web_pipeline.py` | (shared) | Unified ingestion: auto-routes to trafilatura or crawl4ai |

### Web Ingestion Pipeline (`backend/app/connectors/web_pipeline.py`)

Auto-routes URLs to the best extraction engine:

| Content Type | Engine | Detection |
|---|---|---|
| Static HTML | trafilatura | Default (higher extraction quality) |
| JS-rendered SPA | crawl4ai | `force_browser: true` or trafilatura fallback |
| PDF | crawl4ai | `.pdf` extension or `application/pdf` content-type |
| RSS/ATOM feed | trafilatura | `.rss`/`.atom`/`.xml` extension or feed XML |
| Sitemap | trafilatura | `sitemap` in path or sitemap XML |
| Deep crawl | crawl4ai | `deep_crawl: true` in config (BFS/DFS) |

Key exports: `CrawlConfig` (dataclass), `ingest_url()` (async iterator), `detect_strategy()`.

## Documentation

Detailed documentation is available in `docs/wiki/`:

1. [Architecture Overview](docs/wiki/01-architecture.md) — System design, data flow, technology choices
2. [Database Schema](docs/wiki/02-database.md) — Tables, indexes, embedding strategy, unified view
3. [Search Pipeline](docs/wiki/03-search-pipeline.md) — Hybrid retrieval, RRF fusion, reranking, age decay
4. [LLM Provider System](docs/wiki/04-providers.md) — Provider abstraction, capability routing
5. [Data Connectors](docs/wiki/05-connectors.md) — Connector protocol, watermark-based sync
6. [API Reference](docs/wiki/06-api.md) — REST endpoints, authentication, request/response formats
7. [Frontend Architecture](docs/wiki/07-frontend.md) — Pages, components, design system
8. [Configuration Guide](docs/wiki/08-configuration.md) — config.yaml, .env, environment variables
9. [Deployment Guide](docs/wiki/09-deployment.md) — Docker Compose, production hardening
10. [Development Guide](docs/wiki/10-development.md) — Local setup, workflow, conventions
