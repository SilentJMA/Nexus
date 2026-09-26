"""Linear connector — issues + comments via the GraphQL API.

Fetches issues from Linear, one per ``RawDocument``, with title + description +
every comment concatenated. Metadata carries state / assignee / labels /
priority / URL for downstream filtering (spec 03).

Configuration:
    {
        "provider": "linear",
        "api_key": "lin_api_...",
        "team_ids": ["<team-uuid>"],  # optional filter
        "tags": {...}                  # optional
    }
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.net import RetryingTransport

from app.connectors.base import EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_markdown, chunks_to_rows

logger = logging.getLogger(__name__)

_ENDPOINT = "https://api.linear.app/graphql"
_PAGE_SIZE = 50

_ISSUES_QUERY = """
query Issues($filter: IssueFilter, $after: String, $first: Int!) {
  issues(filter: $filter, after: $after, first: $first, orderBy: updatedAt) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      identifier
      title
      description
      url
      priority
      createdAt
      updatedAt
      state { name type }
      assignee { name email }
      creator { name email }
      team { key name }
      labels { nodes { name } }
      comments { nodes { body user { name } } }
    }
  }
}
"""


class LinearConnector:
    """Fetches Linear issues + comments."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._client: httpx.AsyncClient | None = None
        self._api_key: str = ""
        self._team_ids: list[str] = []
        self._tags: dict[str, Any] = {}
        self._latest_updated: str = ""

    async def configure(self, config: dict[str, Any]) -> None:
        api_key = str(config.get("api_key") or "")
        if not api_key:
            raise ValueError("linear connector requires api_key")
        self._api_key = api_key
        self._team_ids = [str(t) for t in config.get("team_ids", []) if t]
        self._tags = dict(config.get("tags") or {})
        self._client = httpx.AsyncClient(timeout=30.0, transport=RetryingTransport())

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        since = watermark.get("updated") if watermark else None
        filter_var: dict[str, Any] = {}
        if since:
            filter_var["updatedAt"] = {"gt": since}
        if self._team_ids:
            filter_var["team"] = {"id": {"in": self._team_ids}}

        cursor: str | None = None
        while True:
            data = await self._query(
                variables={
                    "filter": filter_var or None,
                    "after": cursor,
                    "first": _PAGE_SIZE,
                }
            )
            issues = (data.get("issues") or {}).get("nodes") or []
            for node in issues:
                doc = _issue_to_document(node, tags=self._tags)
                if doc is None:
                    continue
                updated = node.get("updatedAt") or ""
                if updated > self._latest_updated:
                    self._latest_updated = updated
                yield doc

            page = (data.get("issues") or {}).get("pageInfo") or {}
            if not page.get("hasNextPage"):
                break
            cursor = page.get("endCursor")

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_markdown(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        return {"updated": self._latest_updated or ""}

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _query(self, *, variables: dict[str, Any]) -> dict[str, Any]:
        assert self._client is not None
        resp = await self._client.post(
            _ENDPOINT,
            headers={
                "Authorization": self._api_key,
                "Content-Type": "application/json",
            },
            json={"query": _ISSUES_QUERY, "variables": variables},
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("errors"):
            raise RuntimeError(f"Linear GraphQL error: {payload['errors']}")
        return payload.get("data") or {}


def _issue_to_document(node: dict[str, Any], *, tags: dict[str, Any]) -> RawDocument | None:
    identifier = node.get("identifier") or ""
    title = str(node.get("title") or "").strip()
    description = str(node.get("description") or "").strip()

    comments_list = (node.get("comments") or {}).get("nodes") or []
    comments: list[str] = []
    for c in comments_list:
        body = str(c.get("body") or "").strip()
        if body:
            author = (c.get("user") or {}).get("name") or "unknown"
            comments.append(f"{author}: {body}")

    parts: list[str] = []
    if title:
        parts.append(f"# {identifier}: {title}")
    if description:
        parts.append(description)
    if comments:
        parts.append("## Comments\n" + "\n\n".join(f"- {c}" for c in comments))
    content = "\n\n".join(parts).strip()
    if not content:
        return None

    label_names = [
        n.get("name") for n in (node.get("labels") or {}).get("nodes", [])
        if isinstance(n, dict) and n.get("name")
    ]

    metadata = {
        "type": "linear_issue",
        "identifier": identifier,
        "state": _nested(node.get("state"), "name"),
        "state_type": _nested(node.get("state"), "type"),
        "assignee": _nested(node.get("assignee"), "name"),
        "creator": _nested(node.get("creator"), "name"),
        "team": _nested(node.get("team"), "key"),
        "priority": node.get("priority"),
        "labels": label_names,
        "url": node.get("url") or "",
        **tags,
    }

    return RawDocument(
        source_ref=f"linear://{node.get('id') or identifier}",
        content=content,
        metadata=metadata,
        created_at=_parse_ts(node.get("createdAt")),
        updated_at=_parse_ts(node.get("updatedAt")),
    )


def _nested(obj: Any, key: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(key)
    return None


def _parse_ts(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
