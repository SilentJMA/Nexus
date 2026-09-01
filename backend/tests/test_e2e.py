"""End-to-end tests for Nexus API endpoints against a real Postgres database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

DB_URL = "postgresql+asyncpg://ck_user:ck_password@localhost:5432/nexus"


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

class TestHealth:
    async def test_health_check(self, client):
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class TestAuth:
    async def test_unauthenticated_request_rejected(self, client):
        resp = await client.get("/api/sources")
        assert resp.status_code in (401, 403)

    async def test_invalid_api_key_rejected(self, client):
        resp = await client.get(
            "/api/sources",
            headers={"DK-API-Key": "dk-invalid-key-does-not-exist"},
        )
        assert resp.status_code == 401

    async def test_valid_api_key_accepted(self, client, auth_headers):
        resp = await client.get("/api/sources", headers=auth_headers)
        assert resp.status_code == 200

    async def test_bearer_token_invalid(self, client):
        resp = await client.get(
            "/api/sources",
            headers={"Authorization": "Bearer invalid-token"},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Data Sources CRUD
# ---------------------------------------------------------------------------

class TestSources:
    async def test_list_sources_empty(self, client, auth_headers):
        resp = await client.get("/api/sources", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    async def test_create_source_slack(self, client, auth_headers):
        resp = await client.post(
            "/api/sources",
            headers=auth_headers,
            json={
                "name": "Engineering Slack",
                "type": "slack",
                "config": {"channel_ids": ["C123456"]},
                "sync_schedule": "0 */6 * * *",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Engineering Slack"
        assert data["type"] == "slack"
        assert data["sync_status"] == "idle"
        assert data["id"]

    async def test_create_source_code(self, client, auth_headers):
        resp = await client.post(
            "/api/sources",
            headers=auth_headers,
            json={
                "name": "Main Repo",
                "type": "code",
                "config": {"repo_url": "https://github.com/org/repo"},
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["type"] == "code"

    async def test_create_source_wiki(self, client, auth_headers):
        resp = await client.post(
            "/api/sources",
            headers=auth_headers,
            json={"name": "Confluence Wiki", "type": "wiki"},
        )
        assert resp.status_code == 201

    async def test_create_source_custom(self, client, auth_headers):
        resp = await client.post(
            "/api/sources",
            headers=auth_headers,
            json={"name": "PDF Uploads", "type": "custom"},
        )
        assert resp.status_code == 201

    async def test_create_source_invalid_type(self, client, auth_headers):
        resp = await client.post(
            "/api/sources",
            headers=auth_headers,
            json={"name": "Bad Source", "type": "notion"},
        )
        assert resp.status_code == 422

    async def test_list_sources_after_creates(self, client, auth_headers):
        resp = await client.get("/api/sources", headers=auth_headers)
        assert resp.status_code == 200
        sources = resp.json()
        assert len(sources) >= 4
        names = {s["name"] for s in sources}
        assert "Engineering Slack" in names
        assert "Main Repo" in names

    async def test_source_response_shape(self, client, auth_headers):
        resp = await client.get("/api/sources", headers=auth_headers)
        source = resp.json()[0]
        assert set(source.keys()) == {"id", "name", "type", "sync_status", "last_sync_at", "last_error"}


# ---------------------------------------------------------------------------
# Projects CRUD
# ---------------------------------------------------------------------------

class TestProjects:
    async def test_list_projects_empty(self, client, auth_headers):
        resp = await client.get("/api/projects", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    async def test_create_project(self, client, auth_headers):
        resp = await client.post(
            "/api/projects",
            headers=auth_headers,
            json={"name": "Platform Team KB", "description": "Knowledge base for platform team"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Platform Team KB"
        assert data["description"] == "Knowledge base for platform team"
        assert data["id"]
        assert data["created_at"]

    async def test_create_project_minimal(self, client, auth_headers):
        resp = await client.post(
            "/api/projects",
            headers=auth_headers,
            json={"name": "Minimal Project"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["description"] == ""

    async def test_list_projects_after_creates(self, client, auth_headers):
        resp = await client.get("/api/projects", headers=auth_headers)
        assert resp.status_code == 200
        projects = resp.json()
        assert len(projects) >= 2
        names = {p["name"] for p in projects}
        assert "Platform Team KB" in names

    async def test_project_response_shape(self, client, auth_headers):
        resp = await client.get("/api/projects", headers=auth_headers)
        project = resp.json()[0]
        assert set(project.keys()) == {"id", "name", "description", "created_at"}


# ---------------------------------------------------------------------------
# Query endpoint (SSE streaming)
# ---------------------------------------------------------------------------

class TestQuery:
    async def test_query_unauthenticated(self, client):
        resp = await client.post(
            "/api/query",
            json={"query": "test", "project_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert resp.status_code in (401, 403)

    async def test_query_streams_sse(self, client, auth_headers):
        """The query endpoint returns SSE events. With no LLM API keys configured,
        the synthesis step emits an error event, but the pipeline stages before
        it (search + evidence) work correctly."""
        resp = await client.post(
            "/api/query",
            headers=auth_headers,
            json={"query": "How do we deploy?", "project_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert resp.status_code == 200
        body = resp.text
        assert "text/event-stream" in resp.headers.get("content-type", "")
        assert "event: status" in body
        assert "event: evidence" in body
        # Synthesis fails without API keys — the error event proves graceful handling
        assert "event: error" in body or "event: done" in body

    async def test_query_missing_fields(self, client, auth_headers):
        resp = await client.post(
            "/api/query",
            headers=auth_headers,
            json={"query": "test"},
        )
        assert resp.status_code == 422

    async def test_query_max_results_validation(self, client, auth_headers):
        resp = await client.post(
            "/api/query",
            headers=auth_headers,
            json={"query": "test", "project_id": "00000000-0000-0000-0000-000000000000", "max_results": 0},
        )
        assert resp.status_code == 422

        resp = await client.post(
            "/api/query",
            headers=auth_headers,
            json={"query": "test", "project_id": "00000000-0000-0000-0000-000000000000", "max_results": 100},
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Database integrity (uses its own engine to avoid event loop conflicts)
# ---------------------------------------------------------------------------

class TestDatabaseIntegrity:
    async def test_pgvector_extension_loaded(self):
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                )
                row = result.fetchone()
                assert row is not None
                assert row[0] == "vector"
        finally:
            await engine.dispose()

    async def test_pg_trgm_extension_loaded(self):
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text("SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
                )
                row = result.fetchone()
                assert row is not None
        finally:
            await engine.dispose()

    async def test_embeddings_unified_view_exists(self):
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text("SELECT table_name FROM information_schema.views WHERE table_name = 'embeddings_unified'")
                )
                assert result.fetchone() is not None
        finally:
            await engine.dispose()

    async def test_all_tables_exist(self):
        expected = {
            "users", "projects", "project_sources", "project_members",
            "data_sources", "api_keys", "audit_log", "term_stats",
            "slack_embeddings", "code_embeddings", "wiki_embeddings", "custom_embeddings",
        }
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
                tables = {row[0] for row in result.fetchall()}
            assert expected.issubset(tables), f"Missing: {expected - tables}"
        finally:
            await engine.dispose()

    async def test_embedding_table_has_vector_column(self):
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_name = 'slack_embeddings' AND column_name = 'embedding'"
                    )
                )
                row = result.fetchone()
                assert row is not None
                assert row[0] == "USER-DEFINED"
        finally:
            await engine.dispose()

    async def test_hnsw_indexes_exist(self):
        engine = create_async_engine(DB_URL, echo=False)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE tablename = 'slack_embeddings' AND indexname LIKE '%hnsw%'"
                    )
                )
                row = result.fetchone()
                assert row is not None
        finally:
            await engine.dispose()
