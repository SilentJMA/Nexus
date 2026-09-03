---
id: "006"
title: Time-to-first-token & context shaping
type: grilling
status: open
assignee:
blocked_by: ["001", "004"]
---

## Question

Cut **perceived** latency on the streamed answer (synthesis already streams via SSE in `routes.py`).

Decide:
- **Context budget** — the token budget / top-N of reranked context actually sent to synthesis (fewer,
  higher-quality chunks = faster first token and fewer input tokens).
- **Overlap** — start streaming before full rerank completes, or overlap rerank with retrieval, vs the
  current sequential embed → retrieve → rerank → synthesize.
- **Quality trade** — how far context trimming can go before answer quality drops.

Judge TTFT + input tokens against baseline (001). Depends on the rerank posture (004), which fixes how
much reranked context exists to trim.
