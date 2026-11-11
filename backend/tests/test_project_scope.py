"""Project-scoped read access (C04).

Alice is a member of Engineering, Bob of Support. With access.scope_by_project
on they live in different worlds: search, listings, by-id access and the
answer cache. With it off, nothing changes.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from app import cache as answer_cache
from app.access import AccessConfigurationError, ReadScope, read_scope, scope_for_api_key
from app.repositories.errors import ProjectAccessDeniedError
from app.search.pipeline import SearchPipeline

ALICE_KEY = "dk-test-key-alice-0000000000000000"
BOB_KEY = "dk-test-key-bob-000000000000000000"


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def world(engine, setup_test_data):
    """Two members, two projects, one source in each, and one unlinked source."""
    from app.models.schema import WikiEmbedding

    dim = WikiEmbedding.__table__.c.embedding.type.dim
    vec = "[" + ",".join(["1"] + ["0"] * (dim - 1)) + "]"
    ids = {k: uuid.uuid4() for k in ("alice", "bob", "eng", "support", "s_eng", "s_support", "s_loose")}
    async with engine.begin() as conn:
        for who, key in (("alice", ALICE_KEY), ("bob", BOB_KEY)):
            await conn.execute(
                text("INSERT INTO users (id, email, name, role) VALUES (:id, :e, :n, 'member')"),
                {"id": ids[who], "e": f"{who}@scope.test", "n": who.title()},
            )
            await conn.execute(
                text("INSERT INTO api_keys (id, user_id, key_hash) VALUES (:id, :u, :h)"),
                {"id": uuid.uuid4(), "u": ids[who], "h": hashlib.sha256(key.encode()).hexdigest()},
            )
        for proj, name, member in (("eng", "Engineering", "alice"), ("support", "Support", "bob")):
            await conn.execute(
                text("INSERT INTO projects (id, name, description, created_by) VALUES (:id, :n, '', :u)"),
                {"id": ids[proj], "n": name, "u": setup_test_data["user_id"]},
            )
            await conn.execute(
                text("INSERT INTO project_members (user_id, project_id, role) VALUES (:u, :p, 'member')"),
                {"u": ids[member], "p": ids[proj]},
            )
        for src, name, proj, body in (
            ("s_eng", "Eng Wiki", "eng", "The deployment runbook says to drain the node first."),
            ("s_support", "Support Wiki", "support", "The deployment runbook for refunds needs manager approval."),
            ("s_loose", "Loose Wiki", None, "The deployment runbook nobody linked to a project."),
        ):
            await conn.execute(
                text("INSERT INTO data_sources (id, name, type, config) VALUES (:id, :n, 'wiki', '{}'::jsonb)"),
                {"id": ids[src], "n": name},
            )
            if proj:
                await conn.execute(
                    text("INSERT INTO project_sources (project_id, source_id) VALUES (:p, :s)"),
                    {"p": ids[proj], "s": ids[src]},
                )
            await conn.execute(
                text("INSERT INTO wiki_embeddings (id, source_id, source_ref, embedding, content) "
                     "VALUES (:id, :s, :r, CAST(:v AS vector), :c)"),
                {"id": uuid.uuid4(), "s": ids[src], "r": f"page-{src}", "v": vec, "c": body},
            )
    yield ids
    async with engine.begin() as conn:
        src_ids = [ids["s_eng"], ids["s_support"], ids["s_loose"]]
        await conn.execute(text("DELETE FROM wiki_embeddings WHERE source_id = ANY(:s)"), {"s": src_ids})
        await conn.execute(text("DELETE FROM project_sources WHERE source_id = ANY(:s)"), {"s": src_ids})
        await conn.execute(text("DELETE FROM data_sources WHERE id = ANY(:s)"), {"s": src_ids})
        people = [ids["alice"], ids["bob"]]
        for tbl in ("audit_log", "api_keys", "conversations", "project_members"):
            await conn.execute(text(f"DELETE FROM {tbl} WHERE user_id = ANY(:u)"), {"u": people})
        await conn.execute(text("DELETE FROM project_members WHERE project_id = ANY(:p)"),
                           {"p": [ids["eng"], ids["support"]]})
        await conn.execute(text("DELETE FROM projects WHERE id = ANY(:p)"), {"p": [ids["eng"], ids["support"]]})
        await conn.execute(text("DELETE FROM users WHERE id = ANY(:u)"), {"u": people})


@pytest.fixture
def scoping_on(client):
    access = client._transport.app.state.settings.access
    access.scope_by_project = True
    yield
    access.scope_by_project = False


ALICE = {"DK-API-Key": ALICE_KEY}
BOB = {"DK-API-Key": BOB_KEY}


class _Capture:
    """Stands in for the orchestrator: records the scope the route computed."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def query(self, **kwargs):
        from app.query.orchestrator import SSEEvent

        self.calls.append(kwargs)
        yield SSEEvent("evidence", {"items": []})
        yield SSEEvent("done", {})


@pytest.fixture
def captured(client, monkeypatch):
    capture = _Capture()
    monkeypatch.setattr(client._transport.app.state, "query_orchestrator", capture)
    return capture


# --- the scope itself ----------------------------------------------------------


async def test_unenforced_scope_changes_nothing(client, world) -> None:
    scope = ReadScope(enforced=False, project_ids=None)
    assert scope.everything and scope.can_read_project(world["support"])
    async with client._transport.app.state.session_factory() as db:
        assert await scope.readable_source_ids(db) is None
        resolved = await scope.query_projects(db, [])
    assert resolved.project_ids == [] and resolved.restricted is False


async def test_member_scope_is_their_projects(client, world, scoping_on) -> None:
    settings = client._transport.app.state.settings
    async with client._transport.app.state.session_factory() as db:
        scope = await scope_for_api_key(db, ALICE_KEY, settings)
        assert scope.project_ids == frozenset({world["eng"]})
        assert await scope.readable_source_ids(db) == {world["s_eng"]}
        # Empty request = everything readable, as an explicit list.
        everything = await scope.query_projects(db, [])
        assert everything.project_ids == [str(world["eng"])] and everything.restricted
        with pytest.raises(ProjectAccessDeniedError):
            await scope.query_projects(db, [str(world["support"])])
        with pytest.raises(AccessConfigurationError):
            await scope_for_api_key(db, "dk-not-a-key", settings)


async def test_someone_with_no_projects_searches_nothing(client, world, scoping_on) -> None:
    from app.models.schema import User, UserRole

    async with client._transport.app.state.session_factory() as db:
        nobody = User(id=uuid.uuid4(), email="nobody@scope.test", name="Nobody", role=UserRole.viewer)
        scope = await read_scope(db, nobody, client._transport.app.state.settings)
        resolved = await scope.query_projects(db, [])
        assert resolved.project_ids == [] and resolved.restricted is True
        pipeline = SearchPipeline(db, None, client._transport.app.state.settings.search)
        found = await pipeline.search("deployment runbook", resolved.project_ids, tools=["fulltext"],
                                      restricted=resolved.restricted)
        assert found.evidence == []


# --- retrieval ----------------------------------------------------------------


async def test_search_returns_only_the_scoped_projects(client, world) -> None:
    async with client._transport.app.state.session_factory() as db:
        pipeline = SearchPipeline(db, None, client._transport.app.state.settings.search)

        async def names(pids, restricted):
            result = await pipeline.search("deployment runbook", pids, tools=["fulltext"], restricted=restricted)
            return {row.source_name for row in result.evidence}

        assert await names([str(world["eng"])], True) == {"Eng Wiki"}
        assert await names([str(world["support"])], True) == {"Support Wiki"}
        assert await names([str(world["eng"]), str(world["support"])], True) == {"Eng Wiki", "Support Wiki"}
        assert await names([], True) == set()
        # The unscoped meaning of an empty list is unchanged: everything.
        assert await names([], False) == {"Eng Wiki", "Support Wiki", "Loose Wiki"}


# --- the query route ------------------------------------------------------------


async def test_query_uses_the_effective_scope(client, auth_headers, world, scoping_on, captured) -> None:
    ask = {"query": "deployment runbook", "project_ids": []}
    assert (await client.post("/api/query", headers=ALICE, json=ask)).status_code == 200
    assert captured.calls[-1]["project_ids"] == [str(world["eng"])] and captured.calls[-1]["restricted"] is True

    assert (await client.post("/api/query", headers=BOB, json=ask)).status_code == 200
    assert captured.calls[-1]["project_ids"] == [str(world["support"])]

    # An administrator's empty scope is every project, spelled out.
    assert (await client.post("/api/query", headers=auth_headers, json=ask)).status_code == 200
    assert {str(world["eng"]), str(world["support"])} <= set(captured.calls[-1]["project_ids"])
    assert captured.calls[-1]["restricted"] is True

    before = len(captured.calls)
    denied = await client.post("/api/query", headers=ALICE,
                               json={"query": "refunds", "project_ids": [str(world["support"])]})
    assert denied.status_code == 403 and "access" in denied.json()["detail"]
    assert len(captured.calls) == before  # nothing was searched


async def test_the_conversation_stores_the_effective_scope(client, world, scoping_on, captured, engine) -> None:
    await client.post("/api/query", headers=ALICE, json={"query": "scope stored?", "project_ids": []})
    async with engine.connect() as conn:
        stored = (await conn.execute(
            text("SELECT project_ids FROM conversations WHERE user_id = :u ORDER BY created_at DESC LIMIT 1"),
            {"u": world["alice"]},
        )).scalar_one()
    assert stored == [str(world["eng"])]


async def test_scoping_off_passes_the_request_through(client, world, captured) -> None:
    await client.post("/api/query", headers=ALICE, json={"query": "anything", "project_ids": []})
    assert captured.calls[-1]["project_ids"] == [] and captured.calls[-1]["restricted"] is False
    await client.post("/api/query", headers=ALICE,
                      json={"query": "anything", "project_ids": [str(world["support"])]})
    assert captured.calls[-1]["project_ids"] == [str(world["support"])]


# --- the answer cache -----------------------------------------------------------


async def test_cache_entries_are_not_shared_across_scopes(world) -> None:
    both = await answer_cache.answer_scope_key("m", sorted([str(world["eng"]), str(world["support"])]))
    only_eng = await answer_cache.answer_scope_key("m", [str(world["eng"])])
    only_support = await answer_cache.answer_scope_key("m", [str(world["support"])])
    everything = await answer_cache.answer_scope_key("m", [])
    assert len({both, only_eng, only_support, everything}) == 4

    # An administrator's answer over both projects is stored under their scope...
    await answer_cache.store_answer(both, [1.0, 0.0], query="What is the runbook?",
                                    answer="From both projects.", citations=[])
    assert (await answer_cache.find_exact_answer(both, "What is the runbook?", 3600))["answer"] == "From both projects."
    # ...and is not served to someone who can read only one of them.
    assert await answer_cache.find_exact_answer(only_eng, "What is the runbook?", 3600) is None
    assert await answer_cache.find_answer(only_eng, [1.0, 0.0], 0.5, 3600) is None


# --- listings -------------------------------------------------------------------


async def test_listings_show_different_worlds(client, auth_headers, world, scoping_on) -> None:
    async def names(path, headers):
        return {row["name"] for row in (await client.get(path, headers=headers)).json()}

    assert await names("/api/projects", ALICE) == {"Engineering"}
    assert await names("/api/projects", BOB) == {"Support"}
    assert {"Engineering", "Support"} <= await names("/api/projects", auth_headers)

    assert await names("/api/sources", ALICE) == {"Eng Wiki"}
    assert await names("/api/sources", BOB) == {"Support Wiki"}
    # A source linked to no project is for administrators only.
    assert {"Eng Wiki", "Support Wiki", "Loose Wiki"} <= await names("/api/sources", auth_headers)

    assert (await client.get(f"/api/projects/{world['support']}/sources", headers=ALICE)).status_code == 403
    assert await names(f"/api/projects/{world['eng']}/sources", ALICE) == {"Eng Wiki"}

    usage = (await client.get("/api/analytics", headers=ALICE)).json()["source_usage"]
    assert {u["source_name"] for u in usage} == {"Eng Wiki"}

    assert (await client.get("/api/graph/stats", headers=ALICE)).status_code == 200


async def test_sources_outside_the_scope_cannot_be_touched(client, world, scoping_on) -> None:
    other = world["s_support"]
    assert (await client.put(f"/api/sources/{other}", headers=ALICE, json={"name": "Mine now"})).status_code == 404
    assert (await client.post(f"/api/sources/{other}/sync", headers=ALICE)).status_code == 404
    assert (await client.post(f"/api/sources/{other}/validate", headers=ALICE)).status_code == 404
    assert (await client.delete(f"/api/sources/{other}", headers=ALICE)).status_code == 404
    # Their own project's source is still theirs to manage.
    renamed = await client.put(f"/api/sources/{world['s_eng']}", headers=ALICE, json={"name": "Eng Wiki"})
    assert renamed.status_code == 200


async def test_scoping_off_lists_everything(client, world) -> None:
    listed = {row["name"] for row in (await client.get("/api/sources", headers=ALICE)).json()}
    assert {"Eng Wiki", "Support Wiki", "Loose Wiki"} <= listed
    projects = {row["name"] for row in (await client.get("/api/projects", headers=ALICE)).json()}
    assert {"Engineering", "Support"} <= projects


# --- operators ------------------------------------------------------------------


async def test_startup_warns_while_access_is_instance_wide() -> None:
    import inspect

    from app import main

    assert "Read access is instance-wide" in inspect.getsource(main.lifespan)


async def test_grant_all_memberships_reproduces_open_access(client, world, engine, scoping_on) -> None:
    from scripts.grant_all_memberships import grant
    from tests.conftest import DB_URL

    preview = await grant(DB_URL, dry_run=True)
    assert preview["added"] >= 2  # alice->Support, bob->Engineering at least
    assert {row["name"] for row in (await client.get("/api/projects", headers=ALICE)).json()} == {"Engineering"}

    applied = await grant(DB_URL)
    assert applied["added"] == preview["added"]
    try:
        assert {"Engineering", "Support"} <= {
            row["name"] for row in (await client.get("/api/projects", headers=ALICE)).json()
        }
        assert (await grant(DB_URL))["added"] == 0  # safe to run again
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM project_members WHERE (user_id = :a AND project_id = :s) "
                     "OR (user_id = :b AND project_id = :e)"),
                {"a": world["alice"], "s": world["support"], "b": world["bob"], "e": world["eng"]},
            )
            await conn.execute(text(
                "DELETE FROM project_members WHERE user_id IN "
                "(SELECT id FROM users WHERE email NOT LIKE '%@scope.test') "
                "AND project_id = ANY(:p)"), {"p": [world["eng"], world["support"]]})


def test_mcp_refuses_to_start_without_a_key_when_scoped(monkeypatch) -> None:
    pytest.importorskip("mcp.server.fastmcp", reason="optional dependency")
    import app.mcp.server as mcp_server
    from app.config import Settings

    settings = Settings()
    settings.access.scope_by_project = True
    monkeypatch.setattr(mcp_server, "load_settings", lambda: settings)
    monkeypatch.delenv("NEXUS_MCP_API_KEY", raising=False)
    with pytest.raises(AccessConfigurationError, match="NEXUS_MCP_API_KEY"):
        mcp_server._create_mcp_server()
