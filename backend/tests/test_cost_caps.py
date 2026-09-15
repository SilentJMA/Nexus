"""Unit tests for LLM cost-cap plumbing — pricing table + per-request accumulator."""

from __future__ import annotations

import contextvars

import pytest

from app import usage
from app.pricing import PRICES, PricingEntry, cost_usd


# ------------------------------------------------------------ pricing --


def test_cost_usd_known_model_totals_correctly() -> None:
    # Anthropic Haiku: 0.001 in / 0.005 out / 0.0001 read / 0.00125 write per 1k
    c = cost_usd(
        "anthropic", "claude-haiku-4-5-20251001",
        input_tokens=1000, output_tokens=500, cache_read=200, cache_write=100,
    )
    assert abs(c - (0.001 + 0.0025 + 0.00002 + 0.000125)) < 1e-6


def test_cost_usd_unknown_model_falls_back_to_zero() -> None:
    assert cost_usd("banana", "fruity-1", input_tokens=1000) == 0.0


def test_cost_usd_ollama_is_free_via_provider_fallback() -> None:
    assert cost_usd("ollama", "some-brand-new-local-model", input_tokens=99999) == 0.0
    assert cost_usd("lmstudio", "another", output_tokens=99999) == 0.0


def test_cost_usd_case_insensitive_provider() -> None:
    a = cost_usd("Anthropic", "claude-haiku-4-5-20251001", input_tokens=1000)
    b = cost_usd("anthropic", "claude-haiku-4-5-20251001", input_tokens=1000)
    assert a == b > 0


def test_pricing_table_all_prices_non_negative() -> None:
    for (provider, model), entry in PRICES.items():
        for attr in ("input_per_1k", "output_per_1k", "cache_read_per_1k", "cache_write_per_1k"):
            assert getattr(entry, attr) >= 0, f"{provider}/{model} has negative {attr}"


# ------------------------------------------------------------ usage --


def test_accumulator_scopes_per_task() -> None:
    """Two independent contexts must not see each other's entries."""
    seen = []

    def in_context_a():
        acc = usage.begin()
        usage.record_call("openai", "gpt-4o", input_tokens=100)
        seen.append(("a", len(acc.entries)))

    def in_context_b():
        acc = usage.begin()
        usage.record_call("anthropic", "claude-haiku-4-5-20251001", output_tokens=42)
        usage.record_call("openai", "gpt-4o-mini", input_tokens=10)
        seen.append(("b", len(acc.entries)))

    contextvars.Context().run(in_context_a)
    contextvars.Context().run(in_context_b)

    assert seen == [("a", 1), ("b", 2)]


def test_record_call_without_accumulator_is_noop() -> None:
    """No begin() → record_call quietly drops the record."""
    def fresh():
        assert usage.current() is None
        usage.record_call("openai", "gpt-4o", input_tokens=100)
        assert usage.current() is None

    contextvars.Context().run(fresh)


def test_total_tokens_sums_all_kinds() -> None:
    def in_ctx():
        usage.begin()
        usage.record_call(
            "anthropic", "claude-haiku-4-5-20251001",
            input_tokens=1, output_tokens=2, cache_read=3, cache_write=4,
        )
        acc = usage.current()
        assert acc.total_tokens == 10
        assert acc.total_cost_usd > 0

    contextvars.Context().run(in_ctx)


def test_total_cost_uses_pricing_table() -> None:
    def in_ctx():
        usage.begin()
        usage.record_call("ollama", "any-local", input_tokens=1_000_000)
        usage.record_call("openai", "gpt-4o-mini", input_tokens=1000, output_tokens=500)
        # Ollama contributes 0; only the OpenAI call counts.
        acc = usage.current()
        expected = 1000 * 0.00015 / 1000 + 500 * 0.0006 / 1000
        assert abs(acc.total_cost_usd - expected) < 1e-9

    contextvars.Context().run(in_ctx)
