"""Deletion propagation: content removed at the source is removed from the index (C12).

Each connector's remote API is an ``httpx.MockTransport``; the database is real.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Callable

import httpx
import pytest
from sqlalchemy import text

from app.connectors.base import ListingIncomplete, document_ref
from app.connectors.github import GitHubConnector
from app.connectors.google_drive import GoogleDriveConnector
from app.connectors.jira import JiraConnector
from app.connectors.slack import SlackConnector
from app.connectors.wiki import WikiConnector
from app.repositories.errors import SyncInProgressError

Handler = Callable[[httpx.Request], httpx.Response]

TABLES = {"wiki": "wiki_embeddings", "code": "code_embeddings", "slack": "slack_embeddings",
          "custom": "custom_embeddings"}


def _wire(monkeypatch, cls: type, handler: Handler) -> list[httpx.Request]:
    """Let the connector configure itself as usual, then fake only the wire."""
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    original = cls.configure

    async def configure(self, config: dict[str, Any]) -> None:
        await original(self, config)
        self._client._transport = httpx.MockTransport(recording)

    monkeypatch.setattr(cls, "configure", configure)
    return seen


class Source:
    """A source with indexed rows, created straight in the scratch database."""

    def __init__(self, engine, kind: str, config: dict[str, Any]) -> None:
        self.engine, self.kind, self.config = engine, kind, config
        self.id = uuid.uuid4()
        self.table = TABLES[kind]
        self.project_id: uuid.UUID | None = None

    async def create(self, refs: list[str], *, project_owner: Any = None) -> "Source":
        from app.models.schema import WikiEmbedding

        dim = WikiEmbedding.__table__.c.embedding.type.dim
        vec = "[" + ",".join(["1"] + ["0"] * (dim - 1)) + "]"
        async with self.engine.begin() as conn:
            await conn.execute(
                text(f"INSERT INTO data_sources (id, name, type, config) VALUES (:id, :n, '{self.kind}', CAST(:c AS jsonb))"),
                {"id": self.id, "n": f"Reconcile {self.kind}", "c": json.dumps(self.config)},
            )
            for ref in refs:
                await conn.execute(
                    text(f"INSERT INTO {self.table} (id, source_id, source_ref, embedding, content) "
                         "VALUES (:id, :s, :r, CAST(:v AS vector), 'text')"),
                    {"id": uuid.uuid4(), "s": self.id, "r": ref, "v": vec},
                )
            if project_owner is not None:
                self.project_id = uuid.uuid4()
                await conn.execute(
                    text("INSERT INTO projects (id, name, description, created_by) VALUES (:id, 'Reconcile', '', :u)"),
                    {"id": self.project_id, "u": project_owner},
                )
                await conn.execute(
                    text("INSERT INTO project_sources (project_id, source_id) VALUES (:p, :s)"),
                    {"p": self.project_id, "s": self.id},
                )
        return self

    async def refs(self) -> set[str]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(text(f"SELECT source_ref FROM {self.table} WHERE source_id = :s"), {"s": self.id})
            return {r[0] for r in rows}

    async def row(self) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(
                "SELECT last_reconcile_at, last_reconcile_deleted, reconcile_warning, sync_status, "
                "syncs_since_reconcile, last_error FROM data_sources WHERE id = :s"), {"s": self.id})).mappings().one()
            return dict(row)

    async def drop(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("DELETE FROM relations WHERE source_id = :s"), {"s": self.id})
            await conn.execute(text("DELETE FROM entities WHERE source_id = :s"), {"s": self.id})
            await conn.execute(text(f"DELETE FROM {self.table} WHERE source_id = :s"), {"s": self.id})
            await conn.execute(text("DELETE FROM project_sources WHERE source_id = :s"), {"s": self.id})
            await conn.execute(text("DELETE FROM data_sources WHERE id = :s"), {"s": self.id})
            if self.project_id:
                await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": self.project_id})


@pytest.fixture
def scheduler(client):
    sched = client._transport.app.state.scheduler
    before = sched.sync_config
    sched.sync_config = client._transport.app.state.settings.sync.model_copy()
    yield sched
    sched.sync_config = before


# --------------------------------------------------------------- helpers

def test_document_ref_strips_only_chunk_suffixes() -> None:
    assert document_ref("jira://ENG-1#chunk-4") == "jira://ENG-1"
    assert document_ref("github://a/b/x.py#summary") == "github://a/b/x.py"
    assert document_ref("https://wiki/page#section") == "https://wiki/page#section"
    assert document_ref("gdrive://abc") == "gdrive://abc"


# ------------------------------------------------------------ Confluence

CONFLUENCE = {"platform": "confluence", "base_url": "https://wiki.acme.test", "api_token": "tok", "space_keys": ["ENG"]}
PAGE = "https://wiki.acme.test/spaces/ENG/pages/{}"


def _confluence(ids: list[int]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/api/content/search"
        return httpx.Response(200, json={
            "results": [{"id": str(i), "_links": {"webui": f"/spaces/ENG/pages/{i}"}} for i in ids], "_links": {},
        })
    return handler


async def test_confluence_page_deleted_at_source_is_removed(
    client, auth_headers, engine, scheduler, monkeypatch, setup_test_data,
) -> None:
    from app import cache

    src = await Source(engine, "wiki", CONFLUENCE).create(
        [PAGE.format(1), PAGE.format(2), PAGE.format(3) + "#chunk-0", PAGE.format(3) + "#chunk-1"],
        project_owner=setup_test_data["user_id"],
    )
    seen = _wire(monkeypatch, WikiConnector, _confluence([1, 2]))
    try:
        generation = await cache.project_generation(str(src.project_id))
        resp = await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "done" and body["deleted_documents"] == 1 and body["deleted_rows"] == 2
        assert await src.refs() == {PAGE.format(1), PAGE.format(2)}
        assert await cache.project_generation(str(src.project_id)) > generation

        # Ids and links only: page bodies are never requested for a listing.
        assert all("expand" not in r.url.params for r in seen)

        row = await src.row()
        assert row["last_reconcile_at"] is not None and row["last_reconcile_deleted"] == 1
        assert row["reconcile_warning"] is None and row["sync_status"] == "idle"

        listed = (await client.get("/api/sources", headers=auth_headers)).json()
        mine = next(s for s in listed if s["id"] == str(src.id))
        assert mine["last_reconcile_deleted"] == 1 and mine["last_reconcile_at"]

        audit = (await client.get("/api/audit-log?limit=20", headers=auth_headers)).json()
        entries = audit["entries"] if isinstance(audit, dict) else audit
        entry = next(e for e in entries if e["action"] == "source_reconciled")
        assert entry["details"]["deleted_documents"] == 1 and entry["details"]["trigger"] == "manual"
    finally:
        await src.drop()


async def test_listing_error_removes_nothing(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(1), PAGE.format(2)])
    _wire(monkeypatch, WikiConnector, lambda request: httpx.Response(403, json={"message": "no"}))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "aborted" and body["deleted_rows"] == 0
        assert body["can_force"] is False  # forcing cannot repair a listing that failed
        assert len(await src.refs()) == 2
        row = await src.row()
        assert "could not be listed" in row["reconcile_warning"] and row["last_reconcile_at"] is None
        assert "tok" not in row["reconcile_warning"]
    finally:
        await src.drop()


async def test_empty_listing_for_a_non_empty_source_removes_nothing(
    client, auth_headers, engine, scheduler, monkeypatch,
) -> None:
    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(1)])
    _wire(monkeypatch, WikiConnector, _confluence([]))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile?force=true", headers=auth_headers)).json()
        assert body["status"] == "aborted" and "listed nothing" in body["reason"]
        assert len(await src.refs()) == 1
    finally:
        await src.drop()


async def test_large_removal_needs_force(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(i) for i in range(1, 6)])
    _wire(monkeypatch, WikiConnector, _confluence([1, 2]))  # 3 of 5 gone: 60%
    try:
        refused = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert refused["status"] == "aborted" and "60%" in refused["reason"] and refused["can_force"] is True
        assert len(await src.refs()) == 5
        assert "60%" in (await src.row())["reconcile_warning"]

        forced = (await client.post(f"/api/sources/{src.id}/reconcile?force=true", headers=auth_headers)).json()
        assert forced["status"] == "done" and forced["deleted_documents"] == 3
        assert await src.refs() == {PAGE.format(1), PAGE.format(2)}
        assert (await src.row())["reconcile_warning"] is None
    finally:
        await src.drop()


async def test_reconcile_is_admin_only_and_unknown_source_is_404(client, auth_headers, engine) -> None:
    assert (await client.post(f"/api/sources/{uuid.uuid4()}/reconcile", headers=auth_headers)).status_code == 404
    assert (await client.post(f"/api/sources/{uuid.uuid4()}/reconcile")).status_code == 401


async def test_sources_that_cannot_be_listed_are_left_alone(client, auth_headers, engine, scheduler) -> None:
    src = await Source(engine, "wiki", {"platform": "urls", "urls": ["https://docs.acme.test"]}).create(["https://docs.acme.test/a"])
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "unsupported" and len(await src.refs()) == 1
    finally:
        await src.drop()


# ------------------------------------------------------------------ Jira

JIRA = {"provider": "jira", "base_url": "https://acme.atlassian.net", "email": "bot@acme.test",
        "api_token": "tok", "projects": ["ENG"]}


async def test_jira_issue_deleted_at_source_is_removed(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "custom", JIRA).create(["jira://ENG-1", "jira://ENG-2", "jira://ENG-3"])

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["fields"] == "key"
        return httpx.Response(200, json={"issues": [{"key": "ENG-1"}, {"key": "ENG-3"}], "isLast": True})

    _wire(monkeypatch, JiraConnector, handler)
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "done" and body["deleted_documents"] == 1
        assert await src.refs() == {"jira://ENG-1", "jira://ENG-3"}
    finally:
        await src.drop()


async def test_jira_listing_error_removes_nothing(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "custom", JIRA).create(["jira://ENG-1", "jira://ENG-2"])
    _wire(monkeypatch, JiraConnector, lambda request: httpx.Response(401, json={"errorMessages": ["no"]}))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "aborted" and len(await src.refs()) == 2
    finally:
        await src.drop()


# ---------------------------------------------------------------- GitHub

GITHUB = {"token": "tok", "repos": ["acme/app"]}
FILE = "github://acme/app/{}"


def _tree(paths: list[str], truncated: bool = False) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/acme/app/git/trees/HEAD"
        return httpx.Response(200, json={
            "truncated": truncated, "tree": [{"type": "blob", "path": p, "size": 10} for p in paths],
        })
    return handler


async def test_github_file_deleted_at_source_is_removed(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "code", GITHUB).create([
        FILE.format("a.py"), FILE.format("b.py#summary"), FILE.format("b.py#chunk-0"),
        FILE.format("b.py#chunk-1"), FILE.format("c.py"),
    ])
    _wire(monkeypatch, GitHubConnector, _tree(["a.py", "c.py", "logo.png"]))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "done" and body["deleted_documents"] == 1 and body["deleted_rows"] == 3
        assert await src.refs() == {FILE.format("a.py"), FILE.format("c.py")}
    finally:
        await src.drop()


async def test_github_truncated_tree_removes_nothing(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "code", GITHUB).create([FILE.format("a.py"), FILE.format("b.py")])
    _wire(monkeypatch, GitHubConnector, _tree(["a.py"], truncated=True))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "aborted" and len(await src.refs()) == 2
    finally:
        await src.drop()


async def test_github_listing_raises_rather_than_return_part_of_a_tree() -> None:
    connector = GitHubConnector(source_id=uuid.uuid4())
    await connector.configure(GITHUB)
    connector._client._transport = httpx.MockTransport(lambda request: httpx.Response(502))
    with pytest.raises(ListingIncomplete):
        [ref async for ref in connector.list_refs()]
    await connector.close()


# ---------------------------------------------------------- Google Drive

DRIVE = {"provider": "google_drive", "folder_ids": ["root"],
         "service_account_json": {"client_email": "bot@acme.test", "private_key": "unused"}}


async def test_drive_file_deleted_at_source_is_removed(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "custom", DRIVE).create(["gdrive://f1", "gdrive://f2", "gdrive://f3"])

    async def token(self) -> str:
        return "access"

    monkeypatch.setattr(GoogleDriveConnector, "_ensure_token", token)

    def handler(request: httpx.Request) -> httpx.Response:
        parent = request.url.params["q"].split("'")[1]
        assert "trashed=false" in request.url.params["q"]
        files = {
            "root": [{"id": "f1", "mimeType": "text/plain"}, {"id": "sub", "mimeType": "application/vnd.google-apps.folder"}],
            "sub": [{"id": "f3", "mimeType": "text/plain"}],
        }[parent]
        return httpx.Response(200, json={"files": files})

    _wire(monkeypatch, GoogleDriveConnector, handler)
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "done" and body["deleted_documents"] == 1
        assert await src.refs() == {"gdrive://f1", "gdrive://f3"}
    finally:
        await src.drop()


# ----------------------------------------------------------------- Slack

SLACK = {"bot_token": "xoxb-test", "channels": ["C1"]}


def _ts(days_ago: float) -> str:
    return f"{time.time() - days_ago * 86400:.6f}"


async def test_slack_recheck_removes_recent_deleted_messages_only(
    client, auth_headers, engine, scheduler, monkeypatch,
) -> None:
    kept, deleted, old = _ts(1), _ts(2), _ts(30)
    src = await Source(engine, "slack", SLACK).create(
        [f"slack://C1/{kept}", f"slack://C1/{deleted}", f"slack://C1/{old}"]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/conversations.history"
        assert float(request.url.params["oldest"]) > time.time() - 8 * 86400
        return httpx.Response(200, json={"ok": True, "messages": [
            {"ts": kept, "text": "still here"},
            {"ts": _ts(0.5), "thread_ts": kept, "text": "a reply is not a document"},
        ]})

    _wire(monkeypatch, SlackConnector, handler)
    try:
        # Off by default: Slack sources are left alone.
        off = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert off["status"] == "unsupported" and len(await src.refs()) == 3

        scheduler.sync_config.slack_reconcile_days = 7
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "done" and body["deleted_documents"] == 1
        assert await src.refs() == {f"slack://C1/{kept}", f"slack://C1/{old}"}
    finally:
        await src.drop()


async def test_slack_api_error_removes_nothing(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    src = await Source(engine, "slack", SLACK).create([f"slack://C1/{_ts(1)}"])
    _wire(monkeypatch, SlackConnector, lambda request: httpx.Response(200, json={"ok": False, "error": "not_in_channel"}))
    scheduler.sync_config.slack_reconcile_days = 7
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["status"] == "aborted" and len(await src.refs()) == 1
    finally:
        await src.drop()


# ---------------------------------------------------- graph and scheduling

async def test_graph_facts_from_deleted_chunks_go_with_them(client, auth_headers, engine, scheduler, monkeypatch) -> None:
    from app.models.schema import Entity

    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(1), PAGE.format(2), PAGE.format(3)])
    dim = Entity.__table__.c.name_embedding.type.dim
    vec = "[" + ",".join(["1"] + ["0"] * (dim - 1)) + "]"
    ids = {name: uuid.uuid4() for name in ("kept_a", "kept_b", "orphan")}
    async with engine.begin() as conn:
        for name, eid in ids.items():
            await conn.execute(
                text("INSERT INTO entities (id, source_id, name, entity_type, name_embedding) "
                     "VALUES (:id, :s, :n, 'thing', CAST(:v AS vector))"),
                {"id": eid, "s": src.id, "n": name, "v": vec},
            )
        for ref, subject, obj in ((PAGE.format(1), "kept_a", "kept_b"), (PAGE.format(3), "kept_a", "orphan")):
            await conn.execute(
                text("INSERT INTO relations (id, source_id, source_ref, subject_id, object_id, predicate, fact, fact_embedding) "
                     "VALUES (:id, :s, :r, :a, :b, 'uses', 'a uses b', CAST(:v AS vector))"),
                {"id": uuid.uuid4(), "s": src.id, "r": ref, "a": ids[subject], "b": ids[obj], "v": vec},
            )
    _wire(monkeypatch, WikiConnector, _confluence([1, 2]))
    try:
        body = (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).json()
        assert body["deleted_relations"] == 1 and body["deleted_entities"] == 1
        async with engine.connect() as conn:
            names = {r[0] for r in await conn.execute(text("SELECT name FROM entities WHERE source_id = :s"), {"s": src.id})}
        assert names == {"kept_a", "kept_b"}
    finally:
        await src.drop()


async def test_sync_and_reconcile_of_one_source_never_overlap(
    client, auth_headers, engine, scheduler, monkeypatch,
) -> None:
    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(1), PAGE.format(2)])
    started, release = asyncio.Event(), asyncio.Event()
    original = WikiConnector.configure

    async def slow_configure(self, config: dict[str, Any]) -> None:
        await original(self, config)
        self._client._transport = httpx.MockTransport(_confluence([1, 2]))
        started.set()
        await release.wait()

    monkeypatch.setattr(WikiConnector, "configure", slow_configure)
    try:
        running = asyncio.create_task(scheduler.reconcile_source(src.id))
        await asyncio.wait_for(started.wait(), 5)

        # While it runs the source is busy for everyone else.
        assert (await src.row())["sync_status"] == "running"
        with pytest.raises(SyncInProgressError):
            await scheduler.reconcile_source(src.id)
        assert (await client.post(f"/api/sources/{src.id}/sync", headers=auth_headers)).status_code == 409
        assert (await client.post(f"/api/sources/{src.id}/reconcile", headers=auth_headers)).status_code == 409
        await scheduler._sync_source(src.id, "wiki", trigger="manual")  # returns at once: already active
        assert (await src.row())["last_error"] is None

        release.set()
        result = await asyncio.wait_for(running, 5)
        assert result.ok and (await src.row())["sync_status"] == "idle"
    finally:
        release.set()
        await src.drop()


async def test_every_nth_sync_reconciles(client, engine, scheduler, monkeypatch) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.models.schema import WikiEmbedding

    src = await Source(engine, "wiki", CONFLUENCE).create([PAGE.format(1), PAGE.format(2), PAGE.format(3)])
    connector = WikiConnector(source_id=src.id)
    await connector.configure(CONFLUENCE)
    connector._client._transport = httpx.MockTransport(_confluence([1, 2]))
    scheduler.sync_config.reconcile_every_n_syncs = 3
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        for expected in (1, 2):
            async with factory() as db:
                await scheduler._reconcile_if_due(db, src.id, "Reconcile wiki", connector, WikiEmbedding)
            assert (await src.row())["syncs_since_reconcile"] == expected and len(await src.refs()) == 3
        async with factory() as db:
            await scheduler._reconcile_if_due(db, src.id, "Reconcile wiki", connector, WikiEmbedding)
        row = await src.row()
        assert row["syncs_since_reconcile"] == 0 and row["last_reconcile_deleted"] == 1
        assert len(await src.refs()) == 2

        scheduler.sync_config.reconcile_every_n_syncs = 0  # never automatically
        async with factory() as db:
            await scheduler._reconcile_if_due(db, src.id, "Reconcile wiki", connector, WikiEmbedding)
        assert (await src.row())["syncs_since_reconcile"] == 0
    finally:
        await connector.close()
        await src.drop()


# --------------------------------------------- an incremental sync keeps the rest

class _Embedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        from app.models.schema import WikiEmbedding

        dim = WikiEmbedding.__table__.c.embedding.type.dim
        return [[1.0] + [0.0] * (dim - 1) for _ in texts]


async def test_incremental_sync_keeps_unchanged_documents(client, engine, scheduler, monkeypatch) -> None:
    """A sync that returns only what changed must not remove what did not."""
    src = await Source(engine, "wiki", CONFLUENCE).create(
        [PAGE.format(1), PAGE.format(2) + "#chunk-0", PAGE.format(2) + "#chunk-1", PAGE.format(2) + "#chunk-2"]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [{
            "id": "2", "title": "Two", "_links": {"webui": "/spaces/ENG/pages/2"},
            "body": {"storage": {"value": "<p>Now a short page.</p>"}},
            "version": {"when": "2030-01-01T00:00:00Z", "number": 2},
        }], "_links": {}})

    _wire(monkeypatch, WikiConnector, handler)
    # On the class: undoing an instance patch would leave a bound method behind
    # that hides later class-level stubs.
    monkeypatch.setattr(type(scheduler._registry), "get_embed_provider", lambda self: _Embedder())
    monkeypatch.setattr("app.providers.registry.capability_problem", lambda *a, **k: None)
    scheduler.sync_config.reconcile_every_n_syncs = 0
    try:
        await scheduler._sync_source(src.id, "wiki", trigger="manual")
        row = await src.row()
        assert row["last_error"] is None and row["sync_status"] == "idle"
        # Page 1 was not in the changed set and stays; page 2 shrank to one row.
        assert await src.refs() == {PAGE.format(1), PAGE.format(2)}
    finally:
        await src.drop()
