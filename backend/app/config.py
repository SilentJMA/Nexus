"""Application configuration loaded from YAML with environment variable substitution."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings


def _substitute_env_vars(value: Any) -> Any:
    """Recursively substitute ${VAR} and ${VAR:-default} patterns in YAML values."""
    if isinstance(value, str):
        pattern = re.compile(r"\$\{([^}]+)\}")
        def _replacer(match: re.Match[str]) -> str:
            var_expr = match.group(1)
            if ":-" in var_expr:
                var_name, default = var_expr.split(":-", 1)
                return os.environ.get(var_name.strip(), default.strip())
            return os.environ.get(var_expr.strip(), match.group(0))
        return pattern.sub(_replacer, value)
    if isinstance(value, dict):
        return {k: _substitute_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env_vars(item) for item in value]
    return value


def _unset_if_placeholder(value: Any) -> Any:
    """An unresolved ``${VAR}`` (env var not set) means "not configured", not a literal value."""
    if isinstance(value, str) and value.startswith("${"):
        return ""
    return value


class ProviderModelConfig(BaseModel):
    model_config = {"extra": "ignore"}

    provider: str = ""
    model: str = ""
    api_key: str = ""
    base_url: str = ""


class ProvidersConfig(BaseModel):
    embed: ProviderModelConfig = Field(default_factory=ProviderModelConfig)
    distill: ProviderModelConfig = Field(default_factory=ProviderModelConfig)
    rerank: ProviderModelConfig = Field(default_factory=ProviderModelConfig)
    synthesize: ProviderModelConfig = Field(default_factory=ProviderModelConfig)
    embedding_dim: int = 1536


class AuthConfig(BaseModel):
    model_config = {"extra": "ignore"}

    api_key: str = ""
    oidc_provider: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""
    default_role: str = "member"
    # Browser sign-in through the identity provider (authorisation-code flow).
    # Name shown on the sign-in button; defaults to the provider name.
    oidc_provider_label: str = ""
    # Role from group membership: {group claim value: admin|member|viewer}.
    # The highest matching role wins; no match falls back to default_role.
    groups_claim: str = "groups"
    role_mapping: dict[str, str] = Field(default_factory=dict)
    # Re-apply name and mapped role at every sign-in.
    sync_role_on_login: bool = True
    # Optional gates: e-mail domains that may sign in; a group everyone must have.
    allowed_email_domains: list[str] = Field(default_factory=list)
    require_group: str = ""
    # This address becomes an admin at first sign-in (a fresh SSO-only install
    # otherwise has nobody who can administer it).
    bootstrap_admin_email: str = ""
    session_idle_minutes: int = 30
    session_max_hours: int = 12
    # New API keys expire after this many days. 0 = they do not expire.
    api_key_max_age_days: int = 0
    # Failed sign-in attempts allowed per client address, and per key prefix,
    # within the window, before further attempts are refused. 0 = no limit.
    failed_auth_limit: int = 20
    failed_auth_window_minutes: int = 10
    allow_api_keys: bool = True
    require_project_scope: bool = False
    # Invitations
    invite_expiry_days: int = 7
    invite_allowed_domains: list[str] = Field(default_factory=list)


class AppConfig(BaseModel):
    model_config = {"extra": "ignore"}

    name: str = "Nexus"
    url: str = ""
    default_project_id: str = ""
    query_log_retention_days: int = 90
    audit_log_retention_days: int = 365
    # Conversations untouched for this many days are deleted. 0 = keep until
    # the user deletes them.
    conversation_retention_days: int = 0
    stale_sync_timeout_minutes: int = 120
    # Ask GitHub whether a newer version exists (admins see a banner). Off:
    # the app makes no outbound request for this.
    update_check_enabled: bool = True
    # Transparency. ai_notice: the line under the question box; empty = the
    # built-in text in the user's language. acceptable_use: markdown, or the
    # name of a .md/.txt file next to config.yaml.
    ai_notice: str = ""
    privacy_notice_url: str = ""
    acceptable_use: str = ""


class DatabaseConfig(BaseModel):
    url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/nexus"
    pool_size: int = 40
    max_overflow: int = 60
    pool_pre_ping: bool = True
    # Bring the schema up to date when the app starts (see app/schema_sync.py).
    # Turn off only if schema changes must go through a separate release step.
    auto_migrate: bool = True


class AgeDecayConfig(BaseModel):
    slack_half_life_days: int = 90
    wiki_half_life_days: int = 365
    code_half_life_days: int = 180
    custom_half_life_days: int = 365


class AnswerCacheConfig(BaseModel):
    """Opt-in semantic answer cache: serve a stored answer for a near-identical query.

    Off by default. A query is eligible only when it is the first turn of a conversation
    and every project in its scope is listed in ``project_ids``. Cached answers are
    invalidated whenever a source linked to one of those projects finishes a sync.
    """

    enabled: bool = True
    # Empty = every project (and the "all projects" scope). List project ids
    # to restrict caching to those.
    project_ids: list[str] = Field(default_factory=list)
    # Cosine similarity between query embeddings required for a hit. 0.95 allows
    # minor rephrasings to hit the cache while preserving answer quality.
    similarity_threshold: float = 0.95
    ttl_seconds: int = 3_600
    max_entries_per_scope: int = 32


class TranscriptionConfig(BaseModel):
    """Speech-to-text for uploaded audio / video (see app/ingest/transcription.py)."""

    model_config = {"extra": "ignore"}

    enabled: bool = True
    # "local": faster-whisper on this machine — no key, nothing leaves the box.
    # "openai": any OpenAI-compatible /audio/transcriptions endpoint.
    provider: str = "local"
    # local: tiny | base | small | medium | large-v3 (bigger = more accurate, slower)
    # openai: whisper-1, gpt-4o-mini-transcribe, …
    model: str = "base"
    base_url: str = ""
    api_key: str = ""          # defaults to OPENAI_API_KEY
    language: str = ""         # "" = detect; or an ISO code such as "en", "fr", "ar"
    max_upload_mb: int = 500


class IngestionConfig(BaseModel):
    enable_ocr: bool = False
    # The optional OCR packages (surya-ocr, marker-pdf) carry licence terms that
    # restrict commercial use. Set this once someone has read them and confirmed
    # this installation may use them; with enable_ocr on and this off, startup fails.
    ocr_terms_acknowledged: bool = False
    # Internal hosts sources may fetch from (hostnames, "*.corp.example", or CIDRs
    # like "10.0.0.0/8"). Everything non-public is refused otherwise; link-local
    # (cloud metadata) always is. See app/ingest_policy.py.
    allowed_internal_hosts: list[str] = Field(default_factory=list)
    # Folders a custom source may ingest via `paths`; empty disables local files.
    local_path_roots: list[str] = Field(default_factory=list)
    # Write a short description of every table with the distill model and
    # index it with the table, so questions asked in words find tables of
    # numbers. Sends table contents to the distill provider; one call per table.
    describe_tables: bool = False
    describe_tables_max_per_sync: int = 200
    transcription: TranscriptionConfig = Field(default_factory=TranscriptionConfig)


class SearchConfig(BaseModel):
    rrf_k: int = 60
    retriever_weights: dict[str, float] = Field(default_factory=lambda: {
        "vector": 1.0, "fulltext": 1.0, "code": 1.0,
    })
    rerank_top_n: int = 10
    rerank_enabled: bool = True
    rerank_timeout_s: float = 4.0
    use_llm_planner: bool = False
    max_results_per_source: int = 3
    context_expansion_chunks: int = 2
    # Only the top-N fused rows get neighbouring chunks merged in; the rest are
    # never shown to the synthesizer, so expanding them is pure latency.
    context_expansion_top_n: int = 10
    # Budget for the evidence text sent to synthesis (characters, ~4 chars/token).
    # The UI/citations still receive the full content; only the LLM input is clipped.
    synthesis_max_chars_per_item: int = 2_000
    synthesis_max_total_chars: int = 14_000
    # Low temperature keeps answers close to the evidence and repeatable.
    synthesis_temperature: float = 0.1
    # Budget for prior conversation turns sent with a follow-up (characters). The
    # newest turns are kept; older ones are dropped once it is spent, so a long
    # chat can't overflow a small-context model.
    synthesis_max_history_chars: int = 8_000
    age_decay: AgeDecayConfig = Field(default_factory=AgeDecayConfig)
    answer_cache: AnswerCacheConfig = Field(default_factory=AnswerCacheConfig)


class RateLimitTier(BaseModel):
    """Per-role rate-limit tier. Applied when no per-user override is set."""

    requests_per_hour: int = 100
    daily_token_budget: int = 1_000_000


class RateLimitsConfig(BaseModel):
    """Per-role and anonymous request-rate + token-budget tiers.

    Admin is exempt from both by default (``requests_per_hour=0`` here would
    still exempt admins because the check hard-codes that path — this tier's
    values act as a cap only if an admin ever loses exempt status).
    """

    enabled: bool = True
    admin: RateLimitTier = Field(default_factory=lambda: RateLimitTier(
        requests_per_hour=10_000, daily_token_budget=10_000_000,
    ))
    member: RateLimitTier = Field(default_factory=lambda: RateLimitTier(
        requests_per_hour=200, daily_token_budget=1_000_000,
    ))
    viewer: RateLimitTier = Field(default_factory=lambda: RateLimitTier(
        requests_per_hour=60, daily_token_budget=250_000,
    ))
    # Bucket applied by client IP to unauthenticated endpoints (setup/status,
    # invite lookup + accept). Small enough to survive brute-force probes.
    anon_requests_per_minute: int = 10


class SyncConfig(BaseModel):
    """Bounded concurrency for the sync scheduler.

    Two separate semaphores so a wave of scheduled polls can't starve a
    user's "Sync now" click from the UI. Total in-flight sync sessions
    is bounded by ``max_concurrent_scheduled + max_concurrent_manual`` —
    keeps sync from swallowing the DB pool + provider client budget at
    the 300-user reference load.
    """

    max_concurrent_scheduled: int = 3
    max_concurrent_manual: int = 2
    # Deletion propagation: every Nth successful sync, compare what is indexed
    # with what still exists at the source and remove the rest. 0 = never
    # automatically (an administrator can still run it by hand).
    reconcile_every_n_syncs: int = 24
    # Refuse to remove more than this share of a source in one pass.
    reconcile_max_delete_fraction: float = 0.5
    # Slack cannot list deletions: when > 0, the last N days are read again
    # and messages no longer returned are removed. 0 = off.
    slack_reconcile_days: int = 0


class CostCapsConfig(BaseModel):
    """Instance-wide LLM-cost boundaries.

    Per-user daily token budgets live in ``rate_limits.<role>.daily_token_budget``
    (or the ``token_budget_override`` on the users row). This block adds the
    instance-wide ``daily_usd_ceiling`` — a hard 402/429 when today's total
    cross-user spend meets or exceeds the ceiling, plus a warn threshold that
    stamps an ``X-Nexus-Cost-Warning`` header at 80% but doesn't block.
    """

    enabled: bool = True
    daily_usd_ceiling: float = 100.0
    warn_at_fraction: float = 0.8
    # How long we keep raw token_usage rows before the retention loop prunes
    # them. Aggregates for analytics are computed on read.
    usage_retention_days: int = 90


class GuardrailsConfig(BaseModel):
    """Deterministic request guardrails (see ``app/guardrails.py``).

    Three stages: the user's query, the retrieved evidence, the finished
    answer. Each mode is ``"block"`` / ``"flag"`` / ``"off"`` (evidence adds
    ``"drop"``). Every finding lands in ``guardrail_events`` for the admin
    console regardless of mode.
    """

    enabled: bool = True
    # Hard cap on a single question. ~4 chars per token, so 4000 ≈ 1k tokens.
    max_query_chars: int = 4_000
    # Direct injection / jailbreak phrasing in the user's question.
    prompt_injection: str = "block"
    # Instructions planted inside indexed documents. "flag" keeps the chunk
    # (the synthesis prompt treats evidence as quoted data); "drop" removes it.
    evidence_injection: str = "flag"
    # API keys, tokens, private keys pasted into a question are replaced with
    # [REDACTED:<kind>] before the text reaches a provider or the database.
    redact_secrets: bool = True
    redact_card_numbers: bool = True
    # Off by default: "who is jane@acme.com?" is a legitimate KB question.
    redact_emails: bool = False
    # Flag answers that contain credentials or recite the system prompt.
    scan_output: bool = True
    # Case-insensitive substrings an admin wants refused outright.
    blocked_terms: list[str] = Field(default_factory=list)
    retention_days: int = 90


class EvalsConfig(BaseModel):
    """Per-answer quality evaluation (see ``app/evals``).

    Heuristic scores (citation coverage/validity, abstention) are computed for
    every answer at zero cost. The LLM judge (groundedness + relevance) runs
    in the background on a sample, using the ``distill`` provider.
    """

    enabled: bool = True
    llm_judge: bool = True
    # Fraction of answers sent to the judge. 1.0 = every answer.
    judge_sample_rate: float = 0.25
    # Evidence characters shown to the judge (~4 chars/token).
    judge_max_evidence_chars: int = 8_000
    judge_max_concurrency: int = 4
    # Answers scoring below this overall are flagged for review.
    low_score_threshold: float = 0.5
    # Store question + answer text on the evaluation row so admins can review
    # it. Turn off to keep only scores.
    store_text: bool = True
    retention_days: int = 90


class GraphConfig(BaseModel):
    """Graph-augmented retrieval — entity/relation extraction and community detection.

    Off by default. When enabled, the sync scheduler runs an LLM extraction pass
    on newly-inserted/updated chunks to populate the entities and relations
    tables (migration 009). The graph retriever then joins these into RRF fusion.
    """

    enabled: bool = False
    # Skip extraction on chunks shorter than this — not worth an LLM call.
    min_chunk_chars: int = 200
    # Max chunks extracted per sync run (per source). Guards against runaway
    # LLM cost on large first syncs; remaining chunks are picked up next run.
    max_chunks_per_sync: int = 200
    # Batch size for the extraction LLM call; each batch is one prompt.
    extraction_batch_size: int = 4
    # Community detection runs on-demand (e.g. cron); this is the threshold
    # below which a community is not summarized (too small to be useful).
    community_min_size: int = 3


class PrivacyConfig(BaseModel):
    """Who may see what other people asked."""

    # The "most asked" list shows question text across all users. Admins always
    # see it; everyone else only when this is on.
    show_top_queries_to_all: bool = False
    # Administrator views (Quality, guardrail events, audit log, cost) show a
    # pseudonym instead of an e-mail address. Needs PRIVACY_PEPPER in .env.
    pseudonymize_admin_views: bool = False


class MemoryConfig(BaseModel):
    """Personal memory. Each person's memory is visible only to that person.

    Off for the installation by default. When on, each person still decides for
    themselves (Profile, then Memory); nothing is remembered until they do.
    """

    enabled: bool = False
    # Long-term memory: notes the person adds ("I work on the OTTO integration").
    max_notes: int = 50
    max_note_chars: int = 500
    # Episodic memory: excerpts of the person's own earlier conversations that
    # match the new question, limited to projects they can still read.
    episodic: bool = True
    episodic_results: int = 3
    episodic_max_chars: int = 1_500
    # Notes older than this are deleted; 0 keeps them until the person deletes them.
    retention_days: int = 180


class AccessConfig(BaseModel):
    # On: a user reads only the projects they are a member of (admins read
    # all), in search, listings and the MCP server. Off: every signed-in user
    # reads everything. Off by default so an upgrade does not hide anything;
    # run scripts/grant_all_memberships.py before turning it on.
    scope_by_project: bool = False


class GovernanceConfig(BaseModel):
    # A new source is not synced until an administrator approves it. Sources
    # that already existed when this version was installed count as approved.
    require_source_approval: bool = False
    # The most sensitive classification this installation may index:
    # public | internal | confidential | restricted.
    max_classification: str = "restricted"


class AuditConfig(BaseModel):
    """Where a copy of every audit entry and guardrail event is sent."""

    sink: str = "none"            # none | stdout | file | webhook
    file_path: str = "audit.jsonl"
    webhook_url: str = ""
    webhook_secret: str = ""      # signs each batch: X-Nexus-Signature: sha256=<hmac>
    queue_size: int = 10_000      # events held while the sink is slow; oldest dropped beyond this


class BackupConfig(BaseModel):
    # How long the id of an erased account is remembered, so that restoring a
    # backup erases it again. Must exceed the age of the oldest backup kept
    # (6 monthly backups by default).
    ledger_retention_days: int = 210
    # An append-only copy of the ledger next to the backups (the restored
    # database may predate the ledger rows). Empty = table and sink only.
    erasure_file: str = Field(default_factory=lambda: os.environ.get("ERASURE_LEDGER_FILE", ""))


class ComplianceConfig(BaseModel):
    # standard | strict. "strict" supplies stricter defaults for the settings
    # listed in app/compliance.py (STRICT_RULES); anything set in config.yaml
    # still wins. It also refuses to start without PRIVACY_PEPPER and
    # SESSION_SECRET.
    profile: Literal["standard", "strict"] = "standard"
    # Settings whose value came from the profile rather than config.yaml.
    from_profile: list[str] = Field(default_factory=list, exclude=True)
    # Users must accept the current acceptable-use policy before asking.
    require_policy_acceptance: bool = False
    # Model providers this installation may use; empty = any.
    allowed_providers: list[str] = Field(default_factory=list)
    # Endpoints providers may talk to: hostnames, "*.example.com" globs or
    # CIDRs; empty = any.
    allowed_base_urls: list[str] = Field(default_factory=list)


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    log_level: str = "info"


class Settings(BaseSettings):
    app: AppConfig = Field(default_factory=AppConfig)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    graph: GraphConfig = Field(default_factory=GraphConfig)
    rate_limits: RateLimitsConfig = Field(default_factory=RateLimitsConfig)
    cost_caps: CostCapsConfig = Field(default_factory=CostCapsConfig)
    sync: SyncConfig = Field(default_factory=SyncConfig)
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)
    evals: EvalsConfig = Field(default_factory=EvalsConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    compliance: ComplianceConfig = Field(default_factory=ComplianceConfig)
    access: AccessConfig = Field(default_factory=AccessConfig)
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
    audit: AuditConfig = Field(default_factory=AuditConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    # REDIS_URL is what docker-compose sets; without it every container would
    # dial its own localhost and silently fall back to in-process caching.
    redis_url: str = Field(default_factory=lambda: os.environ.get("REDIS_URL", "redis://localhost:6379/0"))

    model_config = {"env_prefix": "CK_"}

    @model_validator(mode="before")
    @classmethod
    def _apply_compliance_profile(cls, data: Any) -> Any:
        """With ``compliance.profile: strict``, fill every strict setting that was not given."""
        if not isinstance(data, dict):
            return data
        section = data.get("compliance")
        profile = section.get("profile") if isinstance(section, dict) else getattr(section, "profile", None)
        if profile != "strict" or not isinstance(section, dict):
            return data
        from app.compliance import STRICT_RULES

        filled: list[str] = []
        for rule in STRICT_RULES:
            node: Any = data
            *parents, leaf = rule.key.split(".")
            for part in parents:
                child = node.get(part)
                if child is None:
                    child = node[part] = {}
                if not isinstance(child, dict):
                    node = None  # given as a ready-made object: leave it alone
                    break
                node = child
            if node is not None and leaf not in node:
                node[leaf] = rule.strict
                filled.append(rule.key)
        section["from_profile"] = filled
        return data


_PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {}


def load_settings() -> Settings:
    """Load settings from config.yaml with env var substitution, falling back to defaults."""
    config_path = Path(os.environ.get("DK_CONFIG_PATH", "../config.yaml"))
    raw: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}
        raw = _substitute_env_vars(raw)
    else:
        # Starting on built-in defaults is almost never what was intended —
        # say so, instead of failing later with a confusing database error.
        import logging
        logging.getLogger(__name__).warning(
            "Config file %s not found (resolved to %s) — using built-in defaults. "
            "Set DK_CONFIG_PATH to an absolute path.", config_path, config_path.resolve(),
        )

    # The database URL from the environment applies whenever config.yaml does
    # not set one, so a missing or minimal config still reaches the right database.
    env_db = os.environ.get("DATABASE_URL", "").strip()
    if env_db:
        db_raw = raw.setdefault("database", {})
        if isinstance(db_raw, dict) and not db_raw.get("url"):
            db_raw["url"] = env_db

    provider_creds: dict[str, dict[str, str]] = {}
    for name in ("anthropic", "openai", "openrouter", "ollama", "lmstudio"):
        section = raw.pop(name, None)
        if isinstance(section, dict):
            provider_creds[name] = {k: _unset_if_placeholder(v) for k, v in section.items()}

    raw.pop("encryption", None)

    # REDIS_URL from the environment wins over config.yaml: compose sets it to
    # the redis service, and a value baked into a shared config.yaml must not
    # send a container looking for Redis on its own localhost.
    env_redis = os.environ.get("REDIS_URL", "").strip()
    if env_redis:
        raw["redis_url"] = env_redis
    elif not isinstance(raw.get("redis_url"), str) or raw.get("redis_url", "").startswith("${"):
        raw.pop("redis_url", None)

    if isinstance(raw.get("auth"), dict):
        auth_raw = raw["auth"]
        oidc = auth_raw.pop("oidc", None)
        if isinstance(oidc, dict):
            auth_raw.setdefault("oidc_provider", oidc.get("provider", "") or "")
            auth_raw.setdefault("oidc_client_id", oidc.get("client_id", "") or "")
            auth_raw.setdefault("oidc_client_secret", oidc.get("client_secret", "") or "")
        auth_raw.pop("session_secret", None)
        # Unresolved ${VAR} placeholders mean "not configured"
        for key, val in list(auth_raw.items()):
            if isinstance(val, str) and val.startswith("${"):
                auth_raw[key] = ""

    providers = raw.get("providers", {})
    if isinstance(providers, dict):
        for cap_cfg in providers.values():
            if isinstance(cap_cfg, dict):
                for key in ("api_key", "base_url"):
                    cap_cfg[key] = _unset_if_placeholder(cap_cfg.get(key, ""))
                prov_name = cap_cfg.get("provider", "")
                creds = provider_creds.get(prov_name, {})
                if creds.get("api_key") and not cap_cfg.get("api_key"):
                    cap_cfg["api_key"] = creds["api_key"]
                if creds.get("base_url") and not cap_cfg.get("base_url"):
                    cap_cfg["base_url"] = creds["base_url"]

    settings = Settings(**raw)
    from app.providers import policy as provider_policy
    provider_policy.configure(settings.compliance)
    return settings
