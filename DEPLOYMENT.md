# Deploying Nexus

This guide takes Nexus from a fresh clone to a running production instance. It is
written to be followed by a human **or** an automation agent: every step is a
copy-pasteable, non-interactive command.

- [TL;DR](#tldr)
- [Prerequisites](#prerequisites)
- [What the stack runs](#what-the-stack-runs)
- [Quick start (single host)](#quick-start-single-host)
- [Configuration](#configuration)
- [Going to production](#going-to-production)
- [Operations](#operations)
- [Upgrades](#upgrades)
- [Troubleshooting](#troubleshooting)
- [Agent playbook](#agent-playbook)

---

## TL;DR

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG
./setup.sh                 # build, start, migrate, bootstrap admin
docker compose logs backend | grep "API key"   # copy the admin API key
open http://localhost:3000  # paste the key on the setup page
```

`setup.sh` is idempotent — re-running it never overwrites your `.env`, config, or
secrets. Migrations and admin bootstrap run automatically every time the backend
container boots. No seed data is required — the system is fully usable after
pasting the API key. Add `--seed` to load demo data.

---

## Prerequisites

| Requirement | Notes |
|-------------|-------|
| Docker Engine 24+ | Docker Desktop on macOS/Windows, or Docker Engine on Linux |
| Docker Compose v2 | Bundled with modern Docker (`docker compose version`) |
| `openssl` **or** `python3` | Used once by `setup.sh` to generate secrets |
| An LLM provider key | Anthropic, OpenAI, or OpenRouter — needed for real answers |

No local Node.js or Python toolchain is required for a container deployment;
everything builds inside Docker.

---

## What the stack runs

`docker compose` starts four services on one network:

| Service | Image / build | Port | Purpose |
|---------|---------------|------|---------|
| `postgres` | `pgvector/pgvector:pg17` | 5432 | Primary store + pgvector/pg_trgm |
| `redis` | `redis:7-alpine` | 6379 | Cache and rate limiting |
| `backend` | `./backend` | 8000 | FastAPI API; runs migrations + admin bootstrap on boot |
| `frontend` | `./frontend` | 3000 | Next.js 15 (standalone) UI |

All four declare healthchecks; `frontend` waits for `backend` to be healthy, and
`backend` waits for `postgres` and `redis`. Postgres data, Redis data, and
user-uploaded files persist in named volumes (`postgres_data`, `redis_data`,
`backend_uploads`).

> **Upgrade note — Redis is now actually used.** The backend reads `REDIS_URL`
> (compose sets `redis://redis:6379/0`). Older builds ignored it, dialed
> `localhost:6379` inside the container, and silently fell back to in-process
> mode: per-worker caches, and **no rate limits or token budgets**. After
> upgrading, the `rate_limits` tiers and `cost_caps` in `config.yaml` are
> enforced, so review them before rolling out.

---

## Quick start (single host)

### One command

```bash
# Development / evaluation — ports on localhost, no TLS:
./setup.sh                 # add --seed to also load showcase demo data

# Production — Caddy TLS on 80/443, un-published DB ports, all cost /
# rate / sync knobs on. Requires HOSTNAME (DNS pointing at this host) and
# at least one cloud LLM provider key in .env.
./setup.sh --prod --hostname kb.example.com
# or: make prod HOSTNAME=kb.example.com
```

The default mode will:

1. Create `.env` from `.env.example` and `config.yaml` from `config.example.yaml`
   (only if they do not already exist).
2. Generate `SESSION_SECRET` and a Fernet `ENCRYPTION_KEY` into `.env` if unset.
3. Build the images and start all services.
4. Wait for the backend `/api/health` endpoint (migrations + admin bootstrap run during boot).
5. Optionally seed demo data (`--seed`).

The **`--prod`** mode does the same, plus: uses `config.prod.example.yaml`
as the template (production-safe defaults for cost caps, rate limits, sync
concurrency, JSON logs), refuses to boot without `--hostname` and at least
one cloud LLM provider key in `.env`, and applies `docker-compose.prod.yml`
which un-publishes the postgres/redis/backend/frontend ports and fronts
everything with Caddy on 80/443 (auto-Let's-Encrypt). Prints a
"before-going-live" checklist covering the last few operator decisions
(cost ceiling, OIDC issuer, backup profile, encryption-key rotation).

On first boot (empty `users` table), the backend creates a default admin user
(`admin@nexus.local`) and prints the API key to stdout. Retrieve it with:

```bash
docker compose logs backend | grep "API key"
```

Open `http://localhost:3000` — the frontend redirects to a **setup page** where you
paste the key. The key is shown only once; save it or create new keys later in
Profile → API Keys.

### Or step by step

```bash
cp .env.example .env
cp config.example.yaml config.yaml

# Generate secrets (or let setup.sh do it):
echo "SESSION_SECRET=$(openssl rand -hex 32)" >> .env
echo "ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env

docker compose up -d --build      # migrations + admin bootstrap run on backend boot
curl -fsS http://localhost:8000/api/health
docker compose logs backend | grep "API key"   # first boot only — save the key
```

Add demo data at any time:

```bash
make seed        # == docker compose exec -T backend python -m scripts.seed_showcase_data
```

---

## Configuration

Nexus separates **secrets** (in `.env`, git-ignored) from **behaviour**
(in `config.yaml`, git-ignored). Both are seeded from the checked-in
`*.example` templates.

### `.env` — secrets and ports

| Variable | Required | Notes |
|----------|----------|-------|
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | yes | Change the password before exposing the DB |
| `SESSION_SECRET` | yes | Auto-generated by `setup.sh` |
| `ENCRYPTION_KEY` | yes | Fernet key; encrypts source-credential fields (`bot_token`, `api_token`, `service_account_json`, …) in `data_sources.config` at rest. Applied at `SourcesRepository.create/update` and reversed at `SyncScheduler._sync_source` before connector configure. Migration 010 seals existing rows. To rotate: set `ENCRYPTION_KEYS=new,old` (comma-separated), let writes re-seal with the new key, then drop `old`. |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY` | one | Whichever providers you route to in `config.yaml` |
| `NEXT_PUBLIC_API_URL` | for remote | Public URL of the backend; baked into the frontend **at build time** |
| `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | for SSO | Google/Okta/Azure AD |
| `SLACK_APP_TOKEN` / `SLACK_BOT_TOKEN` | for Slack | Only if using the Slack connector |

> Provider routing, search tuning, auth, and instance settings are edited in the
> UI (**Settings**, admin-only) and hot-reloaded — you rarely edit `config.yaml`
> by hand after the first boot. See [`config.example.yaml`](config.example.yaml)
> for the full annotated reference.

### `config.yaml` — provider routing & search

Each LLM capability (`embed`, `distill`, `rerank`, `synthesize`) is routed
independently to a provider and model. Secrets are referenced with
`${VAR}` / `${VAR:-default}` substitution so they stay in `.env`.

---

## Going to production

A single-host `docker compose` deployment is production-viable behind a reverse
proxy. Beyond `setup.sh`, do the following before exposing it publicly:

1. **Set strong secrets.** Replace the default `POSTGRES_PASSWORD`; confirm
   `SESSION_SECRET` and `ENCRYPTION_KEY` are unique to this instance.
2. **Set the public API URL.** `NEXT_PUBLIC_API_URL` is compiled into the client
   bundle, so set it in `.env` **before building**:

   ```bash
   echo "NEXT_PUBLIC_API_URL=https://api.kb.example.com" >> .env
   docker compose build frontend && docker compose up -d frontend
   ```

3. **Terminate TLS at a reverse proxy** (Caddy, nginx, or Traefik) in front of
   ports 3000/8000. Example Caddyfile:

   ```
   kb.example.com      { reverse_proxy localhost:3000 }
   api.kb.example.com  { reverse_proxy localhost:8000 }
   ```

4. **Lock down CORS.** In **Settings → Server** (or `config.yaml`
   `server.cors_origins`), set the allowed origin to your frontend URL and set
   `app.url` to the public UI URL so generated links resolve.
5. **Do not publish the database ports.** For a public host, remove the
   `postgres`/`redis` `ports:` mappings from `docker-compose.yml` so they are
   reachable only on the internal Docker network.
6. **Configure a real identity provider** under **Settings → Authentication**
   (OIDC). `auth.oidc_issuer` turns on JWT validation — the backend fetches
   the issuer's JWKS with a 1-hour cache and verifies the token signature,
   issuer, and audience (RS256/ES256) via `python-jose`. Users are
   auto-provisioned on first login by the `email` claim, assigned
   `auth.default_role`. Bearer tokens must be passed as `Authorization: Bearer <jwt>`.

---

## Operations

```bash
make logs                       # tail all services
docker compose logs -f backend  # one service
make db-shell                   # psql into Postgres
docker compose ps               # health/status of every service
```

**Health checks**

- Backend: `GET /api/health` → `{"status":"ok"}`
- Compose: `docker compose ps` shows each service's health state.

**Observability (opt-in)**

```bash
docker compose --profile observability up -d
# Prometheus: http://localhost:9090
# Grafana:    http://localhost:3001  (admin / admin — override GRAFANA_ADMIN_PASSWORD)
```

Prometheus scrapes the backend's `/metrics` endpoint (9 `nexus_`-prefixed
metrics — query latency, LLM latency + tokens, cache hit rates, DB pool
state, active syncs, sync errors, community rebuild). Grafana comes with a
pre-provisioned dashboard and 5 starter alert rules:

- `/query` p95 latency > 8 s (5 min)
- LLM provider 429 rate > 5% (5 min)
- DB pool > 80% checked out (3 min)
- Community rebuild running > 5 min
- Sync error rate per source type (visualisation, no alert)

Structured JSON logs are opt-in via `LOG_FORMAT=json` in `.env` (default
stays human-readable). `extra=` fields on log calls become top-level keys —
plays cleanly with Grafana Loki.

**Backups** (Postgres holds all durable state)

Ship a dedicated backup container with GFS rotation, optional at-rest encryption, and optional S3 push:

```bash
docker compose --profile backup up -d     # scheduled backups
make backup                                # run one on demand
make restore FROM=<file-in-nexus_backups-volume>
```

`docker compose --profile backup up -d` starts a small Alpine container running `crond`. The default schedule is **03:00 UTC daily** (`BACKUP_SCHEDULE=0 3 * * *`). Each run does `pg_dump --format=custom` into the `nexus_backups` named volume, optionally `age`-encrypts the file when `BACKUP_ENCRYPTION_KEY` is set (recipient/public key), and optionally `rclone` pushes to any S3-compatible endpoint when `BACKUP_S3_*` env is populated. Retention is GFS (grandfather-father-son): **7 daily + 4 weekly + 6 monthly** by default (`BACKUP_RETENTION_{DAILY,WEEKLY,MONTHLY}` override).

**Restore drill** — `make restore FROM=nexus-2026-09-15T03-00-00Z.dump` decrypts if needed, then runs `pg_restore -j 4 --clean --if-exists` into the live DB. **This wipes and recreates every object.** Keep the `age` identity (private key `AGE-SECRET-KEY-…`) somewhere separate from the backups themselves — losing it is losing the backups.

Manual fallback if you want to inspect an archive before restoring:

```bash
# Copy the file out of the named volume onto the host
docker compose --profile backup run --rm -v $(pwd):/out backup \
  sh -c "cp /backups/<file> /out/"

# Inspect the pg_dump table of contents
pg_restore -l ./<file>
```

**Reference RTO/RPO**: With scheduled nightly backups + optional S3 push, RPO ≈ 24 h (worst case, all local disks lost between two runs), RTO ≈ 5–15 min for a 10 GB DB on the reference VPS. For tighter RPO, add WAL streaming to a hot standby — out of scope for the single-box target, doable via any streaming-replication guide.

Uploaded custom-source files live in the `backend_uploads` volume — include it in the same offsite push, or accept that a restore rebuilds it from re-syncing sources.

**Retention** for query and audit logs is automatic: the backend purges rows hourly per `app.query_log_retention_days` / `app.audit_log_retention_days`.

---

## Upgrades

```bash
git pull
docker compose build
docker compose up -d          # backend re-runs `alembic upgrade head` on boot
```

Migrations are forward-only and idempotent, so a rolling `up -d` applies any new
schema automatically. Take a database backup before upgrading production.

**Migration 013 (stored tsvector + full-text indexes)** rewrites every
embedding table during boot to add a generated `content_tsv` column, then
indexes it. The rewrite holds an exclusive lock, so search *and* sync are
blocked on those tables until the migration commits, and the backend isn't
ready until then (measured: ~18 s per 70 MB of embedding data). Tables grow
~50%. On a large corpus, upgrade in a maintenance window; see
[Migration 013](docs/wiki/03_database.md#migration-013--stored-tsvector--full-text-indexes-on-embedding-content).

---

## Troubleshooting

| Symptom | Likely cause / fix |
|---------|--------------------|
| `backend` unhealthy on first boot | Migration or DB connection error — `docker compose logs backend`. Confirm `postgres` is healthy. |
| Frontend redirects to `/setup` | No API key in browser storage. Paste the key from `docker compose logs backend \| grep "API key"`. If the key was lost, connect to the DB and create a new user/key, or `make clean && ./setup.sh` to start fresh. |
| Frontend loads but calls fail (CORS/404) | `NEXT_PUBLIC_API_URL` was wrong at **build** time. Fix `.env`, then `docker compose build frontend && up -d frontend`. |
| `config.yaml` mounted as a directory | It must exist as a file before `up`. Run `./setup.sh` or `cp config.example.yaml config.yaml`. |
| "LLM provider not configured" error | Each capability (embed, distill, rerank, synthesize) must be explicitly set in `config.yaml` — there are no hardcoded defaults. Set provider and model for each, then `docker compose restart backend`. |
| Answers are empty / provider errors | No provider key set, or `config.yaml` routes to a model you have no key for. Set the key in `.env`, `docker compose restart backend`. |
| Sync stuck in `running` | The watchdog resets stale syncs on restart and after `app.stale_sync_timeout_minutes`. |

---

## Agent playbook

Fully non-interactive sequence for an automation agent on a fresh clone:

```bash
cd DieKG
./setup.sh                                             # idempotent; generates secrets, builds, migrates, bootstraps admin
curl -fsS http://localhost:8000/api/health              # -> {"status":"ok"}
curl -fsS http://localhost:8000/api/setup/status        # -> {"has_users":true,"app_name":"Nexus"}

# Extract the bootstrap API key from logs
API_KEY=$(docker compose logs backend 2>&1 | grep -oP 'API key:\s+\K\S+')

# Verify auth works
curl -fsS -H "DK-API-Key: $API_KEY" http://localhost:8000/api/me
```

Guardrails for agents:

- **Never commit `.env` or `config.yaml`** — both are git-ignored and hold
  secrets. Provider keys and Slack tokens belong only in `.env` (or the DB via
  the UI), never in tracked files.
- `setup.sh` is safe to re-run; it will not clobber existing secrets or config.
- The bootstrap admin key is printed **only on first boot** (when the `users`
  table is empty). Subsequent boots skip bootstrap silently.
- To reset everything (destroys data): `make clean` then `./setup.sh`.
