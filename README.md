# Nexus

**Nexus** — A self-hosted enterprise knowledge base that unifies Slack conversations, code repositories, wikis, and custom sources into a single searchable interface with AI-powered answers.

Nexus implements hybrid search with Reciprocal Rank Fusion across up to seven parallel retrieval strategies (vector, full-text, code, Slack full-text, Slack thread summary, wiki vector, and an optional entity/relation graph retriever), pluggable LLM providers, and real-time source ingestion from Slack, code repos, wikis, Google Drive, Jira, and Linear.

## What's New in 0.2.0-beta.1

A pre-release: try it on a staging copy first. Upgrade notes are in
[Upgrading to 0.2.0-beta.1](#upgrading-to-020-beta1).

- **Sources can only reach the public internet by default.** Internal hosts (an intranet Confluence, a self-hosted Jira) must be listed in `ingestion.allowed_internal_hosts`; cloud-metadata addresses are always refused; redirects are re-checked hop by hop. Local-file ingestion for custom sources is off unless `ingestion.local_path_roots` names folders — see [Ingestion Safety](#ingestion-safety-configyaml)
- **Project edits need project membership.** Members can change only projects they belong to (creators are enrolled automatically); instance admins can change any project. The UI hides add / edit / delete / sync controls from viewers and from projects the user can't change
- **Credential hardening.** Confluence and Notion `api_token` values are now encrypted and masked like every other source secret; re-pointing a wiki or Jira source at a new server requires re-entering its credential; provider test endpoints are admin-only
- **Structure-aware markdown chunking.** Wiki, Drive, Linear, GitHub docs, custom URLs and uploads are chunked along headings, with the heading path (`Guide > Install > Linux`) at the top of every chunk; tables and code blocks stay whole
- **Faster full-text search.** Migration 013 stores a GIN-indexed `tsvector` per embedding table instead of tokenising every row per query
- **Chat follow-ups keep whole turns** within `search.synthesis_max_history_chars`, and the MCP server's `search` tool honours `top_k`

## Key Features

- **Hybrid Search** — Combines vector similarity (pgvector HNSW), Postgres full-text search (stored `tsvector` column, GIN-indexed per embedding table), IDF scoring, and configurable age decay into a single ranked result set via RRF fusion (K=60)
- **Pluggable LLM Providers** — Four capabilities (embed, distill, rerank, synthesize) independently routable to Anthropic, OpenAI, OpenRouter, or local models (Ollama, LM Studio, any OpenAI-compatible server such as vLLM) through YAML configuration or Settings → LLM Providers. A readiness check (`GET /api/providers/status`) drives an in-app banner until every capability is usable, and syncs are refused with an actionable message instead of failing mid-way
- **Multi-Source Ingestion** — Built-in connectors for Slack (Socket Mode), GitHub, Confluence, Notion, Google Drive (service-account auth, folder traversal with Docs/Sheets/Slides export), Jira Cloud (REST v3, issues + comments), Linear (GraphQL, issues + comments), and arbitrary URLs, plus a unified web ingestion pipeline that auto-routes to the best extraction engine (trafilatura for static HTML/feeds/sitemaps, crawl4ai for JS-heavy pages/PDFs/deep crawls)
- **Graph-Augmented Retrieval** — Optional post-graph-rag pipeline: LLM extracts entities and relations from every synced chunk into Postgres tables, with bi-temporal relations (`valid_from` / `valid_to` / `superseded_by`) so newer facts supersede older ones without deleting history. A `_graph_search` retriever seeds top-K entities by name-embedding similarity, expands 1-2 hops through live relations, and joins evidence back through `embeddings_unified`. Community detection (NetworkX greedy modularity) with LLM summaries seeds broad questions. Feature-flagged via `graph.enabled`; A/B measurable with `python -m eval.runner --compare-graph`
- **Conversational Chat** — Persisted conversation history with history-aware follow-ups, rename/delete, Markdown answers with clickable numbered citations, and search across one, several, or all projects at once
- **Fast Retrieval** — Source-type-aware retriever planning (no LLM planning call), concurrent retrievers, and a bounded LLM rerank that falls back to fusion order — search phase typically < 1 s
- **Caching & Cost Control** — A shared Redis + in-process cache layer for the paid query path: query embeddings and LLM rerank scores are cached across requests, the synthesis prompt is structured as a cacheable prefix for provider prompt caching (Anthropic `cache_control`, OpenAI/OpenRouter automatic), and an opt-in per-project semantic answer cache (similarity threshold 0.95) returns a stored answer for near-identical questions — automatically invalidated when a source finishes a sync. Per-query token usage and cache hit-rates are logged and exposed on `/api/analytics`
- **Document Deduplication** — Content-hash-based deduplication prevents duplicate embeddings during sync. Each document is SHA-256 hashed; unchanged documents are skipped, updated documents are replaced in-place, and stale documents (removed from the source) are automatically cleaned up
- **Production Scaling** — Multi-worker uvicorn (4 by default), DB pool (40+60 with `pool_pre_ping`), per-provider httpx limits (200/50), Redis pool, and SSE disconnect detection. Every LLM + connector httpx client is wired through a **`RetryingTransport`** that retries transient 429 / 408 / 5xx / connection errors up to 3 times with exponential backoff and honours `Retry-After`. **Bounded sync concurrency**: separate `asyncio.Semaphore`s for scheduled polls (N=3) and user-triggered "Sync now" (N=2) so a sync wave can't starve the query path
- **`setup.sh --prod` (one-click production)** — `./setup.sh --prod --hostname kb.example.com` writes a production `config.yaml`, applies a compose overlay that un-publishes the postgres/redis/backend/frontend ports and fronts everything with **Caddy on 80/443** (auto-Let's-Encrypt), refuses to boot without a hostname + at least one cloud LLM key, and prints a "before-going-live" checklist. Opt-in profiles for `backup` (pg_dump + age + rclone with GFS retention) and `observability` (Prometheus + Grafana with 5 baked-in alert rules)
- **Cost & Rate Control** — Per-role rate-limit tiers (admin/member/viewer) with per-user overrides on the `users` row; sliding-window Redis counters emit `X-RateLimit-Limit/Remaining/Reset` on every response. Per-user daily **token budgets** and an **instance-wide daily $ ceiling** (`cost_caps.daily_usd_ceiling`) with a warn header at 80% and a hard 429 at 100%. LLM cost attribution via a `contextvars` accumulator that captures exact provider token totals per request; a static price table in `app/pricing.py` converts them to USD (Ollama free). Every LLM call lands in a durable `token_usage` table. Admin dashboard endpoint `GET /api/analytics/cost` surfaces today's spend, top users, and provider split
- **Secret Vault** — Source credentials (Slack/Jira/GDrive/Linear/GitHub/Wiki tokens and JSON blobs) are Fernet-encrypted at rest in the `data_sources.config` JSONB via `app/secrets/vault.py`. `MultiFernet` rotation via `ENCRYPTION_KEYS`. UI receives `"***"` for every configured secret — never plaintext or ciphertext. Migration 010 seals existing rows idempotently
- **Web-tier Hardening** — `SecurityHeadersMiddleware` stamps CSP, X-Frame-Options DENY, Permissions-Policy, Referrer-Policy on every response; HSTS gated on `X-Forwarded-Proto: https` so `./dev.sh` over plain HTTP doesn't lock browsers into HTTPS. `SessionMiddleware` wired to `SESSION_SECRET` for OIDC callback state. Frontend `next.config.ts` mirrors the header set for the Next.js bundle
- **Update Notifications** — Admins see a dismissible banner when a new version is available on GitHub, with a link to the release page. Polls the GitHub Releases API with a 1-hour cache
- **Self-service Settings** — Every config section (instance, providers, search, auth, server) editable in the UI and hot-reloaded (the sync scheduler and query path pick up provider changes without a restart), with live provider connection tests and an equivalent-YAML preview. The Search tab tunes the full pipeline including context shaping and the answer cache (threshold, TTL, per-project opt-in)
- **Operations Built In** — Derived notifications (sync failures, stale sources) with per-user preferences, analytics from the query log, retention purge, and a watchdog that resets syncs stuck in `running`
- **Multilingual UI (i18n)** — The entire web interface ships in **English, French, Spanish, German, and Arabic**, chosen per user in Settings → Language (or the header switcher) and persisted in the browser. Arabic switches the whole app to right-to-left. A lightweight client-side dictionary with English fallback means untranslated strings degrade gracefully rather than break
- **Three Interfaces** — Web UI, REST API, and an MCP server for integration with Claude Code, Cursor, or any MCP-compatible client
- **Project Scoping** — Organize sources into projects with role-based access (admin/member/viewer) and per-project API keys. Viewers are read-only; members change only the projects they belong to
- **Ingestion Guardrails** — Every URL a source fetches is checked against an allow-list policy (public `http(s)` only by default, redirects re-checked, cloud metadata always blocked), and local-file ingestion is confined to configured folders
- **Structure-Aware Chunking** — Markdown is split along its headings with the heading path prefixed to each chunk; tables and code fences stay intact, oversized tables split by rows with the header repeated
- **User & Invitation Management** — Admin **Members & roles** page with full user CRUD (last-admin protection) plus an email invitation flow — multi-recipient invites with per-role assignment, copy/resend/revoke on pending invites, a configurable link-expiry window and email-domain allow-list, and a public accept page (`/invite/<token>`) that provisions the account
- **Guided First Run** — The onboarding wizard creates a project, connects a first source with its real connection details (repos + token, Slack token + channels, or URLs) and links it to the project; every step can be skipped, and the sync step warns when LLM providers aren't configured yet
- **SSE Streaming** — Real-time query pipeline streams search results and synthesized answers token by token

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────────────────────┐
│   Next.js    │────▶│   FastAPI    │────▶│  Postgres + pgvector (pg17)  │
│   Frontend   │     │   Backend    │     │  + full-text search (FTS)    │
└─────────────┘     └──────┬──────┘     └──────────────────────────────┘
                           │
                    ┌──────┴──────┐
                    │    Redis     │
                    │   (cache)    │
                    └─────────────┘
```

| Layer | Stack |
|-------|-------|
| Frontend | Next.js 15, Tailwind CSS v4, Inter font, TypeScript, i18n (5 languages incl. RTL Arabic) |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic |
| Database | PostgreSQL 17 + pgvector (HNSW indexes) |
| Cache | Redis 7 (50 max connections) — rate limiting + query-path cache (embeddings, rerank scores, semantic answers), with a bounded in-process fallback |
| Search | 6 retriever strategies → RRF fusion → LLM reranking |
| Auth | OIDC (Google, Okta, Azure AD) + API key authentication (SHA-256 hashed) |

## Getting Started

### Prerequisites

- Docker and Docker Compose (for the container stack; for local development only Postgres needs it, and a native PostgreSQL 17 + pgvector works too)
- Node.js 18+ (frontend, and the cross-platform `npm run …` dev scripts)
- Python 3.12 recommended (3.11+) for backend development
- An LLM: a hosted provider key (Anthropic, OpenAI or OpenRouter) **or** a local server (Ollama, LM Studio) — no key needed for local models

### Quick Start

One command from a fresh clone to a running stack — no seed data required:

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

./setup.sh               # build, start, migrate, bootstrap admin
```

Open `http://localhost:3000` — you'll be redirected to the **setup page**. Click **Create Admin Account** to generate your admin user and API key. The key is displayed on screen — **copy and save it somewhere safe**, it will not be shown again.

`setup.sh` creates `.env` and `config.yaml` from the templates, auto-generates
`SESSION_SECRET` and `ENCRYPTION_KEY`, builds the images, starts everything, and
waits for the backend to report healthy. Database migrations and admin bootstrap
run automatically whenever the backend container boots (both are idempotent).
Re-running `setup.sh` never overwrites your secrets or config.

**Next:** add your LLM provider key(s) to `.env` (`ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, or `OPENROUTER_API_KEY`), configure provider routing in
`config.yaml` (each capability — embed, distill, rerank, synthesize — must be
explicitly set; there are no hardcoded defaults), and `docker compose restart backend`.
You can also configure providers from **Settings → LLM Providers** in the UI.

To load demo data: `./setup.sh --seed` or `make seed`.

### Local (Apple Silicon, no cloud keys)

Running Nexus fully on-device — great for a work laptop, an M-series MacBook, or anywhere you'd rather not send prompts to a hosted API:

```bash
brew install --cask ollama   # if you don't have it yet
open -a Ollama               # start the daemon (menu-bar icon)

./setup.sh --local           # or: make local
./dev.sh                     # start backend + frontend natively
```

`setup.sh --local` does the Apple-Silicon-friendly variant of the container quickstart:

- Starts **only** Postgres + Redis in Docker (containers are great for stateful infra, wasteful for a dev loop). Backend and frontend run natively on the host — hot-reload works and there's no container memory overhead.
- Copies `config.local.example.yaml` → `config.yaml`. All four LLM capabilities point at local Ollama with sensible defaults for 36 GB of RAM:
  - `nomic-embed-text` for embeddings (768-dim; the config sets `embedding_dim: 768` so pgvector matches)
  - `llama3.2:3b` for distill + rerank (small, low-latency)
  - `qwen2.5:7b-instruct` for synthesis (the biggest lever on answer quality — swap for a larger model if you have headroom)
- Detects Ollama and offers to pull those three models the first time.
- Creates `backend/.venv`, installs Python deps, installs frontend `node_modules`, and runs Alembic migrations against the local Postgres.
- Prints the next steps — nothing else to configure before the first query.

After `./dev.sh` prints the backend/frontend URLs, open `http://localhost:3000`, click **Create Admin Account**, save the API key, and start adding sources. No cloud API keys required.

**Tuning for M3 Max / 36 GB.** The defaults are conservative. If you have headroom:

- Switch `providers.synthesize.model` to `qwen2.5:14b-instruct` or `llama3.1:8b-instruct-q6_K` for better answers (still runs at reasonable latency on M3 Max).
- Turn on graph-augmented retrieval — `graph.enabled: true` in `config.yaml`. It runs the LLM extractor over every synced chunk, which is heavy locally, but the answer quality lift is measurable via `python -m eval.runner --compare-graph`.
- The default `database.pool_size: 5` and single uvicorn worker are right-sized for one user; leave them alone unless you're stress-testing.

### Production (single self-hosted box, TLS, cost caps on)

Once you have a VPS with DNS pointing at it:

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG

# Set at least one cloud LLM provider key in .env before running:
echo "ANTHROPIC_API_KEY=..." >> .env
# (or OPENAI_API_KEY / OPENROUTER_API_KEY)

./setup.sh --prod --hostname kb.example.com
# or: make prod HOSTNAME=kb.example.com
```

The `--prod` mode:

- Copies `config.prod.example.yaml` → `config.yaml` — production-safe defaults for cost caps (`daily_usd_ceiling: 100.0`), rate-limit tiers (admin/member/viewer), sync concurrency, JSON logs.
- Applies `docker-compose.prod.yml` overlay: **un-publishes** postgres, redis, backend and frontend ports (only reachable inside the compose network), fronts everything with **Caddy on 80/443** with auto-Let's-Encrypt.
- Refuses to boot without `--hostname` and at least one cloud provider key.
- Prints a "before-going-live" checklist: cost ceiling, OIDC issuer, `docker compose --profile backup up -d`, `docker compose --profile observability up -d`, `ENCRYPTION_KEY` rotation off the auto-generated value.

**Optional profiles** (run alongside the prod stack):

```bash
docker compose --profile backup up -d          # nightly pg_dump with GFS retention
docker compose --profile observability up -d   # Prometheus + Grafana on :3001
```

**Recommended reference hardware**: ~8 vCPU / 32 GB RAM / NVMe (mid-range VPS on Hetzner, DigitalOcean, Vultr). The production knobs are tuned against this profile serving ~300 concurrent users at 10–15 QPS with 50 QPS bursts — the load-test harness under `backend/tests/load/` validates the numbers.

### AI Agent Setup (Automated)

AI coding agents (Claude Code, Cursor, Aider, etc.) can bootstrap Nexus end-to-end without human intervention. The setup is designed to be fully non-interactive:

```bash
# 1. Clone and run setup (zero interaction required)
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG
./setup.sh --seed

# 2. Wait for health
until curl -fsS http://localhost:8000/api/health >/dev/null 2>&1; do sleep 2; done

# 3. Configure LLM providers via config.yaml
#    Edit config.yaml to set provider routing, then restart:
docker compose restart backend

# 4. Verify the stack
curl -s http://localhost:8000/api/health      # {"status":"ok"}
curl -s http://localhost:3000 -o /dev/null -w "%{http_code}"  # 200
```

**What the agent gets for free:**
- `setup.sh` is fully idempotent — safe to re-run at any time
- Secrets (`SESSION_SECRET`, `ENCRYPTION_KEY`) are auto-generated on first run
- Database migrations run automatically on backend boot (no manual `make migrate`)
- Admin account is bootstrapped automatically on first boot
- Demo data is loaded with `--seed` (sources, projects, documents, analytics)
- All dependencies (including crawl4ai, trafilatura) are packaged in the Docker images
- The backend runs 4 uvicorn workers by default for production-grade concurrency

**Agent configuration flow:**

| Step | Command | What it does |
|------|---------|--------------|
| Bootstrap | `./setup.sh` | Creates config, generates secrets, builds images, starts stack |
| Provider keys | Edit `.env` | Add `ANTHROPIC_API_KEY` and/or `OPENAI_API_KEY` |
| Provider routing | Edit `config.yaml` | Set `providers.embed`, `providers.synthesize`, etc. |
| Apply config | `docker compose restart backend` | Hot-reloads config on restart |
| Health check | `curl http://localhost:8000/api/health` | Confirms backend is ready |
| Seed data | `make seed` | Loads demo sources and projects (optional) |
| Add sources | `POST /api/sources` | Create sources via API with `DK-API-Key` header |
| Trigger sync | `POST /api/sources/{id}/sync` | Start ingestion for a source |

**For MCP integration** (use Nexus as a tool from your agent), see [MCP Server](#mcp-server).

See [AGENTS.md](AGENTS.md) for full agent instructions including codebase conventions, architecture details, and the complete API reference.

For production hardening (public URLs, TLS/reverse proxy, backups, upgrades), see
**[DEPLOYMENT.md](DEPLOYMENT.md)**.

### Development Mode (npm — Windows, macOS, Linux)

Cross-platform scripts at the repo root; no `make` or Bash needed, and no
extra dependencies (just Node 18+ and Python 3.11+):

```bash
npm run setup     # create .env + config.yaml, generate secrets, install backend + frontend deps
npm run db:up     # start Postgres + Redis in Docker (skip if you run Postgres natively)
npm run dev       # apply migrations, then run backend :8000 + frontend :3000 (Ctrl+C stops both)
```

Also: `npm run migrate`, `npm run dev:backend`, `npm run dev:frontend`, `npm run db:down`.

**Running without Docker at all.** The only hard requirement is PostgreSQL 17
with the [pgvector](https://github.com/pgvector/pgvector) extension; point
`DATABASE_URL` in `.env` at it and skip `npm run db:up` (migrations create the
`vector` and `pg_trgm` extensions, so the database user needs permission to
create extensions). pgvector is packaged for Homebrew and apt
(`postgresql-17-pgvector`); on Windows it has to be built from source (see the
pgvector README). **Redis is optional**: without it, caches are per-process and
rate limits are not enforced.

### Development Mode (make)

```bash
# Install dependencies
cd frontend && npm install && cd ..
cd backend && pip install -r requirements.txt && cd ..

# Run BOTH with hot reload in one command (backend :8000 + frontend :3000).
# Ctrl+C stops both. Needs Postgres running (see Quick Start above).
make dev

# ...or run them separately in two terminals:
make backend-dev    # backend only, port 8000
make frontend-dev   # frontend only, port 3000
```

### Running the Tests

The backend suite runs against a real Postgres with pgvector. It truncates its
tables, so point it at a **throwaway** database, never the one holding your data:

```bash
docker run -d --name nexus-testdb -p 5433:5432 \
  -e POSTGRES_USER=ck_user -e POSTGRES_PASSWORD=ck_password -e POSTGRES_DB=nexus \
  pgvector/pgvector:pg17

cd backend
export TEST_DB=postgresql+asyncpg://ck_user:ck_password@localhost:5433/nexus
.venv/bin/python -m pip install "pytest>=8.0" "pytest-asyncio>=0.24"   # Windows: .venv\Scripts\python.exe
DATABASE_URL=$TEST_DB .venv/bin/python -m alembic upgrade head          # the suite expects a migrated schema
TEST_DATABASE_URL=$TEST_DB .venv/bin/python -m pytest -q
```

`TEST_DATABASE_URL` defaults to `postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus`.
The suite needs no LLM keys. `test_mcp_server.py` is skipped unless the optional
MCP dependency is installed, and `tests/eval/` is skipped without `deepeval`.

Frontend checks: `cd frontend && npx tsc --noEmit && npm run build`.

### Upgrading to 0.2.0-beta.1

Back up the database first. Then pull, and restart (Docker: `docker compose up -d --build`;
npm: `npm run migrate`, then `npm run dev`). Expect:

- **Migration 013** rewrites every embedding table to add the stored `tsvector` (tables grow ~50%, roughly 20–30 s per 100 MB, with search and sync blocked meanwhile). On a large corpus, use a maintenance window — see [DEPLOYMENT.md](DEPLOYMENT.md#upgrades).
- **Syncs from internal URLs stop** until their hosts are listed in `ingestion.allowed_internal_hosts`; custom sources using `paths` need `ingestion.local_path_roots`. The sync error names the setting to change.
- **Members lose edit rights on projects they aren't members of.** There is no API or UI yet to add someone to a project; creators and instance admins can still edit.
- **Multi-chunk markdown documents are re-embedded on their next sync** (new chunk boundaries) — a one-time embedding cost.
- **Confluence/Notion `api_token` values saved before the upgrade** are masked immediately but stay unencrypted in the database until each source is saved again.

## Configuration

### Provider Routing (`config.yaml`)

Each LLM capability is independently routed to a provider and model:

```yaml
providers:
  embed:
    provider: openai                # openai | ollama | lmstudio
    model: text-embedding-3-small
  distill:
    provider: anthropic             # anthropic | openai | openrouter | ollama
    model: claude-haiku-4-5-20251001
  rerank:
    provider: openai                # openai | anthropic | openrouter | ollama
    model: gpt-4o-mini
  synthesize:
    provider: anthropic             # anthropic | openai | openrouter | ollama
    model: claude-sonnet-4-20250514
```

> **No hardcoded defaults.** Every capability must be explicitly configured — the
> backend raises a clear error if a provider or model is missing, rather than
> silently falling back to a default.

Any OpenAI-compatible endpoint (vLLM, Groq, Together, Azure OpenAI…) works with `provider: openai` plus a `base_url`. Use **Settings → LLM Providers → Test connection** to verify a model before saving.

### Search Tuning (`config.yaml`)

Fine-tune the hybrid search pipeline:

```yaml
search:
  rrf_k: 60                    # RRF smoothing parameter
  retriever_weights:            # Per-retriever weights for fusion (retrievers only run
    vector: 1.0                 # when a matching source type is in scope; `graph` only runs
    fulltext: 1.0               # when `graph.enabled` is set)
    thread_summary: 1.0
    slack_fts: 1.0
    wiki_vector: 1.0
    code: 1.0
    graph: 1.0
  rerank_enabled: true          # LLM rerank of the top hits (only with 5+ results)
  rerank_top_n: 10
  rerank_timeout_s: 4.0         # fall back to fusion order if the model is slower
  max_results_per_source: 3
  context_expansion_chunks: 2      # neighbouring chunks merged into a hit for context
  context_expansion_top_n: 10      # only expand the top-N hits (one batched query)
  synthesis_max_chars_per_item: 2000  # cap each evidence item sent to the synthesizer
  synthesis_max_total_chars: 14000    # cap the whole evidence block (UI keeps full text)
  synthesis_max_history_chars: 8000  # cap prior chat turns sent with a follow-up (newest kept)
  age_decay:
    slack_half_life_days: 90    # Slack messages lose relevance faster
    wiki_half_life_days: 365    # Wiki pages stay relevant longer
    code_half_life_days: 180
    custom_half_life_days: 365
  answer_cache:                  # opt-in per-project semantic answer cache
    enabled: true                # master switch — cache still only fires for
                                 # scopes listed in `project_ids` below
    project_ids: []              # empty = cache is effectively OFF
                                 # add project UUIDs to opt them in
    similarity_threshold: 0.95   # cosine similarity for a cache hit
    ttl_seconds: 3600
    max_entries_per_scope: 32
```

The **answer cache** returns a stored answer for a near-identical first-turn query instead of
re-running retrieval and synthesis. It is invalidated instantly when a project's source finishes a
sync or its source links change, so a cached answer never outlives the corpus it was drawn from.
**Opt-in per project**: even with `enabled: true`, the pipeline only serves cached answers when
every project in the query scope appears in `project_ids`. Leave `project_ids: []` (the default)
to keep the cache dark; add the project UUIDs where freshness matters less than latency to opt them
in, or manage the list from **Settings → Search → Answer Cache** in the UI.

### Graph-Augmented Retrieval (`config.yaml`)

Optional post-graph-rag pipeline — off by default. When enabled, sync runs an LLM extraction pass
over changed chunks to populate the `entities`, `relations`, and `communities` tables (migration 009),
and a `_graph_search` retriever joins the six always-on retrievers in RRF fusion.

```yaml
graph:
  enabled: false                  # feature flag; off by default
  min_chunk_chars: 200            # skip extraction on chunks shorter than this
  max_chunks_per_sync: 200        # per-source cap; remaining chunks pick up next run
  extraction_batch_size: 4        # chunks per LLM prompt
  community_min_size: 3           # skip summarising communities smaller than this
```

Extraction uses the configured distill provider; failures are swallowed with a log line so a broken
extractor never fails an otherwise-successful sync. Relations are **bi-temporal** — a re-stated
subject/predicate/object with a different fact statement stamps the older row's `valid_to` and
sets its `superseded_by`, keeping history rather than deleting it. Community detection is
admin-triggered: `POST /api/graph/communities/rebuild` runs NetworkX greedy modularity over the
current graph and refreshes the `communities` table.

Measure the RAGAS delta of turning the graph on:

```bash
python -m eval.runner --compare-graph
```

### Instance & Operations (`config.yaml`)

```yaml
app:
  name: Nexus
  url: https://kb.example.com   # used to build links
  default_project_id: ""        # empty = all projects
  query_log_retention_days: 90  # Analytics data, purged hourly
  audit_log_retention_days: 365
  stale_sync_timeout_minutes: 120  # watchdog resets syncs stuck in "running"
```

All of the above — plus authentication and server settings — can be edited from **Settings** in the web UI (admins only); the UI writes `config.yaml` and hot-reloads the backend. See `config.example.yaml` for the fully commented reference.

### Ingestion Safety (`config.yaml`)

Sources fetch only public `http(s)` URLs. Loopback, private (10/8, 172.16/12,
192.168/16), CGNAT and IPv6 ULA addresses are refused unless allow-listed, every
redirect hop is re-checked, and link-local addresses (169.254.0.0/16, where cloud
metadata lives) are refused even when listed. LLM provider URLs are not affected,
so a local LM Studio or Ollama keeps working.

```yaml
ingestion:
  allowed_internal_hosts:
    - wiki.corp.example      # exact host
    - "*.corp.example"       # any subdomain
    - 10.20.0.0/16           # a network
  local_path_roots:          # custom sources' `paths` must resolve inside one of these;
    - /srv/nexus/docs        # empty (the default) turns local-file ingestion off
```

Known limits: the check resolves DNS before connecting, so a hostile DNS server
could still rebind a name between check and connect; crawl4ai's headless browser
has only its start and final URLs checked; trafilatura fetches nested sitemaps
itself (the page URLs it finds are still checked before download).

### Production Scaling

The backend is configured for production concurrency out of the box:

```yaml
# Environment variables (override in .env or docker-compose.yml)
UVICORN_WORKERS=4                # Number of uvicorn workers (default: 4)
UVICORN_LIMIT_CONCURRENCY=500    # Max concurrent connections per worker

# config.yaml
database:
  pool_size: 40          # Connections per worker (40 × 4 workers = 160 pool)
  max_overflow: 60       # Burst capacity (60 × 4 = 240 additional)
  pool_pre_ping: true    # Detect broken connections before use
```

All LLM provider HTTP clients use connection pooling (200 max connections, 50 keepalive), and Redis is pooled at 50 max connections. SSE streaming detects client disconnects and frees resources immediately.

### Environment Variables (`.env`)

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude models |
| `OPENAI_API_KEY` | OpenAI API key for embeddings/reranking |
| `OPENROUTER_API_KEY` | OpenRouter API key |
| `DATABASE_URL` | Postgres connection string used by the app **and** migrations (`CK_DATABASE_URL` still overrides it for Alembic) |
| `REDIS_URL` | Redis connection string (default `redis://localhost:6379/0`; docker-compose sets `redis://redis:6379/0`). Redis is optional: without it caches are per-process and rate limits are off |
| `POSTGRES_PORT` | Host port for the Docker Postgres (change it if another Postgres already uses 5432) |
| `OIDC_CLIENT_ID` | OAuth client ID for SSO |
| `OIDC_CLIENT_SECRET` | OAuth client secret |
| `SESSION_SECRET` | Session signing secret (auto-generated by `setup.sh`) |
| `ENCRYPTION_KEY` | Fernet key for encrypting source credentials (auto-generated) |
| `SLACK_APP_TOKEN` | Slack app-level token (for Socket Mode) |
| `SLACK_BOT_TOKEN` | Slack bot token |
| `UVICORN_WORKERS` | Number of backend workers (default: 4) |
| `UVICORN_LIMIT_CONCURRENCY` | Max concurrent connections per worker (default: 500) |

A key left as an unresolved `${VAR}` in `config.yaml` (the variable isn't set) counts as **not configured**, not as a literal key.

## Troubleshooting Local Installs

| Symptom | Cause and fix |
|---------|---------------|
| Banner "LLM providers aren't set up yet", or *No API key configured for openai embed provider* | A capability still points at a hosted provider without a key. Set every capability in **Settings → LLM Providers** (local LM Studio / Ollama need no key). `GET /api/providers/status` lists what's missing |
| Sync fails with a vector dimension error after switching embed model | `providers.embedding_dim` must match the model (e.g. 1536 for `text-embedding-3-small`, 768 for `nomic-embed-text`). Change it in **Settings → LLM Providers**, which resizes the columns (and clears existing embeddings) |
| *password authentication failed* for `ck_user` | Another Postgres is answering on the same port (common on Windows, where `localhost` may resolve to `::1`). Set `POSTGRES_PORT` to a free port and use `127.0.0.1:<port>` in `DATABASE_URL` |
| UI says *Cannot reach the backend* while `/api/health` is OK | The backend is up but the request failed: check the backend log for a 500, and make sure `NEXT_PUBLIC_API_URL` matches the backend origin (it's also added to the frontend CSP `connect-src`) |
| Old behaviour persists after a restart (Windows) | A previous backend is still listening on :8000. `npm run dev` and `./dev.sh` stop their whole process trees; check with `netstat -ano \| findstr :8000` |
| `npm run setup` says *No module named pip* | The venv was created by `uv`; setup bootstraps pip automatically on re-run |
| Sync or *Test connection* fails with *resolves to internal address …* | The source points at a private or loopback host. Add it to `ingestion.allowed_internal_hosts` (see [Ingestion Safety](#ingestion-safety-configyaml)) and save any Settings section or restart |
| Backend won't import after installing the optional extras (FastAPI / Starlette version error) | `requirements-optional.txt` was installed on its own and pip upgraded Starlette. Reinstall both files in one command: `pip install -r requirements.txt -r requirements-optional.txt` |

## MCP Server

Use Nexus as a tool from Claude Code, Cursor, or any MCP client. The server
speaks MCP over stdio and runs from the backend's virtualenv (`python -m app.mcp`).
Install the optional dependency **together with** the pinned requirements, so
pip keeps FastAPI's Starlette pin:

```bash
cd backend
.venv/bin/python -m pip install -r requirements.txt -r requirements-optional.txt   # Windows: .venv\Scripts\python.exe
```

(`requirements-optional.txt` also pulls crawl4ai and the OCR models; to add only
MCP, run `pip install -r requirements.txt "mcp>=1.2,<1.13"`.) Then register it
with your client, using absolute paths:

```json
{
  "mcpServers": {
    "nexus": {
      "command": "/path/to/DieKG/backend/.venv/bin/python",
      "args": ["-m", "app.mcp"],
      "env": {
        "PYTHONPATH": "/path/to/DieKG/backend",
        "DK_CONFIG_PATH": "/path/to/DieKG/config.yaml",
        "DATABASE_URL": "postgresql+asyncpg://ck_user:<password>@localhost:5432/nexus",
        "OPENAI_API_KEY": "<the key config.yaml's embed provider uses, if any>"
      }
    }
  }
}
```

The server reads `config.yaml` for provider routing (query embeddings) and
connects straight to Postgres, so it bypasses API-key auth and project scoping:
it can search **every** project. Only give it to people who could read the
database anyway.

**Available tools:** `search`, `search_slack`, `search_code`, `search_wiki`, `who_knows`, `recent_prs`, `ripgrep_code`

## Chat & History

Every question in the Knowledge Base page is stored in a conversation (`conversations` / `conversation_messages`). Follow-ups ("what about the Austrian one?") are answered with the last turns as context, answers are Markdown with `[n]` citations that link to the source, and conversations can be renamed or deleted from the sidebar. The project picker searches one, several, or all projects in a single query.

```bash
# Ask via the API (SSE stream); omit conversation_id to start a new chat
curl -N -X POST http://localhost:8000/api/query \
  -H "DK-API-Key: dk_..." -H "Content-Type: application/json" \
  -d '{"query": "What is the zalando.de channel id?", "project_ids": [], "conversation_id": null}'
```

## Internationalization (i18n)

The web UI is fully localized into five languages — **English (`en`), French (`fr`), Spanish (`es`), German (`de`), and Arabic (`ar`)** — with no build step or server round-trip: language is a per-browser preference resolved entirely on the client.

- **Where to set it** — Settings → **Language** (a card of language tiles, available to every user regardless of role), or the quick switcher in the header user menu. The choice is saved to `localStorage` under `nexus-locale`.
- **Right-to-left** — selecting Arabic sets `dir="rtl"` on `<html>`; because the UI is built with CSS logical properties (`ps-`/`pe-`/`start-`/`end-`), the entire layout — sidebar, menus, tables, forms — mirrors automatically.
- **How it works** — a small React context (`src/lib/i18n.tsx`) exposes `t(key, vars?)` and the active `locale`/`dir`. Dictionaries live one-file-per-locale under `src/lib/locales/`, each ~615 keys. `t()` resolves against the active locale, then falls back to English, then to the key itself, so a missing translation renders in English instead of breaking. Interpolation uses `{name}` placeholders; the active locale is mirrored onto `<html lang>`/`<html dir>`.
- **Coverage** — every page (Dashboard, Knowledge Base, Sources, Projects, Analytics, Admin, Profile, Settings, Invite, onboarding) and shared component is translated, including dynamic strings such as relative timestamps, status labels, validation messages, and toasts. Two developer-only reference blocks in Settings → LLM Providers (the OpenAI-compatible callout and the generated `config.yaml` preview) are intentionally left in English.

**Adding a language:** add a `<code>.ts` file under `src/lib/locales/` exporting the same keys, then register it in the `LOCALES` array and `DICTS` map in `src/lib/i18n.tsx` (with its endonym, English name, `dir`, and flag).

## Sync, Notifications & Retention

- **Scheduler** — sources with a schedule are polled every 60 s; `POST /api/sources/{id}/sync` runs one immediately.
- **Watchdog** — on start-up any source still `running` is reset (nothing survives a restart), and every poll resets syncs older than `app.stale_sync_timeout_minutes` with a clear error message.
- **Notifications** — the header bell shows sync failures, stale sources, completed syncs and recent account events, filtered by per-user preferences (Settings → Notifications).
- **Retention** — an hourly task purges query/audit log rows beyond the configured retention.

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

### Provider dispatch under `custom`

When several connectors share the same `source_type`, the sync scheduler picks one at run time from `data_sources.config.provider`. Today, `source_type=custom` dispatches to:

| `config.provider` | Connector | What it ingests |
|-------------------|-----------|-----------------|
| `url` *(default)* | `CustomConnector` | URLs (via web pipeline) + uploaded files |
| `google_drive` | `GoogleDriveConnector` | Google Drive folders — Docs → text, Sheets → CSV, Slides → text; nested folder traversal; watermarked by `modifiedTime` |
| `jira` | `JiraConnector` | Jira Cloud issues + comments via REST v3 (Basic auth); ADF descriptions flattened |
| `linear` | `LinearConnector` | Linear issues + comments via GraphQL |

This is an additive pattern — new document ingestors land in `custom_embeddings` without a new enum value or a new embedding table. See `docs/wiki/06_connectors.md` for the full protocol and dispatch rules, and `_resolve_connector_cls` in `backend/app/sync/scheduler.py` for the code.

## Database Schema

Nexus uses separate embedding tables per source type (`slack_embeddings`, `code_embeddings`, `wiki_embeddings`, `custom_embeddings`) with identical schemas, unified via a Postgres VIEW for cross-source queries. Each table uses pgvector with HNSW indexes for sub-linear similarity search. A `content_hash` column (SHA-256) on each embedding table enables content-based deduplication — unchanged documents are skipped during sync, and stale documents are automatically cleaned up.

Key tables: `users` (with JSONB `preferences`), `projects`, `project_members`, `project_sources`, `data_sources`, `conversations`, `conversation_messages`, `api_keys`, `invitations`, `audit_log`, `term_stats` (for BM25/IDF scoring).

The optional graph pipeline adds three more (migration 009): `entities` (canonical named entities with an HNSW-indexed `name_embedding`), `relations` (bi-temporal subject-predicate-object edges with `valid_from`/`valid_to`/`superseded_by` and an HNSW-indexed `fact_embedding`), and `communities` (Louvain-detected clusters with LLM-generated summaries and an HNSW-indexed `summary_embedding`). See `docs/wiki/03_database.md` for the schema details.

## Project Structure

```
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes + auth middleware
│   │   ├── connectors/     # Source connectors, web ingestion pipeline, chunking
│   │   ├── mcp/            # MCP server (python -m app.mcp)
│   │   ├── models/         # SQLAlchemy models (users, projects, sources, embeddings)
│   │   ├── repositories/   # Per-aggregate data access + domain invariants (thin handlers)
│   │   ├── providers/      # LLM provider abstraction (Anthropic, OpenAI, Ollama)
│   │   ├── search/         # Hybrid search pipeline (RRF fusion, reranking)
│   │   ├── cache.py        # Query-path cache: embeddings, rerank scores, answer cache
│   │   ├── ingest_policy.py  # Which URLs / local paths sources may reach
│   │   └── synthesis_prompt.py  # Cacheable synthesis system prompt (stable prefix)
│   ├── alembic/            # Database migrations
│   ├── scripts/            # bootstrap.py (first-run admin), seed_showcase_data.py
│   ├── entrypoint.sh       # Runs migrations, bootstrap, then starts multi-worker uvicorn
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/            # Next.js pages (dashboard, sources, sources/add, projects, query, profile, settings, admin, setup)
│   │   ├── components/     # Sidebar, Header, StatsCard, SourcesTable, SearchBar, UpdateBanner
│   │   └── lib/            # API client + types, i18n context (i18n.tsx) + locale dictionaries (locales/)
│   └── Dockerfile
├── docker/
│   └── postgres/init.sql   # pgvector + pg_trgm extensions
├── docs/
│   └── research/           # Architecture decision records
├── docker-compose.yml      # Full stack: Postgres, Redis, backend, frontend
├── config.example.yaml     # Provider routing + search parameters
├── setup.sh                # One-command bootstrap (human + agent friendly)
├── DEPLOYMENT.md           # Production deployment guide
└── Makefile                # Development and deployment shortcuts
```

## Make Commands

| Command | Description |
|---------|-------------|
| `make quickstart` | One-command setup: build, start, migrate, wait for health (runs `./setup.sh`) |
| `make seed` | Load showcase demo data into the running stack |
| `make up` | Start all services via Docker Compose |
| `make down` | Stop all services |
| `make build` | Rebuild Docker images |
| `make logs` | Tail logs from all services |
| `make dev` | Run backend + frontend together (hot reload, Ctrl+C stops both) |
| `make backend-dev` | Run backend with hot reload |
| `make frontend-dev` | Run frontend with hot reload |
| `make db-shell` | Open a psql shell to the database |
| `make migrate` | Run Alembic migrations (local dev; containers migrate on boot) |
| `make migrate-new name="..."` | Create a new migration |
| `make clean` | Stop services and remove volumes |

On Windows (no `make`), use the npm equivalents: `npm run setup`, `npm run db:up`,
`npm run migrate`, `npm run dev` — see [Development Mode (npm)](#development-mode-npm--windows-macos-linux).

For production deployment, see **[DEPLOYMENT.md](DEPLOYMENT.md)**.

## License

MIT
