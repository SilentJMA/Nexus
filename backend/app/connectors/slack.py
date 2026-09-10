"""Slack Socket Mode connector with real-time ingestion and thread-level processing."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.connectors.base import EmbeddingRow, RawDocument

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


DISTILL_PROMPT = """Extract from this Slack thread:
1. A one-line question an engineer would search for
2. A short summary (2-3 sentences)
3. The resolution or answer
4. Systems and code references mentioned

Thread:
{thread_text}

Respond in this exact format:
QUESTION: <one-line question>
SUMMARY: <2-3 sentence summary>
RESOLUTION: <the answer or resolution>
REFERENCES: <comma-separated systems/code refs, or "none">"""


class SlackConnector:
    """Connector for Slack channels using the Web API.

    Config shape:
        bot_token: str        — xoxb-... Bot User OAuth Token (use one of bot_token / user_token)
        user_token: str       — xoxp-... User OAuth Token
        channels: list[str]   — channel IDs to ingest
        team_id: str          — Slack team/workspace ID (optional, for dedup)
    """

    def __init__(self, source_id: UUID, distill_provider: Any = None) -> None:
        self._source_id = source_id
        self._token = ""
        self._channels: list[str] = []
        self._team_id = ""
        self._client: httpx.AsyncClient | None = None
        self._distill = distill_provider

    async def configure(self, config: dict[str, Any]) -> None:
        self._token = config.get("bot_token", "") or config.get("user_token", "")
        self._channels = config.get("channels", [])
        self._team_id = config.get("team_id", "")

        if not self._token:
            raise ValueError("A Slack token is required (bot_token or user_token)")
        if not self._channels:
            raise ValueError("At least one Slack channel ID is required")

        self._client = httpx.AsyncClient(
            base_url="https://slack.com/api",
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=httpx.Timeout(30.0, connect=10.0),
        )

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._client:
            raise RuntimeError("Connector not configured")

        oldest = "0"
        if watermark and watermark.get("oldest"):
            oldest = watermark["oldest"]

        seen_events: set[str] = set()

        for channel_id in self._channels:
            async for doc in self._fetch_channel(channel_id, oldest, seen_events):
                yield doc

    async def _fetch_channel(
        self, channel_id: str, oldest: str, seen: set[str]
    ) -> AsyncIterator[RawDocument]:
        cursor = None
        while True:
            params: dict[str, Any] = {
                "channel": channel_id,
                "oldest": oldest,
                "limit": 200,
                "inclusive": False,
            }
            if cursor:
                params["cursor"] = cursor

            resp = await self._client.get("/conversations.history", params=params)
            data = resp.json()
            if not data.get("ok"):
                error = data.get("error", "unknown_error")
                logger.error("Slack API error for channel %s: %s", channel_id, error)
                raise RuntimeError(f"Slack API error for channel {channel_id}: {error}")

            messages = data.get("messages", [])
            for msg in messages:
                ts = msg.get("ts", "")
                event_id = f"{channel_id}:{ts}"
                if event_id in seen:
                    continue
                seen.add(event_id)

                if msg.get("thread_ts") and msg["thread_ts"] != ts:
                    continue

                if msg.get("thread_ts") == ts or msg.get("reply_count", 0) > 0:
                    thread_doc = await self._fetch_thread(channel_id, ts)
                    if thread_doc:
                        yield thread_doc
                else:
                    text = msg.get("text", "").strip()
                    if not text:
                        continue
                    user = msg.get("user", "unknown")
                    yield RawDocument(
                        source_ref=f"slack://{channel_id}/{ts}",
                        content=text,
                        metadata={
                            "type": "slack_message",
                            "channel_id": channel_id,
                            "user": user,
                            "ts": ts,
                            "team_id": self._team_id,
                        },
                        created_at=datetime.fromtimestamp(float(ts), tz=timezone.utc),
                    )

            meta = data.get("response_metadata", {})
            cursor = meta.get("next_cursor")
            if not cursor:
                break

    async def _fetch_thread(self, channel_id: str, thread_ts: str) -> RawDocument | None:
        resp = await self._client.get(
            "/conversations.replies",
            params={"channel": channel_id, "ts": thread_ts, "limit": 200},
        )
        data = resp.json()
        if not data.get("ok"):
            error = data.get("error", "unknown_error")
            logger.warning("Failed to fetch thread %s in %s: %s", thread_ts, channel_id, error)
            return None

        messages = data.get("messages", [])
        if not messages:
            return None

        parts = []
        users_in_thread: set[str] = set()
        for msg in messages:
            user = msg.get("user", "unknown")
            users_in_thread.add(user)
            text = msg.get("text", "").strip()
            if text:
                parts.append(f"<{user}> {text}")

        if not parts:
            return None

        thread_text = "\n".join(parts)
        return RawDocument(
            source_ref=f"slack://{channel_id}/{thread_ts}",
            content=thread_text,
            metadata={
                "type": "slack_thread",
                "channel_id": channel_id,
                "thread_ts": thread_ts,
                "reply_count": len(messages) - 1,
                "participants": list(users_in_thread),
                "team_id": self._team_id,
            },
            created_at=datetime.fromtimestamp(float(thread_ts), tz=timezone.utc),
        )

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        raw_summary = ""
        is_thread = doc.metadata.get("type") == "slack_thread"

        if is_thread and self._distill:
            try:
                raw_summary = await self._distill_thread(doc.content)
            except Exception:
                logger.warning("Thread distillation failed for %s", doc.source_ref)

        chunks = _chunk_text(doc.content, CHUNK_SIZE, CHUNK_OVERLAP)
        rows = []
        for i, chunk in enumerate(chunks):
            ref = f"{doc.source_ref}#chunk-{i}" if len(chunks) > 1 else doc.source_ref
            rows.append(EmbeddingRow(
                source_id=self._source_id,
                source_ref=ref,
                content=chunk,
                raw_summary=raw_summary if i == 0 else f"{doc.source_ref} (chunk {i + 1}/{len(chunks)})",
                metadata={
                    **doc.metadata,
                    "chunk_index": i,
                    "total_chunks": len(chunks),
                    "distilled": bool(raw_summary) and i == 0,
                },
            ))
        return rows

    async def _distill_thread(self, thread_text: str) -> str:
        """Use the distill LLM provider to extract a structured summary."""
        prompt = DISTILL_PROMPT.format(thread_text=thread_text[:3000])
        messages = [
            {"role": "system", "content": "You extract structured summaries from Slack threads."},
            {"role": "user", "content": prompt},
        ]
        parts: list[str] = []
        async for chunk in self._distill.complete(messages, max_tokens=512):
            parts.append(chunk)
        return "".join(parts)

    def get_watermark(self) -> dict[str, Any]:
        return {"oldest": str(datetime.now(timezone.utc).timestamp())}

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()


def _chunk_text(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + size
        if end < len(text):
            for sep in ["\n\n", "\n", ". ", " "]:
                boundary = text.rfind(sep, start + size // 2, end)
                if boundary != -1:
                    end = boundary + len(sep)
                    break
        chunks.append(text[start:end])
        start = end - overlap
    return chunks
