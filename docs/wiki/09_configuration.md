<!-- PAGE_ID: diekg_09_configuration -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [config.py:1-84](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L1-L84)
- [config.example.yaml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/config.example.yaml#L1-L62)
- [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)
- [Makefile:1-46](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/Makefile#L1-L46)

</details>

# Configuration and Deployment

> **Related Pages**: [[Project Overview|01_overview.md]], [[LLM Provider System|05_providers.md]]

---

<!-- BEGIN:AUTOGEN diekg_09_configuration_config-yaml -->
## config.yaml Reference

DieKG's primary configuration file is `config.yaml`, loaded by `config.py` with environment variable substitution ([config.py:10-30](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L10-L30)). The config path defaults to `../config.yaml` relative to the backend directory and can be overridden via the `DK_CONFIG_PATH` environment variable.

### Environment Variable Substitution

Config values support `${VAR:-default}` syntax ([config.py:12-20](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L12-L20)):

```yaml
providers:
  embed:
    api_key: ${OPENAI_API_KEY}              # Required — no default
    model: ${EMBED_MODEL:-text-embedding-3-small}  # Optional with default
```

### Full Configuration Structure

The canonical, fully commented reference is `config.example.yaml` in the repository root. Every section except `database` and `encryption` can also be edited from **Settings** in the web UI (admins only); the UI writes back to `config.yaml` and hot-reloads the backend.

```yaml
# Instance (Settings → General)
app:
  name: Nexus
  url: ""                              # public URL used to build links
  default_project_id: ""               # empty = all projects
  query_log_retention_days: 90         # Analytics data purged after this
  audit_log_retention_days: 365
  stale_sync_timeout_minutes: 120      # watchdog resets syncs stuck in "running"

# LLM capability routing (Settings → LLM Providers)
providers:
  embed:      { provider: openai,    model: text-embedding-3-small }
  distill:    { provider: anthropic, model: claude-haiku-4-5-20251001 }
  rerank:     { provider: openai,    model: gpt-4o-mini }
  synthesize: { provider: anthropic, model: claude-sonnet-5 }
  # per-capability api_key / base_url override the provider-level blocks below

anthropic: { api_key: ${ANTHROPIC_API_KEY} }
openai:    { api_key: ${OPENAI_API_KEY} }
ollama:    { base_url: http://localhost:11434 }

# Authentication (Settings → Authentication)
auth:
  oidc: { provider: google, client_id: ${OIDC_CLIENT_ID}, client_secret: ${OIDC_CLIENT_SECRET} }
  oidc_issuer: ""                      # setting an issuer enables OIDC bearer auth
  oidc_audience: ""
  oidc_jwks_url: ""
  default_role: member
  allow_api_keys: true
  require_project_scope: false
  invite_expiry_days: 7                # accept-link lifetime for member invitations (1-365)
  invite_allowed_domains: []           # empty = any domain; else only these email domains may be invited

database:
  url: ${DATABASE_URL:-postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus}
  pool_size: 20
  max_overflow: 10

# Server (Settings → General → Server)
server:
  host: 0.0.0.0
  port: 8000
  log_level: info
  cors_origins: [http://localhost:3000]

# Search (Settings → Search)
search:
  rrf_k: 60
  retriever_weights: { vector: 1.0, fulltext: 1.0, code: 1.0, wiki_vector: 1.0, slack_fts: 1.0, thread_summary: 1.0 }
  rerank_enabled: true
  rerank_top_n: 10
  rerank_timeout_s: 4.0
  max_results_per_source: 3
  context_expansion_chunks: 2
  context_expansion_top_n: 10          # only expand the top-N hits (one batched query)
  synthesis_max_chars_per_item: 2000   # cap each evidence item sent to the synthesizer
  synthesis_max_total_chars: 14000     # cap the whole evidence block (UI keeps full text)
  synthesis_max_history_chars: 8000    # cap prior chat turns sent with a follow-up (newest kept)
  age_decay: { slack_half_life_days: 90, wiki_half_life_days: 365, code_half_life_days: 180, custom_half_life_days: 365 }
  answer_cache:                        # opt-in semantic answer cache (default off)
    enabled: false
    project_ids: []                    # only these projects are eligible
    similarity_threshold: 0.97         # cosine similarity for a cache hit
    ttl_seconds: 3600
    max_entries_per_scope: 32

encryption:
  key: ${ENCRYPTION_KEY}
```

### Pydantic Models

The configuration is validated via Pydantic models in `backend/app/config.py`:

| Model | Fields | Description |
|-------|--------|-------------|
| `Settings` | `app`, `providers`, `auth`, `database`, `server`, `search` | Top-level config container |
| `AppConfig` | `name`, `url`, `default_project_id`, `query_log_retention_days`, `audit_log_retention_days`, `stale_sync_timeout_minutes` | Instance identity, retention and watchdog |
| `ProviderModelConfig` | `provider`, `model`, `api_key`, `base_url` | Per-capability provider settings |
| `ProvidersConfig` | `embed`, `distill`, `rerank`, `synthesize` | All 4 capability mappings |
| `AuthConfig` | `oidc_provider`, `oidc_client_id`, `oidc_client_secret`, `oidc_issuer`, `oidc_audience`, `oidc_jwks_url`, `default_role`, `allow_api_keys`, `require_project_scope`, `invite_expiry_days`, `invite_allowed_domains` | `auth.oidc.*` is flattened into these fields; unresolved `${VAR}` values become empty. `invite_*` control the invitation link TTL and email-domain allow-list, edited under Settings → Authentication → Invitations |
| `SearchConfig` | `rrf_k`, `retriever_weights`, `rerank_enabled`, `rerank_top_n`, `rerank_timeout_s`, `max_results_per_source`, `context_expansion_chunks`, `context_expansion_top_n`, `synthesis_max_chars_per_item`, `synthesis_max_total_chars`, `synthesis_max_history_chars`, `age_decay`, `answer_cache` | Pipeline tuning + context shaping |
| `AnswerCacheConfig` | `enabled`, `project_ids`, `similarity_threshold`, `ttl_seconds`, `max_entries_per_scope` | Opt-in per-project semantic answer cache (default off) |
| `RateLimitsConfig` | `enabled`, `admin`, `member`, `viewer` (each a `RateLimitTier` — `requests_per_hour` + `daily_token_budget`), `anon_requests_per_minute` | Per-role rate-limit tiers; per-user overrides live on the `users` row (`rate_limit_override` / `token_budget_override`). Anonymous IP bucket applied to `/setup/*` and `/invitations/{lookup,accept}` |
| `IngestionConfig` | `enable_ocr`, `allowed_internal_hosts`, `local_path_roots` | OCR for uploads; which internal hosts sources may fetch from (hostnames, `*.domain`, CIDRs — everything non-public is refused otherwise, link-local always); folders custom sources may read via `paths` (empty = disabled) |
| `CostCapsConfig` | `enabled`, `daily_usd_ceiling`, `warn_at_fraction`, `usage_retention_days` | Instance-wide daily $ ceiling for LLM spend. Hard 429 at 100%, warn header at 80%. Backing table `token_usage` (migration 012), purged after `usage_retention_days` |
| `SyncConfig` | `max_concurrent_scheduled`, `max_concurrent_manual` | Two-semaphore concurrency for the sync scheduler so scheduled polls can't starve user-triggered "Sync now" clicks |
| `GraphConfig` | `enabled`, `min_chunk_chars`, `max_chunks_per_sync`, `extraction_batch_size`, `community_min_size` | Optional graph-augmented retrieval — LLM entity/relation extraction during sync (migration 009) |
| `DatabaseConfig` | `url`, `pool_size`, `max_overflow`, `pool_pre_ping` | Database connection |
| `ServerConfig` | `host`, `port`, `log_level`, `cors_origins` | Server binding |

Sources: [config.py:1-84](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L1-L84), [config.example.yaml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/config.example.yaml#L1-L62)
<!-- END:AUTOGEN diekg_09_configuration_config-yaml -->

---

<!-- BEGIN:AUTOGEN diekg_09_configuration_env-vars -->
## Environment Variables

### .env File

The `.env` file (copied from `.env.example`) provides secrets that `config.yaml` references via `${VAR}` substitution:

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | If using Anthropic | Anthropic API key (`sk-ant-...`) |
| `OPENAI_API_KEY` | If using OpenAI | OpenAI API key (`sk-...`) |
| `OPENROUTER_API_KEY` | If using OpenRouter | Read through the `openrouter:` section of `config.yaml` |
| `DATABASE_URL` | Yes (local dev) | PostgreSQL connection string, used by the app and by Alembic (`CK_DATABASE_URL` overrides it for migrations). Docker Compose builds it from the `POSTGRES_*` values |
| `POSTGRES_PORT` | No | Host port of the Docker Postgres (default 5432). Change it, and `DATABASE_URL`, if another Postgres already listens there |
| `REDIS_URL` | No | Redis connection string, default `redis://localhost:6379/0`; compose sets `redis://redis:6379/0`. Optional: without Redis, caches are per-process and rate limits / token budgets are off |
| `SESSION_SECRET` | Yes | Session signing secret (generated by `setup.sh` / `npm run setup`) |
| `ENCRYPTION_KEY` | Yes | Fernet key for source credentials at rest (generated by `setup.sh` / `npm run setup`) |
| `NEXT_PUBLIC_API_URL` | No | Backend origin the browser calls (default `http://localhost:8000`); also added to the frontend CSP `connect-src` |
| `DK_CONFIG_PATH` | No | Override config.yaml location |
| `OIDC_CLIENT_ID` | If using OIDC | OIDC provider client ID |
| `OIDC_CLIENT_SECRET` | If using OIDC | OIDC provider client secret |

The OIDC issuer is not an environment variable: set `auth.oidc_issuer` in `config.yaml`.

An unresolved `${VAR}` in `config.yaml` (the variable isn't set) is treated as empty, so a provider whose key
variable is missing shows up as *not configured* instead of sending the literal placeholder as its key.

### Docker Compose Variables

The `docker-compose.yml` passes environment variables to containers ([docker-compose.yml:10-17](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L10-L17)):

| Variable | Container | Default |
|----------|-----------|---------|
| `POSTGRES_USER` | postgres | `ck_user` |
| `POSTGRES_PASSWORD` | postgres | `ck_password` (`.env.example` ships a placeholder that the setup scripts replace) |
| `POSTGRES_DB` | postgres | `nexus` |
| `REDIS_URL` | backend | `redis://redis:6379/0` |
| `NEXT_PUBLIC_API_URL` | frontend | `http://localhost:8000` |

Sources: [docker-compose.yml:10-17](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L10-L17), [config.py:10-30](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L10-L30)
<!-- END:AUTOGEN diekg_09_configuration_env-vars -->

---

<!-- BEGIN:AUTOGEN diekg_09_configuration_docker -->
## Docker Compose Setup

All services are defined in `docker-compose.yml` ([docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)):

```mermaid
graph TD
    subgraph DockerNetwork
        PG["PostgreSQL 17"]
        RD["Redis 7"]
        BE["Backend FastAPI"]
        FE["Frontend Next.js"]
    end

    FE -->|"port 3000 -> 8000"| BE
    BE -->|"port 5432"| PG
    BE -->|"port 6379"| RD

    PG --- V1["pgdata volume"]
    RD --- V2["redis-data volume"]
```

### Services

| Service | Image | Ports | Volumes | Health Check |
|---------|-------|-------|---------|-------------|
| `postgres` | `pgvector/pgvector:pg17` | `5432:5432` | `pgdata:/var/lib/postgresql/data`, `./docker/postgres/init.sql` | `pg_isready` |
| `redis` | `redis:7-alpine` | `6379:6379` | `redis-data:/data` | `redis-cli ping` |
| `backend` | Built from `./backend` | `8000:8000` | `./config.yaml:/app/config.yaml:ro`, `backend_uploads:/app/uploads` | `curl /api/health` |
| `frontend` | Built from `./frontend` | `3000:3000` | — | (waits on backend health) |

All four services declare `restart: unless-stopped`.

### Startup Order

The `depends_on` + healthcheck configuration ensures services start in order:
1. PostgreSQL starts first (with `init.sql` running pgvector + pg_trgm extensions)
2. Redis starts in parallel with PostgreSQL
3. Backend waits for PostgreSQL and Redis health checks, then **runs
   `alembic upgrade head` on boot** (`backend/entrypoint.sh`) before serving
4. Frontend waits until the backend reports healthy (`/api/health`)

> **One-command bootstrap:** `./setup.sh` scaffolds `.env`/`config.yaml`,
> generates `SESSION_SECRET` + `ENCRYPTION_KEY`, builds, starts, and waits for
> health. It is idempotent and non-interactive. See `DEPLOYMENT.md`.
>
> **Local mode (Apple Silicon, no cloud keys):** `./setup.sh --local` — or
> `make local` — runs only Postgres and Redis in Docker; the backend and
> frontend run natively via `./dev.sh`, and all four LLM capabilities are
> pointed at a local Ollama with sensible defaults for 36 GB of RAM. Uses
> `config.local.example.yaml` (`embedding_dim: 768`, `nomic-embed-text` for
> embeddings, `llama3.2:3b` for distill/rerank, `qwen2.5:7b-instruct` for
> synthesis). Pulls the three models the first time it detects Ollama on
> `$PATH`. Nothing else needs configuring before the first query.
>
> **Production mode:** `./setup.sh --prod --hostname <fqdn>` — or
> `make prod HOSTNAME=<fqdn>` — writes `config.yaml` from
> `config.prod.example.yaml` (JSON logs, cost caps + rate-limits on),
> refuses to boot without a cloud LLM key in `.env`, and applies
> `docker-compose.prod.yml` — a Compose overlay that un-publishes the
> postgres/redis/backend/frontend ports (Compose v2.24 `!reset []`) and
> fronts everything with **Caddy** on 80/443 with auto-Let's-Encrypt.
> Prints a "before-going-live" checklist covering the last few operator
> decisions (cost ceiling review, OIDC issuer, `docker compose --profile
> backup up -d`, `--profile observability up -d`, `ENCRYPTION_KEY`
> rotation into secrets management).
>
> **Opt-in profiles** run alongside any of the three modes:
>
> - `docker compose --profile backup up -d` — nightly pg_dump with GFS
>   retention (7 daily / 4 weekly / 6 monthly), optional `age`
>   encryption, optional rclone push to any S3-compatible bucket.
>   `make backup` / `make restore FROM=<file>` for on-demand.
> - `docker compose --profile observability up -d` — Prometheus + Grafana
>   pre-wired against the backend's `/metrics` endpoint. Grafana at
>   `localhost:3001` (`admin`/`admin`, override via `GRAFANA_ADMIN_PASSWORD`),
>   dashboard auto-imported with 5 baked-in alert rules.

### Named Volumes

| Volume | Purpose |
|--------|---------|
| `postgres_data` | PostgreSQL data persistence across container restarts |
| `redis_data` | Redis AOF/RDB persistence |
| `backend_uploads` | User-uploaded custom-source files |

Sources: [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)
<!-- END:AUTOGEN diekg_09_configuration_docker -->

---

<!-- BEGIN:AUTOGEN diekg_09_configuration_production -->
## Production Deployment

> For step-by-step production instructions (TLS, backups, upgrades, agent
> playbook), see the top-level **`DEPLOYMENT.md`**.

### Database Hardening

- Change the default PostgreSQL password (`POSTGRES_PASSWORD` in `.env`; default user/db are `ck_user`/`nexus`)
- Do not publish the `postgres`/`redis` ports on a public host (remove their `ports:` mappings)
- Enable SSL connections (`sslmode=require` in connection string)
- Set `shared_buffers`, `work_mem`, and `maintenance_work_mem` for your instance size
- Tune HNSW index parameters (`ef_search`) for query latency vs. recall tradeoff
- Enable WAL archiving and configure regular `pg_dump` backups

### Backend Hardening

- Set `server.debug: false` in `config.yaml`
- Run behind a reverse proxy (Nginx, Caddy, or cloud load balancer) with TLS
- Configure CORS origins to your frontend domain only
- Use a process manager (systemd, supervisord, or container orchestrator) for auto-restart
- Set appropriate `uvicorn` worker count (`--workers` flag, typically `2 * CPU_CORES + 1`)

### Authentication Hardening

- Turn on OIDC by setting `auth.oidc_issuer` in `config.yaml`; `_validate_oidc_token()` validates JWTs against the issuer's JWKS (1-hour cache) with `python-jose` (RS256/ES256), auto-provisioning first-login users by `email` claim with `auth.default_role`
- Rotate API keys regularly via the Profile > API Keys page
- Enable audit logging and monitor the `audit_log` table

### Frontend Deployment

- Build the production bundle: `cd frontend && npm run build`
- Serve via `next start` or export as static files behind a CDN
- Set `NEXT_PUBLIC_API_URL` to the production backend URL
- Enable HTTP/2 and compression in your reverse proxy

### Redis Configuration

- The backend reads `REDIS_URL` (see Environment Variables). Before this was wired up, containers dialed
  `localhost:6379` and silently fell back to in-process mode, which disabled rate limits and token budgets
  and gave each uvicorn worker its own cache. Check the backend log for Redis connection warnings after deploying

- Set `maxmemory` and `maxmemory-policy allkeys-lru` for cache eviction
- Enable Redis persistence (`appendonly yes`) if cache warmth matters across restarts
- Consider Redis Sentinel or Cluster for high availability

Sources: [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62), [config.py:1-84](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L1-L84)
<!-- END:AUTOGEN diekg_09_configuration_production -->

---
