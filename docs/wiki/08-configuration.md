# Configuration Guide

## Overview

DieKG uses a layered configuration approach:

1. **`config.yaml`** — Primary configuration file for providers, auth, database, and server settings
2. **`.env`** — Environment variables for secrets and Docker Compose overrides
3. **Environment variables** — Direct OS env vars or container-injected values

## config.yaml

The main configuration file. Located at the project root by default; override the path with `DK_CONFIG_PATH` env var.

### Full Reference

```yaml
# LLM Provider routing — each capability maps to a provider + model
providers:
  embed:
    provider: openai                    # openai | anthropic | ollama
    model: text-embedding-3-large       # Model identifier
    api_key: ${OPENAI_API_KEY}          # Env var substitution
    base_url: ""                        # Custom endpoint (for proxies, Azure, etc.)
  distill:
    provider: anthropic
    model: claude-sonnet-5
    api_key: ${ANTHROPIC_API_KEY}
  rerank:
    provider: openai
    model: gpt-4o-mini
    api_key: ${OPENAI_API_KEY}
  synthesize:
    provider: anthropic
    model: claude-sonnet-5
    api_key: ${ANTHROPIC_API_KEY}

# Authentication configuration
auth:
  api_key: ""                           # Legacy single API key (deprecated)
  oidc_issuer: ""                       # OIDC provider URL (e.g., https://accounts.google.com)
  oidc_audience: ""                     # Expected JWT audience claim
  oidc_jwks_url: ""                     # JWKS endpoint for token verification

# Database connection
database:
  url: postgresql+asyncpg://postgres:postgres@localhost:5432/diekg
  pool_size: 10                         # Connection pool size
  max_overflow: 20                      # Max connections above pool_size

# Server settings
server:
  host: 0.0.0.0
  port: 8000
  cors_origins:                         # Allowed CORS origins
    - http://localhost:3000
  log_level: info                       # debug | info | warning | error
```

### Environment Variable Substitution

Values in `config.yaml` support `${VAR}` and `${VAR:default}` syntax:

```yaml
api_key: ${OPENAI_API_KEY}              # Required — keeps ${OPENAI_API_KEY} if unset
api_key: ${OPENAI_API_KEY:sk-default}   # With default value
```

The substitution is recursive — it works in nested dicts and lists too.

### Implementation

`backend/app/config.py`:
- `_substitute_env_vars()` recursively processes YAML values
- `load_settings()` reads YAML, substitutes, validates via Pydantic
- All config sections are Pydantic models with sensible defaults
- Settings class uses `env_prefix = "CK_"` for direct env var overrides

## .env File

Used by Docker Compose and optionally by the backend. Create from the example:

```bash
cp .env.example .env
```

### Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_DB` | `diekg` | PostgreSQL database name |
| `POSTGRES_USER` | `ck_user` | PostgreSQL username |
| `POSTGRES_PASSWORD` | `ck_password` | PostgreSQL password |
| `POSTGRES_PORT` | `5432` | PostgreSQL host port |
| `REDIS_PORT` | `6379` | Redis host port |
| `BACKEND_PORT` | `8000` | Backend API host port |
| `FRONTEND_PORT` | `3000` | Frontend host port |
| `OPENAI_API_KEY` | — | OpenAI API key (for embeddings) |
| `ANTHROPIC_API_KEY` | — | Anthropic API key (for synthesis) |
| `DK_CONFIG_PATH` | `../config.yaml` | Path to config.yaml |

## Frontend Environment

Next.js uses `NEXT_PUBLIC_*` prefix for client-side variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend API base URL |

## Configuration Precedence

1. Direct environment variables (highest priority)
2. `config.yaml` with env var substitution
3. Pydantic model defaults (lowest priority)

## Typical Setups

### Local Development (no Docker)

```bash
# Terminal 1: Start Postgres + Redis manually or via Docker
docker compose up -d postgres redis

# Terminal 2: Backend
export OPENAI_API_KEY=sk-...
export ANTHROPIC_API_KEY=sk-ant-...
make backend-dev

# Terminal 3: Frontend
make frontend-dev
```

### Docker Compose (full stack)

```bash
cp .env.example .env
# Edit .env with your API keys
cp config.example.yaml config.yaml
# Edit config.yaml with your provider settings
make up
```

### Production

Key changes for production deployment:
- Set strong `POSTGRES_PASSWORD`
- Use a managed PostgreSQL instance (update `database.url`)
- Set real OIDC configuration in `auth.*`
- Restrict `server.cors_origins` to your domain
- Set `server.log_level` to `warning` or `error`
- Use Docker secrets or a vault for API keys instead of env vars
