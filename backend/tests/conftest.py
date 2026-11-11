"""Shared fixtures for E2E tests against a real Postgres database."""

from __future__ import annotations

import hashlib
import os
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Point at a disposable database: the session fixtures TRUNCATE users, projects
# and data_sources. Set TEST_DATABASE_URL (`make test` starts a throwaway
# Postgres and sets it). DATABASE_URL is deliberately not read, so a dev .env
# can't aim the suite at real data by accident -- and the fixtures refuse any
# database whose name does not end in "_test" (see destructive_guard_error).
DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus",
)

TEST_USER_EMAIL = "testuser@nexuskb.dev"
TEST_USER_NAME = "Test User"
TEST_API_KEY = "dk-test-key-e2e-0000000000000000"

os.environ["DATABASE_URL"] = DB_URL
os.environ.setdefault("DK_CONFIG_PATH", os.path.join(
    os.path.dirname(__file__), "..", "..", "config.yaml"
))


# Fixtures that reach the database; a test using any of them is marked `db`.
_DB_FIXTURES = {"engine", "setup_test_data", "client", "auth_headers", "db"}


def destructive_guard_error(url: str, environ: dict[str, str] | None = None) -> str | None:
    """Why the destructive fixtures must not run against ``url``; None when safe.

    Safe means the database name ends in ``_test`` or TEST_ALLOW_DESTRUCTIVE=1.
    """
    environ = os.environ if environ is None else environ
    name = make_url(url).database or ""
    if name.endswith("_test") or environ.get("TEST_ALLOW_DESTRUCTIVE") == "1":
        return None
    return (
        f"Refusing to run database tests against '{name}': they delete every user, "
        "project and source. Set TEST_DATABASE_URL to a database whose name ends in "
        "'_test' (`make test` does this for you), or set TEST_ALLOW_DESTRUCTIVE=1 "
        "if this database really is disposable. Run `make test-unit` for the tests "
        "that need no database."
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark database tests, and run every async test in the session-wide loop.

    The engine, the seeded data and the app lifespan are session-scoped, and an
    asyncpg connection is bound to the loop that opened it. Running tests in
    per-function loops (pytest-asyncio's default) hands pooled connections to a
    foreign loop -> "another operation is in progress" / "Event loop is closed".
    """
    session_loop = pytest.mark.asyncio(loop_scope="session")
    for item in items:
        if _DB_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.db)
        if pytest_asyncio.is_async_test(item):
            item.add_marker(session_loop, append=False)


@pytest.fixture(autouse=True)
def no_real_providers(monkeypatch):
    """No test ever reaches a real model provider.

    The app under test loads this machine's config.yaml, which may name a
    hosted provider with a real key. Constructing any provider fails instead;
    a test that needs one substitutes a stub on the registry's getters.
    """
    from app.providers.registry import ProviderRegistry

    def _refuse(self, pmc):
        raise RuntimeError(f"Tests do not call real providers (wanted '{pmc.provider}'). Stub the registry.")

    monkeypatch.setattr(ProviderRegistry, "_get_or_create", _refuse)


# Wipes users, projects and sources plus every row that references them.
# CASCADE follows the foreign keys (api_keys, audit_log, conversations,
# invitations, embeddings, ...), so a new FK to users doesn't break the reset.
RESET_SQL = text("TRUNCATE users, projects, data_sources CASCADE")


async def _reset_tables(session) -> None:
    await session.execute(RESET_SQL)
    await session.commit()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def engine():
    problem = destructive_guard_error(DB_URL)
    if problem:
        pytest.exit(problem, returncode=2)
    # Repository tests never start the app, so bring the schema up to date here.
    import asyncio

    from app.schema_sync import apply_schema
    await asyncio.to_thread(apply_schema, DB_URL)
    eng = create_async_engine(DB_URL, echo=False)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def setup_test_data(engine):
    """Seed a test user and API key, clean up after all tests."""
    from app.models.schema import ApiKey, User, UserRole

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = uuid.uuid4()
    key_hash = hashlib.sha256(TEST_API_KEY.encode()).hexdigest()

    async with session_factory() as session:
        await _reset_tables(session)

        user = User(
            id=user_id,
            email=TEST_USER_EMAIL,
            name=TEST_USER_NAME,
            role=UserRole.admin,
        )
        session.add(user)
        await session.flush()

        api_key = ApiKey(
            id=uuid.uuid4(),
            user_id=user_id,
            key_hash=key_hash,
        )
        session.add(api_key)
        await session.commit()

    yield {"user_id": user_id, "api_key": TEST_API_KEY}

    async with session_factory() as session:
        await _reset_tables(session)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def client(setup_test_data) -> AsyncIterator[AsyncClient]:
    """Async HTTP client wired to the FastAPI app with proper lifespan."""
    from app.main import create_app

    app = create_app()

    # Manually trigger lifespan since ASGITransport doesn't support it
    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await ctx.__aexit__(None, None, None)


@pytest.fixture(scope="session")
def auth_headers(setup_test_data):
    return {"DK-API-Key": setup_test_data["api_key"]}


@pytest_asyncio.fixture(loop_scope="session")
async def db(engine) -> AsyncIterator["AsyncSession"]:
    """A function-scoped session for repository unit tests.

    Repositories flush but never commit, so rolling back on teardown discards
    everything the test wrote -- each test gets a clean slate with no HTTP or
    ASGI in the loop. The slate starts empty: rows committed by the e2e tests
    (or left by an aborted run) are truncated inside the same transaction, so
    the rollback restores them too.
    """
    from sqlalchemy.ext.asyncio import AsyncSession

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        try:
            await session.execute(RESET_SQL)
            yield session
        finally:
            await session.rollback()
