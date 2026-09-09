---
id: "U03"
title: Related follow-up questions — generation mechanism
type: grilling
status: open
assignee: ""
blocked_by: []
---

## Question

How are Perplexity-style "Related" questions produced, without undoing the caching map's work?

- **Mechanism**: append to the existing synthesis call (structured suffix, e.g. a fenced block the
  stream parser strips from visible tokens — the cache-eligible stable prefix stays untouched) vs a
  second small LLM call after synthesis vs heuristic (e.g. from retrieved-but-unused evidence).
  Standing preference: single call.
- **Streaming interaction**: suggestions arrive inside the token stream — how does the UI avoid
  flashing them as answer text? Parser contract for the new SSE event (e.g. `related`).
- **Semantics**: how many, phrasing style (full questions vs topic chips), language (must match the
  user's locale? the answer's language?), click behaviour (fills input vs auto-runs).
- **Answer-cache interplay**: a cached answer replays instantly — are its related questions cached
  with it, or regenerated/skipped?
- **Failure posture**: provider ignores the suffix instruction — degrade silently to no chips.

Output: locked mechanism + SSE/prompt contract that U09 implements. Use `/grilling` +
`/domain-modeling`; read `app/synthesis_prompt.py` and the SSE route first.
