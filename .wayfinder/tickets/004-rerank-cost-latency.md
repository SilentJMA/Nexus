---
id: "004"
title: Rerank cost & latency posture
type: grilling
status: closed
assignee: kilwanitro
blocked_by: ["001"]
---

## Resolution

Posture: **adopt option (a) — cache rerank scores — now; defer (b/c/d) to a tuning pass once
baseline data (001) exists.**

Implemented in `SearchPipeline._rerank` on the 002 substrate:
- Score key `rr:{sha256(model_id ∥ normalized_query ∥ sha256(content))}`; 6h TTL (shorter than
  embeddings — a doc's relevance drifts as its neighbours change).
- Only the **uncached** documents are sent to the LLM; when every top-N doc is cached (a repeated
  query) the rerank LLM call is **skipped entirely**.
- **Verified**: cold query → 1 LLM call for N docs; identical (normalized-equal) query → 0 calls;
  adding one new doc → 1 call for just that doc; reordering preserved.

Deferred (fog, revisit with baseline numbers): (b) lower `rerank_top_n`, (c) swap LLM reranker for a
local cross-encoder / embedding-similarity, (d) tighten gating/timeout.

## Question

Rerank is an LLM call on every query with ≥5 fused results (timeout-guarded, falls back to RRF order —
`pipeline.py:110-118`, `providers/rerank.py`). It costs both latency and tokens on the response path.

Decide the posture:
- **(a) Cache rerank scores** keyed on `(query, doc_id, model)` via the 002 substrate?
- **(b) Lower `rerank_top_n`** — rerank fewer candidates?
- **(c) Swap the LLM reranker** for a cheaper/faster path — a local cross-encoder, or pure
  embedding-similarity rerank — for some or all queries?
- **(d) Tighten gating / timeout** — raise the ≥5 threshold, shorten `rerank_timeout_s`?

Judge against baseline (001): how much rerank latency and how many tokens can we cut without
measurably hurting result quality?
