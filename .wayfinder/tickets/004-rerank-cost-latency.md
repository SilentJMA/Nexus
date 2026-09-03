---
id: "004"
title: Rerank cost & latency posture
type: grilling
status: open
assignee:
blocked_by: ["001"]
---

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
