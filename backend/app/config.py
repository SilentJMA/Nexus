"""Application configuration loaded from YAML with environment variable substitution."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


def _substitute_env_vars(value: Any) -> Any:
    """Recursively substitute ${VAR} patterns in YAML values with environment variables."""
    if isinstance(value, str):
        pattern = re.compile(r"\$\{([^}]+)\}")
        def _replacer(match: re.Match[str]) -> str:
            var_expr = match.group(1)
            if ":" in var_expr:
                var_name, default = var_expr.split(":", 1)
                return os.environ.get(var_name.strip(), default.strip())
            return os.environ.get(var_expr.strip(), match.group(0))
        return pattern.sub(_replacer, value)
    if isinstance(value, dict):
        return {k: _substitute_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env_vars(item) for item in value]
    return value


class ProviderModelConfig(BaseModel):
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""


class ProvidersConfig(BaseModel):
    embed: ProviderModelConfig = Field(default_factory=lambda: ProviderModelConfig(provider="openai", model="text-embedding-3-small"))
    distill: ProviderModelConfig = Field(default_factory=lambda: ProviderModelConfig(provider="anthropic", model="claude-sonnet-4-20250514"))
    rerank: ProviderModelConfig = Field(default_factory=lambda: ProviderModelConfig(provider="openai", model="gpt-4o-mini"))
    synthesize: ProviderModelConfig = Field(default_factory=lambda: ProviderModelConfig(provider="anthropic", model="claude-sonnet-4-20250514"))


class AuthConfig(BaseModel):
    api_key: str = ""
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""


class DatabaseConfig(BaseModel):
    url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/cerebras_knowledge"
    pool_size: int = 10
    max_overflow: int = 20


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    log_level: str = "info"


class Settings(BaseSettings):
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)

    model_config = {"env_prefix": "CK_"}


def load_settings() -> Settings:
    """Load settings from config.yaml with env var substitution, falling back to defaults."""
    config_path = Path(os.environ.get("CK_CONFIG_PATH", "../config.yaml"))
    raw: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}
        raw = _substitute_env_vars(raw)
    return Settings(**raw)
