---
id: "002"
title: Cache substrate & key scheme
type: grilling
status: open
assignee:
blocked_by: []
---

## Question

Where do cached sub-computations live, and how are they keyed?

Decide:
- **Substrate** — the already-deployed **Redis** (shared across workers, survives restart; currently
  used only for rate limiting in `app/api/ratelimit.py`) vs the current in-process `dict`. 
- **Key scheme** — recommend a hash of `provider:model:normalized_query`; define the exact fields.
- **Normalization** — case / whitespace / trimming rules applied before hashing (must be identical
  everywhere the cache is read/written).
- **TTL policy** — per cache kind (embeddings can live long; answers can't — see 007).
- **Scope** — global vs per-project keys.

Output: a small shared cache interface that the embedding cache (003), rerank cache (004) and
answer cache (007) all sit on. This is the structural prerequisite for those three.
