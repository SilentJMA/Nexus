"""Provider readiness: warn before a sync or query fails on an unconfigured LLM."""

from app.config import ProviderModelConfig, ProvidersConfig, _unset_if_placeholder
from app.providers.registry import capability_problem, provider_readiness


def test_local_providers_need_no_key() -> None:
    lm = ProviderModelConfig(provider="lmstudio", model="m", base_url="http://localhost:1234/v1")
    config = ProvidersConfig(embed=lm, distill=lm, rerank=lm, synthesize=lm)
    assert provider_readiness(config) == {}


def test_unset_capabilities_are_reported() -> None:
    assert set(provider_readiness(ProvidersConfig())) == {"embed", "distill", "rerank", "synthesize"}


def test_hosted_provider_without_key_is_reported() -> None:
    assert capability_problem("embed", ProviderModelConfig(provider="openai", model="x"))


def test_openai_compatible_local_url_needs_no_key() -> None:
    pmc = ProviderModelConfig(provider="openai", model="x", base_url="http://127.0.0.1:1234/v1")
    assert capability_problem("embed", pmc) is None


def test_anthropic_cannot_embed() -> None:
    pmc = ProviderModelConfig(provider="anthropic", model="x", api_key="k")
    assert capability_problem("embed", pmc)
    assert capability_problem("synthesize", pmc) is None


def test_unresolved_env_placeholder_is_not_a_key() -> None:
    assert _unset_if_placeholder("${OPENAI_API_KEY}") == ""
    assert _unset_if_placeholder("sk-real") == "sk-real"
