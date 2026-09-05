"""Shared fixtures for E2E tests against a real Postgres database."""

from __future__ import annotations

import asyncio
import hashlib
import os
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DB_URL = "postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus"

TEST_USER_EMAIL = "testuser@nexuskb.dev"
TEST_USER_NAME = "Test User"
TEST_API_KEY = "dk-test-key-e2e-0000000000000000"

os.environ["DATABASE_URL"] = DB_URL
os.environ["DK_CONFIG_PATH"] = os.path.join(
    os.path.dirname(__file__), "..", "..", "config.yaml"
)


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    if not loop.is_closed():
        loop.close()


@pytest_asyncio.fixture(scope="session")
async def engine():
    eng = create_async_engine(DB_URL, echo=False)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture(scope="session")
async def setup_test_data(engine):
    """Seed a test user and API key, clean up after all tests."""
    from app.models.schema import ApiKey, User, UserRole

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = uuid.uuid4()
    key_hash = hashlib.sha256(TEST_API_KEY.encode()).hexdigest()

    async with session_factory() as session:
        await session.execute(text("DELETE FROM api_keys"))
        await session.execute(text("DELETE FROM project_sources"))
        await session.execute(text("DELETE FROM project_members"))
        await session.execute(text("DELETE FROM projects"))
        await session.execute(text("DELETE FROM data_sources"))
        await session.execute(text("DELETE FROM users"))
        await session.commit()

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
        await session.execute(text("DELETE FROM api_keys"))
        await session.execute(text("DELETE FROM project_sources"))
        await session.execute(text("DELETE FROM project_members"))
        await session.execute(text("DELETE FROM projects"))
        await session.execute(text("DELETE FROM data_sources"))
        await session.execute(text("DELETE FROM users"))
        await session.commit()


@pytest_asyncio.fixture(scope="session")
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


@pytest_asyncio.fixture
async def db(engine) -> AsyncIterator["AsyncSession"]:
    """A function-scoped session for repository unit tests.

    Repositories flush but never commit, so rolling back on teardown discards
    everything the test wrote -- each test gets a clean slate with no HTTP or
    ASGI in the loop.
    """
    from sqlalchemy.ext.asyncio import AsyncSession

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
