---
id: "U05"
title: Build — answer-first layout restructure
type: task
status: open
assignee: ""
blocked_by: ["U01"]
---

## Question

Implement the approved U01 direction as the new `/query` skeleton, in place:

- question turns render as plain headings (no bubbles); answers as full-width prose in the
  `max-w-3xl` column; assistant avatar treatment per prototype;
- history sidebar kept and restyled per prototype; **right-side citation panel removed** (the
  `selectedCitations` state and its xl-only aside deleted — sources go inline in U06; until then
  the per-answer `CitationPanel` below the bubble stays so nothing regresses mid-map);
- empty/landing state and input area per prototype;
- light + dark, desktop + mobile widths, RTL-safe (logical properties only);
- all new/changed strings through `t()` with keys added to all five locales.

Done when: human approves the live page (HITL), `npm run build` + `npm run lint` pass, Brave
screenshot self-check attached to the resolution. This is the trunk every later build ticket
hangs off — keep streaming/SSE behaviour byte-identical.
