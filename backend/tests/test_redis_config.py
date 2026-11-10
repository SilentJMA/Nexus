"""REDIS_URL must reach the app: it backs rate limits, budgets and caches."""

from __future__ import annotations

import pytest

from app.config import load_settings


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    def _write(body: str) -> None:
        path = tmp_path / "config.yaml"
        path.write_text(body)
        monkeypatch.setenv("DK_CONFIG_PATH", str(path))
    return _write


def test_redis_url_comes_from_the_environment(config_file, monkeypatch) -> None:
    # Regression: Settings had no redis_url field, so the compose-provided
    # REDIS_URL was ignored and containers looked for Redis on localhost.
    config_file("app:\n  name: Nexus\n")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    assert load_settings().redis_url == "redis://redis:6379/0"


def test_environment_overrides_config_yaml(config_file, monkeypatch) -> None:
    config_file("redis_url: redis://from-yaml:6379/1\n")
    monkeypatch.setenv("REDIS_URL", "redis://from-env:6379/0")
    assert load_settings().redis_url == "redis://from-env:6379/0"


def test_config_yaml_value_used_without_env(config_file, monkeypatch) -> None:
    config_file("redis_url: redis://from-yaml:6379/1\n")
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert load_settings().redis_url == "redis://from-yaml:6379/1"


def test_unset_everywhere_is_the_local_default_not_a_placeholder(config_file, monkeypatch) -> None:
    config_file("redis_url: ${REDIS_URL}\n")
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert load_settings().redis_url == "redis://localhost:6379/0"


def test_database_url_falls_back_to_environment_when_config_is_missing(tmp_path, monkeypatch) -> None:
    # Regression: a relative DK_CONFIG_PATH resolved against the wrong folder,
    # the config was silently skipped, and the app tried to log in to Postgres
    # as the built-in default role.
    monkeypatch.setenv("DK_CONFIG_PATH", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    assert load_settings().database.url == "postgresql+asyncpg://u:p@localhost:5432/db"


def test_config_yaml_database_url_still_wins(config_file, monkeypatch) -> None:
    config_file("database:\n  url: postgresql+asyncpg://yaml@localhost/x\n")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://env@localhost/y")
    assert load_settings().database.url == "postgresql+asyncpg://yaml@localhost/x"
