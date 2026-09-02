"""Background sync scheduler using asyncio tasks."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.connectors.github import GitHubConnector
from app.connectors.custom import CustomConnector
from app.connectors.slack import SlackConnector
from app.connectors.wiki import WikiConnector
from app.models.schema import (
    CodeEmbedding,
    CustomEmbedding,
    DataSource,
    SlackEmbedding,
    SourceType,
    SyncStatus,
    WikiEmbedding,
)
from app.providers.registry import ProviderRegistry

logger = logging.getLogger(__name__)

SCHEDULE_INTERVALS: dict[str, timedelta] = {
    "Every 15 min": timedelta(minutes=15),
    "Every 30 min": timedelta(minutes=30),
    "Every 1 hour": timedelta(hours=1),
    "Every 6 hours": timedelta(hours=6),
    "Every 24 hours": timedelta(hours=24),
}

EMBEDDING_TABLE_MAP: dict[str, type] = {
    "code": CodeEmbedding,
    "custom": CustomEmbedding,
    "slack": SlackEmbedding,
    "wiki": WikiEmbedding,
}

CONNECTOR_MAP: dict[str, type] = {
    "code": GitHubConnector,
    "custom": CustomConnector,
    "slack": SlackConnector,
    "wiki": WikiConnector,
}

POLL_INTERVAL = 60


class SyncScheduler:
    """Polls data_sources on a fixed interval and runs due syncs."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: ProviderRegistry,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def start(self) -> None:
        if self._task is not None:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("Sync scheduler started")

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Sync scheduler stopped")

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._poll()
            except Exception:
                logger.exception("Scheduler poll error")
            await asyncio.sleep(POLL_INTERVAL)

    async def _poll(self) -> None:
        async with self._session_factory() as db:
            result = await db.execute(
                select(DataSource).where(
                    DataSource.sync_schedule.isnot(None),
                    DataSource.sync_status != SyncStatus.running,
                )
            )
            sources = result.scalars().all()

        now = datetime.now(timezone.utc)
        for source in sources:
            if not self._is_due(source, now):
                continue
            asyncio.create_task(self._sync_source(source.id, source.type.value))

    def _is_due(self, source: DataSource, now: datetime) -> bool:
        interval = SCHEDULE_INTERVALS.get(source.sync_schedule or "")
        if interval is None:
            return False
        if source.last_sync_at is None:
            return True
        last = source.last_sync_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (now - last) >= interval

    async def _sync_source(self, source_id: UUID, source_type: str) -> None:
        connector_cls = CONNECTOR_MAP.get(source_type)
        if connector_cls is None:
            logger.warning("No connector for source type: %s", source_type)
            return

        async with self._session_factory() as db:
            try:
                await self._mark_status(db, source_id, SyncStatus.running)

                source = await db.get(DataSource, source_id)
                if source is None:
                    return

                if source_type == "slack":
                    distill = self._registry.get_distill_provider()
                    connector = connector_cls(source_id=source_id, distill_provider=distill)
                else:
                    connector = connector_cls(source_id=source_id)
                await connector.configure(source.config or {})

                embed_provider = self._registry.get_embed_provider()
                embedding_cls = EMBEDDING_TABLE_MAP.get(source_type)
                if embedding_cls is None:
                    return

                doc_count = 0
                async for raw_doc in connector.fetch(source.watermark):
                    rows = await connector.transform(raw_doc)
                    for row in rows:
                        embeddings = await embed_provider.embed([row.content])
                        record = embedding_cls(
                            source_id=row.source_id,
                            source_ref=row.source_ref,
                            content=row.content,
                            raw_summary=row.raw_summary,
                            embedding=embeddings[0],
                            metadata_=row.metadata,
                        )
                        db.add(record)
                    doc_count += len(rows)

                await db.execute(
                    update(DataSource)
                    .where(DataSource.id == source_id)
                    .values(
                        watermark=connector.get_watermark(),
                        last_sync_at=datetime.now(timezone.utc),
                        last_error=None,
                    )
                )
                await db.commit()
                await self._mark_status(db, source_id, SyncStatus.idle)
                logger.info("Synced %d chunks for source %s", doc_count, source_id)

                await connector.close()

            except Exception as exc:
                logger.exception("Sync failed for source %s", source_id)
                await db.rollback()
                await self._mark_status(db, source_id, SyncStatus.error, str(exc))

    async def _mark_status(
        self,
        db: AsyncSession,
        source_id: UUID,
        status: SyncStatus,
        error: str | None = None,
    ) -> None:
        values: dict[str, Any] = {"sync_status": status}
        if error is not None:
            values["last_error"] = error
        elif status == SyncStatus.idle:
            values["last_error"] = None
        await db.execute(
            update(DataSource).where(DataSource.id == source_id).values(**values)
        )
        await db.commit()
