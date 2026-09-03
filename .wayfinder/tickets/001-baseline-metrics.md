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

- (with 005) **Token counts** from the providers' usage blocks: `tokens_input / tokens_output /
  tokens_cache_read / tokens_cache_write` accumulate in `cache.stats()`, and each LLM call logs one
  `llm usage: provider=… model=… input=… cache_read=… cache_write=… output=…` line. Counts are per
  provider+model (the log line), not per capability — rerank and synthesize on the same model are
  summed in the counters.

Still open (needs your call): whether to surface counters via `/api/analytics` or a counter table,
and the **numeric targets** each optimization is judged against. Kept open until those are decided.
