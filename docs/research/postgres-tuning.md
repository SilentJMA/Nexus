# Production Postgres + pgvector Configuration Guide

## 1. pgvector HNSW Index Tuning

### Parameters Overview

| Parameter | Default | Role | Set At |
|-----------|---------|------|--------|
| `m` | 16 | Max bi-directional links per node (graph density) | Index creation (immutable) |
| `ef_construction` | 64 | Search width during index build (build quality) | Index creation (immutable) |
| `ef_search` | 40 | Dynamic candidate list size at query time (recall dial) | Session/GUC (tunable) |

### Recommended Values by Scale

| Scale | m | ef_construction | ef_search | Notes |
|-------|---|-----------------|-----------|-------|
| 100K vectors | 16 | 64 | 40-100 | Defaults work well; index builds in seconds |
| 1M vectors | 16-24 | 128 | 100-200 | Increase ef_construction for better graph quality |
| 10M vectors | 16-24 | 128-200 | 100-400 | Higher ef_search for recall; parallel build essential |
| 100M vectors | 16 | 64-128 | 100 | Partition by tenant/type; keep m moderate |

**Key rules:**
- `ef_construction` >= 2 * `m` (minimum requirement)
- `ef_search` >= k (the number of nearest neighbors requested)
- Above ~1024 dimensions, increasing `m` beyond 16 gives diminishing recall returns
- Lean on `ef_search` (tunable at runtime) rather than `m` (fixed at build time) for recall tuning

### Recall vs Latency Tradeoff (ef_search)

Benchmarks on 10M vectors, 1536 dimensions (AWS m7g instance, 64 concurrent clients):

| ef_search | TPS | Relative Speed |
|-----------|-----|----------------|
| 20 | 28,798 | Fastest (lower recall) |
| 100 | ~8,000 | Good balance |
| 400 | ~2,500 | High recall |
| 800 | 1,265 | Highest recall (slow) |

### Memory Consumption

**HNSW index size formula (rough estimate):**

```
Index memory ~ N * D * 4 bytes * 2
```

Where N = number of vectors, D = dimensions, and 2x accounts for graph overhead (neighbor lists, metadata).

**Examples (1536 dimensions):**

| Vectors | Table Size | Index Size | Total |
|---------|-----------|------------|-------|
| 100K | ~600 MB | ~1.2 GB | ~1.8 GB |
| 1M | ~6 GB | ~12 GB | ~18 GB |
| 10M | ~39 GB | ~38 GB | ~77 GB |
| 100M | ~390 GB | ~8 GB* | ~398 GB* |

*100M figure from production report using quantization; unquantized would be ~380 GB index.

**Precise build memory formula** (from pgvector source):
```
Per-element memory = MAXALIGN(sizeof(HnswElementData))
  + (avgLevel + 1) * sizeof(HnswNeighborArrayPtr)
  + MAXALIGN(HNSW_NEIGHBOR_ARRAY_SIZE(layer0_m))
  + avgLevel * MAXALIGN(HNSW_NEIGHBOR_ARRAY_SIZE(m))
```

Where `layer0_m = 2 * m` and `avgLevel = 1 / ln(m)`.

### Quantization (Storage Reduction)

| Type | Storage Savings | Recall Impact | Use Case |
|------|----------------|---------------|----------|
| halfvec (float16) | 50% | < 1% on normalized embeddings | Default for production |
| Binary quantization | 32x | Significant degradation | Pre-filtering only |

### pgvector-Specific GUC Parameters

```sql
-- Query-time recall dial (main production knob)
SET hnsw.ef_search = 100;

-- Filtered search mode (use when combining WHERE + vector search)
SET hnsw.iterative_scan = 'relaxed_order';  -- or 'strict_order'

-- Cap worst-case scan cost
SET hnsw.max_scan_tuples = 10000;

-- Memory allocation during scanning
SET hnsw.scan_mem_multiplier = 1;
```

---

## 2. PostgreSQL Configuration for Vector Workloads

### Memory Configuration

#### Small (16 GB RAM, up to 1M vectors)

```ini
shared_buffers = '4GB'              # 25% of RAM
work_mem = '64MB'                   # Conservative; vector sorts benefit from more
maintenance_work_mem = '2GB'        # Index builds need this
effective_cache_size = '12GB'       # 75% of RAM (tells planner about OS cache)
```

#### Medium (64 GB RAM, 1M-10M vectors)

```ini
shared_buffers = '16GB'             # 25% of RAM
work_mem = '256MB'                  # Higher for vector operations
maintenance_work_mem = '4GB'        # Minimum for large HNSW builds
effective_cache_size = '48GB'       # 75% of RAM
```

#### Large (256 GB RAM, 10M-100M vectors)

```ini
shared_buffers = '32GB'             # 12.5% (diminishing returns above 32GB)
work_mem = '512MB'                  # Per-query memory for sorts/hashes
maintenance_work_mem = '8GB'        # Aggressive for parallel index builds
effective_cache_size = '192GB'      # 75% of RAM
```

### Parallelism Settings

```ini
# Index build parallelism (pgvector 0.6.0+)
max_parallel_maintenance_workers = 4      # Small/medium systems
# max_parallel_maintenance_workers = 16   # Large systems (match CPU cores)

# Query parallelism
max_parallel_workers_per_gather = 4       # For parallel seq scans
max_parallel_workers = 8                  # Total parallel worker pool

# Checkpoint tuning (heavy write workloads)
checkpoint_completion_target = 0.9
checkpoint_timeout = '15min'              # Reduce I/O spikes
```

### Critical Warning: maintenance_work_mem

If `maintenance_work_mem` is under 1 GB and you have millions of vectors, you will hit the **disk-based build path**, which is 10-50x slower. Always set this per-session before index builds:

```sql
SET maintenance_work_mem = '4GB';
CREATE INDEX CONCURRENTLY idx_embedding ON documents
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 128);
```

### Sizing Rules of Thumb

- **Memory**: 4 GB base + 0.5 GB per million vectors
- **Storage**: 2-3x the raw vector data size (table + indexes)
- **CPU**: 0.1 vCPU per 100 QPS sustained

---

## 3. Index Build Time and Strategies

### Build Time Benchmarks

| Scale | Dimensions | Build Mode | Time | Configuration |
|-------|-----------|------------|------|---------------|
| 100K | 1536 | Single-threaded | ~2 min | m=16, ef_construction=64 |
| 1M | 1536 | Single-threaded | ~87 min | m=16, ef_construction=200 |
| 1M | 1536 | Parallel (pgvector 0.6.0+) | ~9.5 min | 9x speedup |
| 10M | 768 | Single-threaded | 24+ hours | 4 CPU, 16 GB (too small) |
| 10M | 1536 | Parallel (adequate RAM) | ~45 min | 16+ cores, 8 GB maint_work_mem |

### Parallel Index Builds (pgvector 0.6.0+)

```sql
-- Set parallelism before build
SET max_parallel_maintenance_workers = 7;
SET maintenance_work_mem = '4GB';

-- Standard build (locks table for writes)
CREATE INDEX idx_embedding ON documents
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 128);

-- Concurrent build (no write lock, slower, requires extra pass)
CREATE INDEX CONCURRENTLY idx_embedding ON documents
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 128);
```

**Parallel build delivers 10x-30x speedup** over single-threaded. SIMD optimizations in recent pgvector versions add another 2-5x.

### CREATE INDEX CONCURRENTLY

Use `CONCURRENTLY` in production to avoid blocking writes:
- Takes ~2x longer than a regular index build
- Requires two table scans instead of one
- Cannot be run inside a transaction
- If it fails, leaves an INVALID index that must be dropped manually
- Monitor with: `SELECT * FROM pg_stat_progress_create_index;`

### Partial Indexes

Use partial indexes when only a subset of vectors needs fast search:

```sql
-- Index only active documents
CREATE INDEX idx_active_embeddings ON documents
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 128)
  WHERE status = 'active';

-- Index by tenant for multi-tenant systems
CREATE INDEX idx_tenant_a_embeddings ON documents
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 128)
  WHERE tenant_id = 'tenant_a';
```

**When to use partial indexes:**
- Multi-tenant systems (one index per tenant)
- Status-filtered queries (active/archived)
- Document type segmentation
- When full index exceeds available memory

### Partitioning Strategy

For 10M+ vectors, partition the table:

```sql
CREATE TABLE documents (
    id UUID,
    embedding vector(1536),
    doc_type TEXT,
    created_at TIMESTAMPTZ
) PARTITION BY LIST (doc_type);

CREATE TABLE documents_articles PARTITION OF documents FOR VALUES IN ('article');
CREATE TABLE documents_notes PARTITION OF documents FOR VALUES IN ('note');
-- Each partition gets its own HNSW index (smaller, faster to build/rebuild)
```

---

## 4. Backup Strategies

### Tool Comparison

| Feature | pg_dump | pgBackRest | WAL-G |
|---------|---------|------------|-------|
| Backup type | Logical | Physical (files + WAL) | Physical (files + WAL) |
| PITR | No | Yes | Yes |
| Incremental | No | Yes (diff + incr) | Yes |
| Parallel | Limited | Yes | Yes |
| Compression | gzip | gzip, lz4, zstd | lz4, zstd, brotli |
| Encryption | No | OpenSSL built-in | S3 server-side |
| S3 support | Manual | Native | Native (designed for cloud) |
| Delta restore | No | Yes (changed blocks only) | No |
| Best for | Small DBs, schema export | Production single-cluster | Cloud-native, multi-DB |

### pg_dump (Development / Schema Backups)

```bash
# Full logical backup (small databases only)
pg_dump -Fc -Z 9 -j 4 -f backup.dump mydb

# Schema-only backup (always useful alongside physical backups)
pg_dump --schema-only -f schema.sql mydb
```

**Limitations for vector workloads:** Slow for large tables; no PITR; restoring 10M+ vectors takes hours.

### pgBackRest (Recommended for Production)

#### Setup

```ini
# /etc/pgbackrest/pgbackrest.conf
[cerebras-kg]
pg1-path=/var/lib/postgresql/data

[global]
repo1-path=/var/lib/pgbackrest
repo1-retention-full=2
repo1-retention-diff=7
repo1-cipher-pass=<encryption-passphrase>
repo1-cipher-type=aes-256-cbc
compress-type=zstd
compress-level=3
process-max=4

[global:archive-push]
compress-type=lz4
compress-level=1
```

```ini
# postgresql.conf
archive_mode = on
archive_command = 'pgbackrest --stanza=cerebras-kg archive-push %p'
wal_level = replica
max_wal_senders = 3
```

#### Backup Schedule

```bash
# Initialize stanza
pgbackrest --stanza=cerebras-kg stanza-create

# Full backup (weekly)
pgbackrest --stanza=cerebras-kg --type=full backup

# Differential backup (daily)
pgbackrest --stanza=cerebras-kg --type=diff backup

# Verify backup integrity
pgbackrest --stanza=cerebras-kg check
```

#### Point-in-Time Recovery

```bash
# Restore to specific timestamp
pgbackrest --stanza=cerebras-kg --type=time \
  --target="2026-08-31 14:30:00" \
  --target-action=promote restore
```

### Docker Volume Backup Patterns

#### Option A: pgBackRest in Sidecar Container

```yaml
# docker-compose.yml
services:
  postgres:
    image: pgvector/pgvector:pg16
    volumes:
      - pgdata:/var/lib/postgresql/data
      - pgbackrest-conf:/etc/pgbackrest
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD}

  pgbackrest:
    image: pgbackrest/pgbackrest:latest
    volumes:
      - pgdata:/var/lib/postgresql/data:ro
      - pgbackrest-repo:/var/lib/pgbackrest
      - pgbackrest-conf:/etc/pgbackrest
    # Runs backup on schedule via cron or external orchestrator

volumes:
  pgdata:
  pgbackrest-repo:
  pgbackrest-conf:
```

#### Option B: Volume Snapshot + WAL Archive

```bash
# 1. Checkpoint to ensure consistency
docker exec postgres psql -c "SELECT pg_start_backup('snapshot', true);"

# 2. Snapshot the Docker volume
docker run --rm -v pgdata:/source -v /backups:/backup alpine \
  tar czf /backup/pgdata-$(date +%Y%m%d).tar.gz -C /source .

# 3. Stop backup mode
docker exec postgres psql -c "SELECT pg_stop_backup();"
```

#### Option C: pg_dump for Small Deployments

```bash
docker exec postgres pg_dump -Fc -Z 9 mydb > /backups/mydb-$(date +%Y%m%d).dump
```

---

## 5. Monitoring

### pg_stat_statements Setup

```sql
-- Enable in postgresql.conf
-- shared_preload_libraries = 'pg_stat_statements'

CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Top slow vector queries
SELECT query, calls, mean_exec_time, total_exec_time, rows
FROM pg_stat_statements
WHERE query ILIKE '%<->%' OR query ILIKE '%<=>%' OR query ILIKE '%<#>%'
ORDER BY mean_exec_time DESC
LIMIT 20;

-- Queries consuming most total time
SELECT query, calls, total_exec_time / 1000 AS total_seconds,
       mean_exec_time AS avg_ms
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 10;
```

### pgvector-Specific Metrics to Watch

```sql
-- Index sizes (HNSW indexes should fit in shared_buffers + OS cache)
SELECT indexrelname, pg_size_pretty(pg_relation_size(indexrelid)) AS size
FROM pg_stat_user_indexes
WHERE indexrelname LIKE '%hnsw%' OR indexrelname LIKE '%embedding%'
ORDER BY pg_relation_size(indexrelid) DESC;

-- Index health: check for invalid indexes (failed CONCURRENTLY builds)
SELECT indexrelname, indisvalid, indisready
FROM pg_index JOIN pg_class ON pg_class.oid = indexrelid
WHERE NOT indisvalid;

-- Table bloat (frequent updates cause bloat in vector tables)
SELECT schemaname, relname, n_live_tup, n_dead_tup,
       ROUND(n_dead_tup::numeric / NULLIF(n_live_tup, 0) * 100, 1) AS dead_pct
FROM pg_stat_user_tables
WHERE n_dead_tup > 1000
ORDER BY n_dead_tup DESC;

-- Index scan usage (confirm HNSW is being used, not seq scans)
SELECT indexrelname, idx_scan, idx_tup_read, idx_tup_fetch
FROM pg_stat_user_indexes
ORDER BY idx_scan DESC;

-- Monitor ongoing index builds
SELECT * FROM pg_stat_progress_create_index;
```

### Prometheus postgres_exporter

#### Setup

```yaml
# docker-compose.yml addition
  postgres-exporter:
    image: prometheuscommunity/postgres-exporter:latest
    environment:
      DATA_SOURCE_NAME: "postgresql://monitor:${MONITOR_PASSWORD}@postgres:5432/mydb?sslmode=disable"
    ports:
      - "9187:9187"
    volumes:
      - ./postgres-exporter-queries.yml:/etc/queries.yml
    command:
      - '--extend.query-path=/etc/queries.yml'
```

#### Custom Queries for pgvector

```yaml
# postgres-exporter-queries.yml
pg_vector_index_size:
  query: |
    SELECT indexrelname AS index_name,
           pg_relation_size(indexrelid) AS size_bytes
    FROM pg_stat_user_indexes
    WHERE indexrelname LIKE '%hnsw%' OR indexrelname LIKE '%ivfflat%'
  metrics:
    - index_name:
        usage: "LABEL"
    - size_bytes:
        usage: "GAUGE"
        description: "Size of vector indexes in bytes"

pg_vector_query_performance:
  query: |
    SELECT COUNT(*) AS vector_query_count,
           AVG(mean_exec_time) AS avg_latency_ms,
           MAX(mean_exec_time) AS max_latency_ms
    FROM pg_stat_statements
    WHERE query LIKE '%<->%' OR query LIKE '%<=>%' OR query LIKE '%<#>%'
  metrics:
    - vector_query_count:
        usage: "GAUGE"
    - avg_latency_ms:
        usage: "GAUGE"
    - max_latency_ms:
        usage: "GAUGE"

pg_dead_tuple_ratio:
  query: |
    SELECT relname AS table_name,
           n_dead_tup AS dead_tuples,
           n_live_tup AS live_tuples,
           CASE WHEN n_live_tup > 0
                THEN ROUND(n_dead_tup::numeric / n_live_tup * 100, 2)
                ELSE 0 END AS dead_pct
    FROM pg_stat_user_tables
    WHERE n_live_tup > 1000
  metrics:
    - table_name:
        usage: "LABEL"
    - dead_tuples:
        usage: "GAUGE"
    - live_tuples:
        usage: "GAUGE"
    - dead_pct:
        usage: "GAUGE"
```

### Key Alerts

| Alert | Condition | Severity |
|-------|-----------|----------|
| Vector query latency spike | avg_latency_ms > 50ms (p95) | Warning |
| Vector query latency critical | avg_latency_ms > 200ms (p95) | Critical |
| Invalid index exists | COUNT(indisvalid = false) > 0 | Critical |
| Dead tuple ratio high | dead_pct > 20% | Warning (run VACUUM) |
| Disk usage > 80% | disk_used_pct > 80 | Warning |
| Disk usage > 90% | disk_used_pct > 90 | Critical |
| Shared buffers hit ratio low | blks_hit / (blks_hit + blks_read) < 0.95 | Warning |
| Connection count near limit | numbackends > max_connections * 0.8 | Warning |
| WAL archiving lag | last_archived_time > 5 min ago | Warning |
| Replication lag | replay_lag > 1 min | Critical |
| Index build stalled | progress unchanged for 30 min | Warning |

---

## 6. Connection Pooling

### Architecture Decision

| Approach | Best For | Avoid When |
|----------|----------|------------|
| SQLAlchemy AsyncIO pool | Single FastAPI instance, simple setup | Multiple workers/instances |
| PgBouncer (transaction mode) | Multiple app instances, high concurrency | Need prepared statements (pre-1.21) |
| Supavisor | Supabase deployments | Self-hosted without Supabase |

### PgBouncer Configuration (Recommended for Production)

```ini
# pgbouncer.ini
[databases]
mydb = host=postgres port=5432 dbname=mydb

[pgbouncer]
listen_port = 6432
listen_addr = 0.0.0.0
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt

pool_mode = transaction
default_pool_size = 20              # 2-4x CPU cores of DB server
min_pool_size = 5
reserve_pool_size = 5
reserve_pool_timeout = 3

max_client_conn = 1000              # Accept many app connections
max_db_connections = 50             # Cap actual PG connections

# PgBouncer 1.21+ : re-enable prepared statements
max_prepared_statements = 200

# Timeouts
server_idle_timeout = 300
client_idle_timeout = 0
query_timeout = 30
```

### Pool Sizing Formula

```
default_pool_size = min(
    db_cpu_cores * 2-4,
    max_connections - reserved_superuser_connections - monitoring_connections
)

# Example: 8-core DB server, max_connections=100
# default_pool_size = min(32, 100 - 3 - 2) = 32
```

**Total connection budget:**
```
Total PG connections = (FastAPI instances * pool_size_per_instance)
                     + (Celery workers * pool_per_worker)
                     + monitoring + superuser_reserved

# Example: 3 FastAPI + 2 Celery
# = (3 * 10) + (2 * 8) + 2 + 3 = 51
# Set max_connections >= 51
```

### FastAPI + SQLAlchemy + PgBouncer Setup

```python
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool

# With PgBouncer: use NullPool (PgBouncer handles pooling)
engine = create_async_engine(
    "postgresql+asyncpg://user:pass@pgbouncer:6432/mydb",
    poolclass=NullPool,
    connect_args={
        "statement_cache_size": 0,           # Required for PgBouncer < 1.21
        "prepared_statement_cache_size": 0,  # Disable LRU fallback too
    },
)

# With PgBouncer 1.21+ : can re-enable statement caching
engine_modern = create_async_engine(
    "postgresql+asyncpg://user:pass@pgbouncer:6432/mydb",
    poolclass=NullPool,
    connect_args={
        "statement_cache_size": 100,  # Match max_prepared_statements
    },
)

async_session = async_sessionmaker(engine, expire_on_commit=False)
```

### FastAPI + SQLAlchemy Without PgBouncer (Simple Setup)

```python
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

engine = create_async_engine(
    "postgresql+asyncpg://user:pass@postgres:5432/mydb",
    pool_size=10,           # Base connections
    max_overflow=20,        # Burst capacity (total max = 30)
    pool_timeout=30,        # Wait time for connection from pool
    pool_recycle=1800,      # Recycle connections every 30 min
    pool_pre_ping=True,     # Verify connection liveness
)

async_session = async_sessionmaker(engine, expire_on_commit=False)
```

### Monitoring PgBouncer Health

```sql
-- Connect to PgBouncer admin console
-- Key health check: cl_waiting should be near zero
SHOW POOLS;

-- Connection states
SHOW CLIENTS;
SHOW SERVERS;

-- Performance stats
SHOW STATS;
```

---

## Quick Reference: Production Checklist

### Before Going Live

- [ ] Set `maintenance_work_mem >= 2GB` before building HNSW indexes
- [ ] Use `CREATE INDEX CONCURRENTLY` to avoid blocking writes
- [ ] Verify HNSW indexes are valid: `SELECT * FROM pg_index WHERE NOT indisvalid`
- [ ] Enable `pg_stat_statements` extension
- [ ] Set `ef_search` based on recall requirements (start at 100, benchmark)
- [ ] Use halfvec (float16) if embeddings are normalized (50% storage savings)
- [ ] Configure pgBackRest with WAL archiving for PITR
- [ ] Test restore procedure before going live
- [ ] Set up PgBouncer in transaction mode for multi-instance deployments
- [ ] Configure postgres_exporter with custom vector query metrics
- [ ] Set alerts for index health, query latency, and disk usage
- [ ] Benchmark with production-like data volume before launch

### Performance Targets

| Metric | Target | Action if Exceeded |
|--------|--------|--------------------|
| Vector search p50 | < 5ms | Increase ef_search gradually |
| Vector search p99 | < 50ms | Check index residency in RAM |
| Index build (1M vectors) | < 15 min | Increase parallelism + maintenance_work_mem |
| Shared buffer hit ratio | > 95% | Increase shared_buffers or add RAM |
| Dead tuple ratio | < 10% | Tune autovacuum, reduce update frequency |
| Connection wait time | < 100ms | Increase pool size or add PgBouncer |

---

## Sources

- [Neon: Optimize pgvector search](https://neon.com/docs/ai/ai-vector-search-optimization)
- [ParadeDB: Tuning pgvector Performance](https://www.paradedb.com/learn/postgresql/tuning-pgvector)
- [AWS: Accelerate HNSW indexing with pgvector](https://aws.amazon.com/blogs/database/accelerate-hnsw-indexing-and-searching-with-pgvector-on-amazon-aurora-postgresql-compatible-edition-and-amazon-rds-for-postgresql/)
- [Crunchy Data: HNSW Indexes with pgvector](https://www.crunchydata.com/blog/hnsw-indexes-with-postgres-and-pgvector)
- [Neon: pgvector 30x faster index build](https://neon.com/blog/pgvector-30x-faster-index-build-for-your-vector-embeddings)
- [Supabase: pgvector 0.6.0 fast builds](https://supabase.com/blog/pgvector-fast-builds)
- [Scaling PostgreSQL to 100M+ Vectors](https://dev.to/elpic/scaling-postgresql-to-100m-vectors-production-optimization-guide-5fo8)
- [Scaling pgvector: Memory, Quantization, and Index Build Strategies](https://dev.to/philip_mcclarence_2ef9475/scaling-pgvector-memory-quantization-and-index-build-strategies-8m2)
- [pgvector HNSW memory estimation (GitHub PR #765)](https://github.com/pgvector/pgvector/pull/765)
- [pgBackRest vs Barman vs WAL-G (2026)](https://www.pistack.xyz/posts/pgbackrest-vs-barman-vs-wal-g-self-hosted-postgresql-backup-guide-2026/)
- [pgBackRest PITR in Docker](https://dataegret.com/2025/12/pgbackrest-pitr-in-docker-a-simple-demo/)
- [prometheus-community/postgres_exporter](https://github.com/prometheus-community/postgres_exporter)
- [asyncpg + PgBouncer Prepared Statement Trap](https://goldlapel.com/grounds/connection-pooling/asyncpg-pgbouncer-prepared-statement-trap)
- [PgBouncer Transaction Pool Mode](https://stackharbor.com/en/knowledge-base/pgbouncer-transaction-pool-advanced/)
- [Postgres Connection Pool Sizing](https://www.rabinarayanpatra.com/blogs/postgres-connection-pool-pgbouncer-survival-guide)
