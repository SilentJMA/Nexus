"""Jira connector — issues + comments via the REST API.

Works against Jira Cloud (``/rest/api/3/search/jql``, token pagination, Basic
auth with email + API token) and Jira Server / Data Center (``/rest/api/2/search``,
offset pagination, Bearer personal access token when no email is given). The
Cloud endpoint is tried first; a 404/405/410 falls back to the Server one, so
the same source config works on either.

Ingests issues from one or more Jira projects. Each issue becomes one
``RawDocument`` whose content is the issue title, description (flattened from
Atlassian Document Format), and every comment concatenated. Metadata carries
status / assignee / labels / priority / URL for downstream filtering (spec 03).

Configuration:
    {
        "provider": "jira",
        "base_url": "https://acme.atlassian.net",
        "email": "user@acme.com",         # Cloud. Omit on Server/DC to use a PAT.
        "api_token": "<jira-api-token>",
        "projects": ["ENG", "OPS"],   # optional — becomes JQL filter
        "jql": "assignee=currentUser()",  # optional — extra JQL clause
        "tags": {"team": "eng"}       # optional metadata to stamp on every doc
    }
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Iterable
from uuid import UUID

import httpx

from app.ingest_policy import GuardedTransport
from app.net import RetryingTransport

from app.connectors.base import EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_text, chunks_to_rows

logger = logging.getLogger(__name__)


_FIELDS = "summary,description,status,assignee,reporter,labels,priority,issuetype,created,updated,comment"
_PAGE_SIZE = 50
_LIST_PAGE_SIZE = 100


class JiraConnector:
    """Fetches Jira issues + comments."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._client: httpx.AsyncClient | None = None
        self._auth_header: str = ""
        self._base_url: str = ""
        self._projects: list[str] = []
        self._extra_jql: str = ""
        self._tags: dict[str, Any] = {}
        self._latest_updated: str = ""

    async def configure(self, config: dict[str, Any]) -> None:
        base_url = str(config.get("base_url") or "").strip().rstrip("/")
        email = str(config.get("email") or "").strip()
        token = str(config.get("api_token") or "").strip()
        if not base_url or not token:
            raise ValueError("jira connector requires base_url and api_token")
        if not base_url.startswith(("http://", "https://")):
            base_url = f"https://{base_url}"
        if is_atlassian_cloud(base_url) and not email:
            raise ValueError("Jira Cloud requires the account email alongside the API token")

        self._base_url = base_url
        self._auth_header = atlassian_auth_header(email, token)
        self._projects = [str(p).strip() for p in config.get("projects", []) if str(p).strip()]
        self._extra_jql = str(config.get("jql") or "").strip()
        self._tags = dict(config.get("tags") or {})
        # base_url is source-supplied (Jira Server/DC may be internal): policy-checked.
        self._client = httpx.AsyncClient(timeout=30.0, transport=GuardedTransport(RetryingTransport()))

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        since_iso: str | None = None
        if watermark and watermark.get("updated"):
            since_iso = str(watermark["updated"])
        # Carry the old watermark forward so a sync that finds nothing new
        # does not reset the source to a full re-fetch next time.
        self._latest_updated = since_iso or ""

        jql = _build_jql(self._projects, self._extra_jql, since_iso)
        async for issue in self._iter_issues(jql):
            doc = _issue_to_document(issue, base_url=self._base_url, tags=self._tags)
            if doc is None:
                continue
            updated = issue.get("fields", {}).get("updated") or ""
            if _parse_ts(updated) and (
                not _parse_ts(self._latest_updated)
                or _parse_ts(updated) > _parse_ts(self._latest_updated)
            ):
                self._latest_updated = updated
            yield doc

    def list_refs(self) -> AsyncIterator[str]:
        """Every issue currently matched by the source's projects and JQL."""
        return self._list_refs()

    async def _list_refs(self) -> AsyncIterator[str]:
        jql = _build_jql(self._projects, self._extra_jql, None)
        async for issue in self._iter_issues(jql, fields="key", page_size=_LIST_PAGE_SIZE):
            key = issue.get("key") or ""
            if key:
                yield f"jira://{key}"

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_text(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        return {"updated": self._latest_updated or ""}

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _iter_issues(
        self, jql: str, *, fields: str = _FIELDS, page_size: int = _PAGE_SIZE,
    ) -> AsyncIterator[dict[str, Any]]:
        """Page through every issue matching ``jql``, Cloud API first."""
        use_cloud_api = True
        token: str | None = None
        start_at = 0
        while True:
            if use_cloud_api:
                params: dict[str, Any] = {"jql": jql, "maxResults": page_size, "fields": fields}
                if token:
                    params["nextPageToken"] = token
                resp = await self._get("/rest/api/3/search/jql", params)
                if resp.status_code in (404, 405, 410) and token is None:
                    # Jira Server / Data Center has no /search/jql.
                    use_cloud_api = False
                    continue
            else:
                resp = await self._get("/rest/api/2/search", {
                    "jql": jql, "startAt": start_at, "maxResults": page_size, "fields": fields,
                })
            _raise_for_jira(resp)
            data = resp.json()
            issues = data.get("issues", [])
            for issue in issues:
                yield issue

            if use_cloud_api:
                token = data.get("nextPageToken")
                if not issues or not token or data.get("isLast") is True:
                    return
            else:
                start_at += len(issues)
                if not issues or start_at >= int(data.get("total", 0)):
                    return

    async def _get(self, path: str, params: dict[str, Any]) -> httpx.Response:
        assert self._client is not None
        return await self._client.get(
            f"{self._base_url}{path}",
            headers={"Authorization": self._auth_header, "Accept": "application/json"},
            params=params,
        )


def is_atlassian_cloud(base_url: str) -> bool:
    host = httpx.URL(base_url).host or ""
    return host.endswith(".atlassian.net") or host.endswith(".jira.com")


def atlassian_auth_header(email: str, token: str) -> str:
    """Basic (email + API token) on Cloud; Bearer PAT when there is no email."""
    if email:
        creds = base64.b64encode(f"{email}:{token}".encode()).decode()
        return f"Basic {creds}"
    return f"Bearer {token}"


def _raise_for_jira(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    detail = ""
    try:
        body = resp.json()
        messages = list(body.get("errorMessages") or []) + list((body.get("errors") or {}).values())
        detail = "; ".join(str(m) for m in messages)[:300]
    except Exception:
        detail = resp.text[:200]
    hints = {
        400: "Jira rejected the JQL — check the project keys and the extra JQL clause",
        401: "authentication failed — check the email and API token",
        403: "the account cannot browse these projects",
    }
    hint = hints.get(resp.status_code, f"HTTP {resp.status_code}")
    raise RuntimeError(f"Jira: {hint}" + (f" ({detail})" if detail else ""))


def _jql_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _jql_datetime(iso: str) -> str | None:
    """Turn a stored ISO timestamp into a JQL date literal.

    JQL only accepts ``yyyy-MM-dd HH:mm`` and reads it in the *API user's*
    profile timezone, which we cannot see. So we render UTC and step back a
    day: the overlap is re-fetched and discarded by content-hash dedup, which
    is cheaper than silently skipping issues updated inside the offset.
    """
    parsed = _parse_ts(iso)
    if parsed is None:
        return None
    safe = parsed.astimezone(timezone.utc) - timedelta(days=1)
    return safe.strftime("%Y-%m-%d %H:%M")


def _build_jql(projects: list[str], extra: str, since_iso: str | None) -> str:
    clauses: list[str] = []
    if projects:
        clauses.append(f"project in ({', '.join(_jql_quote(p) for p in projects)})")
    if extra:
        clauses.append(f"({extra})")
    since = _jql_datetime(since_iso) if since_iso else None
    if since:
        clauses.append(f'updated >= "{since}"')
    if not clauses:
        # Jira Cloud's /search/jql refuses unbounded queries, so "everything"
        # still needs a restriction.
        clauses.append('created >= "1970-01-01"')
    return " AND ".join(clauses) + " ORDER BY updated ASC"


def _issue_to_document(
    issue: dict[str, Any], *, base_url: str, tags: dict[str, Any]
) -> RawDocument | None:
    fields = issue.get("fields") or {}
    key = issue.get("key") or ""
    summary = str(fields.get("summary") or "").strip()
    description = _adf_to_text(fields.get("description"))
    comments = _flatten_comments(fields.get("comment") or {})

    parts: list[str] = []
    if summary:
        parts.append(f"# {key}: {summary}")
    if description:
        parts.append(description)
    if comments:
        parts.append("## Comments\n" + "\n\n".join(f"- {c}" for c in comments))
    content = "\n\n".join(parts).strip()
    if not content:
        return None

    metadata = {
        "type": "jira_issue",
        "key": key,
        "status": _nested_name(fields.get("status")),
        "assignee": _nested_display(fields.get("assignee")),
        "reporter": _nested_display(fields.get("reporter")),
        "priority": _nested_name(fields.get("priority")),
        "issuetype": _nested_name(fields.get("issuetype")),
        "labels": fields.get("labels") or [],
        "url": f"{base_url}/browse/{key}" if key else "",
        **tags,
    }

    return RawDocument(
        source_ref=f"jira://{key}",
        content=content,
        metadata=metadata,
        created_at=_parse_ts(fields.get("created")),
        updated_at=_parse_ts(fields.get("updated")),
    )


def _flatten_comments(comment_field: dict[str, Any]) -> list[str]:
    items = comment_field.get("comments") if isinstance(comment_field, dict) else None
    if not items:
        return []
    out: list[str] = []
    for c in items:
        author = _nested_display(c.get("author")) or "unknown"
        body = _adf_to_text(c.get("body"))
        if body:
            out.append(f"{author}: {body}")
    return out


def _adf_to_text(node: Any) -> str:
    """Flatten Atlassian Document Format JSON into plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(filter(None, (_adf_to_text(n) for n in node)))
    if not isinstance(node, dict):
        return ""

    if node.get("type") == "text":
        return str(node.get("text") or "")

    content = node.get("content")
    text = _adf_to_text(content) if content else ""

    node_type = node.get("type", "")
    if node_type in ("paragraph", "heading", "blockquote", "codeBlock", "listItem"):
        return text + "\n"
    if node_type in ("bulletList", "orderedList"):
        return text
    return text


def _nested_name(node: Any) -> str:
    if isinstance(node, dict):
        return str(node.get("name") or "")
    return ""


def _nested_display(node: Any) -> str:
    if isinstance(node, dict):
        return str(node.get("displayName") or node.get("emailAddress") or "")
    return ""


def _parse_ts(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.replace("Z", "+00:00")
    # Jira renders offsets as +0000; ISO 8601 parsing wants +00:00.
    if len(text) >= 5 and text[-5] in "+-" and text[-4:].isdigit():
        text = f"{text[:-2]}:{text[-2:]}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
