"""Retention and self-service history deletion (C08)."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from app.config import Settings
from app.models.schema import Conversation, ConversationMessage, QueryEvaluation, User, UserRole
from app.retention import purge


async def _conversation(db, user, title: str, age_days: int) -> Conversation:
    conv = Conversation(user_id=user.id, title=title)
    db.add(conv)
    await db.flush()
    db.add_all([
        ConversationMessage(conversation_id=conv.id, role="user", content=title),
        QueryEvaluation(user_id=user.id, conversation_id=conv.id, query=title, answer="..."),
    ])
    await db.flush()
    await db.execute(
        text("UPDATE conversations SET updated_at = now() - make_interval(days => :d) WHERE id = :id"),
        {"d": age_days, "id": conv.id},
    )
    return conv


async def _titles(db) -> set[str]:
    return set((await db.execute(text("SELECT title FROM conversations"))).scalars().all())


async def test_old_conversations_go_with_their_evaluations(db) -> None:
    user = User(email="r@example.com", name="r", role=UserRole.member)
    db.add(user)
    await db.flush()
    await _conversation(db, user, "old", age_days=120)
    await _conversation(db, user, "recent", age_days=5)

    settings = Settings()
    settings.app.conversation_retention_days = 0
    counts = await purge(db, settings)
    assert "conversations" not in counts and await _titles(db) == {"old", "recent"}   # 0 keeps everything

    settings.app.conversation_retention_days = 90
    counts = await purge(db, settings)
    assert counts["conversations"] == 1 and counts["conversation_evaluations"] == 1
    assert await _titles(db) == {"recent"}
    left = (await db.execute(text("SELECT query FROM query_evaluations"))).scalars().all()
    assert left == ["recent"]
    assert (await db.execute(text("SELECT count(*) FROM conversation_messages"))).scalar_one() == 1
    assert all(isinstance(n, int) for n in counts.values())


async def test_expired_sessions_are_purged_in_the_same_pass(db) -> None:
    user = User(email="s@example.com", name="s", role=UserRole.member)
    db.add(user)
    await db.flush()
    for sid, sql in (("a" * 64, "now() - interval '1 minute'"), ("b" * 64, "now() + interval '1 hour'")):
        await db.execute(text(f"INSERT INTO sessions (id, user_id, expires_at) VALUES (:s, :u, {sql})"),
                         {"s": sid, "u": user.id})
    counts = await purge(db, Settings())
    assert counts["sessions"] == 1
    assert (await db.execute(text("SELECT id FROM sessions"))).scalars().all() == ["b" * 64]


async def test_delete_my_history_needs_confirmation_and_touches_only_me(client, auth_headers, engine, setup_test_data) -> None:
    me, other = setup_test_data["user_id"], uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, name, role) VALUES (:u, 'other@hist.test', 'o', 'member')"), {"u": other})
        for owner in (me, me, other):
            cid = uuid.uuid4()
            await conn.execute(text("INSERT INTO conversations (id, user_id, title, project_ids) VALUES (:c, :u, 'hist', '[]'::jsonb)"), {"c": cid, "u": owner})
            await conn.execute(text("INSERT INTO query_evaluations (id, user_id, conversation_id, query) VALUES (gen_random_uuid(), :u, :c, 'hist')"), {"c": cid, "u": owner})
    try:
        for body in (None, {}, {"confirm": False}):
            refused = await client.request("DELETE", "/api/me/conversations", headers=auth_headers, json=body)
            assert refused.status_code == 422

        done = await client.request("DELETE", "/api/me/conversations", headers=auth_headers, json={"confirm": True})
        assert done.status_code == 200 and done.json()["deleted"] >= 2
        async with engine.connect() as conn:
            owners = (await conn.execute(text("SELECT user_id FROM conversations WHERE title = 'hist'"))).scalars().all()
            assert owners == [other]
            evals = (await conn.execute(text("SELECT user_id FROM query_evaluations WHERE query = 'hist'"))).scalars().all()
            assert evals == [other]
            entry = (await conn.execute(text(
                "SELECT details FROM audit_log WHERE action = 'delete_my_history' ORDER BY created_at DESC LIMIT 1"))).scalar_one()
            assert set(entry) == {"count"}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM query_evaluations WHERE query = 'hist'"))
            await conn.execute(text("DELETE FROM conversations WHERE title = 'hist'"))
            await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": other})
