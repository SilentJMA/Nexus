"""Contract tests for the Slack, Jira and Confluence integrations.

Each test stands in for the remote API with an ``httpx.MockTransport`` that
answers the way the vendor documents (endpoints, auth scheme, pagination
shape, error bodies) and asserts on what the connector *sends* as well as
what it yields. No network.
"""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx
import pytest

from app.connectors.jira import JiraConnector
from app.connectors.slack import SlackConnector
from app.connectors.validate import validate_source
from app.connectors.wiki import WikiConnector

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler, **kwargs: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)


def _swap_transport(connector, handler: Handler) -> None:
    """Keep the connector's own client (base URL, auth headers); fake only the wire."""
    connector._client._transport = httpx.MockTransport(handler)


def _basic(email: str, token: str) -> str:
    return "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()


async def _collect(connector, watermark=None) -> list:
    return [doc async for doc in connector.fetch(watermark)]


def _issue(key: str, updated: str, summary: str = "Fix widget") -> dict[str, Any]:
    return {"key": key, "fields": {
        "summary": summary, "description": "It is broken.", "updated": updated,
        "created": "2026-01-01T00:00:00.000+0000", "status": {"name": "Open"},
        "comment": {"comments": []},
    }}


# ====================================================================== Jira

JIRA_CLOUD = {"base_url": "https://acme.atlassian.net/", "email": "bot@acme.com",
              "api_token": "tok", "projects": ["ENG"]}


@pytest.mark.asyncio
async def test_jira_cloud_uses_search_jql_with_token_pagination() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/rest/api/3/search/jql"
        if "nextPageToken" not in request.url.params:
            return httpx.Response(200, json={
                "issues": [_issue("ENG-1", "2026-03-01T10:00:00.000+0000")], "nextPageToken": "p2",
            })
        assert request.url.params["nextPageToken"] == "p2"
        return httpx.Response(200, json={
            "issues": [_issue("ENG-2", "2026-03-02T10:00:00.000+0000")], "isLast": True,
        })

    connector = JiraConnector(uuid.uuid4())
    await connector.configure(JIRA_CLOUD)
    connector._client = _client(handler)
    docs = await _collect(connector)

    assert [d.source_ref for d in docs] == ["jira://ENG-1", "jira://ENG-2"]
    assert docs[0].metadata["url"] == "https://acme.atlassian.net/browse/ENG-1"
    assert seen[0].headers["authorization"] == _basic("bot@acme.com", "tok")
    assert seen[0].url.params["jql"] == 'project in ("ENG") ORDER BY updated ASC'
    assert "startAt" not in seen[0].url.params
    assert connector.get_watermark() == {"updated": "2026-03-02T10:00:00.000+0000"}


@pytest.mark.asyncio
async def test_jira_server_falls_back_to_v2_search_with_offsets_and_pat() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.headers["authorization"] == "Bearer pat-123"
        if request.url.path == "/rest/api/3/search/jql":
            return httpx.Response(404, json={"errorMessages": ["not found"]})
        assert request.url.path == "/rest/api/2/search"
        start = int(request.url.params["startAt"])
        issues = [_issue(f"OPS-{start + 1}", "2026-03-01T10:00:00.000+0000")] if start < 2 else []
        return httpx.Response(200, json={"issues": issues, "total": 2})

    connector = JiraConnector(uuid.uuid4())
    await connector.configure({"base_url": "https://jira.corp.example", "api_token": "pat-123"})
    connector._client = _client(handler)
    docs = await _collect(connector)

    assert [d.source_ref for d in docs] == ["jira://OPS-1", "jira://OPS-2"]
    assert paths == ["/rest/api/3/search/jql", "/rest/api/2/search", "/rest/api/2/search"]


@pytest.mark.asyncio
async def test_jira_incremental_sync_sends_jql_date_and_keeps_watermark_when_idle() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["jql"] = request.url.params["jql"]
        return httpx.Response(200, json={"issues": [], "isLast": True})

    connector = JiraConnector(uuid.uuid4())
    await connector.configure(JIRA_CLOUD)
    connector._client = _client(handler)
    previous = {"updated": "2026-03-05T12:00:00.000+0000"}
    assert await _collect(connector, previous) == []

    assert 'updated >= "2026-03-04 12:00"' in captured["jql"]
    # Nothing new must not reset the source to a full re-sync.
    assert connector.get_watermark() == previous


@pytest.mark.asyncio
async def test_jira_auth_failure_raises_with_a_usable_message() -> None:
    connector = JiraConnector(uuid.uuid4())
    await connector.configure(JIRA_CLOUD)
    connector._client = _client(lambda r: httpx.Response(401, json={"errorMessages": ["Unauthorized"]}))
    with pytest.raises(RuntimeError, match="authentication failed"):
        await _collect(connector)


@pytest.mark.asyncio
async def test_jira_cloud_requires_email() -> None:
    with pytest.raises(ValueError, match="email"):
        await JiraConnector(uuid.uuid4()).configure(
            {"base_url": "https://acme.atlassian.net", "api_token": "tok"})


# ================================================================ Confluence

CONF_CLOUD = {"platform": "confluence", "base_url": "https://acme.atlassian.net",
              "email": "bot@acme.com", "api_token": "tok", "space_keys": ["ENG"]}


def _page(page_id: str, title: str, when: str, body: str = "<p>Body</p>") -> dict[str, Any]:
    return {"id": page_id, "title": title, "version": {"when": when, "number": 3},
            "body": {"storage": {"value": body}},
            "_links": {"webui": f"/spaces/ENG/pages/{page_id}"}}


@pytest.mark.asyncio
async def test_confluence_cloud_uses_wiki_root_basic_auth_and_follows_next_links() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/wiki/rest/api/content/search"
        if "cursor" not in request.url.params:
            return httpx.Response(200, json={
                "results": [_page("1", "Deploy guide", "2026-03-01T10:00:00.000Z",
                                  "<h1>Steps</h1><p>Tag &amp; push&nbsp;it</p>"
                                  "<ac:plain-text-body><![CDATA[make deploy > log]]></ac:plain-text-body>")],
                "_links": {"next": "/rest/api/content/search?cursor=abc&limit=50"},
            })
        return httpx.Response(200, json={
            "results": [_page("2", "Rollback", "2026-03-02T10:00:00.000Z")], "_links": {},
        })

    connector = WikiConnector(uuid.uuid4())
    await connector.configure(CONF_CLOUD)
    connector._client = _client(handler)
    docs = await _collect(connector)

    assert [d.metadata["title"] for d in docs] == ["Deploy guide", "Rollback"]
    assert docs[0].source_ref == "https://acme.atlassian.net/wiki/spaces/ENG/pages/1"
    assert docs[0].content == "# Deploy guide\n\nSteps Tag & push it make deploy > log"
    assert docs[0].updated_at == datetime(2026, 3, 1, 10, tzinfo=timezone.utc)
    assert seen[0].headers["authorization"] == _basic("bot@acme.com", "tok")
    assert seen[0].url.params["cql"] == 'space = "ENG" AND type = page ORDER BY lastmodified ASC'
    assert seen[1].url.params["cursor"] == "abc"


@pytest.mark.asyncio
async def test_confluence_incremental_sync_filters_server_side_and_exactly() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["cql"] = request.url.params["cql"]
        return httpx.Response(200, json={"results": [
            _page("1", "Old", "2026-03-05T11:00:00.000Z"),   # inside the 1-day overlap, before watermark
            _page("2", "New", "2026-03-05T13:00:00.000Z"),
        ], "_links": {}})

    connector = WikiConnector(uuid.uuid4())
    await connector.configure(CONF_CLOUD)
    connector._client = _client(handler)
    docs = await _collect(connector, {"since": "2026-03-05T12:00:00+00:00"})

    assert 'lastmodified >= "2026-03-04 12:00"' in captured["cql"]
    assert [d.metadata["title"] for d in docs] == ["New"]


@pytest.mark.asyncio
async def test_confluence_data_center_uses_bearer_pat_and_given_root() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer pat-9"
        assert str(request.url).startswith("https://confluence.corp.example/rest/api/content/search")
        return httpx.Response(200, json={"results": [], "_links": {}})

    connector = WikiConnector(uuid.uuid4())
    await connector.configure({"platform": "confluence", "base_url": "https://confluence.corp.example/",
                               "api_token": "pat-9", "space_keys": ["OPS"]})
    connector._client = _client(handler)
    assert await _collect(connector) == []


@pytest.mark.asyncio
async def test_confluence_errors_fail_the_sync_instead_of_yielding_nothing() -> None:
    connector = WikiConnector(uuid.uuid4())
    await connector.configure(CONF_CLOUD)
    connector._client = _client(lambda r: httpx.Response(401, json={}))
    with pytest.raises(RuntimeError, match="authentication failed"):
        await _collect(connector)


@pytest.mark.asyncio
async def test_confluence_watermark_is_sync_start_not_sync_end() -> None:
    connector = WikiConnector(uuid.uuid4())
    await connector.configure(CONF_CLOUD)
    connector._client = _client(lambda r: httpx.Response(200, json={"results": [], "_links": {}}))
    before = datetime.now(timezone.utc)
    await _collect(connector)
    since = datetime.fromisoformat(connector.get_watermark()["since"])
    assert before <= since <= datetime.now(timezone.utc)


@pytest.mark.asyncio
@pytest.mark.parametrize("config,missing", [
    ({**CONF_CLOUD, "email": ""}, "email"),
    ({**CONF_CLOUD, "space_keys": []}, "space key"),
    ({**CONF_CLOUD, "api_token": ""}, "api_token"),
])
async def test_confluence_configure_rejects_incomplete_config(config, missing) -> None:
    with pytest.raises(ValueError, match=missing):
        await WikiConnector(uuid.uuid4()).configure(config)


# ===================================================================== Slack

SLACK = {"bot_token": "xoxb-test", "channels": ["#C0123456789"]}


def _slack_handler(history: dict[str, Any], replies: list[dict[str, Any]] | None = None) -> Handler:
    replies = list(replies or [])

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer xoxb-test"
        if request.url.path.endswith("/conversations.history"):
            assert request.url.params["channel"] == "C0123456789"  # leading '#' stripped
            return httpx.Response(200, json=history)
        if request.url.path.endswith("/conversations.replies"):
            return httpx.Response(200, json=replies.pop(0))
        raise AssertionError(f"unexpected call {request.url}")

    return handler


@pytest.mark.asyncio
async def test_slack_fetches_messages_and_pages_through_long_threads() -> None:
    history = {"ok": True, "messages": [
        {"ts": "1700000002.000100", "text": "standalone note", "user": "U1"},
        {"ts": "1700000001.000100", "thread_ts": "1700000001.000100", "reply_count": 2,
         "text": "how do we deploy?", "user": "U1"},
    ]}
    replies = [
        {"ok": True, "messages": [{"user": "U1", "text": "how do we deploy?"}],
         "response_metadata": {"next_cursor": "c2"}},
        {"ok": True, "messages": [{"user": "U2", "text": "push a tag"}]},
    ]
    connector = SlackConnector(uuid.uuid4())
    await connector.configure(SLACK)
    _swap_transport(connector, _slack_handler(history, replies))
    docs = await _collect(connector)

    assert [d.metadata["type"] for d in docs] == ["slack_message", "slack_thread"]
    assert docs[1].content == "<U1> how do we deploy?\n<U2> push a tag"
    assert docs[1].metadata["reply_count"] == 1


@pytest.mark.asyncio
async def test_slack_not_in_channel_fails_with_the_fix() -> None:
    connector = SlackConnector(uuid.uuid4())
    await connector.configure(SLACK)
    _swap_transport(connector, _slack_handler({"ok": False, "error": "not_in_channel"}))
    with pytest.raises(RuntimeError, match="/invite"):
        await _collect(connector)


@pytest.mark.asyncio
async def test_slack_watermark_is_sync_start() -> None:
    connector = SlackConnector(uuid.uuid4())
    await connector.configure(SLACK)
    _swap_transport(connector, _slack_handler({"ok": True, "messages": []}))
    before = datetime.now(timezone.utc).timestamp()
    await _collect(connector)
    oldest = float(connector.get_watermark()["oldest"])
    assert before <= oldest <= (datetime.now(timezone.utc) + timedelta(seconds=1)).timestamp()


# ================================================================= Validator

def _checks(result: dict[str, Any]) -> dict[str, bool]:
    return {c["name"]: c["ok"] for c in result["checks"]}


@pytest.mark.asyncio
async def test_validate_slack_happy_path() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth.test"):
            return httpx.Response(200, json={"ok": True, "team": "Acme", "user": "nexus"},
                                  headers={"x-oauth-scopes": "channels:history,channels:read"})
        return httpx.Response(200, json={"ok": True, "messages": [{"ts": "1"}]})

    result = await validate_source("slack", SLACK, transport=httpx.MockTransport(handler))
    assert result["ok"] and result["team"] == "Acme"
    assert _checks(result) == {"Authentication": True, "Scopes": True, "Channel C0123456789": True}
    assert result["channels"] == [{"channel": "C0123456789", "ok": True, "has_messages": True}]


@pytest.mark.asyncio
async def test_validate_slack_reports_scope_name_and_membership_problems() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth.test"):
            return httpx.Response(200, json={"ok": True, "team": "Acme", "user": "nexus"},
                                  headers={"x-oauth-scopes": "chat:write"})
        return httpx.Response(200, json={"ok": False, "error": "not_in_channel"})

    result = await validate_source(
        "slack", {"bot_token": "xoxb-test", "channels": ["general", "C0123456789"]},
        transport=httpx.MockTransport(handler))
    assert not result["ok"]
    checks = {c["name"]: c for c in result["checks"]}
    assert "channels:history" in checks["Scopes"]["hint"]
    assert "channel ID" in checks["Channel general"]["hint"]
    assert "/invite" in checks["Channel C0123456789"]["hint"]


@pytest.mark.asyncio
async def test_validate_slack_bad_token() -> None:
    result = await validate_source(
        "slack", SLACK,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": False, "error": "invalid_auth"})))
    assert not result["ok"] and "xoxb" in result["error"]


@pytest.mark.asyncio
async def test_validate_jira_runs_the_real_sync_query() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/myself"):
            return httpx.Response(200, json={"displayName": "Nexus Bot"})
        if request.url.path.endswith("/project/ENG"):
            return httpx.Response(200, json={"name": "Engineering"})
        assert request.url.params["jql"].startswith('project in ("ENG")')
        return httpx.Response(200, json={"issues": [{"key": "ENG-1"}]})

    result = await validate_source(
        "custom", {"provider": "jira", **JIRA_CLOUD}, transport=httpx.MockTransport(handler))
    assert result["ok"], result
    assert _checks(result) == {"Authentication": True, "Project ENG": True, "Issue search": True}
    assert calls[-1] == "/rest/api/3/search/jql"
    # Regression: Jira used to fall into the URL branch and report "No URLs to test" as success.
    assert result.get("message") is None


@pytest.mark.asyncio
async def test_validate_jira_bad_credentials_and_missing_project() -> None:
    bad = await validate_source(
        "custom", {"provider": "jira", **JIRA_CLOUD},
        transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    assert not bad["ok"] and "API token" in bad["error"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/myself"):
            return httpx.Response(200, json={"displayName": "Bot"})
        if "/project/" in request.url.path:
            return httpx.Response(404, json={})
        return httpx.Response(400, json={"errorMessages": ["The value 'ENG' does not exist for the field 'project'."]})

    missing = await validate_source(
        "custom", {"provider": "jira", **JIRA_CLOUD}, transport=httpx.MockTransport(handler))
    assert _checks(missing) == {"Authentication": True, "Project ENG": False, "Issue search": False}


@pytest.mark.asyncio
async def test_validate_confluence_happy_path_and_anonymous_fallthrough() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/wiki/rest/api/")
        if request.url.path.endswith("/user/current"):
            return httpx.Response(200, json={"type": "known", "displayName": "Nexus Bot"})
        return httpx.Response(200, json={"results": [{"id": "1"}]})

    wiki = {k: v for k, v in CONF_CLOUD.items()}
    good = await validate_source("wiki", wiki, transport=httpx.MockTransport(ok_handler))
    assert good["ok"] and _checks(good) == {"Authentication": True, "Space ENG": True}

    # Sites with anonymous access answer 200 for a wrong token; that is not success.
    anon = await validate_source(
        "wiki", wiki,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"type": "anonymous"})))
    assert not anon["ok"] and "authentication failed" in anon["error"]


@pytest.mark.asyncio
async def test_validate_confluence_empty_space_is_a_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/user/current"):
            return httpx.Response(200, json={"type": "known", "displayName": "Bot"})
        return httpx.Response(200, json={"results": []})

    result = await validate_source("wiki", CONF_CLOUD, transport=httpx.MockTransport(handler))
    assert not result["ok"] and "space key" in result["error"]


@pytest.mark.asyncio
async def test_validate_reports_config_and_network_problems_without_raising() -> None:
    missing = await validate_source("custom", {"provider": "jira", "base_url": "https://acme.atlassian.net"})
    assert not missing["ok"] and "API token" in missing["error"]

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    down = await validate_source("slack", SLACK, transport=httpx.MockTransport(boom))
    assert not down["ok"] and "could not reach" in down["error"]


# ===================================================================== Vault

def test_wiki_api_token_is_sealed_and_redacted() -> None:
    from cryptography.fernet import Fernet

    from app.secrets import decrypt_config, encrypt_config, redact_config, set_vault
    from app.secrets.vault import SecretVault, is_encrypted_marker

    set_vault(SecretVault([Fernet.generate_key().decode()]))
    try:
        sealed = encrypt_config(dict(CONF_CLOUD), "wiki")
        assert is_encrypted_marker(sealed["api_token"])
        assert sealed["email"] == "bot@acme.com"  # not a secret, stays inspectable
        assert redact_config(sealed, "wiki")["api_token"] == "***"
        assert decrypt_config(sealed, "wiki")["api_token"] == "tok"
    finally:
        set_vault(None)
