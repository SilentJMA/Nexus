---
id: "007"
title: Semantic answer caching (opt-in, per-project)
type: grilling
status: open
assignee:
blocked_by: ["002", "001"]
---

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
