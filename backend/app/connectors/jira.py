"""Jira Cloud connector — issues + comments via REST API v3.

Ingests issues from one or more Jira Cloud projects. Each issue becomes one
``RawDocument`` whose content is the issue title, description (flattened from
Atlassian Document Format), and every comment concatenated. Metadata carries
status / assignee / labels / priority / URL for downstream filtering (spec 03).

Configuration:
    {
        "provider": "jira",
        "base_url": "https://acme.atlassian.net",
        "email": "user@acme.com",
        "api_token": "<jira-api-token>",
        "projects": ["ENG", "OPS"],   # optional — becomes JQL filter
        "jql": "assignee=currentUser()",  # optional — extra JQL clause
        "tags": {"team": "eng"}       # optional metadata to stamp on every doc
    }
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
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
        base_url = str(config.get("base_url") or "").rstrip("/")
        email = str(config.get("email") or "")
        token = str(config.get("api_token") or "")
        if not base_url or not email or not token:
            raise ValueError("jira connector requires base_url, email, api_token")

        self._base_url = base_url
        creds = base64.b64encode(f"{email}:{token}".encode()).decode()
        self._auth_header = f"Basic {creds}"
        self._projects = [str(p).strip() for p in config.get("projects", []) if p]
        self._extra_jql = str(config.get("jql") or "").strip()
        self._tags = dict(config.get("tags") or {})
        # base_url is source-supplied (Jira Server/DC may be internal): policy-checked.
        self._client = httpx.AsyncClient(timeout=30.0, transport=GuardedTransport(RetryingTransport()))

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        since_iso: str | None = None
        if watermark and watermark.get("updated"):
            since_iso = str(watermark["updated"])

        jql = _build_jql(self._projects, self._extra_jql, since_iso)
        start_at = 0
        while True:
            data = await self._search(jql, start_at)
            issues = data.get("issues", [])
            for issue in issues:
                doc = _issue_to_document(issue, base_url=self._base_url, tags=self._tags)
                if doc is None:
                    continue
                updated = issue.get("fields", {}).get("updated") or ""
                if updated > self._latest_updated:
                    self._latest_updated = updated
                yield doc

            fetched = start_at + len(issues)
            total = int(data.get("total", 0))
            if not issues or fetched >= total:
                break
            start_at = fetched

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_text(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        return {"updated": self._latest_updated or ""}

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _search(self, jql: str, start_at: int) -> dict[str, Any]:
        assert self._client is not None
        resp = await self._client.get(
            f"{self._base_url}/rest/api/3/search",
            headers={"Authorization": self._auth_header, "Accept": "application/json"},
            params={
                "jql": jql,
                "startAt": start_at,
                "maxResults": _PAGE_SIZE,
                "fields": _FIELDS,
            },
        )
        resp.raise_for_status()
        return resp.json()


def _build_jql(projects: list[str], extra: str, since_iso: str | None) -> str:
    clauses: list[str] = []
    if projects:
        clauses.append(f"project in ({','.join(projects)})")
    if extra:
        clauses.append(f"({extra})")
    if since_iso:
        clauses.append(f'updated > "{since_iso}"')
    if not clauses:
        clauses.append("order by updated DESC")
        return " ".join(clauses)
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
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
