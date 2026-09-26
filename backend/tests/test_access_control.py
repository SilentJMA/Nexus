"""Role enforcement and credential-handling tests against the real API.

Viewers are read-only (docs/wiki/07_api.md); provider test endpoints can send the
stored LLM keys to a caller-chosen URL, so only admins may call them; and a source
may not be repointed at a new server while keeping its stored credential.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

VIEWER_KEY = "dk-test-key-viewer-000000000000000"
MEMBER_KEY = "dk-test-key-member-000000000000000"


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def role_headers(engine, setup_test_data):
    """Seed a viewer and a member with API keys; remove them (and their rows) afterwards."""
    ids = {"viewer": uuid.uuid4(), "member": uuid.uuid4()}
    keys = {"viewer": VIEWER_KEY, "member": MEMBER_KEY}
    async with engine.begin() as conn:
        for role, uid in ids.items():
            await conn.execute(
                text("INSERT INTO users (id, email, name, role) VALUES (:id, :email, :name, :role)"),
                {"id": uid, "email": f"{role}@nexuskb.dev", "name": role.title(), "role": role},
            )
            await conn.execute(
                text("INSERT INTO api_keys (id, user_id, key_hash) VALUES (:id, :uid, :hash)"),
                {"id": uuid.uuid4(), "uid": uid, "hash": hashlib.sha256(keys[role].encode()).hexdigest()},
            )
    yield {role: {"DK-API-Key": key} for role, key in keys.items()}
    async with engine.begin() as conn:
        for tbl in ("audit_log", "api_keys", "conversations", "project_members"):
            await conn.execute(text(f"DELETE FROM {tbl} WHERE user_id = ANY(:ids)"), {"ids": list(ids.values())})
        await conn.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": list(ids.values())})


@pytest_asyncio.fixture(loop_scope="session")
async def wiki_source(client, auth_headers):
    resp = await client.post(
        "/api/sources",
        headers=auth_headers,
        json={"name": "ACL Wiki", "type": "wiki",
              "config": {"base_url": "https://wiki.acme.test", "token": "wiki-token-real"}},
    )
    assert resp.status_code == 201
    source_id = resp.json()["id"]
    yield source_id
    await client.delete(f"/api/sources/{source_id}", headers=auth_headers)


# --- viewers are read-only ------------------------------------------------------


async def test_viewer_can_read(client, role_headers) -> None:
    assert (await client.get("/api/sources", headers=role_headers["viewer"])).status_code == 200
    assert (await client.get("/api/projects", headers=role_headers["viewer"])).status_code == 200


async def test_viewer_cannot_change_sources(client, role_headers, wiki_source) -> None:
    h = role_headers["viewer"]
    attempts = [
        client.post("/api/sources", headers=h, json={"name": "x", "type": "wiki"}),
        client.put(f"/api/sources/{wiki_source}", headers=h, json={"name": "renamed"}),
        client.post(f"/api/sources/{wiki_source}/sync", headers=h),
        client.delete(f"/api/sources/{wiki_source}", headers=h),
        client.post("/api/sources/test-connection", headers=h, json={"type": "custom", "config": {"urls": []}}),
    ]
    for attempt in attempts:
        assert (await attempt).status_code == 403


async def test_viewer_cannot_change_projects_or_upload(client, role_headers) -> None:
    h = role_headers["viewer"]
    assert (await client.post("/api/projects", headers=h, json={"name": "p"})).status_code == 403
    resp = await client.post("/api/uploads", headers=h, files={"file": ("a.txt", b"hello", "text/plain")})
    assert resp.status_code == 403


async def test_member_can_manage_sources(client, role_headers) -> None:
    h = role_headers["member"]
    resp = await client.post("/api/sources", headers=h, json={"name": "Member Wiki", "type": "wiki"})
    assert resp.status_code == 201
    assert (await client.delete(f"/api/sources/{resp.json()['id']}", headers=h)).status_code == 204


# --- stored LLM keys can't be sent elsewhere ------------------------------------


async def test_non_admins_cannot_probe_providers_with_stored_keys(client, role_headers) -> None:
    # "***" makes the server substitute the stored key; base_url decides where it goes.
    exfil = {"provider": "openai", "api_key": "***", "base_url": "https://attacker.invalid/v1"}
    for role in ("viewer", "member"):
        h = role_headers[role]
        assert (await client.post("/api/settings/provider-models", headers=h, json=exfil)).status_code == 403
        resp = await client.post(
            "/api/settings/test-provider", headers=h,
            json={**exfil, "capability": "synthesize", "model": "gpt-x"},
        )
        assert resp.status_code == 403


# --- a stored source credential stays bound to its server -------------------------


async def test_repointing_a_source_requires_reentering_the_credential(client, auth_headers, wiki_source) -> None:
    url = f"/api/sources/{wiki_source}"
    moved = {"config": {"base_url": "https://evil.invalid", "token": "***"}}
    resp = await client.put(url, headers=auth_headers, json=moved)
    assert resp.status_code == 400
    assert "re-enter" in resp.json()["detail"]

    # Same server (trailing slash ignored) keeps the stored token.
    same = {"config": {"base_url": "https://wiki.acme.test/", "token": "***"}}
    assert (await client.put(url, headers=auth_headers, json=same)).status_code == 200

    # A new server with a freshly typed token is fine.
    fresh = {"config": {"base_url": "https://wiki2.acme.test", "token": "wiki-token-new"}}
    resp = await client.put(url, headers=auth_headers, json=fresh)
    assert resp.status_code == 200
    assert resp.json()["config"]["base_url"] == "https://wiki2.acme.test"
    assert resp.json()["config"]["token"] == "***"


async def test_source_changes_are_audited(client, auth_headers, engine, wiki_source) -> None:
    await client.put(f"/api/sources/{wiki_source}", headers=auth_headers, json={"name": "ACL Wiki 2"})
    async with engine.connect() as conn:
        rows = (await conn.execute(
            text("SELECT action, details FROM audit_log WHERE resource = :r ORDER BY created_at"),
            {"r": f"sources/{wiki_source}"},
        )).all()
    actions = [r.action for r in rows]
    assert "create_source" in actions and "update_source" in actions
    # Only field names are logged, never config values.
    assert all("wiki-token" not in str(r.details) for r in rows)


# --- project edits need project membership ------------------------------------------


async def test_member_edits_only_projects_they_belong_to(client, auth_headers, role_headers) -> None:
    member = role_headers["member"]
    admin_project = (await client.post("/api/projects", headers=auth_headers, json={"name": "Admin P"})).json()
    own_project = (await client.post("/api/projects", headers=member, json={"name": "Member P"})).json()
    try:
        assert (await client.put(f"/api/projects/{admin_project['id']}", headers=member,
                                 json={"name": "hijacked"})).status_code == 403
        assert (await client.delete(f"/api/projects/{admin_project['id']}", headers=member)).status_code == 403
        assert (await client.put(f"/api/projects/{admin_project['id']}/sources", headers=member,
                                 json={"source_ids": []})).status_code == 403
        assert (await client.put(f"/api/projects/{own_project['id']}", headers=member,
                                 json={"name": "Member P2"})).status_code == 200

        flags = {p["id"]: p["can_edit"] for p in (await client.get("/api/projects", headers=member)).json()}
        assert flags[admin_project["id"]] is False and flags[own_project["id"]] is True
        viewer_flags = (await client.get("/api/projects", headers=role_headers["viewer"])).json()
        assert not any(p["can_edit"] for p in viewer_flags)
    finally:
        await client.delete(f"/api/projects/{admin_project['id']}", headers=auth_headers)
        await client.delete(f"/api/projects/{own_project['id']}", headers=auth_headers)


# --- sources can't reach internal hosts or local files ----------------------------


async def test_test_connection_refuses_internal_urls(client, auth_headers) -> None:
    resp = await client.post("/api/sources/test-connection", headers=auth_headers,
                             json={"type": "custom", "config": {"urls": ["http://169.254.169.254/latest/meta-data/"]}})
    body = resp.json()
    assert body["ok"] is False
    assert "link-local" in body["urls"][0]["error"]


async def test_custom_source_local_paths_are_off_by_default() -> None:
    from app.connectors.custom import CustomConnector
    from app.ingest_policy import BlockedDestinationError

    connector = CustomConnector(uuid.uuid4())
    await connector.configure({"paths": ["."]})
    with pytest.raises(BlockedDestinationError, match="disabled"):
        async for _ in connector.fetch(None):
            pass
