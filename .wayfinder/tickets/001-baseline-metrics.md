---
id: "001"
title: Baseline metrics & targets
type: grilling
status: open
assignee:
blocked_by: []
---

## Question

What do we measure to prove "faster and cheaper," and what are the numeric targets each optimization
is judged against?

Decide:
- **The metric set** — per-query prompt/completion tokens split by capability (embed/rerank/synthesize),
  end-to-end latency, **time-to-first-token**, rerank latency, embed cache hit-rate, and $ cost/query.
  The code already logs `search timings: embed/retrieve/rerank/expand/total` (pipeline.py:125) — decide
  what to add (token counts, TTFT) and how.
- **Where they surface** — structured logs only, a counters table, and/or the existing `/api/analytics`.
- **The targets** — the before/after bar every downstream ticket must clear (e.g. "-X% synthesis tokens",
  "TTFT < Y ms at p50").

This gates 004, 005, 006, 007: none of them close without a before/after against this baseline.

## Progress (partial)

Landed the measurement **mechanism**:
- Process-wide cache **hit/miss counters** (`cache.stats()` / `reset_stats()`) for embeddings and rerank.
- The `search timings:` log line now carries `cache=embed h/total rerank h/total` alongside the existing
  per-stage timings.

Still open (needs your call): **per-capability prompt/completion token counts** (needs provider `usage`
plumbing through `complete`/`embed`), whether to surface counters via `/api/analytics` or a counter
table, and the **numeric targets** each optimization is judged against. Kept open until those are decided.
