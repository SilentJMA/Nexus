# Deployment Hardening for DieKG

Companion to [postgres-tuning.md](./postgres-tuning.md), which covers HNSW index
parameters, Postgres memory sizing, backup strategies, monitoring queries, and
connection pooling in detail. This document focuses on Docker Compose production
configuration, hybrid query performance, Redis tuning, and operational hardening
that the tuning guide does not cover.

---

## 1. Docker Compose Production Configuration

The current `docker-compose.yml` lacks resource limits, restart policies, and
several production-critical settings. Below is a hardened overlay.

### docker-compose.prod.yml

```yaml
# Usage: docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

services:
  postgres:
    image: pgvector/pgvector:pg17
    restart: unless-stopped
    shm_size: '256mb'                          # Default 64mb is too small for parallel sorts
    deploy:
      resources:
        limits:
          cpus: '4'
          memory: 8G
        reservations:
          cpus: '2'
          memory: 4G
    command:
      - postgres
      - -c
      - shared_buffers=2GB
      - -c
      - effective_cache_size=6GB
      - -c
      - work_mem=64MB
      - -c
      - maintenance_work_mem=2GB
      - -c
      - max_parallel_maintenance_workers=4
      - -c
      - max_parallel_workers_per_gather=2
      - -c
      - max_parallel_workers=4
      - -c
      - max_connections=100
      - -c
      - shared_preload_libraries=pg_stat_statements
      - -c
      - checkpoint_completion_target=0.9
      - -c
      - checkpoint_timeout=15min
      - -c
      - wal_level=replica
      - -c
      - max_wal_size=2GB
      - -c
      - min_wal_size=512MB
      - -c
      - random_page_cost=1.1                   # SSD storage
      - -c
      - effective_io_concurrency=200           # SSD storage
      - -c
      - log_min_duration_statement=500         # Log queries > 500ms
      - -c
      - log_checkpoints=on
      - -c
      - log_lock_waits=on
      - -c
      - idle_in_transaction_session_timeout=60000   # Kill idle-in-txn after 60s
      - -c
      - statement_timeout=30000                     # Kill queries after 30s
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./docker/postgres/init.sql:/docker-entrypoint-initdb.d/init.sql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-ck_user} -d ${POSTGRES_DB:-diekg}"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 30s                        # Give PG time to start
    logging:
      driver: json-file
      options:
        max-size: "50m"
        max-file: "5"

  redis:
    image: redis:7-alpine
    restart: unless-stopped
    deploy:
      resources:
        limits:
          cpus: '1'
          memory: 1G
        reservations:
          memory: 256M
    command:
      - redis-server
      - --maxmemory
      - 768mb
      - --maxmemory-policy
      - allkeys-lru
      - --save
      - "900 1"                                # RDB snapshot: after 900s if >= 1 key changed
      - --save
      - "300 100"                              # After 300s if >= 100 keys changed
      - --appendonly
      - "no"                                   # Cache-only; no AOF persistence needed
      - --tcp-backlog
      - "511"
      - --timeout
      - "300"                                  # Close idle connections after 5 min
      - --tcp-keepalive
      - "60"
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 10s
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

  backend:
    restart: unless-stopped
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 4G
        reservations:
          cpus: '1'
          memory: 1G
    environment:
      # Inherit from base compose, add production overrides
      UVICORN_WORKERS: "4"                     # Match CPU limit
      UVICORN_TIMEOUT_KEEP_ALIVE: "65"         # > load balancer timeout (typically 60s)
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
      interval: 15s
      timeout: 5s
      retries: 3
      start_period: 20s
    logging:
      driver: json-file
      options:
        max-size: "50m"
        max-file: "5"

  frontend:
    restart: unless-stopped
    deploy:
      resources:
        limits:
          cpus: '1'
          memory: 1G
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:3000"]
      interval: 15s
      timeout: 5s
      retries: 3
      start_period: 15s
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

volumes:
  pgdata:
    driver: local
  redis_data:
    driver: local
```

### Key decisions

| Setting | Why |
|---------|-----|
| `shm_size: 256mb` | Parallel query workers and hash joins use `/dev/shm`. The Docker default of 64 MB causes "could not resize shared memory segment" errors under load. |
| `restart: unless-stopped` | Auto-restart on crash or host reboot, but honor explicit `docker compose stop`. |
| `start_period` on healthchecks | Prevents false-positive unhealthy during startup. Postgres can take 10-20s on first boot (initdb). |
| `max-size` / `max-file` on logging | Without these, container logs grow unbounded and fill the disk. |
| `random_page_cost=1.1` + `effective_io_concurrency=200` | Correct for SSD. Default values (4.0 and 1) bias the planner toward sequential scans, which hurts HNSW index usage. |

### Volume backup

Named volumes (`pgdata`, `redis_data`) persist data across container restarts.
For backup, see the pgBackRest sidecar pattern in postgres-tuning.md Section 4.
At minimum, schedule a daily `pg_dump` via cron on the host:

```bash
# /etc/cron.d/diekg-backup
0 3 * * * root docker exec -u postgres diekg-postgres-1 \
  pg_dump -Fc -Z 9 diekg > /backups/diekg-$(date +\%Y\%m\%d).dump 2>&1
```

---

## 2. Hybrid Query Performance (Vector + Full-Text)

### The hybrid query pattern

DieKG combines cosine similarity search with GIN full-text search. The typical
query shape is:

```sql
-- Reciprocal Rank Fusion of vector + full-text results
WITH vector_results AS (
  SELECT id, 1 - (embedding <=> $1::vector) AS score
  FROM chunks
  WHERE project_id = $2
  ORDER BY embedding <=> $1::vector
  LIMIT 20
),
fts_results AS (
  SELECT id, ts_rank_cd(search_vector, websearch_to_tsquery('english', $3)) AS score
  FROM chunks
  WHERE project_id = $2
    AND search_vector @@ websearch_to_tsquery('english', $3)
  ORDER BY score DESC
  LIMIT 20
)
SELECT COALESCE(v.id, f.id) AS id,
       COALESCE(v.score, 0) * 0.7 + COALESCE(f.score, 0) * 0.3 AS combined_score
FROM vector_results v
FULL OUTER JOIN fts_results f USING (id)
ORDER BY combined_score DESC
LIMIT 10;
```

### EXPLAIN ANALYZE patterns to watch for

```sql
-- Run with ANALYZE, BUFFERS, and SETTINGS to see actual I/O
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT id, embedding <=> $1::vector AS distance
FROM chunks
WHERE project_id = $2
ORDER BY embedding <=> $1::vector
LIMIT 10;
```

**Good plan** -- uses index:
```
Limit
  ->  Index Scan using idx_chunks_embedding_hnsw on chunks
        Order By: (embedding <=> $1)
        Filter: (project_id = $2)
        Rows Removed by Filter: 5
        Buffers: shared hit=1234
```

**Bad plan** -- sequential scan:
```
Limit
  ->  Sort
        Sort Key: (embedding <=> $1)
        ->  Seq Scan on chunks
              Filter: (project_id = $2)
              Buffers: shared hit=50000 read=12000   <-- high read count
```

Common causes of seq scan instead of HNSW:
- `ef_search` not set (defaults to 40, but planner may still reject index)
- Missing `SET hnsw.iterative_scan = 'relaxed_order'` when the query has a WHERE filter
- Table statistics stale -- run `ANALYZE chunks`
- `random_page_cost` too high (default 4.0 penalizes index scans on SSD)

### Filtered vector search (critical for multi-tenant)

pgvector 0.8+ supports iterative scan, which handles WHERE clauses with HNSW:

```sql
-- Enable iterative scan for filtered queries
SET hnsw.iterative_scan = 'relaxed_order';

-- Cap scan depth to bound worst-case latency
SET hnsw.max_scan_tuples = 20000;

-- Now the planner can use HNSW even with WHERE project_id = ...
SELECT id, embedding <=> $1::vector AS distance
FROM chunks
WHERE project_id = $2
ORDER BY embedding <=> $1::vector
LIMIT 10;
```

Without iterative scan, pgvector scans the full HNSW graph first and then
applies the WHERE filter as a post-filter. If the target project is a small
fraction of the total data, most HNSW results get discarded and recall drops.

### IVFFlat vs HNSW decision matrix

| Factor | HNSW | IVFFlat |
|--------|------|---------|
| Recall at same speed | Higher (typically 95-99%) | Lower (90-95%) |
| Build time | Slower (10-50x) | Faster |
| Index size | 2-3x table size | 1-1.5x table size |
| Insert performance | O(log N) per insert | O(1) append, but needs periodic retraining |
| Update-heavy workloads | Good (graph adapts) | Bad (stale centroids degrade recall) |
| Best for DieKG | Yes -- documents are mostly appended, rarely bulk-updated | Only if index build time is a constraint |

**Recommendation for DieKG**: Use HNSW. The 100K-500K scale is comfortably
within HNSW's sweet spot. IVFFlat only makes sense if you need to rebuild
indexes very frequently (e.g., full re-embedding runs) and can tolerate lower
recall.

### Partial indexes for multi-tenant scoping

If certain projects have disproportionate query volume, create dedicated partial
indexes:

```sql
-- High-traffic project gets its own index
CREATE INDEX CONCURRENTLY idx_chunks_embedding_project_42
  ON chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 100)
  WHERE project_id = 42;

-- The query planner automatically picks the partial index when
-- WHERE project_id = 42 is present
```

Trade-off: each partial index is a separate HNSW graph, so total index storage
grows. For 10+ active projects, a single full index with iterative scan is more
practical.

### Partitioning

For 500K+ embeddings with clear tenant boundaries:

```sql
CREATE TABLE chunks (
    id UUID DEFAULT gen_random_uuid(),
    project_id INTEGER NOT NULL,
    content TEXT,
    embedding vector(1536),
    search_vector tsvector,
    created_at TIMESTAMPTZ DEFAULT now()
) PARTITION BY HASH (project_id);

-- Create 8 partitions (tune based on project count)
CREATE TABLE chunks_p0 PARTITION OF chunks FOR VALUES WITH (MODULUS 8, REMAINDER 0);
CREATE TABLE chunks_p1 PARTITION OF chunks FOR VALUES WITH (MODULUS 8, REMAINDER 1);
-- ... through chunks_p7

-- Each partition gets its own indexes (smaller, faster to build/rebuild)
-- Postgres creates these automatically if you define them on the parent:
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 100);
CREATE INDEX ON chunks USING gin (search_vector);
```

Hash partitioning distributes evenly. Use LIST partitioning if you need to drop
entire projects (detach partition is instant vs DELETE which is slow and bloats).

---

## 3. Operational Hardening

### Connection limits and timeouts

```sql
-- postgresql.conf (or via docker command flags as shown above)

-- Hard limit: max_connections should account for all consumers
-- Formula: app_pool + celery_workers + monitoring + superuser_reserved
max_connections = 100

-- Kill queries that run longer than 30 seconds
statement_timeout = '30s'

-- Kill sessions idle in a transaction for more than 60 seconds
-- Prevents long-held locks and connection leaks
idle_in_transaction_session_timeout = '60s'

-- Lock wait timeout: don't let queries wait forever for a lock
lock_timeout = '10s'
```

For the FastAPI backend (SQLAlchemy async pool):

```python
engine = create_async_engine(
    DATABASE_URL,
    pool_size=10,
    max_overflow=10,
    pool_timeout=30,          # Raise after 30s if no connection available
    pool_recycle=1800,        # Recycle connections every 30 min
    pool_pre_ping=True,       # Detect stale connections
    connect_args={
        "server_settings": {
            "statement_timeout": "30000",       # 30s per query
            "lock_timeout": "10000",            # 10s lock wait
            "idle_in_transaction_session_timeout": "60000",
        }
    },
)
```

### Autovacuum tuning for vector tables

Vector tables with frequent inserts and occasional deletes need aggressive
autovacuum to prevent bloat:

```sql
-- Per-table autovacuum settings for the chunks table
ALTER TABLE chunks SET (
    autovacuum_vacuum_scale_factor = 0.05,      -- Trigger at 5% dead tuples (default 20%)
    autovacuum_analyze_scale_factor = 0.02,      -- Re-analyze at 2% changes (default 10%)
    autovacuum_vacuum_cost_delay = 2,            -- Less throttling (default 2ms, but set explicitly)
    autovacuum_vacuum_cost_limit = 1000          -- Higher budget (default 200)
);
```

### WAL archiving for point-in-time recovery

Minimum viable WAL archiving without pgBackRest (for smaller deployments):

```sql
-- postgresql.conf
wal_level = replica
archive_mode = on
archive_command = 'test ! -f /archive/%f && cp %p /archive/%f'
archive_timeout = 300        -- Force archive every 5 min even with low write volume
```

Add a volume mount in docker-compose:

```yaml
  postgres:
    volumes:
      - pgdata:/var/lib/postgresql/data
      - wal_archive:/archive
```

### Monitoring checklist

Key metrics to watch beyond what postgres-tuning.md Section 5 covers:

| Metric | Query / Source | Alert Threshold |
|--------|---------------|-----------------|
| Cache hit ratio | `SELECT sum(blks_hit)::float / sum(blks_hit + blks_read) FROM pg_stat_database` | < 0.95 warning, < 0.90 critical |
| Active connections | `SELECT count(*) FROM pg_stat_activity WHERE state = 'active'` | > 80% of max_connections |
| Longest running query | `SELECT max(now() - query_start) FROM pg_stat_activity WHERE state = 'active'` | > 30s |
| Replication slot lag | `SELECT slot_name, pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) FROM pg_replication_slots` | > 1 GB |
| Table bloat ratio | See postgres-tuning.md Section 5 | > 20% dead tuples |
| Redis memory usage | `redis-cli INFO memory \| grep used_memory_human` | > 90% of maxmemory |
| Redis eviction rate | `redis-cli INFO stats \| grep evicted_keys` | Sustained > 100/s |
| Redis hit rate | `keyspace_hits / (keyspace_hits + keyspace_misses)` | < 0.80 |

### Health check script

```bash
#!/bin/bash
# deploy/healthcheck.sh -- run from cron every minute

set -euo pipefail

DB_CONTAINER="diekg-postgres-1"
REDIS_CONTAINER="diekg-redis-1"

# Postgres: check connection and basic query
docker exec "$DB_CONTAINER" pg_isready -U ck_user -d diekg || exit 1

# Postgres: check for long-running queries
LONG_QUERIES=$(docker exec "$DB_CONTAINER" psql -U ck_user -d diekg -tAc \
  "SELECT count(*) FROM pg_stat_activity WHERE state = 'active' AND now() - query_start > interval '60 seconds'")
if [ "$LONG_QUERIES" -gt 0 ]; then
  echo "WARNING: $LONG_QUERIES queries running longer than 60s"
fi

# Redis: check ping and memory
docker exec "$REDIS_CONTAINER" redis-cli ping > /dev/null || exit 1

REDIS_MEM=$(docker exec "$REDIS_CONTAINER" redis-cli INFO memory | grep used_memory_rss: | cut -d: -f2 | tr -d '\r')
echo "Redis RSS: $REDIS_MEM bytes"
```

---

## 4. Redis Configuration for Caching Layer

### Memory policy

DieKG uses Redis for two purposes:

1. **Search result caching** -- cache vector search results keyed by query hash
2. **Rate limiting** -- sliding window counters per API key

```
# Recommended redis.conf settings (passed via command flags in docker-compose)

maxmemory 768mb
maxmemory-policy allkeys-lru          # Evict least-recently-used keys when full

# Persistence: RDB snapshots only (cache is reconstructible)
save 900 1
save 300 100
appendonly no

# Connection management
timeout 300                            # Close idle connections after 5 min
tcp-keepalive 60                       # Detect dead connections
maxclients 1000                        # Enough for all app workers
```

### Why `allkeys-lru` and not `volatile-lru`

`volatile-lru` only evicts keys with a TTL set. If any keys are inserted
without a TTL (a common bug), they accumulate and eventually prevent eviction
entirely, causing OOM. `allkeys-lru` evicts any key, which is safer for a
cache-only deployment.

### TTL strategy

```python
# backend/cache.py -- example TTL tiers

CACHE_TTLS = {
    "search_results": 300,        # 5 min -- results may change as docs are ingested
    "document_metadata": 3600,    # 1 hour -- rarely changes
    "project_config": 1800,       # 30 min
    "rate_limit_window": 60,      # 1 min sliding window
    "embedding_model_info": 86400 # 24 hours -- effectively static
}
```

### Redis memory sizing

For 100K-500K cached search results with an average value size of 2 KB:

```
500K keys * 2 KB = ~1 GB uncompressed
With Redis overhead (pointers, dict entries): ~1.5 GB
```

768 MB `maxmemory` means Redis will start evicting at roughly 300-400K cached
results. This is fine -- LRU eviction keeps the hot set in memory. If hit rate
drops below 80%, increase `maxmemory` or the container memory limit.

### Redis Sentinel or Cluster

For the 50-200 concurrent user target, a single Redis instance is sufficient.
Redis handles 100K+ ops/sec on modest hardware. Consider Sentinel (for HA
failover) only when downtime tolerance is under 5 minutes. Redis Cluster is
overkill at this scale.

---

## 5. FastAPI Backend Hardening

### Uvicorn production settings

```dockerfile
# backend/Dockerfile -- production entrypoint
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "4", \
     "--timeout-keep-alive", "65", \
     "--limit-concurrency", "200", \
     "--limit-max-requests", "10000", \
     "--access-log"]
```

| Setting | Value | Rationale |
|---------|-------|-----------|
| `--workers 4` | Match CPU cores available to the container | |
| `--timeout-keep-alive 65` | Must exceed any upstream load balancer's idle timeout (usually 60s) to prevent premature connection drops | |
| `--limit-concurrency 200` | Cap in-flight requests to prevent memory exhaustion during embedding calls | |
| `--limit-max-requests 10000` | Recycle workers to prevent memory leaks from accumulating | |

### Request timeout middleware

```python
import asyncio
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

class TimeoutMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, timeout: float = 30.0):
        super().__init__(app)
        self.timeout = timeout

    async def dispatch(self, request, call_next):
        try:
            return await asyncio.wait_for(call_next(request), timeout=self.timeout)
        except asyncio.TimeoutError:
            return JSONResponse({"detail": "Request timeout"}, status_code=504)
```

### Graceful shutdown

Ensure in-flight requests complete before the container stops:

```yaml
# docker-compose.prod.yml
  backend:
    stop_grace_period: 30s       # Wait up to 30s for graceful shutdown
```

Uvicorn handles SIGTERM by default: it stops accepting new connections and waits
for in-flight requests to finish.

---

## 6. Security Hardening Checklist

- [ ] Change default Postgres password (`ck_password` in docker-compose is a dev default)
- [ ] Use Docker secrets or a `.env` file with restricted permissions (chmod 600)
- [ ] Do not expose Postgres port (5432) to the host in production -- only the backend container needs access
- [ ] Do not expose Redis port (6379) to the host -- same reason
- [ ] Set `POSTGRES_PASSWORD` via `POSTGRES_PASSWORD_FILE` with Docker secrets
- [ ] Enable SSL for Postgres connections (`ssl = on` in postgresql.conf)
- [ ] Use a read-only Postgres user for search queries; write user only for ingestion
- [ ] Set `requirepass` on Redis if the network is not fully isolated
- [ ] Rate-limit the API at the reverse proxy level (nginx/Caddy) in addition to app-level

### Network isolation in Docker Compose

```yaml
# docker-compose.prod.yml -- add network segmentation

networks:
  frontend:                      # Frontend <-> Backend only
  backend:                       # Backend <-> Postgres, Redis

services:
  postgres:
    networks:
      - backend
    ports: []                    # Remove host port binding

  redis:
    networks:
      - backend
    ports: []                    # Remove host port binding

  backend:
    networks:
      - frontend
      - backend

  frontend:
    networks:
      - frontend
```

---

## Quick Reference: Production Launch Checklist

### Infrastructure

- [ ] Docker Compose production overlay applied (`-f docker-compose.prod.yml`)
- [ ] Resource limits set on all containers
- [ ] `shm_size` increased for Postgres container (>= 256 MB)
- [ ] Log rotation configured (`max-size`, `max-file`)
- [ ] Health checks have `start_period` to avoid false positives
- [ ] Named volumes on a durable filesystem (not tmpfs)
- [ ] Backup cron job or pgBackRest sidecar configured

### Postgres

- [ ] `shared_buffers` = 25% of container memory limit
- [ ] `effective_cache_size` = 75% of container memory limit
- [ ] `maintenance_work_mem` >= 2 GB (for HNSW index builds)
- [ ] `random_page_cost` = 1.1 (SSD storage)
- [ ] `statement_timeout` and `idle_in_transaction_session_timeout` set
- [ ] `pg_stat_statements` loaded
- [ ] HNSW indexes validated (`SELECT * FROM pg_index WHERE NOT indisvalid`)
- [ ] `hnsw.iterative_scan = 'relaxed_order'` set for filtered queries
- [ ] Autovacuum tuned for vector tables (lower scale factors)

### Redis

- [ ] `maxmemory` set (768 MB is a good start for this scale)
- [ ] `maxmemory-policy` = `allkeys-lru`
- [ ] Persistence = RDB snapshots only (no AOF for cache-only use)
- [ ] `timeout` set to close idle connections

### Application

- [ ] Uvicorn workers = container CPU limit
- [ ] `--timeout-keep-alive` > load balancer idle timeout
- [ ] `--limit-concurrency` set to prevent overload
- [ ] `stop_grace_period` >= 30s for graceful shutdown
- [ ] Default passwords changed
- [ ] Postgres and Redis ports not exposed to host network
- [ ] Network segmentation applied (frontend/backend networks)

---

## Sources

- [Docker Compose deploy resources](https://docs.docker.com/reference/compose-file/deploy/#resources)
- [Postgres 17 runtime config](https://www.postgresql.org/docs/17/runtime-config.html)
- [pgvector iterative scan](https://github.com/pgvector/pgvector#iterative-index-scans)
- [Redis maxmemory policies](https://redis.io/docs/latest/develop/reference/eviction/)
- [Uvicorn deployment](https://www.uvicorn.org/deployment/)
- See also: [postgres-tuning.md](./postgres-tuning.md) for HNSW parameters, memory sizing, pgBackRest setup, monitoring queries, and PgBouncer configuration
