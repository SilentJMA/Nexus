"""The database tests refuse to run against a database that may hold real data."""

from __future__ import annotations

from tests.conftest import destructive_guard_error


def test_refuses_a_database_without_the_test_suffix() -> None:
    problem = destructive_guard_error("postgresql+asyncpg://u:p@localhost:5432/nexus", {})
    assert problem is not None
    assert "TEST_DATABASE_URL" in problem and "TEST_ALLOW_DESTRUCTIVE" in problem
    assert "p@" not in problem  # never echo credentials


def test_accepts_a_test_database() -> None:
    assert destructive_guard_error("postgresql+asyncpg://u:p@localhost:5432/nexus_test", {}) is None


def test_override_allows_any_name() -> None:
    url = "postgresql+asyncpg://u:p@localhost:5432/scratch"
    assert destructive_guard_error(url, {"TEST_ALLOW_DESTRUCTIVE": "1"}) is None
    assert destructive_guard_error(url, {"TEST_ALLOW_DESTRUCTIVE": "0"}) is not None
