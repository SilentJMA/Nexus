"""LLM $-cost conversion — a hand-maintained price table.

Prices are per 1,000 tokens in USD, split by kind (input / output / cache
read / cache write). Providers publish these in press releases, not APIs,
so this file is edited by hand when models are upgraded. Unknown
``(provider, model)`` combinations fall back to zero with a one-line warning
log — an unknown model doesn't block the query, it just doesn't count
toward cost.

Sources (as of 2026-09):
- Anthropic pricing page (Sonnet 4/5, Haiku)
- OpenAI pricing page (gpt-4o, gpt-4o-mini, text-embedding-3-small)
- Ollama / LM Studio: local, priced at 0
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PricingEntry:
    """USD per 1,000 tokens, per kind. All fields default to 0 (self-hosted)."""

    input_per_1k: float = 0.0
    output_per_1k: float = 0.0
    cache_read_per_1k: float = 0.0
    cache_write_per_1k: float = 0.0


# ``(provider, model)`` → PricingEntry. Match is exact on both keys.
# Provider names are the lowercase strings used in `providers.<capability>.provider`.
PRICES: dict[tuple[str, str], PricingEntry] = {
    # --- Anthropic ---------------------------------------------------------
    ("anthropic", "claude-sonnet-5"): PricingEntry(
        input_per_1k=0.003, output_per_1k=0.015,
        cache_read_per_1k=0.0003, cache_write_per_1k=0.00375,
    ),
    ("anthropic", "claude-sonnet-4-20250514"): PricingEntry(
        input_per_1k=0.003, output_per_1k=0.015,
        cache_read_per_1k=0.0003, cache_write_per_1k=0.00375,
    ),
    ("anthropic", "claude-haiku-4-5-20251001"): PricingEntry(
        input_per_1k=0.001, output_per_1k=0.005,
        cache_read_per_1k=0.0001, cache_write_per_1k=0.00125,
    ),
    ("anthropic", "claude-opus-5"): PricingEntry(
        input_per_1k=0.015, output_per_1k=0.075,
        cache_read_per_1k=0.0015, cache_write_per_1k=0.01875,
    ),

    # --- OpenAI ------------------------------------------------------------
    ("openai", "gpt-4o"): PricingEntry(
        input_per_1k=0.0025, output_per_1k=0.01,
        cache_read_per_1k=0.00125,
    ),
    ("openai", "gpt-4o-mini"): PricingEntry(
        input_per_1k=0.00015, output_per_1k=0.0006,
        cache_read_per_1k=0.000075,
    ),
    ("openai", "text-embedding-3-small"): PricingEntry(input_per_1k=0.00002),
    ("openai", "text-embedding-3-large"): PricingEntry(input_per_1k=0.00013),

    # --- Ollama / LM Studio — local, no cost. Entries here so an unknown
    #     local model still lands in the table at zero rather than logging.
    ("ollama", ""): PricingEntry(),
    ("lmstudio", ""): PricingEntry(),
}


def cost_usd(
    provider: str,
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
) -> float:
    """Convert a completion's token totals into USD.

    Unknown ``(provider, model)`` combos return 0. For local providers
    (``ollama``, ``lmstudio``) the fallback lookup on ``(provider, "")``
    catches every model at zero without noise.
    """
    p = provider.lower()
    entry = PRICES.get((p, model))
    if entry is None:
        entry = PRICES.get((p, ""))
    if entry is None:
        logger.debug(
            "cost_usd: no pricing entry for provider=%s model=%s — counting as 0",
            provider, model,
        )
        return 0.0
    return (
        input_tokens * entry.input_per_1k / 1000.0
        + output_tokens * entry.output_per_1k / 1000.0
        + cache_read * entry.cache_read_per_1k / 1000.0
        + cache_write * entry.cache_write_per_1k / 1000.0
    )
