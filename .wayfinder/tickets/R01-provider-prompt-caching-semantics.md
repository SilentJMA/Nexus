---
id: "R01"
title: Provider prompt-caching semantics
type: research
status: closed
assignee: kilwanitro
blocked_by: []
---

## Resolution

Findings: [research/R01-findings.md](../research/R01-findings.md).

- **Anthropic**: explicit `cache_control` breakpoints (max 4); min cacheable prefix is model-tier
  dependent (~1,024 tokens on Opus/Sonnet 4.x); TTL 5-min or 1-hr; pricing ≈ 1.25× input for a 5-min
  cache write, 2× for 1-hr write, **0.1× for reads**.
- **OpenAI**: fully automatic (no opt-in), triggers at ~1,024 tokens (2,048 on older models) on an
  **exact prefix match**; ~50% read discount on older models, 0.1× read / 1.25× write on the newest tier.
- **OpenRouter**: passes provider-native caching through — Anthropic still needs explicit breakpoints,
  OpenAI stays automatic.
- **Implication for 005**: keep one prompt order (stable system + format rules first, volatile chunks +
  query last) and branch only to inject the `cache_control` breakpoint for Claude models.
- **Re-verify before hard-coding**: newest model-tier minimums (Opus 5 / GPT-5.6-class) and OpenAI's
  explicit-breakpoint API — the live docs referenced tiers newer than the researcher's training data.


## Question

Establish the exact prompt-caching mechanics for the paid externals so ticket 005 can be decided.

Deliver a short comparison table of `{provider, mechanism, min cacheable size, TTL, price delta
(cache write vs read), how to structure our prompt}` for:
- **Anthropic Messages API** — `cache_control` usage, minimum cacheable prefix size (tokens), TTL
  options (5-min vs 1-hr), max breakpoints, write-vs-read pricing.
- **OpenAI** — automatic prefix caching: threshold to trigger, ordering requirements, discount.
- **OpenRouter** — whether/how it passes caching through per underlying provider.

Findings → `.wayfinder/research/R01-findings.md`, linked back here on resolution.
