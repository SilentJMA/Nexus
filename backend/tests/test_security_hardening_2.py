"""Regression tests for the second security audit's fixes."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest_asyncio
from sqlalchemy import text

SCOPED_KEY = "dk-test-scoped-key-000000000000000"


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def scoped(engine, setup_test_data):
    """An owner with a key bound to project A, and conversations in A and in B."""
    uid, pa, pb, ca, cb = (uuid.uuid4() for _ in range(5))
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, name, role) VALUES (:id, 'scoped.owner@nexuskb.dev', 'Owner', 'member')"), {"id": uid})
        for pid, name in ((pa, "Scoped A"), (pb, "Scoped B")):
            await conn.execute(text("INSERT INTO projects (id, name, description) VALUES (:id, :n, '')"), {"id": pid, "n": name})
        await conn.execute(text("INSERT INTO api_keys (id, user_id, key_hash, project_id) VALUES (:id, :u, :h, :p)"),
                           {"id": uuid.uuid4(), "u": uid, "h": hashlib.sha256(SCOPED_KEY.encode()).hexdigest(), "p": pa})
        for cid, pid, title in ((ca, pa, "About A"), (cb, pb, "About B")):
            await conn.execute(text("INSERT INTO conversations (id, user_id, title, project_ids) VALUES (:id, :u, :t, CAST(:p AS jsonb))"),
                               {"id": cid, "u": uid, "t": title, "p": json.dumps([str(pid)])})
    yield {"h": {"DK-API-Key": SCOPED_KEY}, "conv_a": str(ca), "conv_b": str(cb)}
    async with engine.begin() as conn:
        for tbl in ("audit_log", "api_keys", "conversations", "user_memories"):
            await conn.execute(text(f"DELETE FROM {tbl} WHERE user_id = :u"), {"u": uid})
        await conn.execute(text("DELETE FROM projects WHERE id = ANY(:ids)"), {"ids": [pa, pb]})
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})


async def test_scoped_key_cannot_take_account_wide_actions(client, scoped) -> None:
    h = scoped["h"]
    assert (await client.get("/api/me/export", headers=h)).status_code == 403
    assert (await client.post("/api/keys", headers=h, json={"name": "escape"})).status_code == 403
    assert (await client.get("/api/keys", headers=h)).status_code == 403
    assert (await client.get("/api/me/memory", headers=h)).status_code == 403
    assert (await client.put("/api/me/memory", headers=h, json={"enabled": False})).status_code == 403
    assert (await client.request("DELETE", "/api/me/conversations", headers=h, json={"confirm": True})).status_code == 403


async def test_scoped_key_sees_only_its_projects_conversations(client, scoped) -> None:
    h = scoped["h"]
    titles = [c["title"] for c in (await client.get("/api/conversations", headers=h)).json()]
    assert titles == ["About A"]
    assert (await client.get(f"/api/conversations/{scoped['conv_a']}", headers=h)).status_code == 200
    assert (await client.get(f"/api/conversations/{scoped['conv_b']}", headers=h)).status_code == 404
    assert (await client.delete(f"/api/conversations/{scoped['conv_b']}", headers=h)).status_code == 404


async def test_setup_stays_closed_once_any_account_exists(client) -> None:
    # The suite's seeded users exist, so first-run setup must refuse.
    assert (await client.post("/api/setup/create-admin")).status_code == 403


def test_memory_is_never_used_for_a_scoped_key() -> None:
    from app.config import Settings
    from app.repositories.memory import memory_active

    settings = Settings()
    settings.memory.enabled = True
    owner = type("U", (), {"preferences": {"memory_enabled": True}, "key_project_id": None})()
    scoped = type("U", (), {"preferences": {"memory_enabled": True}, "key_project_id": uuid.uuid4()})()
    assert memory_active(settings, owner) is True
    assert memory_active(settings, scoped) is False


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, int] = {}

    def pipeline(self):
        outer = self

        class P:
            def __init__(self):
                self.ops = []

            def incrby(self, k, n):
                self.ops.append(("incr", k, n))

            def expire(self, k, s):
                self.ops.append(("exp", k, s))

            async def execute(self):
                out = []
                for op, k, n in self.ops:
                    if op == "incr":
                        outer.store[k] = outer.store.get(k, 0) + n
                        out.append(outer.store[k])
                    else:
                        out.append(True)
                return out
        return P()

    async def get(self, k):
        return self.store.get(k)

    async def decrby(self, k, n):
        self.store[k] = self.store.get(k, 0) - n


async def test_token_reservation_stops_parallel_overrun(monkeypatch) -> None:
    import asyncio

    import pytest
    from fastapi import HTTPException

    from app.api import ratelimit

    fake = _FakeRedis()

    async def get_redis(_request):
        return fake

    monkeypatch.setattr(ratelimit, "get_redis", get_redis)
    monkeypatch.setattr(ratelimit, "_resolve_user_limits", lambda request, user: (100, 10_000))
    user = type("U", (), {"id": "u1", "role": "member", "token_budget_override": None})()

    results = await asyncio.gather(
        *(ratelimit.check_token_budget(None, user, reserve=6_000) for _ in range(3)),
        return_exceptions=True,
    )
    allowed = [r for r in results if r == 6_000]
    refused = [r for r in results if isinstance(r, HTTPException)]
    assert len(allowed) == 2 and len(refused) == 1  # 0 and 6,000 fit under 10,000; the third does not
    with pytest.raises(HTTPException):
        await ratelimit.check_token_budget(None, user, reserve=6_000)
