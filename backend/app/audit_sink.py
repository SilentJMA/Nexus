"""Ship audit entries and guardrail events somewhere else.

``audit.sink``: ``none`` (default), ``stdout``, ``file`` or ``webhook``. One
JSON object per event: ``ts``, ``seq``, ``action``, ``actor``, ``resource``,
``details``, ``entry_hash``.

Interface: ``configure(settings)`` at startup and on settings reload;
``emit(event)`` — never blocks and never raises; ``await close()``.

Events are queued in memory (bounded) and written by a background task. A
webhook receives batches with ``X-Nexus-Signature: sha256=<HMAC of the body
with audit.webhook_secret>``; failures are retried with backoff. When the
queue is full the oldest event is dropped and counted in
``nexus_audit_sink_dropped_total``. A slow or dead sink costs a request nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import sys
from collections import deque
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_BATCH = 100
_BACKOFF = (1, 2, 5, 15, 30)


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class AuditSink:
    def __init__(self, cfg: Any = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.kind = (getattr(cfg, "sink", "none") or "none").lower()
        self.file_path = getattr(cfg, "file_path", "") or "audit.jsonl"
        self.webhook_url = getattr(cfg, "webhook_url", "") or ""
        self.webhook_secret = getattr(cfg, "webhook_secret", "") or ""
        self.max_queue = max(1, int(getattr(cfg, "queue_size", 10_000) or 10_000))
        self._transport = transport
        self._queue: deque[dict[str, Any]] = deque()
        self._wake: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None
        self.dropped = 0

    @property
    def enabled(self) -> bool:
        return self.kind in ("stdout", "file", "webhook")

    def emit(self, event: dict[str, Any]) -> None:
        if not self.enabled:
            return
        try:
            if len(self._queue) >= self.max_queue:
                self._queue.popleft()
                self.dropped += 1
                try:
                    from app.observability import audit_sink_dropped
                    audit_sink_dropped.inc()
                except Exception:
                    pass
            self._queue.append(event)
            self._ensure_worker()
            if self._wake is not None:
                self._wake.set()
        except Exception:
            logger.debug("audit sink emit failed", exc_info=True)

    def _ensure_worker(self) -> None:
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return   # no loop (a script): events stay queued until flush()
        self._wake = asyncio.Event()
        self._task = loop.create_task(self._run())

    async def _run(self) -> None:
        attempt = 0
        while True:
            if not self._queue:
                assert self._wake is not None
                self._wake.clear()
                await self._wake.wait()
            batch = [self._queue[i] for i in range(min(_BATCH, len(self._queue)))]
            try:
                await self._write(batch)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                delay = _BACKOFF[min(attempt, len(_BACKOFF) - 1)]
                attempt += 1
                logger.warning("Audit sink (%s) failed: %s; retrying in %ss", self.kind, type(exc).__name__, delay)
                await asyncio.sleep(delay)
                continue
            attempt = 0
            # Drop what was written; the queue may have lost its head meanwhile.
            for sent in batch:
                if self._queue and self._queue[0] is sent:
                    self._queue.popleft()

    async def _write(self, batch: list[dict[str, Any]]) -> None:
        lines = [json.dumps(e, ensure_ascii=False, sort_keys=True, default=str) for e in batch]
        if self.kind == "stdout":
            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
        elif self.kind == "file":
            await asyncio.to_thread(self._append, lines)
        elif self.kind == "webhook":
            body = ("[" + ",".join(lines) + "]").encode()
            headers = {"Content-Type": "application/json"}
            if self.webhook_secret:
                headers["X-Nexus-Signature"] = sign(body, self.webhook_secret)
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                resp = await client.post(self.webhook_url, content=body, headers=headers)
                resp.raise_for_status()

    def _append(self, lines: list[str]) -> None:
        with open(self.file_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    async def flush(self, timeout: float = 5.0) -> None:
        """Wait until the queue is empty (tests, shutdown)."""
        self._ensure_worker()
        if self._wake is not None:
            self._wake.set()
        deadline = asyncio.get_running_loop().time() + timeout
        while self._queue and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)

    async def close(self) -> None:
        if self.enabled:
            await self.flush(timeout=3.0)
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None


_sink = AuditSink()
_actor_label = None   # set by configure(): turns a user id into what a sink may see


def configure(settings: Any, transport: httpx.AsyncBaseTransport | None = None) -> AuditSink:
    global _sink, _actor_label
    old = _sink
    _sink = AuditSink(getattr(settings, "audit", None), transport)
    from app.privacy import pseudonymizer
    p = pseudonymizer(settings)
    # A sink never receives an address: a pseudonym when those are on, else the id.
    _actor_label = (lambda uid: p.name(uid)) if p.enabled else (lambda uid: str(uid))
    if old._task is not None:
        old._task.cancel()
    return _sink


def current() -> AuditSink:
    return _sink


def actor(user_id: Any) -> str | None:
    if user_id is None:
        return None
    return _actor_label(user_id) if _actor_label else str(user_id)


def emit(event: dict[str, Any]) -> None:
    _sink.emit(event)


async def close() -> None:
    await _sink.close()
