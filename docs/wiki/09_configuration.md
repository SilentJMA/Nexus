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

```yaml
# Server settings
server:
  host: "0.0.0.0"
  port: 8000
  debug: false

# Database connection
database:
  url: ${DATABASE_URL:-postgresql+asyncpg://diekg:diekg@localhost:5432/diekg}

# LLM Provider routing — each capability independently configurable
providers:
  embed:
    provider: openai                    # Provider name (openai, anthropic, ollama)
    model: text-embedding-3-small       # Model identifier
    api_key: ${OPENAI_API_KEY}          # API key (use env var substitution)
  distill:
    provider: anthropic
    model: claude-sonnet-4-20250514
    api_key: ${ANTHROPIC_API_KEY}
  rerank:
    provider: openai
    model: gpt-4o-mini
    api_key: ${OPENAI_API_KEY}
  synthesize:
    provider: anthropic
    model: claude-sonnet-4-20250514
    api_key: ${ANTHROPIC_API_KEY}

# Search pipeline tuning
search:
  top_k: 20                            # Candidates passed to reranker
  rrf_k: 60                            # RRF fusion constant
  retriever_weights:
    vector: 1.0
    fulltext: 0.8
    thread_summary: 0.6
    slack_fts: 0.5
    wiki_vector: 0.9
    code: 0.7

# Authentication
auth:
  api_key_enabled: true
  oidc:
    enabled: false
    provider: google                    # google, okta, azure
    client_id: ${OIDC_CLIENT_ID}
    client_secret: ${OIDC_CLIENT_SECRET}
    issuer_url: ${OIDC_ISSUER_URL}

# Redis cache
redis:
  url: ${REDIS_URL:-redis://localhost:6379/0}
```

### Pydantic Models

The configuration is validated via Pydantic models ([config.py:32-70](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L32-L70)):

| Model | Fields | Description |
|-------|--------|-------------|
| `Settings` | `server`, `database`, `providers`, `auth`, `redis` | Top-level config container |
| `ProviderModelConfig` | `provider`, `model`, `api_key`, `base_url` | Per-capability provider settings |
| `ProvidersConfig` | `embed`, `distill`, `rerank`, `synthesize` | All 4 capability mappings |
| `AuthConfig` | `api_key_enabled`, `oidc` | Auth method configuration |
| `DatabaseConfig` | `url` | Database connection string |
| `ServerConfig` | `host`, `port`, `debug` | Server binding |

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
| `DATABASE_URL` | No | PostgreSQL connection string (default in docker-compose) |
| `REDIS_URL` | No | Redis connection string (default in docker-compose) |
| `DK_CONFIG_PATH` | No | Override config.yaml location |
| `OIDC_CLIENT_ID` | If using OIDC | OIDC provider client ID |
| `OIDC_CLIENT_SECRET` | If using OIDC | OIDC provider client secret |
| `OIDC_ISSUER_URL` | If using OIDC | OIDC provider issuer URL |

### Docker Compose Variables

The `docker-compose.yml` passes environment variables to containers ([docker-compose.yml:10-17](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L10-L17)):

| Variable | Container | Default |
|----------|-----------|---------|
| `POSTGRES_USER` | postgres | `diekg` |
| `POSTGRES_PASSWORD` | postgres | `diekg` |
| `POSTGRES_DB` | postgres | `diekg` |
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
| `backend` | Built from `./backend` | `8000:8000` | `./config.yaml:/app/config.yaml` | — |
| `frontend` | Built from `./frontend` | `3000:3000` | — | — |

### Startup Order

The `depends_on` configuration ensures services start in order:
1. PostgreSQL starts first (with `init.sql` running pgvector + pg_trgm extensions)
2. Redis starts in parallel with PostgreSQL
3. Backend waits for PostgreSQL and Redis health checks
4. Frontend starts after backend is available

### Named Volumes

| Volume | Purpose |
|--------|---------|
| `pgdata` | PostgreSQL data persistence across container restarts |
| `redis-data` | Redis AOF/RDB persistence |

Sources: [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62)
<!-- END:AUTOGEN diekg_09_configuration_docker -->

---

<!-- BEGIN:AUTOGEN diekg_09_configuration_production -->
## Production Deployment

### Database Hardening

- Change default PostgreSQL credentials from `diekg/diekg`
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

- Implement real OIDC JWT validation in `_validate_oidc_token()` (currently stubbed)
- Rotate API keys regularly via the Profile > API Keys page
- Enable audit logging and monitor the `audit_log` table

### Frontend Deployment

- Build the production bundle: `cd frontend && npm run build`
- Serve via `next start` or export as static files behind a CDN
- Set `NEXT_PUBLIC_API_URL` to the production backend URL
- Enable HTTP/2 and compression in your reverse proxy

### Redis Configuration

- Set `maxmemory` and `maxmemory-policy allkeys-lru` for cache eviction
- Enable Redis persistence (`appendonly yes`) if cache warmth matters across restarts
- Consider Redis Sentinel or Cluster for high availability

Sources: [docker-compose.yml:1-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/docker-compose.yml#L1-L62), [config.py:1-84](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/config.py#L1-L84)
<!-- END:AUTOGEN diekg_09_configuration_production -->

---
