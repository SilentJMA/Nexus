---
id: "001"
title: Baseline metrics & targets
type: grilling
status: closed
assignee: kilwanitro
blocked_by: []
---

## Resolution

**Metric set** (all landed, all provider-agnostic):

| Metric | Where it comes from |
| --- | --- |
| Per-stage latency: embed / retrieve / rerank / expand / total | `search timings:` log line (`pipeline.py`) |
| Cache hit-rate per layer: embedding, rerank score, answer | `cache.stats()` counters; the `search timings:` line shows `cache=embed h/t rerank h/t` |
| **Time-to-first-token**, stream time, end-to-end total, evidence items/chars, answer chars | `synthesis timings:` log line (`routes.py`) |
| Prompt / completion tokens and **provider-cached** tokens (`cache_read`, `cache_write`) | `llm usage:` log line per LLM call (per provider+model) and `tokens_*` counters |
| Answer-cache hit similarity | `synthesis timings: answer-cache hit similarity=…` |

**Where they surface**: structured logs (per query / per LLM call) **and** `GET /api/analytics`,
which now returns a `cache` block with the process-wide counters. Not a dedicated table: the
counters reset with the worker, which is the right lifetime for tuning; durable per-query history
already exists in `audit_log` (`results`, `cached`). $-per-query is derived, not stored: multiply
`tokens_*` by the configured provider's price sheet.

**Targets** (the bar each optimization is judged against, measured on a repeated-query workload
against a warm cache):

- Embedding cache hit-rate on repeated/paraphrased queries: **≥ 80 %** (003).
- Rerank LLM calls on an exactly repeated query: **0** (004).
- Synthesis `cache_read` tokens on the 2nd+ query within the provider TTL: **≥ 1,000** per call
  (i.e. the whole stable prefix) on Anthropic/OpenAI/OpenRouter (005).
- Evidence sent to synthesis: **≤ 14 k chars (~3.5 k tokens)** per query; context expansion
  **1 DB query** per search regardless of result count (006).
- TTFT p50 on a warm cache with an external synthesizer: **< 1.5 s**; answer-cache hit total:
  **< 300 ms** (006/007). These two are *provisional* until a real trace is captured — the
  instrumentation exists; run ~20 representative queries twice and read the `synthesis timings:`
  lines to set them for good.

Not done (deliberately): per-*capability* token split. Counters are per provider+model; rerank and
synthesize on the same model are summed. Cheap to add later by passing a `capability` kwarg through
`complete`, but no decision currently needs it.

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
