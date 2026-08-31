# Embedding Models for Enterprise RAG: Research & Recommendations

> Research date: 2026-08-31

## Executive Summary

For an enterprise knowledge base using pgvector, the recommended defaults are:

| Use Case | Model | Dims | Price/1M tokens | Why |
|---|---|---|---|---|
| **Cloud (OpenAI stack)** | text-embedding-3-small | 1536 | $0.02 | Best cost/quality ratio; matches pgvector sweet spot |
| **Cloud (Anthropic stack)** | voyage-4 | 1024 | $0.06 | Anthropic-recommended; superior retrieval quality |
| **Cloud (Google stack)** | gemini-embedding-001 | 768-3072 | $0.15 | Top MTEB scores; Matryoshka flexible dims |
| **High accuracy** | Cohere embed-v4 | 1024 | $0.12 | Multimodal, 128K context, top multilingual MTEB |
| **Cost-optimized** | text-embedding-3-small | 1536 | $0.02 | Hard to beat on price/quality |
| **Privacy-first (local)** | nomic-embed-text | 768 | Free | 274 MB, runs on CPU, good quality for size |
| **Privacy-first (quality)** | Qwen3-Embedding-8B | 32-7168 | Free | MTEB leader, Apache 2.0, self-hostable |
| **Multilingual** | Cohere embed-v4 | 1024 | $0.12 | 100+ languages, top multilingual benchmarks |

---

## 1. OpenAI Embedding Models

### text-embedding-3-large (3072 dims)

| Attribute | Value |
|---|---|
| Dimensions | 3072 (default), reducible via Matryoshka (256, 512, 1024, 1536) |
| Max tokens | 8,191 |
| Price | $0.13/1M tokens ($0.065 with Batch API) |
| MTEB score | ~64.6 |

**Matryoshka support**: The model supports dimension truncation. Dropping from 3072 to 1024 dims reduces storage by 3x with only ~2% retrieval quality loss. This makes it flexible but introduces complexity.

**pgvector concern**: The standard `vector` type in pgvector has a 2,000-dimension limit for HNSW indexes. To index 3072-dim vectors you must use `halfvec` (float16), which raises the limit to 4,000 dims but halves precision. This is a meaningful operational complication.

### text-embedding-3-small (1536 dims)

| Attribute | Value |
|---|---|
| Dimensions | 1536 (default), reducible via Matryoshka (512) |
| Max tokens | 8,191 |
| Price | $0.02/1M tokens ($0.01 with Batch API) |
| MTEB score | ~62.3 |

**Why this is the OpenAI default choice**: At 6.5x cheaper than the large model with only ~2 points lower MTEB, and 1536 dims fits comfortably under pgvector's 2,000-dim HNSW limit. No halfvec workaround needed.

### OpenAI Verdict

**Use text-embedding-3-small** as the default. The large model's quality advantage does not justify 6.5x the cost plus the pgvector dimension workaround for most enterprise RAG workloads. If a deployment needs maximum quality and can afford it, use text-embedding-3-large truncated to 1024 or 1536 dims via Matryoshka.

---

## 2. Voyage AI (Anthropic-Recommended)

### Anthropic Has No Native Embedding API

Anthropic does not offer its own embedding model. Their official documentation recommends Voyage AI (now owned by MongoDB) as the preferred provider for embeddings when using Claude.

### Voyage 4 Models (Current Generation)

| Model | Dims | Price/1M tokens | Context | Notes |
|---|---|---|---|---|
| voyage-4-large | 256/512/1024/2048 | $0.12 ($0.08 batch) | 32K | Best general-purpose quality |
| voyage-4 | 256/512/1024/2048 | $0.06 ($0.04 batch) | 32K | Balanced quality/cost |
| voyage-4-lite | 256/512/1024/2048 | $0.02 ($0.013 batch) | 32K | Optimized for latency/cost |
| voyage-4-nano | 256/512/1024/2048 | Open-weight | 32K | Apache 2.0, self-hostable |

All Voyage 4 models support Matryoshka dimension reduction and quantization (float32, int8, uint8, binary). Every account gets 200M free tokens on the Voyage 4 generation. Batch API takes 33% off every tier.

### Specialized Models

| Model | Price/1M tokens | Use case |
|---|---|---|
| voyage-code-3 | Domain-specific | Code retrieval |
| voyage-finance-2 | Domain-specific | Finance RAG |
| voyage-law-2 | Domain-specific | Legal RAG |
| voyage-context-4 | Context-aware | 120K context, chunk-level embeddings |
| voyage-multimodal-3.5 | Multimodal | Text + images + video |

### Quality Comparison vs OpenAI

Voyage AI reports voyage-3.5 outperforms OpenAI text-embedding-3-large by 8.26% on average across evaluated domains, with smaller embedding dimensions (1024 vs 3072). The Voyage 4 generation builds on this lead. This means lower vector DB costs at equal or better retrieval quality.

### Voyage AI Verdict

**Use voyage-4** as the default for Anthropic/Claude deployments. At $0.06/1M tokens with 1024 dims, it offers better retrieval quality than OpenAI's models at a competitive price, with smaller vectors that reduce pgvector storage. The 200M free token tier helps with initial setup.

For cost-sensitive deployments, voyage-4-lite at $0.02/1M tokens matches OpenAI small pricing with better quality per dimension.

---

## 3. Cohere Embed Models

### embed-v4 (Current Generation)

| Attribute | Value |
|---|---|
| Dimensions | 1024 (default), supports 256/384/512/768/1024/1536 via Matryoshka |
| Max tokens | 128,000 |
| Price | $0.12/1M tokens |
| MTEB score | ~65.8-66.3 (English), top multilingual scores |
| Languages | 100+ |
| Modalities | Text + images (multimodal) |

**Key features**:
- **Multimodal**: Can embed both text and images into a shared vector space
- **128K context**: Largest context window of any commercial embedding model
- **Matryoshka + quantization**: Supports float32, int8, uint8, binary precision and flexible dimensions
- **Multilingual leader**: Top scores on multilingual MTEB leaderboard across 100+ languages

### Previous Generation

| Model | Dims | Price/1M tokens | Context | Notes |
|---|---|---|---|---|
| embed-english-v3.0 | 1024 | $0.10 | 512 | English-only |
| embed-multilingual-v3.0 | 1024 | $0.10 | 512 | 100+ languages |

### Cohere Verdict

**Use embed-v4** when multilingual support or multimodal embeddings are primary requirements. The 128K context window is unmatched and useful for embedding long documents without chunking. At $0.12/1M tokens it is 6x more expensive than OpenAI small and 2x more than Voyage 4, so the premium is justified mainly by the multilingual/multimodal capabilities.

---

## 4. Google Embedding Models

### gemini-embedding-001 (Current GA)

| Attribute | Value |
|---|---|
| Dimensions | 3072 (default), 768/1536 via Matryoshka |
| Max tokens | 2,048 |
| Price | $0.15/1M tokens ($0.075 batch) |
| MTEB score | ~68.3 (multilingual overall, March 2025 SOTA) |
| Languages | 100+ |

**Key features**:
- Achieved state-of-the-art on MTEB Multilingual leaderboard (March 2025)
- Excels at classification (+9.6), clustering (+3.7), and retrieval (+9.0) vs second-best
- Supports task type hints (retrieval_document, retrieval_query, semantic_similarity, classification, clustering)

### text-embedding-005 (Legacy, Still Available)

| Attribute | Value |
|---|---|
| Dimensions | 768 |
| Max tokens | 2,048 |
| Price | $0.025/1M tokens |
| MTEB score | Lower than gemini-embedding-001 |

### gemini-embedding-2-preview

| Attribute | Value |
|---|---|
| Dimensions | TBD |
| Price | $0.20/1M tokens |
| Status | Preview |

### Google Verdict

**text-embedding-005** is the value play at $0.025/1M with decent quality. **gemini-embedding-001** is justified only when top-tier MTEB scores matter and cost is secondary. The 2,048 max token limit is a constraint -- documents must be chunked more aggressively than with Cohere or Voyage (32K-128K context windows).

---

## 5. Local / Self-Hosted Models

### Cloud-Quality Self-Hosted

| Model | Params | Dims | License | MTEB Score | Notes |
|---|---|---|---|---|---|
| Qwen3-Embedding-8B | 8B | 32-7168 (Matryoshka) | Apache 2.0 | ~70.6 (multilingual) | MTEB #1, 32K context, 100+ languages |
| NV-Embed-v2 (NVIDIA) | 8B | 4096 | Custom | High | Fine-tuned from Llama-3.1-8B |
| voyage-4-nano | - | 256-2048 | Apache 2.0 | Good | Official self-hostable Voyage model |

### Ollama-Ready Models

| Model | Params | Dims | Size on Disk | RAM Required | MTEB Score | Speed |
|---|---|---|---|---|---|---|
| nomic-embed-text | 137M | 768 | 274 MB | ~500 MB | ~53.0 | Very fast |
| mxbai-embed-large | 335M | 1024 | 670 MB | ~1.2 GB | ~64.7 | Fast |
| all-minilm-l6-v2 | 22.7M | 384 | 46 MB | ~490 MB | Low | Very fast |
| snowflake-arctic-embed-l | 335M | 1024 | ~670 MB | ~1.2 GB | High | Fast |
| snowflake-arctic-embed2 | 568M | 1024 | ~1.1 GB | ~2 GB | Higher | Moderate |

All models run on CPU without a GPU. They can coexist with a chat model on modest hardware.

### nomic-embed-text (Recommended Lightweight Default)

- 768 dimensions, 137M parameters, 274 MB download
- Best balance of quality, speed, and resource usage for local deployment
- Runs in ~300 MB RAM, fast enough for real-time embedding
- Available directly via `ollama pull nomic-embed-text`

### mxbai-embed-large (Quality-First Local, No GPU)

- 1024 dimensions, 335M parameters, 670 MB download
- Highest MTEB score among common Ollama-size models (~64.7)
- Still CPU-friendly at ~1.2 GB RAM
- Available via `ollama pull mxbai-embed-large`

### Qwen3-Embedding-8B (Best Self-Hosted Quality)

- Matryoshka dimensions from 32 to 7,168
- 8B parameters, requires GPU (16GB+ VRAM recommended)
- MTEB #1 at 70.58 on multilingual leaderboard
- Apache 2.0 license, 32K context, 100+ languages + programming languages
- Overkill for small deployments, justified for privacy-first enterprises at scale

### Quality Gap: Local vs Cloud

Local models trail cloud models by a meaningful margin on broad benchmarks. However, for enterprise knowledge bases with domain-specific content, the gap narrows because:

1. The knowledge base content is typically well-structured (docs, wikis, tickets)
2. Queries tend to be domain-specific rather than open-domain
3. Retrieval quality can be improved with reranking (a separate step)
4. The cost and latency advantages of local embedding compound at scale

### Local Model Verdict

**Use nomic-embed-text** for resource-constrained Ollama deployments. **Use mxbai-embed-large** when quality matters but GPU is unavailable. **Use Qwen3-Embedding-8B** for enterprises with GPU resources that need cloud-beating quality with full data control.

---

## 6. Dimension Handling in pgvector

### Storage Per Row (vector type, float32)

Each dimension = 4 bytes. Per-vector overhead = 8 bytes.

| Dimensions | Bytes/Vector | Per 1M Vectors | Per 10M Vectors |
|---|---|---|---|
| 384 | 1,544 | ~1.4 GB | ~14 GB |
| 768 | 3,080 | ~2.9 GB | ~29 GB |
| 1024 | 4,104 | ~3.8 GB | ~38 GB |
| 1536 | 6,152 | ~5.7 GB | ~57 GB |
| 3072 | 12,296 | ~11.5 GB | ~115 GB |

### HNSW Index Size

The HNSW index adds 1.5-2x overhead on top of raw vector storage:

| Dimensions | Raw Data (1M rows) | HNSW Index (est.) | Total RAM Needed |
|---|---|---|---|
| 384 | ~1.4 GB | ~2-3 GB | ~4-5 GB |
| 768 | ~2.9 GB | ~4-6 GB | ~7-9 GB |
| 1024 | ~3.8 GB | ~6-8 GB | ~10-12 GB |
| 1536 | ~5.7 GB | ~9-11 GB | ~15-17 GB |
| 3072 | ~11.5 GB | ~17-23 GB | ~29-35 GB |

For production performance, the entire HNSW index should fit in memory.

### pgvector Dimension Limits

| Type | Max Dims for HNSW | Bytes/Dim | Notes |
|---|---|---|---|
| vector (float32) | 2,000 | 4 | Standard type |
| halfvec (float16) | 4,000 | 2 | Half storage, <1% recall loss on normalized vectors |

**Key constraint**: OpenAI's text-embedding-3-large at 3072 dims and gemini-embedding-001 at 3072 dims exceed the 2,000-dim HNSW limit for `vector`. You must use `halfvec` or truncate via Matryoshka. All other recommended models (1536 dims or fewer) work with the standard `vector` type.

### Handling Mixed-Dimension Embeddings

DieKG supports pluggable embedding providers, so deployments may use different models. Here is how to handle this:

**Option A: Separate columns per provider (recommended)**

```sql
ALTER TABLE chunks ADD COLUMN embedding_openai vector(1536);
ALTER TABLE chunks ADD COLUMN embedding_voyage vector(1024);
ALTER TABLE chunks ADD COLUMN embedding_local vector(768);

-- Each column gets its own HNSW index
CREATE INDEX CONCURRENTLY idx_emb_openai ON chunks
  USING hnsw (embedding_openai vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX CONCURRENTLY idx_emb_voyage ON chunks
  USING hnsw (embedding_voyage vector_cosine_ops) WITH (m = 16, ef_construction = 64);
```

Pros: Clean separation, no dimension conflicts, independent index tuning.
Cons: Storage overhead if multiple providers are populated simultaneously.

**Option B: Normalize to a single dimension via Matryoshka truncation**

If all chosen models support Matryoshka (OpenAI v3, Voyage 4, Cohere v4, Gemini all do), request embeddings at a common dimension (e.g., 1024) from every provider:

```python
# OpenAI: request 1024 dims instead of native 1536 or 3072
response = openai.embeddings.create(
    model="text-embedding-3-small",
    input=text,
    dimensions=1024  # Matryoshka truncation
)

# Voyage: request 1024 dims (native default)
result = voyageai.embed(texts, model="voyage-4", output_dimension=1024)
```

Pros: Single vector column, single index, models are swappable.
Cons: Quality loss from truncation (typically 1-3%), not all models may support the target dimension.

**Option C: Pad shorter vectors to a common dimension**

Zero-pad shorter vectors to match the longest dimension. This wastes storage but allows a single column:

```sql
-- Pad 768-dim vector to 1536 by appending zeros
-- This works but is NOT recommended: the padding distorts distance calculations
```

This approach is **not recommended** -- zero-padding changes cosine distances and degrades retrieval quality.

### Quantization Options

For large-scale deployments, consider these pgvector optimizations:

- **halfvec**: Float32 to float16, halves storage, <1% recall loss
- **Scalar quantization (SQ)**: Further compression for large indexes
- **Binary quantization**: Voyage AI and Cohere models support binary output for 32x compression, suitable for first-pass filtering before re-scoring

### Is 1536 the Sweet Spot?

**Not anymore.** 1024 dimensions has become the practical sweet spot in 2026:

- Voyage AI standardized on 1024 as the default across all models
- Cohere embed-v4 defaults to 1024
- 1024 dims provides ~33% storage savings vs 1536 with minimal quality loss
- Well under pgvector's 2,000-dim HNSW limit with plenty of margin
- Query latency stays comfortably under 10ms at 1M scale
- OpenAI's models can be Matryoshka-truncated to 1024

**1536 remains a good choice** for OpenAI text-embedding-3-small since that is its native (and only non-truncated) dimension. Do not truncate it further unless standardizing dimensions across providers.

**Impact on current schema**: The current `Vector(1536)` column works for OpenAI text-embedding-3-small. If switching to Voyage or Cohere (1024 dims), a migration is needed -- see Section 8.

---

## 7. Recommendations by Use Case

### High Accuracy (cost not primary concern)

| Priority | Model | Dims | Price | Rationale |
|---|---|---|---|---|
| 1st | Cohere embed-v4 | 1024 | $0.12/1M | Top MTEB, multimodal, 128K context |
| 2nd | voyage-4-large | 1024 | $0.12/1M | Excellent retrieval quality |
| 3rd | gemini-embedding-001 | 1536 | $0.15/1M | MTEB SOTA (truncate from 3072 to 1536) |
| Self-hosted | Qwen3-Embedding-8B | 1024 | Free | MTEB #1 multilingual, Apache 2.0 |

### Cost-Optimized (high volume, budget-conscious)

| Priority | Model | Dims | Price | Rationale |
|---|---|---|---|---|
| 1st | text-embedding-3-small | 1536 | $0.02/1M ($0.01 batch) | Best price/quality ratio cloud |
| 2nd | voyage-4-lite | 1024 | $0.02/1M ($0.013 batch) | Same price, better retrieval quality |
| 3rd | text-embedding-005 (Google) | 768 | $0.025/1M | Cheap, decent quality |
| Self-hosted | nomic-embed-text | 768 | Free | Zero marginal cost at any volume |

### Privacy-First (local/self-hosted)

| Priority | Model | Dims | Resource Needs | Rationale |
|---|---|---|---|---|
| 1st (has GPU) | Qwen3-Embedding-8B | 1024 | 16GB+ VRAM | Cloud-beating quality, Apache 2.0 |
| 2nd (has GPU) | voyage-4-nano | 1024 | GPU | Official Voyage quality, self-hostable |
| 1st (CPU only) | mxbai-embed-large | 1024 | 1.2 GB RAM | Best CPU-only quality |
| 2nd (CPU only) | nomic-embed-text | 768 | 500 MB RAM | Lightest resource footprint |

### Multilingual

| Priority | Model | Dims | Price | Languages | Rationale |
|---|---|---|---|---|---|
| 1st | Cohere embed-v4 | 1024 | $0.12/1M | 100+ | Top multilingual MTEB, multimodal |
| 2nd | gemini-embedding-001 | 1536 | $0.15/1M | 100+ | Strong multilingual MTEB scores |
| 3rd | voyage-4 | 1024 | $0.06/1M | Multilingual | Good multilingual at lower cost |
| Self-hosted | Qwen3-Embedding-8B | 1024 | Free | 100+ | MTEB #1 multilingual, Apache 2.0 |

---

## 8. Migration Strategy

### When Migration Is Required

You must re-embed all content when:
- Switching embedding models (embeddings from different models are **never** comparable)
- Changing dimension count (even with Matryoshka -- truncation must happen at embedding time, not after storage)
- Upgrading model versions (e.g., voyage-3 to voyage-4)

### Zero-Downtime Migration: Dual-Column Approach

This is the recommended production strategy. It keeps search working throughout migration.

**Step 1: Add new embedding column**

```sql
-- Add column for new model (e.g., switching from OpenAI 1536 to Voyage 1024)
ALTER TABLE chunks ADD COLUMN embedding_new vector(1024);
```

**Step 2: Build new embeddings in background**

```python
import asyncio
from datetime import datetime

async def backfill_embeddings(batch_size=100, concurrency=5):
    """Re-embed all chunks using the new model, in batches."""
    while True:
        # Fetch chunks that haven't been re-embedded yet
        rows = await db.fetch("""
            SELECT id, content FROM chunks
            WHERE embedding_new IS NULL
            ORDER BY id
            LIMIT $1
        """, batch_size)

        if not rows:
            break

        # Embed batch with new model
        texts = [r['content'] for r in rows]
        new_embeddings = await new_model.embed(texts)

        # Update in batch
        for row, emb in zip(rows, new_embeddings):
            await db.execute("""
                UPDATE chunks SET embedding_new = $1 WHERE id = $2
            """, emb, row['id'])

        # Log progress
        remaining = await db.fetchval(
            "SELECT COUNT(*) FROM chunks WHERE embedding_new IS NULL"
        )
        print(f"[{datetime.now()}] {remaining} chunks remaining")
```

**Step 3: Build HNSW index concurrently (no table locks)**

```sql
-- CONCURRENTLY allows reads/writes during index build
CREATE INDEX CONCURRENTLY idx_emb_new ON chunks
  USING hnsw (embedding_new vector_cosine_ops) WITH (m = 16, ef_construction = 64);
```

**Step 4: Validate retrieval quality**

Before switching, run a test suite comparing old and new embeddings:

```python
async def validate_migration(test_queries, k=10, min_overlap=0.7):
    """Compare retrieval results between old and new embeddings."""
    for query in test_queries:
        old_results = await search(query, column='embedding', k=k)
        new_results = await search(query, column='embedding_new', k=k)

        old_ids = {r['id'] for r in old_results}
        new_ids = {r['id'] for r in new_results}
        overlap = len(old_ids & new_ids) / k

        if overlap < min_overlap:
            print(f"WARNING: Low overlap ({overlap:.0%}) for query: {query}")

    print("Validation complete")
```

**Step 5: Atomic switchover**

```sql
-- In a single transaction: rename columns and drop old index
BEGIN;
  ALTER TABLE chunks RENAME COLUMN embedding TO embedding_old;
  ALTER TABLE chunks RENAME COLUMN embedding_new TO embedding;
  -- Update the application's search queries to use the new column
COMMIT;

-- After confirming everything works (wait at least 24h):
ALTER TABLE chunks DROP COLUMN embedding_old;
DROP INDEX IF EXISTS idx_emb_old;
```

**Step 6: Update new-document pipeline**

Ensure the ingestion pipeline uses the new model for all new documents. This should be configuration-driven:

```yaml
# Switch active embedding model
embedding:
  provider: voyage
  model: voyage-4
  dimensions: 1024
```

### Incremental Migration (for very large datasets)

For datasets too large to re-embed in one pass (10M+ documents):

1. **Phase 1**: New documents use new model immediately (write to `embedding_new`)
2. **Phase 2**: Background job re-embeds old documents in batches (nights/weekends for rate limit headroom)
3. **Phase 3**: Search queries check both columns, merging results with RRF (Reciprocal Rank Fusion)
4. **Phase 4**: When `embedding_new IS NULL` count reaches zero, switch over

```python
async def hybrid_search(query_text, k=10):
    """Search both old and new embedding columns, merge with RRF."""
    query_old = await old_model.embed(query_text)
    query_new = await new_model.embed(query_text)

    results_old = await vector_search('embedding', query_old, k=k)
    results_new = await vector_search('embedding_new', query_new, k=k)

    # Reciprocal Rank Fusion
    scores = {}
    for rank, r in enumerate(results_old):
        scores[r['id']] = scores.get(r['id'], 0) + 1 / (60 + rank)
    for rank, r in enumerate(results_new):
        scores[r['id']] = scores.get(r['id'], 0) + 1 / (60 + rank)

    return sorted(scores.items(), key=lambda x: -x[1])[:k]
```

### Cost & Time Estimates for Migration

| Dataset Size | Tokens (est.) | text-embedding-3-small | voyage-4 | Local (nomic) |
|---|---|---|---|---|
| 100K docs | 50M | $1.00 / ~17 min | $3.00 / ~17 min | $0 / ~30 min |
| 1M docs | 500M | $10.00 / ~3 hrs | $30.00 / ~3 hrs | $0 / ~5 hrs |
| 10M docs | 5B | $100.00 / ~28 hrs | $300.00 / ~28 hrs | $0 / ~50 hrs |

Time estimates assume ~3,000 RPM for cloud APIs and modest CPU for local models. Use Batch API for cloud models to halve cost (24-hour turnaround).

---

## 9. Default Configuration for DieKG

### Recommended Defaults

```yaml
embedding:
  # OpenAI deployments
  openai:
    model: text-embedding-3-small
    dimensions: 1536
    price_per_1m_tokens: 0.02

  # Anthropic/Claude deployments
  voyage:
    model: voyage-4
    dimensions: 1024
    price_per_1m_tokens: 0.06

  # Cohere deployments (multilingual/multimodal)
  cohere:
    model: embed-v4
    dimensions: 1024
    price_per_1m_tokens: 0.12

  # Google deployments
  google:
    model: gemini-embedding-001
    dimensions: 1536  # truncated from 3072 via Matryoshka
    price_per_1m_tokens: 0.15

  # Local/Ollama deployments
  ollama:
    model: nomic-embed-text
    dimensions: 768
    price_per_1m_tokens: 0  # free

  # pgvector settings (adjust for your scale)
  pgvector:
    vector_type: vector      # use halfvec only if dims > 2000
    index_type: hnsw
    m: 16                    # HNSW connections per layer
    ef_construction: 64      # build-time search width
    ef_search: 40            # query-time search width (increase for better recall)
```

### Cost Projections (1M documents, avg 500 tokens each = 500M tokens)

| Model | Embedding Cost | Storage (pgvector) | Monthly Query Cost (10K queries/day) |
|---|---|---|---|
| text-embedding-3-small | $10.00 | ~5.7 GB | ~$0.30/month |
| voyage-4 | $30.00 | ~3.8 GB | ~$0.90/month |
| voyage-4-lite | $10.00 | ~3.8 GB | ~$0.30/month |
| Cohere embed-v4 | $60.00 | ~3.8 GB | ~$1.80/month |
| gemini-embedding-001 | $75.00 | ~5.7 GB (at 1536) | ~$2.25/month |
| nomic-embed-text (local) | $0 | ~2.9 GB | $0 |

### Decision Matrix

```
Is the deployment air-gapped or must data stay on-prem?
  YES -> Has GPU?
           YES -> Qwen3-Embedding-8B (1024 dims)
           NO  -> nomic-embed-text (768 dims, Ollama)
  NO  -> Primary requirement?
           Multilingual    -> Cohere embed-v4 (1024 dims, $0.12/1M)
           Max quality     -> voyage-4-large (1024 dims, $0.12/1M)
           Budget-first    -> text-embedding-3-small (1536 dims, $0.02/1M)
           Anthropic stack -> voyage-4 (1024 dims, $0.06/1M)
           OpenAI stack    -> text-embedding-3-small (1536 dims, $0.02/1M)
           Google stack    -> text-embedding-005 (768 dims, $0.025/1M)
```

---

## Sources

- [OpenAI Embeddings Documentation](https://platform.openai.com/docs/guides/embeddings)
- [OpenAI Embedding Pricing (2026)](https://embeddingcost.com/openai)
- [Anthropic Embeddings Guide (Voyage AI)](https://platform.claude.com/docs/en/build-with-claude/embeddings)
- [Voyage AI Documentation](https://docs.voyageai.com/docs/embeddings)
- [Voyage AI Pricing](https://docs.voyageai.com/docs/pricing)
- [Voyage 4 Blog Post](https://blog.voyageai.com/2026/01/15/voyage-4/)
- [Cohere Embed v4](https://pricepertoken.com/embedding/model/cohere-embed-4)
- [Cohere Embed v4 on AWS Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-embed-v4.html)
- [Google gemini-embedding-001 Guide](https://tokenmix.ai/blog/gemini-embedding-001-dimensions-pricing-guide-2026)
- [Google Gemini Embedding Blog](https://developers.googleblog.com/gemini-embedding-available-gemini-api/)
- [MTEB Leaderboard Analysis (2026)](https://www.premai.io/blog/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting/)
- [Embedding Models Compared (2026)](https://pecollective.com/tools/text-embedding-models-compared/)
- [pgvector GitHub](https://github.com/pgvector/pgvector)
- [pgvector DBA Guide - Indexes (2026)](https://www.dbi-services.com/blog/pgvector-a-guide-for-dba-part-2-indexes-update-march-2026/)
- [Zero-Downtime Embedding Migration](https://medium.com/google-cloud/migrating-vector-embeddings-in-production-without-downtime-8a0464af6f55)
- [Ollama Embedding Models Blog](https://ollama.com/blog/embedding-models)
- [Qwen3-Embedding Technical Report](https://arxiv.org/pdf/2508.21632)
