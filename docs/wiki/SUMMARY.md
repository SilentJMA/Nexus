# Wiki Documentation Summary

Generated: 2026-09-01 09:52:43
Manually updated: 2026-09-04 — query-path caching layer (`app/cache.py`, `synthesis_prompt.py`), context shaping, opt-in answer cache, provider token accounting, the redesigned Profile page, and the reworked Settings page (context-shaping + answer-cache controls, editable via `/api/settings`).
Manually updated: 2026-09-04 — full UI internationalization (`src/lib/i18n.tsx` + `src/lib/locales/{en,fr,es,de,ar}.ts`): English, French, Spanish, German, Arabic; per-browser locale (`nexus-locale`), RTL for Arabic, language selector in Settings → Language and the header menu. See the Internationalization section in `08_frontend.md`.
Manually updated: 2026-09-14 — Phase 2 completion:
  - **Graph-augmented retrieval** (`app/graph/*`, migration 009). Entity/relation extraction during sync, bi-temporal supersession, `_graph_search` retriever with 1-2 hop traversal, NetworkX community detection with LLM summaries, RRF fusion integration, and A/B eval via `python -m eval.runner --compare-graph`. Feature-flagged via `graph.enabled`. See `04_search-pipeline.md` (Graph retriever) and `03_database.md` (Migration 009).
  - **Three new connectors** dispatched under `source_type=custom` via `config.provider`: `GoogleDriveConnector` (service-account JWT, folder traversal, Docs/Sheets/Slides export), `JiraConnector` (REST v3, issues + comments with ADF flattening), `LinearConnector` (GraphQL, issues + comments). See `06_connectors.md`.
Manually updated: 2026-09-16 — production-readiness map ([wayfinder #118](https://github.com/SilentJMA/DieKG/issues/118)) complete:
  - **`setup.sh --prod`** — one-click production install (`docker-compose.prod.yml` overlay + Caddy TLS + Compose v2.24 `!reset []` to un-publish ports). Adds `config.prod.example.yaml` with production-safe defaults. See `09_configuration.md`.
  - **Encrypt source credentials at rest** — Fernet vault (`app/secrets/vault.py`) with `MultiFernet` rotation. Migration 010 seals existing rows idempotently. Field-level allow-list per `(source_type, provider)`. See `03_database.md`.
  - **Web-tier hardening** — `SecurityHeadersMiddleware` (CSP, X-Frame-Options DENY, HSTS gated on `X-Forwarded-Proto`, Permissions-Policy, Referrer-Policy) + `SessionMiddleware` wired to `SESSION_SECRET`. Frontend `next.config.ts` mirrors the header set.
  - **Retry + backoff** — every httpx client (providers + connectors) uses `app/net/retry.py`'s `RetryingTransport` — retries 408/429/500-504 + transient httpx errors with exponential backoff, honours `Retry-After`.
  - **Rate limits + per-user overrides + anon IP bucket** — per-role tiers in `config.rate_limits`, per-user `rate_limit_override`/`token_budget_override` columns (migration 011), `check_rate_limit_anon(request)` for `/setup/*` and `/invitations/*`. `X-RateLimit-*` response headers.
  - **LLM cost caps + attribution** — `contextvars` accumulator captures exact provider tokens; static price table in `app/pricing.py`; durable `token_usage` table (migration 012); instance-wide daily $ ceiling; `GET /api/analytics/cost` admin endpoint.
  - **Sync durability** — two `asyncio.Semaphore`s (scheduled N=3 / manual N=2); community rebuild guarded by `pg_try_advisory_lock` + fire-and-forget.
  - **Observability** — Prometheus `/metrics` (9 `nexus_`-prefixed metrics), Grafana dashboard with 5 baked-in alerts, JSON logs via `LOG_FORMAT=json`. `docker compose --profile observability up`.
  - **Backups** — `docker/backup/` container: pg_dump + `age` encryption + rclone S3 push + GFS retention (7/4/6). `docker compose --profile backup up -d`, `make backup`, `make restore FROM=<file>`.
  - **Load-test harness** — k6 script under `backend/tests/load/` (300 VUs ramp + hold + burst). `make load-test`.
Manually updated: 2026-09-24 — first-run and local-install fixes ([PR on `fix/local-dev-setup`](https://github.com/SilentJMA/DieKG/tree/fix/local-dev-setup)):
  - **Cross-platform dev scripts** — root `package.json` + dependency-free `scripts/nexus.mjs`: `npm run setup / db:up / migrate / dev` for Windows, macOS and Linux, plus how to run with a native PostgreSQL 17 + pgvector (Redis optional). See `10_development.md`.
  - **Provider readiness** — `GET /api/providers/status`, 409 from `POST /api/sources/{id}/sync` when `embed`/`distill` can't run, `ProviderSetupBanner`, `/settings?tab=providers` deep link; provider changes now reach the sync scheduler and query orchestrator without a restart. See `05_providers.md`, `07_api.md`.
  - **Onboarding wizard** — the source step collects real connection details, links the source to the new project, and can be skipped. See `08_frontend.md`.
  - **Install fixes** — `REDIS_URL` is honoured (containers previously ran without Redis), Alembic falls back to `DATABASE_URL`, migration 009 creates `pg_trgm`, unresolved `${VAR}` keys count as unset, `OPENROUTER_API_KEY` is read, `dev.sh` stops its process trees on Windows. See `03_database.md`, `09_configuration.md`.
  - **Corrections** — embedding-table indexes (no full-text/trigram GIN index exists; FTS computes `to_tsvector` per row), provider method status (all providers implement LLM rerank; Anthropic `embed` raises), `nexus-` localStorage keys, compose defaults.
Manually updated: 2026-09-26 — **v0.2.0-beta.1** (pre-release):
  - **Ingestion policy** — `app/ingest_policy.py`: public-only `http(s)` by default, per-hop redirect checks through `GuardedTransport`, link-local always blocked, `ingestion.allowed_internal_hosts` / `ingestion.local_path_roots`. Wiki, Jira, the web pipeline, custom `paths` and test-connection go through it. See `06_connectors.md`, `09_configuration.md`.
  - **Permissions** — viewers read-only on every write endpoint (incl. uploads); project edits need project membership (`ProjectAccessDeniedError`, 403) with `can_edit` on `GET /api/projects`; provider test endpoints admin-only; re-pointing a wiki/Jira `base_url` requires re-entering the credential; wiki `api_token` joins the vault's secret fields. See `07_api.md`.
  - **Frontend** — `useCurrentUser()` hides write controls from viewers and from projects the user can't edit.
  - **Chunking** — `chunk_markdown` (heading paths, whole tables/fences). See `04_search-pipeline.md`, `06_connectors.md`.
  - **Full-text search** — migration 013 stores `content_tsv` with a GIN index per embedding table. See `03_database.md`.
  - **Chat / MCP** — turn-based history budget (`search.synthesis_max_history_chars`); MCP `search` honours `top_k`; `mcp` pinned `>=1.2,<1.13`.
  - **Docs fixes** — health endpoint is `/api/health`; MCP launch is `python -m app.mcp`; how to run the backend tests (`10_development.md`).
Repository: DieKG
Commit: `819c9f7`

## Generation Status

**Overall Status**: ✅ Complete

| Metric | Expected | Actual | Status |
|--------|----------|--------|--------|
| Pages | 10 | 10 | ✅ |
| Sections | 38 | 38 | ✅ |
| Citations | - | 200 | ✅ |
| Diagrams | 12 | 12 valid | ✅ |

## Page Details

| Page | Title | Sections | Citations | Diagrams | Status |
|------|-------|----------|-----------|----------|--------|
| 01_overview.md | Project Overview | 4/4 | 43 | 1 | ✅ |
| 02_architecture.md | System Architecture | 4/4 | 29 | 3 | ✅ |
| 03_database.md | Database Schema | 4/4 | 27 | 1 | ✅ |
| 04_search-pipeline.md | Search Pipeline | 5/5 | 9 | 2 | ✅ |
| 05_providers.md | LLM Provider System | 3/3 | 22 | 1 | ✅ |
| 06_connectors.md | Data Connectors | 3/3 | 17 | 1 | ✅ |
| 07_api.md | API Reference | 3/3 | 16 | 1 | ✅ |
| 08_frontend.md | Frontend Architecture | 4/4 | 0 | 1 | ✅ |
| 09_configuration.md | Configuration and Deployment | 4/4 | 16 | 1 | ✅ |
| 10_development.md | Development Guide | 4/4 | 21 | 0 | ✅ |

## Source Coverage

### Covered Files

- `Makefile` - cited in 01_overview.md, 09_configuration.md, 10_development.md
- `README.md` - cited in 01_overview.md
- `backend/alembic/versions/001_initial_schema.py` - cited in 02_architecture.md, 03_database.md
- `backend/app/api/auth.py` - cited in 02_architecture.md, 07_api.md
- `backend/app/api/routes.py` - cited in 02_architecture.md, 04_search-pipeline.md, 07_api.md
- `backend/app/config.py` - cited in 02_architecture.md, 09_configuration.md
- `backend/app/connectors/base.py` - cited in 02_architecture.md, 05_providers.md, 06_connectors.md
- `backend/app/main.py` - cited in 02_architecture.md
- `backend/app/models/schema.py` - cited in 02_architecture.md, 03_database.md, 06_connectors.md
- `backend/app/providers/anthropic.py` - cited in 05_providers.md
- `backend/app/providers/base.py` - cited in 02_architecture.md, 05_providers.md, 06_connectors.md
- `backend/app/providers/ollama.py` - cited in 05_providers.md
- `backend/app/providers/openai_provider.py` - cited in 05_providers.md
- `backend/app/providers/registry.py` - cited in 02_architecture.md, 05_providers.md
- `config.example.yaml` - cited in 01_overview.md, 09_configuration.md
- `docker-compose.yml` - cited in 01_overview.md, 02_architecture.md, 09_configuration.md
- `docker/postgres/init.sql` - cited in 03_database.md
- `frontend/package.json` - cited in 10_development.md
- `package.json` - cited in 10_development.md

### Uncovered Files

> Files listed in TOC but not cited in any documentation:

- `.env.example`
- `backend/app/search/pipeline.py`
- `backend/pyproject.toml`
- `backend/requirements.txt`
- `frontend/src/app/globals.css`
- `frontend/src/app/layout.tsx`
- `frontend/src/app/page.tsx`
- `frontend/src/app/profile/page.tsx`
- `frontend/src/app/projects/page.tsx`
- `frontend/src/app/query/page.tsx`
- `frontend/src/app/settings/page.tsx`
- `frontend/src/app/sources/page.tsx`
- `frontend/src/components/AnswerPanel.tsx`
- `frontend/src/components/CitationPanel.tsx`
- `frontend/src/components/Header.tsx`
- `frontend/src/components/ProjectSelector.tsx`
- `frontend/src/components/SearchBar.tsx`
- `frontend/src/components/Sidebar.tsx`
- `frontend/src/components/SourcesTable.tsx`
- `frontend/src/components/StatsCard.tsx`
- `frontend/src/lib/api.ts`

## Issues

### Errors

None

### Recommendations

- Add citations for 21 uncovered source files
- Improve citation coverage in 1 pages with fewer than 3 citations
