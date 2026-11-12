"""End-to-end acceptance for the compliance work (C17).

One scratch instance, switched to the strict profile's values, with an
in-process identity provider and stand-ins for the remote systems. The steps
follow the scenario in the compliance specification:

  1  the report says the installation meets the strict profile
  2  alice and bob sign in through single sign-on and accept the policy; no key in the browser
  3  projects, memberships, a source in each; an unapproved source will not sync
  4  each reads only their own project; neither reads the audit log or cost
  5  a secret pasted into a question is stored as a redaction marker
  7  alice exports her data
  8  a page deleted at the source disappears from the index and from answers
 10  an idle session is rejected after 31 minutes
 11  with the update check off, nothing is sent to the version server

Steps 6 (pseudonyms and recorded reveals) and 9 (backup, erase, restore,
erase again, verify the chain) need their own fixtures and are exercised in
tests/test_pseudonyms.py and tests/test_erasure_ledger.py.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app import compliance
from app.connectors.wiki import WikiConnector
from tests.test_sso import ORIGIN, _sign_in
from tests.test_sso import sso  # noqa: F401  (fixture)

FAKE_TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
PAGE = "https://wiki.acme.test/spaces/{}/pages/{}"


@pytest_asyncio.fixture(loop_scope="session")
async def strict(client, sso, engine, monkeypatch):  # noqa: F811
    """The running app with every strict-profile value applied, and what to clean up."""
    app = client._transport.app
    settings = app.state.settings
    before = {rule.key: compliance.setting(settings, rule.key) for rule in compliance.STRICT_RULES}
    for rule in compliance.STRICT_RULES:
        section, _, field = rule.key.rpartition(".")
        setattr(compliance.setting(settings, section), field, rule.strict)
    saved_policy = (settings.app.acceptable_use, settings.compliance.profile)
    settings.app.acceptable_use = "Use Nexus for work. Do not paste credentials or personal data."
    settings.compliance.profile = "strict"
    app.state.scheduler.governance = settings.governance
    sso.auth.role_mapping = {"nexus-admins": "admin"}
    monkeypatch.setenv("PRIVACY_PEPPER", "p" * 40)
    monkeypatch.setenv("SESSION_SECRET", "s" * 40)
    made: dict[str, list] = {"projects": [], "sources": []}
    yield type("Strict", (), {"app": app, "settings": settings, "sso": sso, "made": made})
    for key, value in before.items():
        section, _, field = key.rpartition(".")
        setattr(compliance.setting(settings, section), field, value)
    settings.app.acceptable_use, settings.compliance.profile = saved_policy
    app.state.scheduler.governance = settings.governance
    async with engine.begin() as conn:
        for sid in made["sources"]:
            await conn.execute(text("DELETE FROM wiki_embeddings WHERE source_id = :s"), {"s": sid})
            await conn.execute(text("DELETE FROM project_sources WHERE source_id = :s"), {"s": sid})
            await conn.execute(text("DELETE FROM data_sources WHERE id = :s"), {"s": sid})
        people = [r[0] for r in await conn.execute(text("SELECT id FROM users WHERE email LIKE '%@example.test'"))]
        for table in ("project_members", "policy_acceptances", "conversations", "audit_log", "query_evaluations", "guardrail_events"):
            await conn.execute(text(f"DELETE FROM {table} WHERE user_id = ANY(:u)"), {"u": people})
        for pid in made["projects"]:
            await conn.execute(text("DELETE FROM project_members WHERE project_id = :p"), {"p": pid})
            await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": pid})


async def _as(client, strict, who: str, code: str) -> None:
    """Sign in through the identity provider; the browser holds a cookie and nothing else."""
    client.cookies.clear()
    resp = await _sign_in(client, strict.sso, code=code, email=f"{who}@example.test", name=who.title(),
                          groups=[{"alice": "eng", "bob": "support"}[who]])
    assert resp.status_code in (302, 303), resp.text


async def _ask(client, question: str, project_ids: list[str]) -> httpx.Response:
    return await client.post("/api/query", json={"query": question, "project_ids": project_ids},
                             headers={"Origin": ORIGIN})


def _evidence_sources(body: str) -> set[str]:
    names: set[str] = set()
    lines = body.splitlines()
    for i, line in enumerate(lines):
        if line == "event: evidence" and i + 1 < len(lines):
            names |= {item["source_name"] for item in json.loads(lines[i + 1][len("data: "):])["items"]}
    return names


async def test_strict_installation_end_to_end(client, auth_headers, strict, engine, monkeypatch) -> None:
    from app.models.schema import WikiEmbedding
    from app.providers.registry import ProviderRegistry

    dim = WikiEmbedding.__table__.c.embedding.type.dim
    vec = "[" + ",".join(["1"] + ["0"] * (dim - 1)) + "]"

    class _Embedder:
        async def embed(self, texts, **kwargs):
            return [[1.0] + [0.0] * (dim - 1) for _ in texts]

    monkeypatch.setattr(ProviderRegistry, "get_embed_provider", lambda self: _Embedder())

    # -- 1. the report agrees that this is a strict installation
    report = (await client.get("/api/admin/compliance/report", headers=auth_headers)).json()
    assert report["strict_ready"] is True, [c for c in report["checks"] if c["status"] == "FAIL"]
    assert report["profile"] == "strict" and report["authentication"]["single_sign_on"] is True

    # -- 3. two projects, a source in each; approval comes first
    projects, sources = {}, {}
    for name in ("Eng", "Support"):
        created = await client.post("/api/projects", headers=auth_headers, json={"name": f"E2E {name}", "description": ""})
        assert created.status_code == 201, created.text
        projects[name] = created.json()["id"]
        strict.made["projects"].append(uuid.UUID(projects[name]))
        source = await client.post("/api/sources", headers=auth_headers, json={
            "name": f"E2E {name} Wiki", "type": "wiki", "steward_email": "steward@acme.test",
            "classification": "internal", "purpose": f"{name} handbook",
            "config": {"platform": "confluence", "base_url": "https://wiki.acme.test", "api_token": "tok",
                       "space_keys": [name.upper()]},
        })
        assert source.status_code == 201, source.text
        sources[name] = source.json()["id"]
        strict.made["sources"].append(uuid.UUID(sources[name]))
        assert source.json()["awaiting_approval"] is True
        refused = await client.post(f"/api/sources/{sources[name]}/sync", headers=auth_headers)
        assert refused.status_code == 409 and "approv" in refused.json()["detail"].lower()
        assert (await client.post(f"/api/sources/{sources[name]}/approve", headers=auth_headers)).status_code == 200
        linked = await client.post(f"/api/projects/{projects[name]}/sources/{sources[name]}", headers=auth_headers)
        assert linked.status_code in (200, 201, 204), linked.text

    async with engine.begin() as conn:
        for name, pages in (("Eng", {1: "The rollout runbook says to drain the node first.",
                                     2: "The rollout checklist for the retired cluster zeta."}),
                            ("Support", {7: "The rollout of refunds needs a manager to approve."})):
            for page, body in pages.items():
                await conn.execute(
                    text("INSERT INTO wiki_embeddings (id, source_id, source_ref, embedding, content) "
                         "VALUES (:id, :s, :r, CAST(:v AS vector), :c)"),
                    {"id": uuid.uuid4(), "s": sources[name], "r": PAGE.format(name.upper(), page), "v": vec, "c": body},
                )

    # -- 2. alice signs in through the identity provider and accepts the policy
    await _as(client, strict, "alice", "e2e-a1")
    me = (await client.get("/api/me")).json()
    assert me["email"] == "alice@example.test" and me["role"] == "member"
    assert "DK-API-Key" not in client.headers and (await client.get("/api/keys")).json() == []
    blocked = await _ask(client, "How does the rollout work?", [])
    assert blocked.status_code == 428 and blocked.json()["detail"]["code"] == "policy_acceptance_required"
    policy = (await client.get("/api/policy")).json()
    assert policy["accepted"] is False and "credentials" in policy["acceptable_use"]
    assert (await client.post("/api/me/policy-acceptance", headers={"Origin": ORIGIN})).status_code in (200, 201)
    alice_id = me["id"]

    await _as(client, strict, "bob", "e2e-b1")
    bob_id = (await client.get("/api/me")).json()["id"]
    assert (await client.post("/api/me/policy-acceptance", headers={"Origin": ORIGIN})).status_code in (200, 201)

    # Memberships have no endpoint of their own yet; an administrator sets them in the database.
    async with engine.begin() as conn:
        for user_id, name in ((alice_id, "Eng"), (bob_id, "Support")):
            await conn.execute(
                text("INSERT INTO project_members (user_id, project_id, role) VALUES (:u, :p, 'member')"),
                {"u": user_id, "p": projects[name]},
            )

    # -- 4. each reads only their own project
    for who, code, own, other in (("alice", "e2e-a2", "Eng", "Support"), ("bob", "e2e-b2", "Support", "Eng")):
        await _as(client, strict, who, code)
        answer = await _ask(client, "How does the rollout work?", [])
        assert answer.status_code == 200, answer.text
        assert _evidence_sources(answer.text) == {f"E2E {own} Wiki"}, (who, answer.text[:400])
        assert (await _ask(client, "How does the rollout work?", [projects[other]])).status_code == 403
        listed = {s["name"] for s in (await client.get("/api/sources")).json()}
        assert f"E2E {own} Wiki" in listed and f"E2E {other} Wiki" not in listed
        assert (await client.get("/api/audit-log")).status_code == 403
        assert (await client.get("/api/analytics/cost")).status_code == 403
        assert (await client.get("/api/admin/compliance/report")).status_code == 403

    # -- 5. a pasted credential never reaches storage
    await _as(client, strict, "alice", "e2e-a3")
    leaked = await _ask(client, f"Why does the rollout fail with token {FAKE_TOKEN}?", [])
    assert leaked.status_code == 200
    async with engine.connect() as conn:
        stored = " ".join(str(r[0]) for r in await conn.execute(text(
            "SELECT m.content FROM conversation_messages m JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.user_id = :u"), {"u": alice_id}))
        audited = " ".join(json.dumps(r[0]) for r in await conn.execute(
            text("SELECT details FROM audit_log WHERE user_id = :u"), {"u": alice_id}))
    assert "[REDACTED:github_token]" in stored and FAKE_TOKEN not in stored and FAKE_TOKEN not in audited

    # -- 7. alice exports what is held about her
    export = await client.get("/api/me/export")
    assert export.status_code == 200
    data = export.json()
    for category in ("profile", "conversations", "api_keys", "policy_acceptances", "project_memberships"):
        assert category in data, (category, list(data))
    assert "key_hash" not in export.text and FAKE_TOKEN not in export.text
    assert any("rollout" in json.dumps(c) for c in data["conversations"])

    # -- 8. a page deleted at the source disappears here
    def confluence(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [{"id": "1", "_links": {"webui": "/spaces/ENG/pages/1"}}], "_links": {}})

    original_configure = WikiConnector.configure

    async def configure(self, config):
        await original_configure(self, config)
        self._client._transport = httpx.MockTransport(confluence)

    monkeypatch.setattr(WikiConnector, "configure", configure)
    before = await _ask(client, "What about the retired cluster zeta checklist?", [])
    assert "zeta" in before.text
    client.cookies.clear()
    reconciled = await client.post(f"/api/sources/{sources['Eng']}/reconcile", headers=auth_headers)
    assert reconciled.status_code == 200 and reconciled.json()["deleted_documents"] == 1, reconciled.text
    await _as(client, strict, "alice", "e2e-a4")
    after = await _ask(client, "What about the retired cluster zeta checklist?", [])
    assert after.status_code == 200 and "zeta" not in after.text.split("event: evidence", 1)[-1].split("event:", 1)[0]

    # -- 10. thirty-one idle minutes end bob's session
    await _as(client, strict, "bob", "e2e-b3")
    assert (await client.get("/api/me")).status_code == 200
    strict.sso.clock.advance(minutes=31)
    assert (await client.get("/api/me")).status_code == 401
    client.cookies.clear()

    # -- 11. the update check is off: nothing goes to the version server
    sent: list[str] = []
    real_send = httpx.AsyncClient.send

    async def recording_send(self, request, *args, **kwargs):
        sent.append(str(request.url))
        return await real_send(self, request, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", recording_send)
    version = await client.get("/api/version", headers=auth_headers)
    assert version.status_code == 200 and version.json()["update_check"] == "disabled"
    assert not [url for url in sent if "github" in url], sent
