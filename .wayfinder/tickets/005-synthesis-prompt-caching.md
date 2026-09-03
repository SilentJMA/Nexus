---
id: "005"
title: Synthesis prompt caching on external providers
type: grilling
status: closed
assignee: kilwanitro
blocked_by: ["001"]
---

## Resolution

**Grow the stable prefix past the provider minimum, then mark it as the cache breakpoint.**

- **The split** (unchanged order, now cache-eligible): `system = SYNTHESIS_PROMPT` (stable) → history
  → evidence + query (volatile). The prompt moved to `backend/app/synthesis_prompt.py` and grew from
  ~350 to **~1,210 tokens** (cl100k/o200k) with query-independent material only: citation rules, a
  formatting guide, four worked examples (good evidence / conflicting evidence / no evidence /
  history-dependent follow-up) and a never-do list. The module docstring states the invariant: nothing
  per-request may ever be interpolated into it.
- **Anthropic**: `AnthropicProvider.complete` now sends `system` as a text block with
  `cache_control: {"type": "ephemeral"}` (one breakpoint, on the whole stable prefix). Below the
  minimum Anthropic ignores the marker, so the short rerank prompt is unaffected.
- **OpenAI**: nothing to add — automatic prefix caching, and the prefix is now long enough. Requests
  add `stream_options.include_usage` so `cached_tokens` is observable.
- **OpenRouter**: system messages are sent as content parts carrying `cache_control`, which OpenRouter
  forwards to Anthropic and ignores for providers that cache automatically. One request shape for all.
- **Local providers** (Ollama, LM Studio): request shape unchanged; LM Studio explicitly opts out of
  `stream_options` (older builds reject unknown fields).

**Measurement** (feeds 001): every `complete` call now records `input / output / cache_read /
cache_write` tokens from the provider's usage block into `cache.stats()` and logs one `llm usage:` line.

**Verified** with fake streams: Anthropic payload carries the breakpoint and `cache_read_input_tokens`
is counted; OpenAI keeps plain string messages and counts `prompt_tokens_details.cached_tokens`;
OpenRouter wraps the system message with the marker; LM Studio sends the plain shape.

**Expected effect** on the paid externals: the ~1.2k-token instruction prefix is billed at 0.1×
(Anthropic) / ~0.5× (OpenAI) on every query after the first within the TTL. The saving is bounded by
the prefix size — the evidence block remains the dominant, uncacheable input cost, which is what 006
(context shaping) attacks. Caveat: Anthropic Haiku models require a 2,048-token minimum; the prefix is
not long enough for them.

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
