---
id: "U01"
title: Layout & visual direction prototype
type: prototype
status: open
assignee: ""
blocked_by: ["UR01"]
---

## Question

What does the new `/query` look like, concretely — one visual direction the human signs off on
before any production code is written?

Build a throwaway static prototype (single HTML file or a stub route, fake content — no SSE, no
backend) via `/prototype`, using UR01's teardown as reference and the Metronic design tokens
(`globals.css` variables, light + dark). It must show, at desktop and mobile widths:

- answer-first layout: user question as plain heading (no bubbles), answer as full-width prose;
- sources chip row above the answer (source-type icon, name, domain/snippet hint);
- inline `[n]` superscripts with a hover preview card (static mock of the open state);
- search-steps block ("Searching → Reading N sources → Writing"), collapsed and expanded;
- related follow-up chips below the answer;
- edit-and-rerun + delete affordances on a question turn (placement per UR01, adapted);
- the streaming state (steps visible, partial answer, cursor) and the empty/landing state;
- history sidebar kept, right-side citation panel gone.

Resolves when the human picks/approves a direction (with deltas noted). Prototype linked as an
asset; production fidelity decisions (exact spacing, motion) may stay open for U10.
