# Sizing Spike: Route LLM Synthesis / Rerank to Cerebras Inference

**Status:** Out-of-scope research spike (no application code changed)
**Date:** 2026-09-03
**Question:** How big is the latency win from routing streaming synthesis and/or reranking to Cerebras Inference vs. typical OpenAI/Anthropic hosted models?

---

## TL;DR verdict

Routing **streaming chat synthesis** to Cerebras is a **large, order-of-magnitude latency win** — Cerebras advertises ~1,500–3,000 output tokens/sec vs. ~40–130 tok/s for hosted Anthropic/OpenAI models, i.e. **roughly 15–60x faster token generation**. It is OpenAI-API-compatible, so it can slot into an existing OpenAI-style provider with minimal glue (base_url + key + model id swap). The main catch is model choice: the public rate card is essentially **open-weight models only** (gpt-oss-120b, Qwen, Gemma preview) — there is no Claude/GPT-4-class frontier model and **no embeddings or rerank endpoint**, so "route rerank to Cerebras" would mean an LLM-as-reranker pattern, not a drop-in rerank API. Verdict: **synthesis routing justifies a dedicated future effort; rerank routing is marginal / not directly supported.**

---

## 1. Cerebras Inference throughput (advertised, official)

Wafer-scale hardware; headline output tokens/sec:

| Model | Advertised output tok/s | Source |
| --- | --- | --- |
| `gpt-oss-120b` (OpenAI open model) | **~3,000 tok/s** (docs); ~1,700 tok/s sustained per Artificial Analysis (Jul 2026) | inference-docs models overview; AA |
| `qwen-3.8-27b` | **~1,500 tok/s** | inference-docs models overview |
| Llama 3.1 8B | **~1,800–2,000+ tok/s** | Cerebras launch/3x-faster blog |
| Llama 3.1 70B | **~2,100 tok/s** (was 450 at launch, 3x boost) | Cerebras "3x faster" blog |
| Llama 3.1 405B | **~969 tok/s** | Cerebras 405B blog |

Cerebras frames this as **~16x faster than GPU solutions and ~68x faster than hyperscale clouds**. Note the gap between vendor headline (3,000) and independent sustained measurement (~1,700 for gpt-oss-120b) — treat headline numbers as best-case.

> ⚠️ **Freshness flag:** The Llama 3.1 8B/70B/405B numbers are from 2024 launch-era blogs. As of mid-2026 the **public per-token rate card lists only open-weight models** (gpt-oss-120b production; Gemma 4 31B and ZAI-GLM-4.7 as previews). Llama/Qwen3/Mistral/DeepSeek families appear to be available only via **Dedicated (reserved-capacity) endpoints**, not the public pay-per-token catalog. Confirm current catalog at the models page before committing.

## 2. Comparable OpenAI / Anthropic throughput (for contrast)

| Model | Output tok/s (approx) | Source |
| --- | --- | --- |
| Claude 4.5 Sonnet (non-reasoning) | **~41.5 tok/s** | Artificial Analysis |
| Claude 4.5 Sonnet (reasoning) | **~47.3 tok/s** | Artificial Analysis |
| GPT-4o class | **~80–130 tok/s** (typical; varies by load) | general benchmarks |

So Cerebras is roughly **15–60x faster in raw generation speed** depending on which model you compare. For a streaming synthesis step producing, say, 800 output tokens: ~0.3–0.5s on Cerebras vs. ~6–20s on a hosted Anthropic model (generation time only, excluding TTFT/network).

## 3. API compatibility & capabilities

- **OpenAI-compatible: YES.** Docs page "OpenAI Compatibility" — "Use OpenAI client libraries with Cerebras Inference." Base URL `https://api.cerebras.ai/v1/`. Works with the OpenAI SDK by overriding `base_url` + API key, so it can drop into an OpenAI-style provider abstraction.
- Native SDK also exists: `from cerebras.cloud.sdk import Cerebras`, `client.chat.completions.create()`.
- **Documented endpoints:** `chat/completions`, `completions`, list/retrieve models, **batch** operations, **file management**, metrics, plus a customer/model-deployment management API.
- **Capabilities:** streaming, structured outputs, tool calling, prompt caching, image inputs; 50+ framework integrations.
- **Embeddings endpoint: NOT documented.** **Rerank endpoint: NOT documented.** → No drop-in rerank/embeddings API. Reranking on Cerebras would have to be done as LLM-as-judge/reranker via chat completions.

## 4. Pricing (published per-token rate card, mid-2026)

| Model | Input $/Mtok | Output $/Mtok |
| --- | --- | --- |
| `gpt-oss-120b` | $0.35 | $0.75 |
| `qwen-3-32b` | $0.40 | $0.80 |
| Gemma 4 31B (preview) | $0.99 | $1.49 |
| ZAI-GLM-4.7 (preview, deprecating) | $2.25 | $2.75 |

- **Free tier:** ~1,000,000 tokens/day, no credit card.
- **Reserved capacity:** ~$0.25–$0.60 /Mtok depending on model/volume.
- Pricing is competitive-to-cheap vs. frontier hosted models, but you are paying for open-weight model quality, not Claude/GPT-4-class reasoning.

## 5. Verdict (one paragraph)

**Route synthesis: worth a dedicated future effort.** The latency delta is genuinely order-of-magnitude (roughly 15–60x faster generation than Anthropic/OpenAI hosted endpoints), the API is OpenAI-compatible so integration cost is low (base_url + model-id swap behind the existing provider seam), and pricing is favorable. For any user-facing streaming synthesis step where perceived speed matters, this is a strong lever. **Two real constraints temper it:** (1) you trade frontier model quality for open-weight models (gpt-oss-120b is the strongest production option) — acceptable for extractive/grounded synthesis over retrieved context, riskier for hard reasoning; and (2) **there is no rerank or embeddings endpoint**, so "route rerank to Cerebras" is not a drop-in and would only make sense as an LLM-as-reranker pattern — that specific idea is marginal. Recommendation: scope a future spike around **synthesis only**, gated on a quality eval of gpt-oss-120b vs. the current model on real grounded-answer prompts, and confirm the live model catalog (Llama/Qwen availability shifted toward dedicated endpoints in 2026).

---

## Sources

- [Introducing Cerebras Inference (launch)](https://www.cerebras.ai/blog/introducing-cerebras-inference-ai-at-instant-speed)
- [Cerebras Inference now 3x faster: Llama 3.1-70B at 2,100 tok/s](https://www.cerebras.ai/blog/cerebras-inference-3x-faster)
- [Llama 3.1 405B at 969 tok/s](https://www.cerebras.ai/blog/llama-405b-inference)
- [gpt-oss-120b runs fastest on Cerebras](https://www.cerebras.ai/blog/openai-gpt-oss-120b-runs-fastest-on-cerebras)
- [Cerebras Inference docs — models overview](https://inference-docs.cerebras.ai/models/overview)
- [Cerebras Inference docs — chat completions / OpenAI compatibility](https://inference-docs.cerebras.ai/api-reference/chat-completions)
- [Cerebras docs index (llms.txt)](https://inference-docs.cerebras.ai/llms.txt)
- [Artificial Analysis — Claude 4.5 Sonnet performance](https://artificialanalysis.ai/models/claude-4-5-sonnet)
- Pricing aggregators (secondary, verify against official console): [pricepertoken.com/endpoints/cerebras](https://pricepertoken.com/endpoints/cerebras), [genai-prices cerebras.yml](https://github.com/pydantic/genai-prices/blob/main/prices/providers/cerebras.yml)

> **Caveats:** Vendor throughput headlines are best-case; independent (Artificial Analysis) sustained numbers run lower (~1,700 vs 3,000 tok/s for gpt-oss-120b). Llama/Qwen tok/s figures are 2024 launch-era. Live model catalog and pricing should be re-confirmed on the official console before any implementation decision.
