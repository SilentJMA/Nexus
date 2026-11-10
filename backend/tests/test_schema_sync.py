"""The app keeps its own schema current — no migration step for the installer."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app import schema_sync

VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def test_expected_revision_is_the_newest_revision_file() -> None:
    newest = max(int(m.group(1)) for p in VERSIONS.glob("*.py") if (m := re.match(r"(\d+)_", p.name)))
    assert schema_sync.expected_revision() == f"{newest:03d}"


def test_revisions_form_one_unbroken_chain() -> None:
    # Two heads (a forgotten down_revision) would make startup refuse to pick one.
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(schema_sync._alembic_config("postgresql+asyncpg://"))
    assert len(script.get_heads()) == 1
    assert len(list(script.walk_revisions())) == len(list(VERSIONS.glob("[0-9]*.py")))


class _Engine:
    """Stands in for an engine whose database is at a given revision."""


@pytest.mark.asyncio
async def test_current_database_is_left_alone(monkeypatch) -> None:
    async def at_head(_engine):
        return schema_sync.expected_revision()

    monkeypatch.setattr(schema_sync, "current_revision", at_head)
    monkeypatch.setattr(schema_sync, "apply_schema", lambda url: pytest.fail("must not run"))
    await schema_sync.ensure_schema(_Engine(), "postgresql+asyncpg://x")


@pytest.mark.asyncio
async def test_outdated_database_is_updated(monkeypatch) -> None:
    calls: list[str] = []

    async def behind(_engine):
        return "008"

    monkeypatch.setattr(schema_sync, "current_revision", behind)
    monkeypatch.setattr(schema_sync, "apply_schema", calls.append)
    await schema_sync.ensure_schema(_Engine(), "postgresql+asyncpg://x")
    assert calls == ["postgresql+asyncpg://x"]


@pytest.mark.asyncio
async def test_auto_migrate_off_warns_and_does_nothing(monkeypatch, caplog) -> None:
    async def behind(_engine):
        return "008"

    monkeypatch.setattr(schema_sync, "current_revision", behind)
    monkeypatch.setattr(schema_sync, "apply_schema", lambda url: pytest.fail("must not run"))
    await schema_sync.ensure_schema(_Engine(), "postgresql+asyncpg://x", enabled=False)
    assert "auto_migrate" in caplog.text


@pytest.mark.asyncio
async def test_unreachable_database_says_what_to_check(monkeypatch) -> None:
    async def down(_engine):
        raise OSError("connection refused")

    monkeypatch.setattr(schema_sync, "current_revision", down)
    with pytest.raises(RuntimeError, match="Is PostgreSQL running"):
        await schema_sync.ensure_schema(_Engine(), "postgresql+asyncpg://x")
