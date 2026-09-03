# R01 — Prompt-Caching Mechanics Across Providers (Anthropic / OpenAI / OpenRouter)

**Ticket:** Establish exact prompt-caching mechanics for a synthesis-prompt-caching decision in Nexus (RAG synthesis).
**Researched:** 2026-09-03
**Primary sources:** platform.claude.com/docs (Anthropic), developers.openai.com/api/docs (OpenAI), openrouter.ai/docs (OpenRouter).

> **Currency caveat.** The official docs fetched on this date reference model tiers that are newer than the assistant's Jan-2026 training data (e.g. Claude Opus 5 / Fable 5.1 / Mythos 5.1, GPT-5.6, OpenAI `prompt_cache_breakpoint`). The **mechanics and multipliers** below are quoted from the live docs and are internally consistent with long-standing behavior; treat the **specific model-tier minimums and the very newest OpenAI explicit-breakpoint API** as the items most worth re-verifying against the live docs before you hard-code them.

---

## Comparison table

| Provider | Mechanism | Min cacheable prefix (tokens) | TTL options | Price delta (write vs read vs normal input) | How to structure the prompt to hit it |
|---|---|---|---|---|---|
| **Anthropic Messages API** | **Explicit opt-in.** Set `"cache_control": {"type": "ephemeral"}` on a content block (tools / system / message / tool_result). System caches the prefix up to and including that block. Up to **4** explicit breakpoints; can also auto-advance one breakpoint on the last cacheable block. | Model-dependent: **1,024** for Opus 4.x / Sonnet 4.x / Sonnet 5 / Opus 4.8; **512** for the newest small tiers (Fable 5 / 5.1, Mythos 5 / 5.1, Opus 5); **2,048** for Haiku 3.5 & some previews; **4,096** for Haiku 4.5 and Opus 4.5/4.6. Shorter prefixes silently skip caching (no error). | **5-min** (default, `type:"ephemeral"`) and **1-hour** (`"ttl":"1h"`). Lifetime measured from the **start** of the request that writes/reads the entry. | Write 5m = **1.25×** base input; Write 1h = **2×**; Read (hit/refresh) = **0.1×** base input (**0.025×** on Fable 5.1 / Mythos 5.1). Output priced normally. | Put the largest **stable** prefix first (tools → system → static instructions), then one `cache_control` breakpoint at the end of the stable region; put volatile content (retrieved chunks, user turn) **after** it. |
| **OpenAI (Responses/Chat)** | **Automatic** — no config required, on by default for supported models. Longest previously-seen **prefix** is reused. (Newest models add optional **explicit** breakpoints via `prompt_cache_breakpoint` + `prompt_cache_options`, and `prompt_cache_key` to steer routing.) | **1,024** tokens for GPT-5.6+ (**2,048** for models older than GPT-5.6). Caching then applies in ~128-token increments above the threshold. | Not user-settable. Cached prefix eligible for reuse for **~30 min** after last use on GPT-5.6+ (older models: minutes-scale in-memory, up to ~1h off-peak). No hard guarantee. | Historically read = **0.5×** (50% off) cached input on GPT-4o/4.1-era models. On **GPT-5.6+** docs quote read = **0.1×** and write = **1.25×** base input. No separate "write" charge on older automatic-only models. | Keep the **static** portion (system/developer message, tool defs, format rules) **verbatim and first**; never let anything before the breakpoint change between calls. Put retrieved chunks + user query **last**. Optionally set a stable `prompt_cache_key` per tenant/route. |
| **OpenRouter** | **Pass-through.** For **Anthropic** you must send the same explicit `cache_control` breakpoints (max **4**) exactly as you would to Anthropic direct (OpenRouter also supports auto-advancing the last breakpoint). For **OpenAI** it is **automatic**, inherited from OpenAI — nothing to add. | Inherits the underlying provider's minimum (see above). | Inherits underlying provider TTLs (Anthropic 5m/1h; OpenAI ~30 min). | Inherits underlying multipliers: Anthropic 1.25×/2× write, 0.1× read; OpenAI automatic discount. OpenRouter surfaces cache tokens/cost in the `usage` object (request `usage: {include: true}` on streaming to see it). | Same as the underlying provider. For Anthropic-via-OpenRouter you MUST add `cache_control`; for OpenAI-via-OpenRouter you need nothing. Do not assume one code path serves both. |

---

## Provider notes

### 1. Anthropic
- **Breakpoints:** max **4** explicit `cache_control` blocks; each looks **back up to 20 blocks** for a matching prefix. If all 4 slots are used, adding more returns HTTP **400**.
- **Cacheable:** tools, system, text messages, images/documents, tool_use & tool_result. **Not cacheable:** thinking blocks (marked directly), sub-content blocks like citations, empty text blocks.
- **Usage accounting:** `cache_creation_input_tokens` (write), `cache_read_input_tokens` (read, 0.1×), `input_tokens` (uncached tail). Total = sum of the three.
- **Worked example (Opus 5):** base input $5/MTok → 5m write $6.25, 1h write $10, read $0.50, output $25.

### 2. OpenAI
- **Nothing to opt into** for the discount — automatic once a prompt crosses the threshold and shares a prefix with a recent request. The only "structuring" lever is **prefix stability + ordering**.
- Only an **exact rendered-prefix match** is reused; any change before the match point invalidates everything downstream — so keep static content byte-identical and at the front.
- The **explicit breakpoint API** (`prompt_cache_breakpoint`, `prompt_cache_options.mode`) is the newest addition and is the least-certain detail here — verify before relying on it.

### 3. OpenRouter
- OpenRouter does **not** invent a caching layer; it forwards provider-native caching. The behavioral split is the important part: **Anthropic = explicit `cache_control` required**, **OpenAI = automatic, no flags**.
- Cache cost/tokens appear in the response `usage`; on streaming, request `usage: { include: true }` to receive it.

---

## Recommendation for Nexus

For a RAG synthesis prompt shaped as **`[system instructions + answer-format rules]` (stable)** followed by **`[retrieved chunks + user query + conversation]` (volatile)**, the ordering is the same everywhere and it already matches the ideal: **put the entire stable block first, the volatile block last** — never interleave.

- **Anthropic (direct or via OpenRouter):** Place tool definitions (if any) and the system + format-rules block first, then set **one** `cache_control: {type:"ephemeral"}` breakpoint at the **end of the stable region** (the boundary just before retrieved chunks). Use the **5-minute** TTL for interactive traffic; switch that single breakpoint to **`ttl:"1h"`** only if the same system/format prefix is reused for >5 min stretches (batch/eval runs) — the 2× write is only worth it when reads amortize it. Ensure the stable prefix clears the model's minimum (1,024 tokens on the Sonnet/Opus 4.x tiers); pad or consolidate instructions if it's borderline. Keep 3 breakpoints in reserve if you later want to also cache a large, semi-stable retrieved corpus.
- **OpenAI (direct or via OpenRouter):** Do nothing special — caching is automatic. Just guarantee the stable block is **byte-identical across calls and physically first** (no timestamps, no per-request IDs, no shuffled tool order before the volatile content). Optionally attach a stable `prompt_cache_key` per tenant/route to improve hit routing. Confirm the stable prefix exceeds **1,024 tokens** (GPT-5.6+) so it's eligible.
- **Cross-provider code path:** Because Anthropic needs an explicit breakpoint and OpenAI needs none, Nexus should branch on provider when building the request: inject `cache_control` for Anthropic/Claude models (incl. via OpenRouter) and skip it for OpenAI. The **prompt ordering itself stays identical**, so the branch is one small conditional at serialization time, not two prompt builders.

---

## Source URLs
- Anthropic prompt caching: https://platform.claude.com/docs/en/docs/build-with-claude/prompt-caching (redirected from docs.anthropic.com/en/docs/build-with-claude/prompt-caching)
- OpenAI prompt caching: https://developers.openai.com/api/docs/guides/prompt-caching (redirected from platform.openai.com/docs/guides/prompt-caching)
- OpenRouter prompt caching: https://openrouter.ai/docs/features/prompt-caching
