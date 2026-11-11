"""Data-subject export (C02)."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest_asyncio
from sqlalchemy import text

from app.api import ratelimit

SUBJECT_KEY = "dk-test-key-subject-00000000000000"

CATEGORIES = {
    "profile", "api_keys", "project_memberships", "conversations", "evaluations", "guardrail_events",
    "audit_entries", "token_usage", "invitations_sent", "policy_acceptances", "sessions",
}


@pytest_asyncio.fixture(loop_scope="session")
async def subject(engine, setup_test_data):
    """A member with one row in every category."""
    uid, pid, cid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    key_hash = hashlib.sha256(SUBJECT_KEY.encode()).hexdigest()
    async with engine.begin() as conn:
        run = conn.execute
        await run(text("INSERT INTO users (id, email, name, role) VALUES (:u, 'subject@export.test', 'Subject', 'member')"), {"u": uid})
        await run(text("INSERT INTO api_keys (id, user_id, name, key_hash, key_prefix) VALUES (gen_random_uuid(), :u, 'laptop', :h, 'dk-test')"), {"u": uid, "h": key_hash})
        await run(text("INSERT INTO projects (id, name, description, created_by) VALUES (:p, 'Export project', '', :u)"), {"p": pid, "u": uid})
        await run(text("INSERT INTO project_members (user_id, project_id, role) VALUES (:u, :p, 'member')"), {"u": uid, "p": pid})
        await run(text("INSERT INTO conversations (id, user_id, title, project_ids) VALUES (:c, :u, 'Holiday policy', '[]'::jsonb)"), {"c": cid, "u": uid})
        await run(text("INSERT INTO conversation_messages (id, conversation_id, role, content, citations) VALUES (gen_random_uuid(), :c, 'user', 'How many holidays?', '[]'::jsonb)"), {"c": cid})
        await run(text("INSERT INTO query_evaluations (id, user_id, conversation_id, query, answer, feedback, feedback_comment) VALUES (gen_random_uuid(), :u, :c, 'How many holidays?', '30.', 1, 'right')"), {"u": uid, "c": cid})
        await run(text("INSERT INTO guardrail_events (user_id, stage, rule, action, query_preview) VALUES (:u, 'input', 'secret', 'redact', 'my key is [redacted]')"), {"u": uid})
        await run(text("INSERT INTO audit_log (id, user_id, action, resource, details) VALUES (gen_random_uuid(), :u, 'query', 'conversations/x', '{\"query\": \"How many holidays?\"}'::jsonb)"), {"u": uid})
        await run(text("INSERT INTO token_usage (user_id, provider, model, input_tokens, output_tokens) VALUES (:u, 'stub', 'm', 3, 4)"), {"u": uid})
        await run(text("INSERT INTO invitations (id, email, name, role, token, status, invited_by) VALUES (gen_random_uuid(), 'friend@export.test', '', 'member', :t, 'pending', :u)"), {"t": uuid.uuid4().hex, "u": uid})
        await run(text("INSERT INTO policy_acceptances (user_id, policy_version) VALUES (:u, 'abc123')"), {"u": uid})
        await run(text("INSERT INTO sessions (id, user_id, expires_at, ip) VALUES (:s, :u, now() + interval '1 hour', '10.0.0.1')"), {"s": uuid.uuid4().hex * 2, "u": uid})
    ratelimit._local_hits.clear()
    yield {"id": uid, "key_hash": key_hash}
    async with engine.begin() as conn:
        for tbl in ("guardrail_events", "query_evaluations", "audit_log", "token_usage", "api_keys",
                    "project_members", "conversations"):
            await conn.execute(text(f"DELETE FROM {tbl} WHERE user_id = :u"), {"u": uid})
        await conn.execute(text("DELETE FROM invitations WHERE invited_by = :u"), {"u": uid})
        await conn.execute(text("DELETE FROM project_members WHERE project_id = :p"), {"p": pid})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": pid})
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})


SUBJECT = {"DK-API-Key": SUBJECT_KEY}


async def test_export_holds_every_category_and_no_secret(client, subject) -> None:
    resp = await client.get("/api/me/export", headers=SUBJECT)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    disposition = resp.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="nexus-export-') and "subject" not in disposition

    doc = resp.json()
    assert doc["schema_version"] == 1 and CATEGORIES <= set(doc)
    for category in CATEGORIES - {"profile"}:
        assert doc[category], f"{category} is empty"
    assert doc["profile"]["email"] == "subject@export.test"
    assert doc["conversations"][0]["messages"][0]["content"] == "How many holidays?"
    assert doc["evaluations"][0]["rating"] == 1 and doc["evaluations"][0]["comment"] == "right"
    assert doc["api_keys"][0] == {**doc["api_keys"][0], "name": "laptop", "prefix": "dk-test"}

    raw = json.dumps(doc)
    assert "key_hash" not in raw and subject["key_hash"] not in raw and SUBJECT_KEY not in raw


async def test_only_admins_export_someone_else(client, auth_headers, subject, setup_test_data) -> None:
    other = setup_test_data["user_id"]
    assert (await client.get(f"/api/admin/users/{other}/export", headers=SUBJECT)).status_code == 403
    as_admin = await client.get(f"/api/admin/users/{subject['id']}/export", headers=auth_headers)
    assert as_admin.status_code == 200 and as_admin.json()["profile"]["email"] == "subject@export.test"


async def test_sixth_export_in_an_hour_is_refused(client, subject, engine) -> None:
    for _ in range(5):
        assert (await client.get("/api/me/export", headers=SUBJECT)).status_code == 200
    sixth = await client.get("/api/me/export", headers=SUBJECT)
    assert sixth.status_code == 429 and "Retry-After" in sixth.headers
    async with engine.connect() as conn:
        entries = (await conn.execute(text(
            "SELECT resource, details::text FROM audit_log WHERE action = 'export_user_data' AND user_id = :u"),
            {"u": subject["id"]})).all()
    assert len(entries) == 5
    assert all(str(subject["id"]) not in r.resource and "@" not in r[1] for r in entries)


async def test_export_of_an_erased_user_is_not_found(client, auth_headers, subject) -> None:
    assert (await client.delete(f"/api/users/{subject['id']}", headers=auth_headers)).status_code == 204
    gone = await client.get(f"/api/admin/users/{subject['id']}/export", headers=auth_headers)
    assert gone.status_code == 404
