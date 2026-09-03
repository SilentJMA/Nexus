---
id: "003"
title: Query-embedding cache hardening
type: grilling
status: closed
assignee: kilwanitro
blocked_by: ["002"]
---

## Resolution

Implemented — `SearchPipeline._embed_query` (`backend/app/search/pipeline.py`) now reads/writes the
shared cache (002) instead of the unbounded per-instance `dict`, which is deleted.

- Cross-request/cross-worker: the pipeline is rebuilt per request, so the old instance dict never hit
  across queries; the shared LRU+Redis does.
- Normalization + model namespacing handled by `cache.embedding_key` (002).
- Query-side only for now; document-side embedding dedup during ingestion left as fog (not needed for
  the response-path win).
- **Verified**: unit checks on the cache (normalization, hit/miss, bounded eviction) and an
  end-to-end pipeline check — two whitespace/case-equivalent queries trigger a single provider
  `embed()` call.

## Question

Replace the unbounded per-process `_embed_cache` (`pipeline.py:61`, read at :160) with the substrate
chosen in 002.

Decide:
- **Normalization** applied to the query before hashing (must match 002's rules).
- **TTL + eviction** — embeddings are deterministic per model, so long TTL; still need a size bound.
- **Document-side embeddings** — do we also cache/dedup embeddings during ingestion, or query-side only?
- **Cross-worker** behavior — confirm the shared substrate removes the per-process duplication.

Cheapest immediate win: query embeddings are deterministic, recomputed today on every cold query and
never shared across workers.
