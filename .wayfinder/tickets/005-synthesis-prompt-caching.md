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

## Note (found while implementing 002/003)

The synthesis prompt is already ordered correctly: `system = SYNTHESIS_PROMPT` (stable) → history →
evidence+query (volatile) — `routes.py:301-315`. **But** the stable prefix (`SYNTHESIS_PROMPT`) is only
~350 tokens, below R01's ~1,024-token provider minimum, so adding `cache_control` today caches nothing.
The real decision this ticket must make is therefore: **is there enough legitimately-stable material to
push the prefix over ~1k tokens** (richer system instructions, few-shot exemplars, a pinned
glossary/style guide), and is that worth it — or does the cost win stay marginal and we lean on
retrieval/context shaping (006) instead? Do not add breakpoints until that's settled.
