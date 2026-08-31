# Code Embedding Research: CocoIndex for Enterprise Knowledge Bases

**Date:** 2026-08-31
**Context:** Evaluating CocoIndex as the code-embedding layer for an enterprise knowledge base inspired by Cerebras Knowledge (15K+ queries/day, repos up to 40GB+).

---

## 1. CocoIndex Overview

**Repository:** [cocoindex-io/cocoindex](https://github.com/cocoindex-io/cocoindex)
**License:** Apache 2.0
**Stars:** ~11.4K | **Forks:** ~893 | **Commits:** 2,044+
**Language:** Rust core, Python API (3.10-3.13)
**Install:** `pip install -U cocoindex`

CocoIndex is an incremental data pipeline engine for AI. Its core abstraction is `Target = F(Source)` -- you declare the desired target state, and the engine maintains synchronization, reprocessing only deltas. The Rust core provides parallel processing and failure isolation; the Python layer exposes a declarative API for defining sources, transformations, and targets.

### Related Projects
- **cocoindex-code** -- lightweight AST-based code search CLI for coding agents (70% token reduction)
- **realtime-codebase-indexing** -- reference example for tree-sitter + pgvector code indexing

---

## 2. Architecture and API

### Pipeline Structure

```python
import cocoindex as coco
from cocoindex.targets import postgres

@coco.fn(memo=True)
async def process_file(file, table):
    text = await file.read_text()
    language = detect_code_language(filename=str(file.file_path.path.name))
    chunks = _splitter.split(text, chunk_size=1000, min_chunk_size=300,
                             chunk_overlap=300, language=language)
    id_gen = IdGenerator()
    await coco.map(process_chunk, chunks, file.file_path.path, id_gen, table)

@coco.fn
async def process_chunk(chunk, filename, id_gen, table):
    embedding = await coco.use_context(EMBEDDER).embed(chunk.text)
    table.declare_row(row=CodeEmbedding(
        id=await id_gen.next_id(chunk.text),
        filename=str(filename),
        code=chunk.text,
        embedding=embedding,
        start_line=chunk.start.line,
        end_line=chunk.end.line,
    ))
```

### Key Components
| Component | Role |
|-----------|------|
| `RecursiveSplitter` | Tree-sitter AST-aware chunking with configurable sizes |
| `@coco.fn(memo=True)` | Hash-based memoization -- skips unchanged files/chunks |
| `mount_table_target` | pgvector table with idempotent upserts and orphan cleanup |
| `declare_vector_index` | Creates pgvector index on embedding column |
| `EMBEDDER` context | Shared embedding model (default: `all-MiniLM-L6-v2`) |

### Data Model (per chunk row)
- `id` -- deterministic hash-based identifier
- `filename` -- source file path
- `code` -- chunk text content
- `embedding` -- vector (dimensionality depends on model)
- `start_line`, `end_line` -- source location for grounding

---

## 3. Language-Aware Chunking

### Tree-Sitter Integration
CocoIndex uses tree-sitter for syntax-aware code splitting. Chunks follow real code structure (functions, classes, blocks) rather than arbitrary line windows. The splitter tries coarse boundaries first (classes), then falls back to finer boundaries (methods, blocks) if chunks exceed the size limit.

### Supported Languages (25+)
Python, JavaScript, TypeScript, Rust, Go, Java, C, C++, C#, Kotlin, Swift, Scala, Fortran, Pascal, SQL, Shell, Markdown, YAML, JSON, CSS, HTML, and more. Unknown file types fall back to plain-text splitting.

### Chunking Parameters
| Parameter | Default | Purpose |
|-----------|---------|---------|
| `chunk_size` | 1000 | Target chunk size in characters |
| `min_chunk_size` | 300 | Minimum viable chunk size |
| `chunk_overlap` | 300 | Overlap between adjacent chunks |
| `language` | auto-detected | Override language detection |

### Multi-Granularity
A single file can generate multiple embeddings at different levels of specificity. Cerebras uses file-level and function-level records to enable both broad-context and precise retrieval.

---

## 4. Incremental Update Mechanism

This is CocoIndex's strongest feature for large repos.

### How It Works
1. **Content fingerprinting** -- each file and chunk is hashed
2. **Memoization** -- `@coco.fn(memo=True)` skips processing when both the file content and the function's code are unchanged
3. **Delta propagation** -- only changed chunks trigger re-embedding
4. **Orphan cleanup** -- `mount_table_target` deletes rows for removed files/chunks

### Update Scenarios
| Change | Action |
|--------|--------|
| File added | Only new file processed |
| File deleted | Corresponding rows removed |
| File edited | Only modified chunks re-embedded; unchanged chunks retain IDs and embeddings |
| No changes | Nothing happens (full skip) |

### Sync Metadata
CocoIndex stores synchronization state in Postgres alongside the embeddings. On each commit, it re-embeds and re-exports only changed chunks. This is particularly efficient because the sync state and embedding store share the same database -- no cross-system coordination needed.

### Live Mode
```bash
cocoindex update -L main    # filesystem watching, sub-second updates
```
In live mode (`live=True`), each file save costs one chunk re-embed, applied within about a second.

---

## 5. Postgres / pgvector Integration

### Setup
```bash
# Docker Compose (from CocoIndex examples)
docker compose -f dev/postgres.yaml up -d

# Environment
POSTGRES_URL="postgres://cocoindex:cocoindex@localhost/cocoindex"
```

### Table Management
```python
table = await postgres.mount_table_target(
    PG_DB, table_name=TABLE_NAME, ...
)
table.declare_vector_index(column="embedding")
```

CocoIndex handles schema creation, pgvector index, idempotent upserts, and orphan cleanup automatically.

### Querying
```python
query_vec = await embedder.embed(query)
rows = await conn.fetch(
    'SELECT filename, code FROM table ORDER BY embedding <=> $1 LIMIT $2',
    query_vec, top_k
)
```

The `<=>` operator is pgvector's cosine distance. For production, also consider hybrid search combining pgvector cosine similarity with Postgres full-text search (`tsvector`) for exact term matching.

---

## 6. Scale Considerations

### Known Benchmarks
- **Cold index of 622 files:** 43 seconds (Rust core)
- **Incremental update:** ~1 second per file save
- **Cerebras production:** Repos up to 40GB+, 15K queries/day across code + Slack + wikis

### Memory / LMDB
CocoIndex uses LMDB for memory-mapped local state. For very large codebases, you may hit `MDB_MAP_FULL` -- the fix is raising the LMDB map size. The Rust core handles parallel processing with failure isolation.

### Scaling Strategy for 40GB+ Repos
- **File-path allowlists/denylists** -- exclude generated code, vendored deps, binary files
- **Per-repo configuration** -- Cerebras uses team-submitted configs reviewed via PR
- **Incremental-only after cold start** -- the initial embed is expensive; subsequent runs are near-free
- **Embedding model choice matters** -- `all-MiniLM-L6-v2` is fast but low-dimensional (384d); consider `nomic-embed-text` (768d) or `text-embedding-3-small` for production

### Resource Estimates (rough)
| Repo Size | Files | Cold Index Time | Disk (embeddings) |
|-----------|-------|-----------------|-------------------|
| 1 GB | ~5K | ~5-10 min | ~500 MB |
| 10 GB | ~50K | ~1-2 hr | ~5 GB |
| 40 GB+ | ~200K+ | ~4-8 hr | ~20 GB+ |

These are rough estimates. Actual numbers depend heavily on file types (code vs binary), chunk sizes, and embedding model latency. The critical insight is that the cold start is a one-time cost; incremental updates are sub-second per changed file.

---

## 7. FastAPI Integration

CocoIndex ships examples showing FastAPI integration. The pattern uses FastAPI's lifespan to run the index in the background:

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI, Query

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start CocoIndex in live mode; blocks until first sweep completes
    flow = coco.App(...)
    await flow.start(live=True)      # READY signal when collection is queryable
    yield
    await flow.stop()

app = FastAPI(lifespan=lifespan)

@app.get("/search")
async def search(q: str = Query(...), limit: int = Query(5)):
    query_vec = await embedder.embed(q)
    rows = await conn.fetch(
        'SELECT filename, code, 1 - (embedding <=> $1) AS score '
        'FROM code_embeddings ORDER BY embedding <=> $1 LIMIT $2',
        query_vec, limit
    )
    return {"results": [dict(r) for r in rows]}
```

One process both keeps the collection current (watching for file changes) and answers queries. This is the recommended integration pattern.

### Per-Repo Configuration
```python
REPO_CONFIGS = {
    "cerebras-core": {
        "path": "/repos/cerebras-core",
        "included_patterns": ["**/*.py", "**/*.rs", "**/*.go"],
        "excluded_patterns": ["**/.*", "**/target", "**/node_modules", "**/vendor"],
        "chunk_size": 1000,
        "chunk_overlap": 300,
    },
    # ...
}
```

---

## 8. Alternatives Considered

### Tree-Sitter Based Chunkers

| Tool | Approach | Pros | Cons |
|------|----------|------|------|
| **Graphify** | Local tree-sitter graph, MCP | Zero code egress, typed graph | Limited to structure queries, no embedding pipeline |
| **Context+** | Tree-sitter + Ollama/OpenAI | 43 languages, local-first | No incremental sync |
| **Repomix** | Tree-sitter compression | 70% token reduction | Designed for context windows, not vector search |
| **libragen** | AST-aware code chunking | First-class chunking support | Newer, less battle-tested |

### Platform Solutions

| Tool | Approach | Pros | Cons |
|------|----------|------|------|
| **Sourcegraph** | Server-side code graph + Amp | Rich semantic data (symbols, refs, cross-repo) | SaaS/enterprise pricing, not embedding-focused |
| **Greptile** | Server-side repo indexing | API-first, answers natural language | Code egress to third party, cost at scale |

### Custom Solutions

| Approach | Pros | Cons |
|----------|------|------|
| **tree-sitter + LangChain** | Full control, many splitters | No incremental sync, must build pipeline |
| **tree-sitter + custom pgvector** | Minimal dependencies | Significant engineering for sync, orphan cleanup |
| **AST-only (no embeddings)** | Deterministic, no model cost | Cannot do semantic/natural-language search |

### Recommendation
CocoIndex is the strongest option for this use case because:
1. **Incremental sync is built-in** -- the hardest part of large-repo embedding at scale
2. **Postgres-native** -- sync metadata and vectors in one DB, matching our architecture
3. **Apache 2.0** -- no licensing concerns
4. **Production-validated** -- Cerebras runs it on 40GB+ repos at 15K queries/day
5. **Active maintenance** -- 11K+ stars, 2K+ commits, responsive maintainers

The main risk is LMDB memory limits on very large repos (mitigated by config tuning) and the cold-start time for initial embedding of massive repos.

---

## 9. Integration Plan (Recommended)

### Phase 1: Single Repo Prototype
1. Install CocoIndex: `pip install -U cocoindex`
2. Run Postgres + pgvector via Docker
3. Configure one repo with allowlist/denylist
4. Run cold index, validate chunk quality
5. Test incremental updates (edit file, verify re-embed)

### Phase 2: FastAPI Integration
1. Add CocoIndex to FastAPI lifespan (live mode)
2. Expose `/search/code` endpoint
3. Unify with existing Slack/wiki embeddings in same Postgres table
4. Add hybrid search (cosine + full-text)

### Phase 3: Multi-Repo Scale
1. Per-repo configs (team-submitted, PR-reviewed)
2. File-path denylists for generated/vendored code
3. Monitor LMDB map size, Postgres storage
4. Consider embedding model upgrade (`nomic-embed-text` or OpenAI `text-embedding-3-small`)
5. Add commit-hook or CI trigger for incremental re-index

### Dependencies
```
cocoindex>=1.0
psycopg[binary]>=3.1
pgvector>=0.3
sentence-transformers>=2.2  # or preferred embedding provider
fastapi>=0.100
uvicorn>=0.20
```

---

## Sources

- [CocoIndex GitHub](https://github.com/cocoindex-io/cocoindex) -- main repo, Apache 2.0
- [CocoIndex Code Embedding Example](https://github.com/cocoindex-io/cocoindex/tree/main/examples/code_embedding)
- [Realtime Codebase Indexing](https://github.com/cocoindex-io/realtime-codebase-indexing) -- tree-sitter reference
- [Index Your Codebase V1 Blog](https://cocoindex.io/blogs/index-codebase-v1/) -- technical deep dive
- [How Cerebras Built a 15K-Query/Day Knowledge Base](https://mer.vin/2026/07/how-cerebras-built-a-15k-query-day-internal-knowledge-base/)
- [CocoIndex Docs: Examples](https://cocoindex.io/docs/examples/)
- [CocoIndex Language Support (Twitter)](https://x.com/cocoindex_io/status/1932108144047800472) -- 25+ languages confirmed
- [Best Codebase Context Tools 2026](https://graphify.com/blog/best-codebase-context-tools-for-ai-coding-assistants-2026) -- alternatives comparison
