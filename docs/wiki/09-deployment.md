# Deployment Guide

## Docker Compose (Recommended)

The project ships with a `docker-compose.yml` that runs all four services.

### Services

| Service | Image | Port | Purpose |
|---------|-------|------|---------|
| `postgres` | `pgvector/pgvector:pg17` | 5432 | Database with pgvector + pg_trgm |
| `redis` | `redis:7-alpine` | 6379 | Caching layer |
| `backend` | Custom build | 8000 | FastAPI API server |
| `frontend` | Custom build | 3000 | Next.js web application |

### Quick Start

```bash
# 1. Clone and configure
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge

# 2. Create config files
cp .env.example .env
cp config.example.yaml config.yaml

# 3. Edit .env with your secrets
#    - POSTGRES_PASSWORD (set something strong)
#    - OPENAI_API_KEY
#    - ANTHROPIC_API_KEY

# 4. Edit config.yaml with your provider models

# 5. Start everything
make up          # or: docker compose up -d

# 6. Run database migrations
make migrate     # or: docker compose exec backend alembic upgrade head

# 7. Check health
curl http://localhost:8000/api/health
# → {"status": "ok"}

# 8. Open the UI
open http://localhost:3000
```

### Volumes

| Volume | Purpose |
|--------|---------|
| `postgres_data` | Persistent database storage |
| `redis_data` | Redis persistence (optional) |

### Health Checks

Both `postgres` and `redis` services have Docker health checks configured (5s interval, 5 retries). The `backend` service waits for both to be healthy before starting.

## Database Initialization

The `docker/postgres/init.sql` script runs on first container start:
- Creates the `pgvector` extension
- Creates the `pg_trgm` extension

After the container is up, run Alembic migrations to create the application schema:

```bash
make migrate
```

## Production Hardening

### Database

- Use a managed PostgreSQL service (AWS RDS, Google Cloud SQL, etc.)
- Enable SSL connections: `database.url: postgresql+asyncpg://user:pass@host:5432/diekg?ssl=require`
- Set appropriate `pool_size` and `max_overflow` for your load
- Schedule regular backups
- Tune pgvector HNSW parameters for your data size:
  - `m` — Max connections per node (default 16, increase for better recall)
  - `ef_construction` — Build-time search width (default 64, increase for better recall)

### Backend

- Run behind a reverse proxy (nginx, Caddy, or cloud load balancer)
- Set `server.cors_origins` to your actual domain(s)
- Set `server.log_level` to `warning` in production
- Use Docker secrets or a vault for API keys
- Configure rate limiting at the proxy level
- Set `uvicorn --workers N` for multi-process mode (N = CPU cores)

### Frontend

- Build with `npm run build` and serve with `npm start` or a static hosting service
- Set `NEXT_PUBLIC_API_URL` to your backend's production URL
- Enable CDN caching for static assets

### Authentication

For production OIDC:

```yaml
auth:
  oidc_issuer: https://accounts.google.com        # or your IdP
  oidc_audience: your-client-id
  oidc_jwks_url: https://www.googleapis.com/oauth2/v3/certs
```

The OIDC validation in `backend/app/api/auth.py` needs to be implemented (currently stubbed).

### Monitoring

- Health endpoint: `GET /api/health`
- FastAPI auto-generates OpenAPI docs at `/docs` (disable in production with `docs_url=None`)
- Monitor sync status via `data_sources.sync_status` and `data_sources.last_error`
- Track query latency and token usage for cost management

## Infrastructure Options

### Minimal (Single VPS)

```
VPS (4 CPU, 8GB RAM)
├── Docker Compose
│   ├── postgres (1GB RAM)
│   ├── redis (256MB RAM)
│   ├── backend (1GB RAM)
│   └── frontend (512MB RAM)
└── Caddy (reverse proxy + auto-TLS)
```

### Scalable (Cloud)

```
Load Balancer
├── Backend (N instances, stateless)
├── Frontend (CDN + static hosting)
├── Managed PostgreSQL (pgvector extension)
└── Managed Redis (ElastiCache / Memorystore)
```

### Kubernetes

The Docker images work in K8s. You would need:
- Deployments for backend and frontend
- ConfigMap for `config.yaml`
- Secrets for API keys and database credentials
- Service + Ingress for routing
- PersistentVolumeClaim for PostgreSQL (or use a managed DB)
