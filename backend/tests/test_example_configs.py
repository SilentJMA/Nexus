"""The example configs people copy are complete and load."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ["config.example.yaml", "config.local.example.yaml", "config.prod.example.yaml"]
SECTIONS = {"app", "providers", "search", "auth", "access", "privacy", "compliance", "guardrails", "evals"}


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_config_has_every_section_and_loads(name: str, monkeypatch) -> None:
    raw = yaml.safe_load((ROOT / name).read_text())
    assert SECTIONS <= set(raw), f"{name} is missing {SECTIONS - set(raw)}"

    from app.config import load_settings

    monkeypatch.setenv("DK_CONFIG_PATH", str(ROOT / name))
    settings = load_settings()
    assert settings.access.scope_by_project is False
    assert settings.app.update_check_enabled is True
    assert settings.auth.session_idle_minutes == 30
