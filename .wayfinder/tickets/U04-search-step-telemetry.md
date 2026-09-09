---
id: "U04"
title: Search-step telemetry — what the pipeline exposes to the UI
type: grilling
status: open
assignee: ""
blocked_by: []
---

## Question

What should the visible search-steps block actually say, and what must the backend emit for it?

- **Step vocabulary**: current SSE `status` stages are `planning`/`searching`/`synthesizing`.
  Perplexity-grade is richer: which retrievers ran, "Reading N sources", rerank pass, "Writing".
  Decide the step list and what each step displays (counts, source names, elapsed time?).
- **Available facts**: the caching effort already instruments per-stage timings (`search timings:`,
  `synthesis timings:` TTFT logs) and the pipeline knows retriever fan-out and evidence counts —
  fact-find what's on hand in `app/search/pipeline.py` before deciding what's cheap to emit.
- **SSE contract**: extend the `status` event payload vs a new `steps` event; when steps finalize
  (evidence event already lands mid-flight); back/forward compatibility with the existing parser.
- **Honesty rule**: steps must reflect real work — no fake progress for its own sake; what shows
  when a stage is skipped (e.g. rerank disabled, answer-cache hit)?
- **i18n**: step labels are user-facing strings — key set for all five locales.

Output: locked step list + SSE payload contract that U07 implements. Use `/grilling` +
`/domain-modeling`.
