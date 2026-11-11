"""Provider registry that maps capabilities to provider+model pairs."""

from __future__ import annotations

from typing import Any

from app.config import ProvidersConfig, ProviderModelConfig
from app.providers import policy as provider_policy
from app.providers.base import LLMProvider
from app.providers.anthropic import AnthropicProvider
from app.providers.openai_provider import OpenAIProvider
from app.providers.ollama import OllamaProvider
from app.providers.lmstudio import LMStudioProvider
from app.providers.openrouter import OpenRouterProvider


_PROVIDER_CLASSES: dict[str, type] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
    "lmstudio": LMStudioProvider,
    "openrouter": OpenRouterProvider,
}

AVAILABLE_PROVIDERS = list(_PROVIDER_CLASSES.keys())

# Hosted providers that refuse to run without an API key (unless pointed at a local URL).
_KEY_REQUIRED = {"anthropic", "openai", "openrouter"}

CAPABILITIES = ("embed", "distill", "rerank", "synthesize")


def capability_problem(capability: str, pmc: ProviderModelConfig) -> str | None:
    """Why this capability can't run yet, or None if it looks usable.

    Mirrors the checks the providers make at call time, so the UI can warn
    before a sync or query fails instead of after.
    """
    if not pmc.provider or not pmc.model:
        return f"No provider/model set for '{capability}'."
    if pmc.provider not in _PROVIDER_CLASSES:
        return f"Unknown provider '{pmc.provider}' for '{capability}'."
    not_allowed = provider_policy.problem(pmc.provider, pmc.base_url)
    if not_allowed:
        return not_allowed
    if capability == "embed" and pmc.provider == "anthropic":
        return "Anthropic has no embeddings API; choose another provider for 'embed'."
    if pmc.provider in _KEY_REQUIRED and not pmc.api_key:
        from app.providers.openai_provider import _is_local
        if not (pmc.base_url and _is_local(pmc.base_url)):
            return f"'{capability}' uses {pmc.provider} but no API key is set."
    return None


def provider_readiness(config: ProvidersConfig) -> dict[str, str]:
    """Map of capability -> problem, for every capability that isn't usable. Empty = ready."""
    problems: dict[str, str] = {}
    for cap in CAPABILITIES:
        problem = capability_problem(cap, getattr(config, cap))
        if problem:
            problems[cap] = problem
    return problems


class ProviderRegistry:
    """Maps capabilities (embed, distill, rerank, synthesize) to provider instances."""

    def __init__(self, config: ProvidersConfig) -> None:
        self._config = config
        self._instances: dict[str, LLMProvider] = {}

    def _get_or_create(self, pmc: ProviderModelConfig) -> LLMProvider:
        if not pmc.provider or not pmc.model:
            raise ValueError(
                "LLM provider not configured. Set provider and model "
                "for each capability in config.yaml under 'providers'."
            )
        provider_policy.check(pmc.provider, pmc.base_url)
        cache_key = f"{pmc.provider}:{pmc.model}:{pmc.base_url}"
        if cache_key not in self._instances:
            cls = _PROVIDER_CLASSES.get(pmc.provider)
            if cls is None:
                raise ValueError(
                    f"Unknown provider: {pmc.provider}. "
                    f"Available: {', '.join(AVAILABLE_PROVIDERS)}"
                )
            self._instances[cache_key] = cls(
                model=pmc.model,
                api_key=pmc.api_key,
                base_url=pmc.base_url,
            )
        return self._instances[cache_key]

    def get_embed_provider(self) -> LLMProvider:
        return self._get_or_create(self._config.embed)

    def embed_model_id(self) -> str:
        """Identity of the configured embed model, for namespacing cache keys."""
        return f"{self._config.embed.provider}:{self._config.embed.model}"

    def get_distill_provider(self) -> LLMProvider:
        return self._get_or_create(self._config.distill)

    def distill_model_id(self) -> str:
        """Identity of the configured distill model (also the eval judge)."""
        return f"{self._config.distill.provider}:{self._config.distill.model}"

    def get_rerank_provider(self) -> LLMProvider:
        return self._get_or_create(self._config.rerank)

    def rerank_model_id(self) -> str:
        """Identity of the configured rerank model, for namespacing cache keys."""
        return f"{self._config.rerank.provider}:{self._config.rerank.model}"

    def get_synthesize_provider(self) -> LLMProvider:
        return self._get_or_create(self._config.synthesize)

    def get_provider_for(self, capability: str) -> LLMProvider:
        """Look up a provider by capability name."""
        mapping: dict[str, ProviderModelConfig] = {
            "embed": self._config.embed,
            "distill": self._config.distill,
            "rerank": self._config.rerank,
            "synthesize": self._config.synthesize,
        }
        pmc = mapping.get(capability)
        if pmc is None:
            raise ValueError(f"Unknown capability: {capability}")
        return self._get_or_create(pmc)

    async def close(self) -> None:
        """Close all provider HTTP clients."""
        for provider in self._instances.values():
            if hasattr(provider, "close"):
                await provider.close()  # type: ignore[attr-defined]
        self._instances.clear()
