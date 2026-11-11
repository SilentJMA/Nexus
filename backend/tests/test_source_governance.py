"""Source governance: steward, classification, approval (C11)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app import governance
from app.config import GovernanceConfig
from app.governance import AWAITING_APPROVAL

WIKI = {"name": "Governed Wiki", "type": "wiki",
        "config": {"base_url": "https://wiki.acme.test", "token": "wiki-token-real"}}


@pytest.fixture
def approval_required(client):
    rules = client._transport.app.state.settings.governance
    before = (rules.require_source_approval, rules.max_classification)
    rules.require_source_approval = True
    client._transport.app.state.scheduler.governance = rules
    yield rules
    rules.require_source_approval, rules.max_classification = before


def test_classifications_are_ordered() -> None:
    order = [governance.rank(c) for c in governance.CLASSIFICATIONS]
    assert order == sorted(order) and governance.rank("nonsense") > governance.rank("restricted")
    rules = GovernanceConfig(max_classification="internal")
    assert governance.exceeds_maximum("restricted", rules) and not governance.exceeds_maximum("public", rules)


async def test_flag_off_new_sources_are_usable_at_once(client, auth_headers) -> None:
    created = await client.post("/api/sources", headers=auth_headers, json=WIKI)
    assert created.status_code == 201
    body = created.json()
    try:
        assert body["awaiting_approval"] is False and body["approved_at"] is not None
        assert body["classification"] == "internal" and body["steward_email"] is None
        bad = await client.post("/api/sources", headers=auth_headers, json={**WIKI, "classification": "secret"})
        assert bad.status_code == 422
    finally:
        await client.delete(f"/api/sources/{body['id']}", headers=auth_headers)


async def test_a_new_source_waits_for_approval(client, auth_headers, approval_required, engine) -> None:
    # A steward is required when approval is.
    no_steward = await client.post("/api/sources", headers=auth_headers, json=WIKI)
    assert no_steward.status_code == 422 and "steward" in no_steward.json()["detail"]

    created = await client.post("/api/sources", headers=auth_headers, json={
        **WIKI, "steward_email": "Dana@Acme.Test", "classification": "confidential",
        "purpose": "Engineering handbook for support answers",
    })
    assert created.status_code == 201
    source = created.json()
    sid = source["id"]
    try:
        assert source["awaiting_approval"] is True and source["approved_at"] is None
        assert source["steward_email"] == "dana@acme.test" and source["classification"] == "confidential"

        # Manual sync is refused.
        refused = await client.post(f"/api/sources/{sid}/sync", headers=auth_headers)
        assert refused.status_code == 409 and "approval" in refused.json()["detail"]

        # The scheduler skips it and says why, without fetching anything.
        scheduler = client._transport.app.state.scheduler
        await scheduler._sync_source(uuid.UUID(sid), "wiki")
        async with engine.connect() as conn:
            row = (await conn.execute(text(
                "SELECT sync_status::text, last_error, last_sync_at FROM data_sources WHERE id = :s"),
                {"s": sid})).one()
        assert row.last_error == AWAITING_APPROVAL and row.last_sync_at is None and row.sync_status == "idle"

        # Only an administrator approves.
        approved = await client.post(f"/api/sources/{sid}/approve", headers=auth_headers)
        assert approved.status_code == 200
        assert approved.json()["awaiting_approval"] is False and approved.json()["last_error"] is None
        async with engine.connect() as conn:
            audit = (await conn.execute(text(
                "SELECT details FROM audit_log WHERE action = 'source_approved' AND resource = :r"),
                {"r": f"sources/{sid}"})).scalar_one()
        assert audit["classification"] == "confidential"

        # Now a sync is no longer refused for approval (it may be refused for
        # other reasons, such as providers not being set up here).
        again = await client.post(f"/api/sources/{sid}/sync", headers=auth_headers)
        assert "approval" not in str(again.json().get("detail", ""))
    finally:
        await client.delete(f"/api/sources/{sid}", headers=auth_headers)


async def test_changing_what_is_indexed_clears_approval_but_a_rename_does_not(
    client, auth_headers, approval_required,
) -> None:
    created = (await client.post("/api/sources", headers=auth_headers,
                                 json={**WIKI, "steward_email": "dana@acme.test"})).json()
    sid = created["id"]
    try:
        await client.post(f"/api/sources/{sid}/approve", headers=auth_headers)

        renamed = await client.put(f"/api/sources/{sid}", headers=auth_headers, json={"name": "Renamed"})
        assert renamed.json()["awaiting_approval"] is False
        steward = await client.put(f"/api/sources/{sid}", headers=auth_headers,
                                   json={"steward_email": "lee@acme.test", "sync_schedule": "daily"})
        assert steward.json()["awaiting_approval"] is False

        creds = await client.put(f"/api/sources/{sid}", headers=auth_headers,
                                 json={"config": {"base_url": "https://wiki.acme.test", "token": "new-token"}})
        assert creds.json()["awaiting_approval"] is True

        await client.post(f"/api/sources/{sid}/approve", headers=auth_headers)
        reclassified = await client.put(f"/api/sources/{sid}", headers=auth_headers,
                                        json={"classification": "restricted"})
        assert reclassified.json()["awaiting_approval"] is True
    finally:
        await client.delete(f"/api/sources/{sid}", headers=auth_headers)


async def test_a_source_above_the_maximum_cannot_be_approved(client, auth_headers, approval_required) -> None:
    approval_required.max_classification = "internal"
    created = (await client.post("/api/sources", headers=auth_headers, json={
        **WIKI, "steward_email": "dana@acme.test", "classification": "restricted"})).json()
    try:
        refused = await client.post(f"/api/sources/{created['id']}/approve", headers=auth_headers)
        assert refused.status_code == 422 and "restricted" in refused.json()["detail"]
    finally:
        await client.delete(f"/api/sources/{created['id']}", headers=auth_headers)


async def test_approval_is_admin_only(client, auth_headers, approval_required, engine) -> None:
    import hashlib

    uid, key = uuid.uuid4(), "dk-test-key-governance-member-0000"
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, name, role) VALUES (:u, 'gov@member.test', 'm', 'member')"), {"u": uid})
        await conn.execute(text("INSERT INTO api_keys (id, user_id, key_hash) VALUES (gen_random_uuid(), :u, :h)"),
                           {"u": uid, "h": hashlib.sha256(key.encode()).hexdigest()})
    created = (await client.post("/api/sources", headers=auth_headers,
                                 json={**WIKI, "steward_email": "dana@acme.test"})).json()
    try:
        denied = await client.post(f"/api/sources/{created['id']}/approve", headers={"DK-API-Key": key})
        assert denied.status_code == 403
    finally:
        await client.delete(f"/api/sources/{created['id']}", headers=auth_headers)
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM api_keys WHERE user_id = :u"), {"u": uid})
            await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})


async def test_existing_sources_are_grandfathered_and_the_revision_reruns_cleanly(engine) -> None:
    """Rows that exist when the columns are added count as approved; a rerun changes nothing."""
    sid_old, sid_new = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("SAVEPOINT g"))
        for col in ("approved_by", "approved_at", "purpose", "steward_email", "classification"):
            await conn.execute(text(f"ALTER TABLE data_sources DROP COLUMN {col}"))
        await conn.execute(text("INSERT INTO data_sources (id, name, type, config) VALUES (:s, 'old', 'wiki', '{}'::jsonb)"), {"s": sid_old})

        def run_upgrade(sync_conn):
            from alembic.migration import MigrationContext
            from alembic.operations import Operations
            import importlib.util
            from pathlib import Path

            path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "020_source_governance.py"
            spec = importlib.util.spec_from_file_location("rev020", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with Operations.context(MigrationContext.configure(sync_conn)):
                module.upgrade()

        await conn.run_sync(run_upgrade)
        old = (await conn.execute(text("SELECT approved_at, classification FROM data_sources WHERE id = :s"), {"s": sid_old})).one()
        assert old.approved_at is not None and old.classification == "internal"

        # A source created afterwards is not swept up by a second run.
        await conn.execute(text("INSERT INTO data_sources (id, name, type, config) VALUES (:s, 'new', 'wiki', '{}'::jsonb)"), {"s": sid_new})
        await conn.run_sync(run_upgrade)
        new = (await conn.execute(text("SELECT approved_at FROM data_sources WHERE id = :s"), {"s": sid_new})).scalar_one()
        assert new is None
        await conn.execute(text("ROLLBACK TO SAVEPOINT g"))
