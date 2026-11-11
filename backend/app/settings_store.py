"""Settings store: the config-round-trip seam.

A deep module over `config.yaml`. It owns the two halves of one contract that
were previously smeared across two 100-line handlers:

- **read side** (`view` + `redact`): shape the in-memory `Settings` into the API
  sections, redacting secrets to `****`.
- **write side** (`merge` + `apply`): coerce/clamp each field, **preserve a
  stored secret when the client sends back its `****` placeholder**, and persist
  to the YAML file.

`view` and `merge` are pure/static, so the redaction and — most importantly —
the secret-preservation rule are unit-testable without HTTP or a running app.
The hot-reload handshake (rebuilding the provider registry and search pipeline)
stays in the request handler, since it mutates live `app.state`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from app.providers.registry import AVAILABLE_PROVIDERS

ALL_RETRIEVERS = ["vector", "fulltext", "code", "thread_summary", "slack_fts", "wiki_vector"]


class SettingsResponse(BaseModel):
    general: dict[str, Any]
    llm_providers: dict[str, Any]
    search: dict[str, Any]
    auth: dict[str, Any]
    notifications: dict[str, Any]


class SettingsUpdateRequest(BaseModel):
    app: dict[str, Any] | None = None
    providers: dict[str, Any] | None = None
    search: dict[str, Any] | None = None
    server: dict[str, Any] | None = None
    auth: dict[str, Any] | None = None
    notifications: dict[str, bool] | None = None


class SettingsStore:
    def __init__(self, config_path: Path) -> None:
        self._path = config_path

    # --- read side --------------------------------------------------------

    @staticmethod
    def redact(value: str) -> str:
        """Redact a sensitive value to a `****` preview."""
        if not value:
            return ""
        return value[:4] + "****" if len(value) > 4 else "****"

    @classmethod
    def view(cls, settings: Any, notification_prefs: dict[str, bool]) -> SettingsResponse:
        """Shape the in-memory settings into API sections, secrets redacted."""

        from app.providers import policy as provider_policy

        def _cap(pmc: Any) -> dict[str, Any]:
            return {
                "provider": pmc.provider,
                "model": pmc.model,
                "api_key": cls.redact(pmc.api_key),
                "has_key": bool(pmc.api_key),
                "base_url": pmc.base_url or "",
                # Where content goes: "local" stays on your network.
                "locality": provider_policy.provider_locality(pmc.provider, pmc.base_url) if pmc.provider else None,
                "policy_problem": provider_policy.problem(pmc.provider, pmc.base_url),
            }

        auth = settings.auth
        weights = {
            name: float(settings.search.retriever_weights.get(name, 1.0))
            for name in ALL_RETRIEVERS
        }
        return SettingsResponse(
            general={
                "instance_name": settings.app.name,
                "instance_url": settings.app.url,
                "default_project_id": settings.app.default_project_id,
                "query_log_retention_days": settings.app.query_log_retention_days,
                "audit_log_retention_days": settings.app.audit_log_retention_days,
                "host": settings.server.host,
                "port": settings.server.port,
                "log_level": settings.server.log_level,
                "cors_origins": settings.server.cors_origins,
            },
            llm_providers={
                "available_providers": AVAILABLE_PROVIDERS,
                # Per provider, with its default endpoint: locality, and why
                # policy forbids it (null when allowed).
                "provider_policy": {
                    name: {
                        "locality": provider_policy.provider_locality(name),
                        "problem": provider_policy.problem(name),
                    }
                    for name in AVAILABLE_PROVIDERS
                },
                "allowed_providers": provider_policy.allowed_providers(),
                "embed": _cap(settings.providers.embed),
                "distill": _cap(settings.providers.distill),
                "rerank": _cap(settings.providers.rerank),
                "synthesize": _cap(settings.providers.synthesize),
                "embedding_dim": settings.providers.embedding_dim,
            },
            search={
                "rrf_k": settings.search.rrf_k,
                "rerank_top_n": settings.search.rerank_top_n,
                "rerank_enabled": settings.search.rerank_enabled,
                "rerank_timeout_s": settings.search.rerank_timeout_s,
                "max_results_per_source": settings.search.max_results_per_source,
                "context_expansion_chunks": settings.search.context_expansion_chunks,
                "context_expansion_top_n": settings.search.context_expansion_top_n,
                "synthesis_max_chars_per_item": settings.search.synthesis_max_chars_per_item,
                "synthesis_max_total_chars": settings.search.synthesis_max_total_chars,
                "synthesis_max_history_chars": settings.search.synthesis_max_history_chars,
                "retriever_weights": weights,
                "age_decay": settings.search.age_decay.model_dump(),
                "answer_cache": settings.search.answer_cache.model_dump(),
            },
            auth={
                "mode": "oidc" if auth.oidc_issuer else "api_key",
                "oidc_provider": auth.oidc_provider,
                "oidc_issuer": auth.oidc_issuer,
                "oidc_audience": auth.oidc_audience,
                "oidc_jwks_url": auth.oidc_jwks_url,
                "oidc_client_id": auth.oidc_client_id,
                "has_client_secret": bool(auth.oidc_client_secret),
                "default_role": auth.default_role,
                "allow_api_keys": auth.allow_api_keys,
                "require_project_scope": auth.require_project_scope,
                "invite_expiry_days": auth.invite_expiry_days,
                "invite_allowed_domains": auth.invite_allowed_domains,
            },
            notifications={
                "prefs": notification_prefs,
                "note": "Notification preferences are saved per user.",
            },
        )

    # --- write side -------------------------------------------------------

    @staticmethod
    def is_secret_placeholder(val: Any) -> bool:
        """True when `val` is empty or a redacted `****` preview (never persist it)."""
        return not isinstance(val, str) or val == "" or "****" in val

    @classmethod
    def merge(cls, raw: dict[str, Any], body: SettingsUpdateRequest) -> dict[str, Any]:
        """Merge an update into the raw config dict (pure — no IO).

        Coerces and clamps each field to its type/range and preserves stored
        secrets when the client sends back the `****` placeholder.
        """
        if body.app:
            existing_app = raw.get("app", {}) or {}
            for key in ("name", "url", "default_project_id"):
                if key in body.app:
                    existing_app[key] = str(body.app[key] or "")
            for key in ("query_log_retention_days", "audit_log_retention_days"):
                if key in body.app:
                    existing_app[key] = max(1, int(body.app[key]))
            raw["app"] = existing_app

        if body.providers:
            existing = raw.get("providers", {}) or {}
            for cap in ("embed", "distill", "rerank", "synthesize"):
                if cap in body.providers:
                    cap_update = body.providers[cap] or {}
                    existing.setdefault(cap, {})
                    for field in ("provider", "model", "api_key", "base_url"):
                        if field in cap_update:
                            val = cap_update[field]
                            if field == "api_key" and cls.is_secret_placeholder(val):
                                continue
                            existing[cap][field] = val
            if "embedding_dim" in body.providers:
                dim = int(body.providers["embedding_dim"])
                if dim in (256, 384, 512, 768, 1024, 1536, 3072):
                    existing["embedding_dim"] = dim
            raw["providers"] = existing

        if body.search:
            existing_search = raw.get("search", {}) or {}
            for key in (
                "rrf_k", "rerank_top_n", "max_results_per_source", "context_expansion_chunks",
                "context_expansion_top_n", "synthesis_max_chars_per_item", "synthesis_max_total_chars",
                "synthesis_max_history_chars",
            ):
                if key in body.search:
                    existing_search[key] = int(body.search[key])
            if "rerank_enabled" in body.search:
                existing_search["rerank_enabled"] = bool(body.search["rerank_enabled"])
            if "rerank_timeout_s" in body.search:
                existing_search["rerank_timeout_s"] = max(0.5, float(body.search["rerank_timeout_s"]))
            if "retriever_weights" in body.search:
                existing_search["retriever_weights"] = {
                    k: float(v)
                    for k, v in (body.search["retriever_weights"] or {}).items()
                    if k in ALL_RETRIEVERS
                }
            if "age_decay" in body.search:
                existing_decay = existing_search.get("age_decay", {}) or {}
                existing_decay.update({k: int(v) for k, v in (body.search["age_decay"] or {}).items()})
                existing_search["age_decay"] = existing_decay
            if "answer_cache" in body.search:
                ac_in = body.search["answer_cache"] or {}
                ac = existing_search.get("answer_cache", {}) or {}
                if "enabled" in ac_in:
                    ac["enabled"] = bool(ac_in["enabled"])
                if "project_ids" in ac_in:
                    ac["project_ids"] = [str(p) for p in (ac_in["project_ids"] or [])]
                if "similarity_threshold" in ac_in:
                    ac["similarity_threshold"] = min(1.0, max(0.5, float(ac_in["similarity_threshold"])))
                if "ttl_seconds" in ac_in:
                    ac["ttl_seconds"] = max(60, int(ac_in["ttl_seconds"]))
                if "max_entries_per_scope" in ac_in:
                    ac["max_entries_per_scope"] = max(1, int(ac_in["max_entries_per_scope"]))
                existing_search["answer_cache"] = ac
            raw["search"] = existing_search

        if body.server:
            existing_server = raw.get("server", {}) or {}
            for key in ("host", "log_level"):
                if key in body.server and body.server[key]:
                    existing_server[key] = str(body.server[key])
            if "port" in body.server:
                existing_server["port"] = int(body.server["port"])
            if "cors_origins" in body.server:
                origins = body.server["cors_origins"]
                if isinstance(origins, str):
                    origins = [o.strip() for o in origins.replace("\n", ",").split(",") if o.strip()]
                existing_server["cors_origins"] = list(origins)
            raw["server"] = existing_server

        if body.auth:
            existing_auth = raw.get("auth", {}) or {}
            oidc = existing_auth.get("oidc", {}) or {}
            if "oidc_provider" in body.auth:
                oidc["provider"] = str(body.auth["oidc_provider"] or "")
            if "oidc_client_id" in body.auth:
                oidc["client_id"] = str(body.auth["oidc_client_id"] or "")
            if "oidc_client_secret" in body.auth and not cls.is_secret_placeholder(body.auth["oidc_client_secret"]):
                oidc["client_secret"] = str(body.auth["oidc_client_secret"])
            existing_auth["oidc"] = oidc
            for key in ("oidc_issuer", "oidc_audience", "oidc_jwks_url", "default_role"):
                if key in body.auth:
                    existing_auth[key] = str(body.auth[key] or "")
            for key in ("allow_api_keys", "require_project_scope"):
                if key in body.auth:
                    existing_auth[key] = bool(body.auth[key])
            if "invite_expiry_days" in body.auth:
                try:
                    existing_auth["invite_expiry_days"] = max(1, min(365, int(body.auth["invite_expiry_days"])))
                except (TypeError, ValueError):
                    pass
            if "invite_allowed_domains" in body.auth:
                domains_raw = body.auth["invite_allowed_domains"]
                if isinstance(domains_raw, str):
                    domains_raw = [domains_raw]
                existing_auth["invite_allowed_domains"] = [
                    d.strip().lower().lstrip("@")
                    for d in (domains_raw or [])
                    if isinstance(d, str) and d.strip()
                ]
            raw["auth"] = existing_auth

        return raw

    # --- persistence ------------------------------------------------------

    def load(self) -> dict[str, Any]:
        if not self._path.exists():
            raise FileNotFoundError(str(self._path))
        with open(self._path) as f:
            return yaml.safe_load(f) or {}

    def save(self, raw: dict[str, Any]) -> None:
        with open(self._path, "w") as f:
            yaml.dump(raw, f, default_flow_style=False, sort_keys=False)

    def apply(self, body: SettingsUpdateRequest) -> None:
        """Load the config file, merge the update in, and write it back."""
        self.save(self.merge(self.load(), body))
