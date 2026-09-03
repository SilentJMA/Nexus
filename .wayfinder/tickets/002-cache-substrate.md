---
id: "002"
title: Cache substrate & key scheme
type: grilling
status: closed
assignee: kilwanitro
blocked_by: []
---

## Resolution

Implemented as `backend/app/cache.py`.

- **Substrate**: two layers that degrade safely — a bounded in-process **LRU** (always on,
  cross-request within a worker, size-capped at 4,096) plus **Redis** when reachable (cross-worker,
  survives restart). Redis is reused from the same URL as rate limiting; if it is down the cache is
  process-local only (same pattern as `app/api/ratelimit.py`).
- **Key scheme**: `emb:{sha256(model_id \x00 normalized_query)}` where `model_id =
  "{provider}:{model}"` (via `ProviderRegistry.embed_model_id()`).
- **Normalization**: whitespace collapsed + lower-cased before hashing, so trivially different
  spellings share a vector; model in the key prevents cross-space collisions.
- **TTL**: 24h for embeddings (`EMBED_TTL_SECONDS`); interface takes a per-call `ttl` so answer/rerank
  caches can pick their own.
- **Scope**: global (embeddings are project-independent).

Wired into the app lifespan (`main.py`: `configure()` at startup, `close()` at shutdown).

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
