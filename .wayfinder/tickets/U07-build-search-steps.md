---
id: "U07"
title: Build — visible search steps (UI + SSE telemetry)
type: task
status: open
assignee: ""
blocked_by: ["U04", "U05"]
---

## Question

Implement the search-steps block per U04's locked contract:

- backend: emit the decided step payloads from the query route/pipeline (retriever fan-out,
  evidence counts, stage transitions) over the agreed SSE shape; skipped stages reported honestly
  (rerank off, answer-cache hit);
- frontend: steps render above the streaming answer — collapsed summary line while streaming
  ("Reading 12 sources…"), expandable detail per prototype; replaces the current three-dot
  `StatusIndicator`; final state persists on the completed answer (Perplexity keeps it);
- motion CSS-first; i18n step labels in all five locales; no layout shift as steps update.

Done when: human approves live (HITL) watching a real query stream, build + lint pass, backend
emits verified in the SSE stream (curl or browser network tab), Brave screenshots attached.
