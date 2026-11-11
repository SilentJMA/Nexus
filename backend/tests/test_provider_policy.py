"""Provider allow-list, locality and the update check (C07)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import ProviderModelConfig
from app.providers import policy
from app.providers.registry import ProviderRegistry, capability_problem


def _public(_host):  # a resolver that always answers with a public address
    return ["93.184.216.34"]


def _private(_host):
    return ["10.20.30.40"]


@pytest.fixture(autouse=True)
def reset_policy():
    yield
    policy.configure(SimpleNamespace(allowed_providers=[], allowed_base_urls=[]))


@pytest.mark.parametrize(
    ("provider", "base_url", "resolve", "expected"),
    [
        ("ollama", "", _public, "local"),
        ("lmstudio", "", _public, "local"),
        ("openai", "http://localhost:1234/v1", _public, "local"),
        ("openai", "http://10.0.0.5:8000", _public, "local"),
        ("openai", "https://api.openai.com/v1", _public, "hosted"),
        ("openai", "", _public, "hosted"),
        ("anthropic", "", _public, "hosted"),
        ("openai", "https://llm.corp.example/v1", _private, "local"),   # resolves to a private address
        ("ollama", "https://ollama.vendor.example", _public, "hosted"),  # a "local" provider pointed outward
        ("openai", "https://does-not-resolve.invalid/v1", lambda h: (_ for _ in ()).throw(OSError()), "hosted"),
    ],
)
def test_locality(provider, base_url, resolve, expected) -> None:
    assert policy.provider_locality(provider, base_url, resolve=resolve) == expected


def test_empty_lists_allow_everything() -> None:
    policy.configure(SimpleNamespace(allowed_providers=[], allowed_base_urls=[]))
    assert policy.problem("openai") is None and policy.problem("ollama") is None


def test_allowed_providers_refuses_the_rest_with_one_message() -> None:
    policy.configure(SimpleNamespace(allowed_providers=["ollama"], allowed_base_urls=[]))
    assert policy.problem("ollama") is None
    assert policy.problem("openai") == "Provider openai is not allowed by this installation's policy."

    pmc = ProviderModelConfig(provider="openai", model="gpt-4o", api_key="k")
    assert "not allowed by this installation's policy" in capability_problem("synthesize", pmc)
    with pytest.raises(policy.ProviderNotAllowedError):
        policy.check("openai")


def test_allowed_base_urls_accept_hosts_globs_and_networks() -> None:
    policy.configure(SimpleNamespace(
        allowed_providers=[], allowed_base_urls=["llm.corp.example", "*.models.example", "10.0.0.0/8", "127.0.0.0/8"],
    ))
    assert policy.problem("openai", "https://llm.corp.example/v1") is None
    assert policy.problem("openai", "https://eu.models.example/v1") is None
    assert policy.problem("openai", "http://10.1.2.3:8000/v1") is None
    assert "allowed_base_urls" in policy.problem("openai", "https://api.openai.com/v1")
    assert "allowed_base_urls" in policy.problem("openai")  # default endpoint is judged too
    assert policy.problem("ollama", resolve=lambda h: ["127.0.0.1"]) is None


async def test_settings_show_locality_and_refuse_a_forbidden_provider(client, auth_headers) -> None:
    body = (await client.get("/api/settings", headers=auth_headers)).json()["llm_providers"]
    assert body["provider_policy"]["openai"] == {"locality": "hosted", "problem": None}
    assert body["provider_policy"]["ollama"]["locality"] == "local"
    assert "locality" in body["synthesize"]

    policy.configure(SimpleNamespace(allowed_providers=["ollama"], allowed_base_urls=[]))
    refused = await client.put("/api/settings", headers=auth_headers,
                               json={"providers": {"synthesize": {"provider": "openai", "model": "gpt-4o"}}})
    assert refused.status_code == 422
    assert "not allowed by this installation's policy" in refused.json()["detail"]

    listed = (await client.get("/api/settings", headers=auth_headers)).json()["llm_providers"]
    assert "not allowed" in listed["provider_policy"]["openai"]["problem"]
    assert listed["allowed_providers"] == ["ollama"]

    for path, payload in (
        ("/api/settings/test-provider", {"capability": "synthesize", "provider": "openai", "model": "gpt-4o"}),
        ("/api/settings/provider-models", {"provider": "openai"}),
    ):
        result = (await client.post(path, headers=auth_headers, json=payload)).json()
        assert result["ok"] is False and "not allowed" in result["error"]


async def test_disabled_update_check_makes_no_request(client, auth_headers, monkeypatch) -> None:
    import httpx

    def _fail(*args, **kwargs):
        raise AssertionError("the update check must not open an HTTP client when disabled")

    app_cfg = client._transport.app.state.settings.app
    monkeypatch.setattr(app_cfg, "update_check_enabled", False)
    monkeypatch.setattr(httpx, "AsyncClient", _fail)
    body = (await client.get("/api/version", headers=auth_headers)).json()
    assert body["update_available"] is False and body["update_check"] == "disabled"
