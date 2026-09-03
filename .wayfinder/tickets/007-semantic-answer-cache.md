---
id: "007"
title: Semantic answer caching (opt-in, per-project)
type: grilling
status: closed
assignee: kilwanitro
blocked_by: ["002", "001"]
---

## Resolution

Implemented on the 002 substrate (`app/cache.py`, "Semantic answer cache" section), **default off**.

- **Enable flag**: `search.answer_cache` in `config.yaml` — `enabled: false` master switch plus an
  explicit `project_ids` allow-list. A query is eligible only when (a) the cache is enabled, (b) it is
  the **first turn** of a conversation (follow-ups depend on history and are never cached), (c) it has
  an explicit project scope, and (d) **every** project in that scope is opted in. Unscoped
  ("all projects") queries are never cached. No schema change was needed.
- **Hit definition**: cosine similarity between the (already cached, 003) query embedding and stored
  entries under the same *scope key*, threshold `similarity_threshold: 0.97` (same question with
  trivial rewording). Scope key = `sha256(embed_model ∥ sorted project ids ∥ each project's
  generation)`; scanning is linear over ≤ `max_entries_per_scope: 32` entries, embeddings rounded to
  4 dp.
- **Invalidation** (the crux): each project has a **generation counter** (`acgen:{project}` in Redis,
  process-local fallback). It is bumped when a sync of any linked source **completes** (scheduler,
  after commit) and when a project's source links change (`PUT /projects/{id}/sources`,
  `POST`/`DELETE /projects/{id}/sources/{sid}`). Because the generation is part of the scope key,
  every answer cached before the bump becomes unreachable instantly (and expires with its
  `ttl_seconds: 3600`) — no scans, no explicit deletes, no race with in-flight syncs.
- **Stored payload**: query, embedding, answer text, the full citations list, created-at. On a hit the
  route streams `status: cached` (with the similarity), the stored `evidence`, one `token` event with
  the whole answer and `done: {cached: true}`; the assistant turn is persisted and audited exactly as
  a live answer (audit row carries `cached: true`).
- **Measurement** (feeds 001): `answer_hit` / `answer_miss` counters in `cache.stats()`, and the
  `synthesis timings:` log reports `answer-cache hit similarity=… total=…`.

**Verified** (process-local mode): near-duplicate query hits (cos ≈ 0.996), orthogonal query and a
different project scope miss, a generation bump orphans previous entries, per-scope eviction keeps the
newest, counters correct; routes/scheduler import cleanly; default config is off.

**Risk posture**: staleness is bounded by (sync completion ∪ link change) → instant, and TTL → 1h.
The remaining known gap is a document edited *without* a sync (impossible today — all content enters
via sync). Enable per project deliberately, watching `answer_hit` and spot-checking answers.

## Question

Design the **opt-in, per-project** full-answer cache — return a stored answer for a near-identical
query instead of re-running retrieval + synthesis.

Decide:
- **Hit definition** — the embedding used for the cache key and the **similarity threshold** for a hit.
- **Invalidation** — drop cached answers when a project's source is re-synced (watermark bump / sync
  completion), so a stale answer never outlives its sources. This is the crux: sources sync continuously.
- **Enable flag** — per-project opt-in (default off).
- **Stored payload** — answer text + citations + which sources it drew on (for invalidation).

Highest-risk ticket (staleness), which is why it's gated behind explicit opt-in. Sits on the 002
substrate; judged against baseline (001) for hit-rate and latency/$ saved.
