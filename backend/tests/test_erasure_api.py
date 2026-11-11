"""Erasing a user through the API (C01): works for a user with history, and the
pages that list other people's rows keep working once their owner is gone."""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.schema import (
    ApiKey,
    AuditLog,
    Conversation,
    ConversationMessage,
    GuardrailEvent,
    QueryEvaluation,
    User,
    UserRole,
)


async def _user_with_history(engine) -> uuid.UUID:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        user = User(email=f"leaver-{uuid.uuid4().hex[:8]}@example.com", name="Leaver", role=UserRole.member)
        s.add(user)
        await s.flush()
        conv = Conversation(user_id=user.id, title="salary bands")
        s.add(conv)
        await s.flush()
        s.add_all([
            ApiKey(user_id=user.id, key_hash=hashlib.sha256(uuid.uuid4().bytes).hexdigest()),
            ConversationMessage(conversation_id=conv.id, role="user", content="salary bands?"),
            AuditLog(user_id=user.id, action="query", resource=f"conversations/{conv.id}",
                     details={"query": "salary bands?", "results": 1}),
            QueryEvaluation(user_id=user.id, conversation_id=conv.id, query="salary bands?", answer="..."),
            GuardrailEvent(user_id=user.id, stage="input", rule="secret", action="redact",
                           query_preview="salary bands?"),
        ])
        await s.commit()
        return user.id


async def test_erase_user_with_history_then_pages_still_load(client, auth_headers, engine) -> None:
    uid = await _user_with_history(engine)

    resp = await client.delete(f"/api/users/{uid}", headers=auth_headers)
    assert resp.status_code == 204, resp.text

    # Idempotent in effect: the user is gone, so a repeat is a 404.
    assert (await client.delete(f"/api/users/{uid}", headers=auth_headers)).status_code == 404

    async with engine.connect() as conn:
        entry = (await conn.execute(text(
            "SELECT resource, details::text AS details FROM audit_log "
            "WHERE action = 'erase_user' ORDER BY created_at DESC LIMIT 1"))).one()
        assert str(uid) not in entry.resource and "@" not in entry.details
        orphan = (await conn.execute(text(
            "SELECT details FROM audit_log WHERE action = 'query' AND user_id IS NULL"))).scalars().all()
        assert orphan and all("query" not in d for d in orphan)
        assert (await conn.execute(text(
            "SELECT count(*) FROM query_evaluations WHERE query = 'salary bands?'"))).scalar_one() == 0

    # Rows whose user is NULL render without error.
    for path in ("/api/audit-log", "/api/queries/recent", "/api/admin/quality/summary",
                 "/api/admin/quality/evaluations", "/api/admin/quality/guardrail-events", "/api/users"):
        r = await client.get(path, headers=auth_headers)
        assert r.status_code == 200, f"{path}: {r.text}"


async def test_guards_still_apply(client, auth_headers, setup_test_data) -> None:
    # The seeded admin is the only admin and is also the caller.
    resp = await client.delete(f"/api/users/{setup_test_data['user_id']}", headers=auth_headers)
    assert resp.status_code in (400, 409)
