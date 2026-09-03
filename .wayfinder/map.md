---
label: wayfinder:map
title: Faster, cheaper query path — caching & external-LLM cost plan
---

# Faster, cheaper query path — caching & external-LLM cost plan

## Destination

A **decided optimization plan** for the live query path (embed → rerank → synthesize) that cuts
perceived latency and paid-external-provider token cost, with the **caching architecture locked**
(deterministic sub-computation caching + opt-in semantic answer caching). Handed off for
implementation — this map produces decisions, not the code.

## Notes

- **Domain**: Nexus RAG query path. Hot files: `backend/app/search/pipeline.py` (embed cache at :61,
  rerank at :110-118), `backend/app/api/routes.py` (SSE synthesis), `backend/app/providers/*`.
- **Standing preferences**: every change stays **provider-abstract**; optimize primarily for the
  **paid externals** (OpenAI, Anthropic, OpenRouter) where caching pays off, but structural wins
  (dedup, shaping, parallelism) must also help local (Ollama/LMStudio). **Measurement-first**: no
  optimization ticket closes without a before/after against the baseline (ticket 001).
- **Skills**: `/grilling` + `/domain-modeling` for decision tickets; `/research` for research tickets.
- Redis is already deployed (rate limiting only today) — the intended cache substrate.

## Decisions so far

<!-- one line per closed ticket -->

- [Baseline metrics & targets](tickets/001-baseline-metrics.md) — **closed**: per-stage timings, TTFT,
  cache hit-rates per layer and LLM token usage (incl. provider-cached tokens) are logged per query and
  exposed as a `cache` block on `GET /api/analytics`; numeric targets recorded (TTFT targets provisional
  until a real trace is captured).
- [Semantic answer caching (opt-in, per-project)](tickets/007-semantic-answer-cache.md) — **implemented,
  default off**: `search.answer_cache` (enabled + project allow-list, cos ≥ 0.97, 1h TTL); first-turn,
  scoped queries only; invalidated instantly via per-project generation counters bumped on sync
  completion and on project-source link changes.
- [Cache substrate & key scheme](tickets/002-cache-substrate.md) — **implemented** (`app/cache.py`): Redis
  when reachable + bounded in-process LRU fallback; key `emb:{sha256(model_id ∥ normalized_query)}`; 24h TTL; global scope.
- [Query-embedding cache hardening](tickets/003-embedding-cache.md) — **implemented**: `_embed_query` now
  uses the shared cache; unbounded per-instance dict deleted. Verified: 2 equivalent queries → 1 embed call.
- [Rerank cost & latency posture](tickets/004-rerank-cost-latency.md) — **implemented** score caching (option a):
  `_rerank` scores only uncached docs; a repeated query skips the LLM call entirely. (b/c/d deferred to a tuning pass.)
- [Synthesis prompt caching on external providers](tickets/005-synthesis-prompt-caching.md) — **implemented**:
  stable prefix grown to ~1.2k tokens (`app/synthesis_prompt.py`, few-shot exemplars + rules, strictly
  query-independent); Anthropic/OpenRouter send it with a `cache_control` breakpoint, OpenAI caches it
  automatically; every completion now records input/output/cache-read/cache-write tokens.
- [Time-to-first-token & context shaping](tickets/006-ttft-context-shaping.md) — **implemented**: evidence
  sent to synthesis is size-budgeted (2k chars/item, 14k total; UI keeps full text); context expansion
  runs on the top-10 only via one batched query instead of one query per row; source-type lookup and
  query embedding overlap; `synthesis timings:` (TTFT) logged per query.
- [Provider prompt-caching semantics](tickets/R01-provider-prompt-caching-semantics.md) — Anthropic needs
  explicit `cache_control` breakpoints (reads 0.1×, ~1k-token min); OpenAI caches automatically on exact
  prefix (~1k tokens); OpenRouter passes both through. → 005: one prompt order (stable prefix first),
  branch only to add Claude's breakpoint. Full table: `research/R01-findings.md`.

## Status

**All seven decision tickets are closed and implemented** on PR #53. The map has reached its
destination: the caching architecture is locked (deterministic sub-computation caching for
embeddings + rerank scores; cache-eligible synthesis prefix; opt-in semantic answer cache) and every
piece is instrumented. What remains below is a *second-pass* frontier — only worth opening once a
real trace against the 001 targets says where the residual cost is.

## Not yet specified

- **Capture the real baseline** — run ~20 representative queries twice against a configured external
  provider and read `search timings:` / `synthesis timings:` / `llm usage:` to replace the provisional
  TTFT targets in 001 and to decide whether any of the deferred tuning knobs below are worth it.
- **Rerank tuning pass** (deferred from 004: lower `rerank_top_n`, local cross-encoder, tighter gating)
  — only with baseline data.
- Cross-request **retrieval** caching (fused retrieval results for repeated queries) — now largely
  subsumed by the answer cache for opted-in projects; open only if non-opted-in projects show heavy
  repeat traffic.
- **Multi-turn conversation** context growth — history is capped at 6 turns but each stored assistant
  turn is unbounded; specifiable now, not yet ticketed.
- **Per-capability model routing for cost** (e.g. a cheaper/faster model just for rerank) — and a
  per-capability token split in the counters to judge it.

## Out of scope

- **Cerebras / faster-provider routing** — sending synthesis or rerank to a faster external is a
  change of provider *strategy*, not of the current path; separate effort. **Spike done**
  (`research/cerebras-spike.md`): ~1,500–3,000 tok/s vs ~40–130 for hosted Claude/GPT (~15–60× generation
  speed), OpenAI-compatible API, cheap — but **open-weight models only** (no Claude/GPT-4-class) and
  **no embeddings/rerank endpoint**. Verdict: routing *streaming synthesis* is worth a future dedicated
  effort **gated on a quality eval of gpt-oss-120b**; routing *rerank* is marginal. Stays out of scope here.
- **Distill / ingestion-time LLM cost** — batch path, off the response path.
