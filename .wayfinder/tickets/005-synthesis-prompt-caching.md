---
id: "005"
title: Synthesis prompt caching on external providers
type: grilling
status: open
assignee:
blocked_by: ["001"]
---

## Question

Restructure the synthesis prompt so its **stable prefix is cache-eligible** on the paid externals —
the highest-leverage external-provider cost lever.

Decide:
- **The split** — what is stable across queries (system instructions, answer-format rules, any pinned
  corpus/context) vs volatile (retrieved chunks, user query, conversation history), and reorder the
  prompt so the stable part is a cacheable prefix.
- **Anthropic** — where to place `cache_control` breakpoint(s).
- **OpenAI / OpenRouter** — ordering to hit automatic prefix caching.

Depends on the facts from R01 (min cacheable size, TTL, price deltas, ordering rules). Judge the token
$ saving against baseline (001).
