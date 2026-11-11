"""Pseudonymised administrator views (C09)."""

from __future__ import annotations

import json
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from app import privacy
from app.api import ratelimit
from app.config import Settings
from app.privacy import Pseudonymizer

ADMIN_PATHS = (
    "/api/admin/quality/summary",
    "/api/admin/quality/evaluations",
    "/api/admin/quality/guardrail-events",
    "/api/audit-log?limit=200",
    "/api/analytics/cost",
)


def test_pseudonyms_are_stable_distinct_and_unrelated_to_the_address() -> None:
    p = Pseudonymizer(enabled=True, pepper="pepper-one")
    a, b = uuid.uuid4(), uuid.uuid4()
    assert p.name(a) == p.name(a) and p.name(a) != p.name(b)
    assert p.name(a).startswith("u-") and len(p.name(a)) == 10
    assert Pseudonymizer(enabled=True, pepper="pepper-two").name(a) != p.name(a)   # the pepper matters
    assert p.label(a, "jane.doe@example.com") == p.name(a) and "jane" not in p.name(a)
    assert Pseudonymizer(enabled=False).label(a, "jane.doe@example.com") == "jane.doe@example.com"
    assert p.label(None, None) is None


def test_scrub_removes_addresses_and_typed_text() -> None:
    p = Pseudonymizer(enabled=True, pepper="x")
    assert p.scrub({"email": "a@b.co", "role": "member", "query": "secret plan", "results": 3}) == {
        "email": privacy.HIDDEN, "role": "member", "results": 3,
    }
    off = Pseudonymizer(enabled=False)
    assert off.scrub({"email": "a@b.co", "query": "q"}) == {"email": "a@b.co", "query": "q"}


def test_startup_refuses_the_flag_without_a_pepper(monkeypatch) -> None:
    settings = Settings()
    settings.privacy.pseudonymize_admin_views = True
    monkeypatch.delenv("PRIVACY_PEPPER", raising=False)
    with pytest.raises(RuntimeError, match="PRIVACY_PEPPER"):
        privacy.check_startup(settings)
    monkeypatch.setenv("PRIVACY_PEPPER", "long-random-value")
    privacy.check_startup(settings)
    settings.privacy.pseudonymize_admin_views = False
    monkeypatch.delenv("PRIVACY_PEPPER")
    privacy.check_startup(settings)


@pytest_asyncio.fixture(loop_scope="session")
async def asker(engine, setup_test_data):
    """A member who asked one question that tripped a guardrail."""
    uid, eid = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as conn:
        run = conn.execute
        await run(text("INSERT INTO users (id, email, name, role) VALUES (:u, 'pat@pseudo.test', 'Pat', 'member')"), {"u": uid})
        await run(text("INSERT INTO query_evaluations (id, user_id, query, answer, overall) VALUES (:e, :u, 'When is payday?', 'The 25th.', 0.9)"), {"e": eid, "u": uid})
        await run(text("INSERT INTO guardrail_events (user_id, evaluation_id, stage, rule, action, query_preview) VALUES (:u, :e, 'input', 'secret', 'redact', 'When is payday?')"), {"u": uid, "e": eid})
        await run(text("INSERT INTO audit_log (id, user_id, action, resource, details) VALUES (gen_random_uuid(), :u, 'query', 'conversations/x', '{\"query\": \"When is payday?\"}'::jsonb)"), {"u": uid})
        await run(text("INSERT INTO audit_log (id, user_id, action, resource, details) VALUES (gen_random_uuid(), :a, 'create_user', :r, '{\"email\": \"pat@pseudo.test\"}'::jsonb)"), {"a": setup_test_data["user_id"], "r": f"users/{uid}"})
        await run(text("INSERT INTO token_usage (user_id, provider, model, input_tokens, output_tokens, cost_usd) VALUES (:u, 'stub', 'm', 1, 1, 0.5)"), {"u": uid})
    ratelimit._local_hits.clear()
    yield uid
    async with engine.begin() as conn:
        for tbl in ("guardrail_events", "query_evaluations", "audit_log", "token_usage"):
            await conn.execute(text(f"DELETE FROM {tbl} WHERE user_id = :u"), {"u": uid})
        await conn.execute(text("DELETE FROM audit_log WHERE resource = :r OR action = 'privacy_reveal'"), {"r": f"users/{uid}"})
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})


@pytest.fixture
def hidden(client, monkeypatch):
    monkeypatch.setenv("PRIVACY_PEPPER", "test-pepper-0123456789")
    settings = client._transport.app.state.settings
    monkeypatch.setattr(settings.privacy, "pseudonymize_admin_views", True)
    return settings


async def test_flag_off_shows_addresses_as_before(client, auth_headers, asker) -> None:
    rows = (await client.get("/api/admin/quality/evaluations", headers=auth_headers)).json()
    mine = next(r for r in rows if r["query"] == "When is payday?")
    assert mine["user"] == "pat@pseudo.test" and mine["user_email"] == "pat@pseudo.test"
    assert mine["pseudonymized"] is False and "user_id" not in mine


async def test_flag_on_no_address_reaches_an_admin_view(client, auth_headers, asker, hidden) -> None:
    expected = privacy.pseudonymizer(hidden).name(asker)
    for path in ADMIN_PATHS:
        resp = await client.get(path, headers=auth_headers)
        assert resp.status_code == 200, path
        assert "@" not in json.dumps(resp.json()), f"{path} leaked an address"

    evals = (await client.get("/api/admin/quality/evaluations", headers=auth_headers)).json()
    mine = next(r for r in evals if r["query"] == "When is payday?")
    assert mine["user"] == expected and mine["user_email"] is None and mine["pseudonymized"] is True
    events = (await client.get("/api/admin/quality/guardrail-events", headers=auth_headers)).json()
    assert any(e["user"] == expected for e in events)
    audit = (await client.get("/api/audit-log?limit=200", headers=auth_headers)).json()
    assert any(row["user"] == expected for row in audit)
    assert not any("query" in row["details"] for row in audit)
    cost = (await client.get("/api/analytics/cost", headers=auth_headers)).json()
    assert expected in {u["email"] for u in cost["top_users"]}


async def test_without_stored_text_nobody_reads_what_an_individual_asked(client, auth_headers, asker, hidden, monkeypatch) -> None:
    monkeypatch.setattr(hidden.evals, "store_text", False)
    blobs = []
    for path in ADMIN_PATHS + ("/api/queries/recent?limit=50",):
        blobs.append(json.dumps((await client.get(path, headers=auth_headers)).json()))
    assert "payday" not in " ".join(blobs)


async def test_reveal_needs_a_reason_and_is_recorded(client, auth_headers, asker, hidden, engine) -> None:
    pseudonym = privacy.pseudonymizer(hidden).name(asker)
    for body in ({"pseudonym": pseudonym}, {"pseudonym": pseudonym, "reason": "curious"},
                 {"pseudonym": "pat@pseudo.test", "reason": "a long enough reason"}):
        assert (await client.post("/api/admin/privacy/reveal", headers=auth_headers, json=body)).status_code == 422

    reason = "Security incident INC-42: leaked credential in a question"
    found = await client.post("/api/admin/privacy/reveal", headers=auth_headers,
                              json={"pseudonym": pseudonym, "reason": reason})
    assert found.status_code == 200 and found.json()["email"] == "pat@pseudo.test"

    async with engine.connect() as conn:
        entry = (await conn.execute(text(
            "SELECT resource, details FROM audit_log WHERE action = 'privacy_reveal' ORDER BY created_at DESC LIMIT 1"))).one()
    assert entry.resource == f"pseudonyms/{pseudonym}" and entry.details["reason"] == reason
    # The reason stays readable in the audit log; the address is not in it.
    audit = (await client.get("/api/audit-log?limit=200", headers=auth_headers)).json()
    shown = next(r for r in audit if r["action"] == "privacy_reveal")
    assert shown["details"]["reason"] == reason and "@" not in json.dumps(shown)

    missing = await client.post("/api/admin/privacy/reveal", headers=auth_headers,
                                json={"pseudonym": "u-00000000", "reason": reason})
    assert missing.status_code == 404


async def test_reveals_are_limited_per_admin(client, auth_headers, asker, hidden) -> None:
    pseudonym = privacy.pseudonymizer(hidden).name(asker)
    body = {"pseudonym": pseudonym, "reason": "Routine audit sample check"}
    codes = [(await client.post("/api/admin/privacy/reveal", headers=auth_headers, json=body)).status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
