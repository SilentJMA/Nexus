---
id: "U09"
title: Build — related follow-up chips
type: task
status: open
assignee: ""
blocked_by: ["U03", "U05"]
---

## Question

Implement related follow-ups per U03's locked mechanism:

- backend: the decided generation path (standing preference: structured suffix on the existing
  synthesis call), stream parsing that keeps suggestions out of the visible answer tokens, new SSE
  event per contract; answer-cache interplay per spec; silent degradation when the provider doesn't
  cooperate;
- frontend: chips below the completed answer per U01's direction, click behaviour per U03 (fill vs
  auto-run), absent while streaming, i18n'd label if any;
- no impact on TTFT: suggestions must not delay visible answer tokens.

Done when: human approves live (HITL) on a real query, build + lint pass, SSE event verified in the
stream, Brave screenshot attached.
