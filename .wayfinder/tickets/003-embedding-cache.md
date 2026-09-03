---
id: "003"
title: Query-embedding cache hardening
type: grilling
status: open
assignee:
blocked_by: ["002"]
---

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
