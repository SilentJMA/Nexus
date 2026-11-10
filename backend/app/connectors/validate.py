"""Connection validator — "will a sync of this source work?"

Interface: ``validate_source(source_type, config) -> dict``.

For each integration it runs the same calls a sync would make, cheapest
first — authenticate, then touch every configured container (channel, project,
space, repo), then run one real page of the sync query — and reports each as
a named check with a plain-language hint when it fails. Nothing is written
anywhere and no content is returned to the caller.

The result keeps the legacy top-level keys (``team``, ``channels``, ``repos``,
``urls``) the UI already renders, and adds ``checks`` — the full list.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.connectors.jira import (
    _build_jql,
    atlassian_auth_header,
    is_atlassian_cloud,
)
from app.connectors.slack import SLACK_ERROR_HINTS
from app.connectors.wiki import _confluence_cql, confluence_api_root

_TIMEOUT = httpx.Timeout(15.0, connect=8.0)
_MAX_CONTAINERS = 10
_SLACK_CHANNEL_ID = re.compile(r"^[CGD][A-Z0-9]{6,}$")


class _Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.extra: dict[str, Any] = {}

    def add(self, name: str, ok: bool, detail: str = "", hint: str = "") -> bool:
        self.checks.append({"name": name, "ok": ok, "detail": detail, "hint": "" if ok else hint})
        return ok

    def result(self, message: str = "") -> dict[str, Any]:
        failed = [c for c in self.checks if not c["ok"]]
        error = None
        if failed:
            first = failed[0]
            error = f"{first['name']}: {first['hint'] or first['detail'] or 'failed'}"
        return {
            "ok": not failed,
            "error": error,
            "message": message or None,
            "checks": self.checks,
            **self.extra,
        }


def _http_hint(status_code: int, what: str) -> str:
    return {
        401: f"authentication failed for {what} — check the credentials",
        403: f"the account is not allowed to read {what}",
        404: f"{what} was not found — check the name and the base URL",
        429: "rate limited — wait a minute and try again",
    }.get(status_code, f"{what} returned HTTP {status_code}")


async def validate_source(
    source_type: str,
    config: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Run the connection checks for one source. Never raises on remote errors."""
    provider = str(config.get("provider") or "url").lower()
    platform = str(config.get("platform") or "urls").lower()

    if source_type == "slack":
        runner = _slack
    elif source_type == "code":
        runner = _github
    elif source_type == "wiki" and platform == "confluence":
        runner = _confluence
    elif source_type == "wiki" and platform == "notion":
        runner = _notion
    elif source_type == "custom" and provider == "jira":
        runner = _jira
    elif source_type == "custom" and provider == "linear":
        runner = _linear
    elif source_type == "custom" and provider == "google_drive":
        runner = _google_drive
    elif source_type in ("wiki", "custom"):
        runner = _urls
    else:
        return {"ok": True, "error": None, "checks": [],
                "message": f"No test available for source type: {source_type}"}

    report = _Report()
    try:
        # Every address here comes from the person filling in the form, so the
        # same outbound policy as a sync applies: internal hosts are refused
        # unless allow-listed (see app/ingest_policy.py).
        from app.ingest_policy import GuardedTransport
        from app.net import RetryingTransport

        async with httpx.AsyncClient(
            timeout=_TIMEOUT, follow_redirects=True,
            transport=transport or GuardedTransport(RetryingTransport()),
        ) as client:
            message = await runner(client, config, report)
    except httpx.TimeoutException:
        report.add("Connection", False, hint="the service did not respond in time — check the URL and your network")
        message = ""
    except httpx.HTTPError as exc:
        report.add("Connection", False, hint=f"could not reach the service ({type(exc).__name__}) — check the URL")
        message = ""
    except ValueError as exc:
        report.add("Configuration", False, hint=str(exc))
        message = ""
    return report.result(message or "")


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------

async def _slack(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    token = str(config.get("bot_token") or config.get("user_token") or "").strip()
    channels = [str(c).strip().lstrip("#") for c in config.get("channels", []) if str(c).strip()]
    if not token:
        raise ValueError("a Slack token is required (bot or user)")
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.get("https://slack.com/api/auth.test", headers=headers)
    data = resp.json()
    if not data.get("ok"):
        code = data.get("error", "unknown")
        report.add("Authentication", False, code, SLACK_ERROR_HINTS.get(code, f"Slack said: {code}"))
        return ""
    report.extra["team"] = data.get("team", "")
    report.extra["bot_user"] = data.get("user", "")
    report.add("Authentication", True, f"{data.get('team', '')} as {data.get('user', '')}")

    # Bot tokens report their scopes in a response header.
    scopes = {s.strip() for s in resp.headers.get("x-oauth-scopes", "").split(",") if s.strip()}
    if scopes:
        can_read = bool(scopes & {"channels:history", "groups:history", "im:history", "mpim:history"})
        report.add(
            "Scopes", can_read, ", ".join(sorted(scopes)),
            "add channels:history (public) and groups:history (private) under "
            "OAuth & Permissions, then reinstall the app",
        )

    if not channels:
        report.add("Channels", False, hint="add at least one channel ID")
        return ""

    results: list[dict[str, Any]] = []
    for channel in channels[:_MAX_CONTAINERS]:
        if not _SLACK_CHANNEL_ID.match(channel):
            hint = ("use the channel ID, not its name — open the channel, click its name, "
                    "and copy the ID at the bottom (starts with C)")
            report.add(f"Channel {channel}", False, "not a channel ID", hint)
            results.append({"channel": channel, "ok": False, "error": hint})
            continue
        hist = (await client.get(
            "https://slack.com/api/conversations.history",
            headers=headers, params={"channel": channel, "limit": 1},
        )).json()
        if hist.get("ok"):
            has_messages = bool(hist.get("messages"))
            report.add(f"Channel {channel}", True, "readable" if has_messages else "readable, no messages yet")
            results.append({"channel": channel, "ok": True, "has_messages": has_messages})
        else:
            code = hist.get("error", "unknown")
            needed = hist.get("needed")
            hint = SLACK_ERROR_HINTS.get(code, f"Slack said: {code}")
            if code == "missing_scope" and needed:
                hint = f"the token lacks the {needed} scope — add it and reinstall the app"
            report.add(f"Channel {channel}", False, code, hint)
            results.append({"channel": channel, "ok": False, "error": hint})
    report.extra["channels"] = results
    return ""


# ---------------------------------------------------------------------------
# Jira
# ---------------------------------------------------------------------------

async def _jira(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    base_url = str(config.get("base_url") or "").strip().rstrip("/")
    email = str(config.get("email") or "").strip()
    token = str(config.get("api_token") or "").strip()
    projects = [str(p).strip() for p in config.get("projects", []) if str(p).strip()]
    if not base_url or not token:
        raise ValueError("Jira needs a base URL and an API token")
    if not base_url.startswith(("http://", "https://")):
        base_url = f"https://{base_url}"
    cloud = is_atlassian_cloud(base_url)
    if cloud and not email:
        raise ValueError("Jira Cloud needs the account email alongside the API token")
    headers = {"Authorization": atlassian_auth_header(email, token), "Accept": "application/json"}

    me = await client.get(f"{base_url}/rest/api/2/myself", headers=headers)
    if me.status_code != 200:
        hint = _http_hint(me.status_code, "Jira")
        if me.status_code == 401 and cloud:
            hint = ("authentication failed — use the Atlassian account email and an API token from "
                    "id.atlassian.com/manage-profile/security/api-tokens (not your password)")
        report.add("Authentication", False, f"HTTP {me.status_code}", hint)
        return ""
    who = me.json()
    report.add("Authentication", True, str(who.get("displayName") or who.get("name") or email))

    for key in projects[:_MAX_CONTAINERS]:
        resp = await client.get(f"{base_url}/rest/api/2/project/{key}", headers=headers)
        report.add(
            f"Project {key}", resp.status_code == 200,
            str(resp.json().get("name", "")) if resp.status_code == 200 else f"HTTP {resp.status_code}",
            f"project {key} does not exist or this account cannot browse it — use the project key (e.g. ENG)",
        )

    # One page of the real sync query, on the endpoint the sync will use.
    jql = _build_jql(projects, str(config.get("jql") or "").strip(), None)
    params = {"jql": jql, "maxResults": 1, "fields": "summary"}
    search = await client.get(f"{base_url}/rest/api/3/search/jql", headers=headers, params=params)
    api = "Cloud search API"
    if search.status_code in (404, 405, 410):
        search = await client.get(f"{base_url}/rest/api/2/search", headers=headers, params=params)
        api = "Server/Data Center search API"
    if search.status_code == 200:
        found = len(search.json().get("issues", []))
        report.add("Issue search", True, f"{api}; " + ("issues found" if found else "query is valid but matched no issues"))
    else:
        detail = ""
        try:
            detail = "; ".join(search.json().get("errorMessages") or [])[:200]
        except Exception:
            pass
        report.add(
            "Issue search", False, detail or f"HTTP {search.status_code}",
            "Jira rejected the query — check the project keys and the extra JQL clause"
            if search.status_code == 400 else _http_hint(search.status_code, "issue search"),
        )
    return ""


# ---------------------------------------------------------------------------
# Confluence
# ---------------------------------------------------------------------------

async def _confluence(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    raw_url = str(config.get("base_url") or "").strip()
    email = str(config.get("email") or "").strip()
    token = str(config.get("api_token") or config.get("token") or "").strip()
    spaces = [str(k).strip() for k in config.get("space_keys", []) if str(k).strip()]
    if not raw_url or not token:
        raise ValueError("Confluence needs a base URL and an API token")
    base_url = confluence_api_root(raw_url)
    cloud = is_atlassian_cloud(base_url)
    if cloud and not email:
        raise ValueError("Confluence Cloud needs the account email alongside the API token")
    headers = {"Authorization": atlassian_auth_header(email, token), "Accept": "application/json"}

    me = await client.get(f"{base_url}/rest/api/user/current", headers=headers)
    # An anonymous-access site answers 200 with type "anonymous" for bad credentials.
    anonymous = me.status_code == 200 and me.json().get("type") == "anonymous"
    if me.status_code != 200 or anonymous:
        hint = _http_hint(me.status_code, "Confluence")
        if me.status_code == 401 or anonymous:
            hint = ("authentication failed — on Cloud use the account email plus an API token; "
                    "on Data Center leave the email empty and use a personal access token")
        elif me.status_code == 404:
            hint = "the REST API was not found here — on Cloud the base URL is https://<site>.atlassian.net/wiki"
        report.add("Authentication", False, f"HTTP {me.status_code}", hint)
        return ""
    who = me.json()
    report.add("Authentication", True, str(who.get("displayName") or who.get("username") or email))

    if not spaces:
        report.add("Spaces", False, hint="add at least one space key (the short code in a space URL, e.g. ENG)")
        return ""

    for key in spaces[:_MAX_CONTAINERS]:
        resp = await client.get(
            f"{base_url}/rest/api/content/search",
            headers=headers,
            params={"cql": _confluence_cql(key, None), "limit": 1},
        )
        if resp.status_code == 200:
            found = len(resp.json().get("results", []))
            report.add(f"Space {key}", bool(found), "pages readable" if found else "no pages visible",
                       f"space {key} has no pages this account can see — check the space key and its permissions")
        else:
            report.add(f"Space {key}", False, f"HTTP {resp.status_code}",
                       f"space {key} was rejected — check the space key (short code, not the display name)"
                       if resp.status_code == 400 else _http_hint(resp.status_code, f"space {key}"))
    return ""


# ---------------------------------------------------------------------------
# Notion / Linear / GitHub / Google Drive / URLs
# ---------------------------------------------------------------------------

async def _notion(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    token = str(config.get("api_token") or "").strip()
    if not token:
        raise ValueError("Notion needs an integration token")
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"}
    me = await client.get("https://api.notion.com/v1/users/me", headers=headers)
    if not report.add("Authentication", me.status_code == 200, f"HTTP {me.status_code}",
                      _http_hint(me.status_code, "Notion")):
        return ""
    for db_id in list(config.get("database_ids", []))[:_MAX_CONTAINERS]:
        resp = await client.get(f"https://api.notion.com/v1/databases/{db_id}", headers=headers)
        report.add(f"Database {str(db_id)[:8]}…", resp.status_code == 200, f"HTTP {resp.status_code}",
                   "share the database with the integration (••• → Connections) and check the ID")
    return ""


async def _linear(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    key = str(config.get("api_key") or "").strip()
    if not key:
        raise ValueError("Linear needs an API key")
    resp = await client.post(
        "https://api.linear.app/graphql",
        headers={"Authorization": key, "Content-Type": "application/json"},
        json={"query": "{ viewer { name } teams { nodes { id key } } }"},
    )
    body = resp.json() if resp.status_code == 200 else {}
    data = body.get("data") or {}
    if not report.add("Authentication", bool(data.get("viewer")), f"HTTP {resp.status_code}",
                      "the API key was rejected — create a personal API key under Settings → API"):
        return ""
    known = {t["id"] for t in (data.get("teams") or {}).get("nodes", [])}
    for team_id in list(config.get("team_ids", []))[:_MAX_CONTAINERS]:
        report.add(f"Team {str(team_id)[:8]}…", team_id in known, hint="this key cannot see that team ID")
    return ""


async def _github(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    repos = [str(r).strip() for r in config.get("repos", []) if str(r).strip()]
    token = str(config.get("token") or "").strip()
    if not repos:
        raise ValueError("at least one repository is required")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    results = []
    for repo in repos[:_MAX_CONTAINERS]:
        resp = await client.get(f"https://api.github.com/repos/{repo}", headers=headers)
        ok = resp.status_code == 200
        hint = ("repository not found — check owner/name; private repositories need a token with repo read access"
                if resp.status_code == 404 else _http_hint(resp.status_code, repo))
        report.add(f"Repository {repo}", ok, "accessible" if ok else f"HTTP {resp.status_code}", hint)
        results.append({"repo": repo, "ok": ok, **({} if ok else {"error": hint})})
    report.extra["repos"] = results
    return ""


async def _google_drive(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    sa = config.get("service_account_json") or {}
    well_formed = isinstance(sa, dict) and bool(sa.get("client_email")) and bool(sa.get("private_key"))
    report.add(
        "Service account key", well_formed,
        str(sa.get("client_email", "")) if isinstance(sa, dict) else "",
        "paste the full service-account JSON key (it must contain client_email and private_key)",
    )
    if well_formed:
        report.add("Folders", bool(config.get("folder_ids")), hint="add at least one Drive folder ID")
        return (f"Key looks valid. Share each folder with {sa['client_email']} — "
                "access is confirmed on the first sync.")
    return ""


async def _urls(client: httpx.AsyncClient, config: dict[str, Any], report: _Report) -> str:
    urls = [str(u).strip() for u in config.get("urls", []) if str(u).strip()]
    if not urls:
        return "No URLs to test (file-only source)"
    from app.connectors.web_pipeline import detect_strategy

    results = []
    for url in urls[:5]:
        try:
            resp = await client.head(url)
            if resp.status_code in (403, 405):  # many servers refuse HEAD
                resp = await client.get(url)
            ok = resp.status_code < 400
            entry: dict[str, Any] = {"url": url, "ok": ok, "status": resp.status_code}
            try:
                entry["strategy"] = (await detect_strategy(url)).value
            except Exception:
                pass
            report.add(url, ok, f"HTTP {resp.status_code}",
                       "this page needs a login — a crawler cannot read it; use the Confluence, Notion "
                       "or Jira integration instead" if resp.status_code in (401, 403)
                       else _http_hint(resp.status_code, "the page"))
        except httpx.HTTPError as exc:
            entry = {"url": url, "ok": False, "error": type(exc).__name__}
            report.add(url, False, type(exc).__name__, "the URL could not be reached")
        results.append(entry)
    report.extra["urls"] = results
    return ""
