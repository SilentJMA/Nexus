"""Background sync scheduler using asyncio tasks."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.connectors.github import GitHubConnector
from app.connectors.custom import CustomConnector
from app.connectors.google_drive import GoogleDriveConnector
from app.connectors.jira import JiraConnector
from app.connectors.linear import LinearConnector
from app.connectors.slack import SlackConnector
from app.connectors.wiki import WikiConnector
from app.models.schema import (
    CodeEmbedding,
    CustomEmbedding,
    DataSource,
    ProjectSource,
    SlackEmbedding,
    SourceType,
    SyncStatus,
    WikiEmbedding,
)
from app.providers.registry import ProviderRegistry
from app.config import GraphConfig, SyncConfig
from app.repositories.errors import SourceNotFoundError, SyncInProgressError
from app.sync.reconcile import ABORTED, DONE, ReconcileResult, reconcile
from app.graph import ChunkInput, GraphExtractor, persist_extraction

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

# For source_type=custom, `config.provider` selects among several document
# ingestors: default "url" -> CustomConnector, plus Google Drive / Jira / Linear.
_CUSTOM_PROVIDER_MAP: dict[str, type] = {
    "url": CustomConnector,
    "google_drive": GoogleDriveConnector,
    "jira": JiraConnector,
    "linear": LinearConnector,
}


def _resolve_connector_cls(source_type: str, config: dict[str, Any]) -> type | None:
    """Pick the connector class for a source, factoring in the config provider."""
    if source_type == "custom":
        provider = str(config.get("provider") or "url").lower()
        return _CUSTOM_PROVIDER_MAP.get(provider, CustomConnector)
    return CONNECTOR_MAP.get(source_type)

POLL_INTERVAL = 60
DEFAULT_STALE_SYNC_TIMEOUT = timedelta(hours=2)


class SyncScheduler:
    """Polls data_sources on a fixed interval and runs due syncs."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: ProviderRegistry,
        stale_sync_timeout: timedelta = DEFAULT_STALE_SYNC_TIMEOUT,
        graph_config: GraphConfig | None = None,
        max_concurrent_scheduled: int = 3,
        max_concurrent_manual: int = 2,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._stale_sync_timeout = stale_sync_timeout
        self._graph_config = graph_config or GraphConfig()
        # settings.governance; set by the app (and again on settings reload).
        self.governance: Any = None
        # settings.sync; set the same way. Defaults apply until it is.
        self.sync_config: Any = None
        # settings.ingestion (table descriptions); set the same way.
        self.ingestion: Any = None
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._active: set[UUID] = set()
        # Two independent semaphores so a burst of scheduled 15-min polls
        # can't starve a user's manual "Sync now" click. Total in-flight
        # bounded by (scheduled + manual) sessions — well under the DB pool.
        self._scheduled_sem = asyncio.Semaphore(max(1, max_concurrent_scheduled))
        self._manual_sem = asyncio.Semaphore(max(1, max_concurrent_manual))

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
        # Nothing can still be running after a restart: any `running` row is an orphan.
        try:
            await self._reset_orphaned_syncs()
        except Exception:
            logger.exception("Failed to reset orphaned syncs on startup")

        while self._running:
            try:
                await self._reap_stale_syncs()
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
            asyncio.create_task(
                self._sync_source(source.id, source.type.value, trigger="scheduled")
            )

    # ------------------------------------------------------------------
    # Watchdog
    # ------------------------------------------------------------------

    async def _reset_orphaned_syncs(self) -> None:
        """On startup, mark every `running` source as errored — its task died with the old process."""
        async with self._session_factory() as db:
            result = await db.execute(
                update(DataSource)
                .where(DataSource.sync_status == SyncStatus.running)
                .values(
                    sync_status=SyncStatus.error,
                    sync_started_at=None,
                    last_error="Sync was interrupted by a backend restart. Run sync again.",
                )
            )
            await db.commit()
            if result.rowcount:
                logger.warning("Reset %d orphaned sync(s) left in 'running' state", result.rowcount)

    async def _reap_stale_syncs(self) -> None:
        """Reset syncs that have been `running` longer than the timeout and are not tracked in-process."""
        cutoff = datetime.now(timezone.utc) - self._stale_sync_timeout
        async with self._session_factory() as db:
            result = await db.execute(
                select(DataSource.id, DataSource.name, DataSource.sync_started_at).where(
                    DataSource.sync_status == SyncStatus.running,
                )
            )
            stale: list[tuple[UUID, str]] = []
            for sid, name, started in result.all():
                if sid in self._active and started is not None and started >= cutoff:
                    continue
                if started is None or started < cutoff:
                    stale.append((sid, name))
            for sid, name in stale:
                mins = int(self._stale_sync_timeout.total_seconds() // 60)
                await db.execute(
                    update(DataSource)
                    .where(DataSource.id == sid, DataSource.sync_status == SyncStatus.running)
                    .values(
                        sync_status=SyncStatus.error,
                        sync_started_at=None,
                        last_error=f"Sync exceeded the {mins} min timeout and was reset by the watchdog.",
                    )
                )
                self._active.discard(sid)
                logger.warning("Watchdog reset stale sync for source %s (%s)", name, sid)
            if stale:
                await db.commit()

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

    async def _sync_source(
        self,
        source_id: UUID,
        source_type: str,
        *,
        trigger: str = "scheduled",
    ) -> None:
        if source_id in self._active:
            logger.info("Sync already in progress for source %s", source_id)
            return

        # Pick the semaphore matching the trigger. Scheduled polls and manual
        # user clicks each get their own concurrency budget so neither can
        # starve the other. Released in the finally at the end of this method.
        sem = self._manual_sem if trigger == "manual" else self._scheduled_sem
        await sem.acquire()

        self._active.add(source_id)

        try:
            from app.observability import active_syncs
            active_syncs.labels(source_type=source_type).inc()
        except Exception:
            logger.debug("active_syncs bump failed", exc_info=True)

        async with self._session_factory() as db:
            try:
                await self._mark_status(db, source_id, SyncStatus.running)

                source = await db.get(DataSource, source_id)
                if source is None:
                    return

                # Not approved yet: nothing is fetched, and the source says why.
                from app.governance import AWAITING_APPROVAL, awaiting_approval
                if self.governance is not None and awaiting_approval(source, self.governance):
                    await self._mark_status(db, source_id, SyncStatus.idle)
                    await db.execute(
                        update(DataSource).where(DataSource.id == source_id).values(last_error=AWAITING_APPROVAL)
                    )
                    await db.commit()
                    return

                from app.secrets import decrypt_config

                decrypted_config = decrypt_config(source.config or {}, source_type)
                connector_cls = _resolve_connector_cls(source_type, decrypted_config)
                if connector_cls is None:
                    logger.warning("No connector for source type: %s", source_type)
                    await self._mark_status(
                        db, source_id, SyncStatus.error, f"No connector for source type: {source_type}"
                    )
                    return

                from app.providers.registry import capability_problem

                # Scheduled polls would otherwise fail (with a traceback) every
                # cycle until providers are configured; record why instead.
                needed = ["embed"] + (["distill"] if source_type == "slack" else [])
                problems = [
                    p for c in needed
                    if (p := capability_problem(c, getattr(self._registry._config, c)))
                ]
                if problems:
                    await self._mark_status(
                        db, source_id, SyncStatus.error,
                        "LLM providers are not set up: " + " ".join(problems)
                        + " Configure them in Settings → LLM Providers.",
                    )
                    return

                if source_type == "slack":
                    distill = self._registry.get_distill_provider()
                    connector = connector_cls(source_id=source_id, distill_provider=distill)
                else:
                    connector = connector_cls(source_id=source_id)
                await connector.configure(decrypted_config)
                fetches_everything = bool(getattr(connector, "fetches_everything", False))

                embed_provider = self._registry.get_embed_provider()
                from app.ingest.enrich import TableDescriber

                describer = TableDescriber.from_settings(self.ingestion, self._registry)
                embedding_cls = EMBEDDING_TABLE_MAP.get(source_type)
                if embedding_cls is None:
                    return

                seen_refs: set[str] = set()
                changed_chunks: list[ChunkInput] = []
                inserted = 0
                updated = 0
                skipped = 0
                stale_count = 0

                async for raw_doc in connector.fetch(source.watermark):
                    rows = await connector.transform(raw_doc)
                    if rows:
                        # A document that got shorter leaves chunks behind:
                        # drop the ones this version no longer produces.
                        base = raw_doc.source_ref
                        leftover = await db.execute(
                            delete(embedding_cls)
                            .where(
                                embedding_cls.source_id == source_id,
                                or_(
                                    embedding_cls.source_ref == base,
                                    embedding_cls.source_ref == f"{base}#summary",
                                    embedding_cls.source_ref.startswith(f"{base}#chunk-", autoescape=True),
                                ),
                                embedding_cls.source_ref.notin_({row.source_ref for row in rows}),
                            )
                            .returning(embedding_cls.id)
                        )
                        stale_count += len(leftover.all())
                    for row in rows:
                        content_hash = hashlib.sha256(row.content.encode()).hexdigest()
                        seen_refs.add(row.source_ref)

                        existing = (
                            await db.execute(
                                select(embedding_cls)
                                .where(
                                    embedding_cls.source_id == source_id,
                                    embedding_cls.source_ref == row.source_ref,
                                )
                            )
                        ).scalar_one_or_none()

                        # The hash is of the text as fetched, so an unchanged
                        # chunk is skipped before any description is written.
                        if existing is not None and existing.content_hash == content_hash:
                            skipped += 1
                            continue
                        content = await describer.enrich(row.content) if describer else row.content
                        if existing is not None:
                            embeddings = await embed_provider.embed([content])
                            existing.content = content
                            existing.content_hash = content_hash
                            existing.raw_summary = row.raw_summary
                            existing.embedding = embeddings[0]
                            existing.metadata_ = row.metadata
                            updated += 1
                            changed_chunks.append(
                                ChunkInput(source_ref=row.source_ref, content=row.content)
                            )
                        else:
                            embeddings = await embed_provider.embed([content])
                            record = embedding_cls(
                                source_id=row.source_id,
                                source_ref=row.source_ref,
                                content_hash=content_hash,
                                content=content,
                                raw_summary=row.raw_summary,
                                embedding=embeddings[0],
                                metadata_=row.metadata,
                            )
                            db.add(record)
                            inserted += 1
                            changed_chunks.append(
                                ChunkInput(source_ref=row.source_ref, content=row.content)
                            )

                # Only a connector that returns everything on every fetch may
                # treat "not seen this time" as "gone". The others return what
                # changed since the watermark; what they did not return is
                # unchanged, and removing deleted documents is reconcile's job.
                # ...and only after a sync that read every URL. A page that
                # timed out or answered 5xx this time is not gone.
                report = getattr(connector, "report", None)
                complete = not getattr(connector, "incomplete", False)
                if seen_refs and fetches_everything and complete:
                    stale = await db.execute(
                        delete(embedding_cls)
                        .where(
                            embedding_cls.source_id == source_id,
                            embedding_cls.source_ref.notin_(seen_refs),
                        )
                        .returning(embedding_cls.id)
                    )
                    stale_count += len(stale.all())

                graph_entities, graph_relations = await self._run_graph_extraction(
                    db, source_id, changed_chunks, embed_provider
                )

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
                partial = report.summary() if report is not None and not complete else ""
                if partial:
                    # What was read is saved; the source shows which URLs failed.
                    await self._mark_status(db, source_id, SyncStatus.error, partial)
                else:
                    await self._mark_status(db, source_id, SyncStatus.idle)
                logger.info(
                    "Synced source %s: %d inserted, %d updated, %d unchanged, "
                    "%d stale removed, %d entities, %d relations",
                    source_id, inserted, updated, skipped, stale_count,
                    graph_entities, graph_relations,
                )

                # The corpus behind every project linked to this source just changed:
                # invalidate cached answers for those projects (wayfinder ticket 007).
                try:
                    from app import cache as answer_cache

                    pid_rows = await db.execute(
                        select(ProjectSource.project_id).where(ProjectSource.source_id == source_id)
                    )
                    await answer_cache.bump_project_generation([str(p) for p in pid_rows.scalars().all()])
                except Exception:
                    logger.debug("answer-cache invalidation failed for %s", source_id, exc_info=True)

                # Every Nth successful sync, remove what was deleted at the
                # source. Still inside this sync's slot, so the two never overlap.
                try:
                    await self._reconcile_if_due(db, source_id, source.name, connector, embedding_cls)
                except Exception:
                    logger.exception("Reconcile after sync failed for source %s", source_id)
                    await db.rollback()

                await connector.close()

            except Exception as exc:
                logger.exception("Sync failed for source %s", source_id)
                await db.rollback()
                await self._mark_status(db, source_id, SyncStatus.error, str(exc))
                try:
                    from app.observability import sync_errors
                    sync_errors.labels(source_type=source_type).inc()
                except Exception:
                    logger.debug("sync_errors bump failed", exc_info=True)
            finally:
                self._active.discard(source_id)
                from app import usage as _usage
                _usage.flush_background(self._session_factory)
                try:
                    from app.observability import active_syncs
                    active_syncs.labels(source_type=source_type).dec()
                except Exception:
                    logger.debug("active_syncs dec failed", exc_info=True)
                sem.release()

    # ------------------------------------------------------------------
    # Deletion propagation
    # ------------------------------------------------------------------

    def _sync_settings(self) -> Any:
        return self.sync_config if self.sync_config is not None else SyncConfig()

    async def _reconcile_if_due(
        self, db: AsyncSession, source_id: UUID, name: str, connector: Any, embedding_cls: type,
    ) -> None:
        every = int(getattr(self._sync_settings(), "reconcile_every_n_syncs", 0) or 0)
        if every <= 0:
            return
        done = (
            await db.execute(select(DataSource.syncs_since_reconcile).where(DataSource.id == source_id))
        ).scalar_one_or_none() or 0
        if done + 1 < every:
            await db.execute(
                update(DataSource).where(DataSource.id == source_id).values(syncs_since_reconcile=done + 1)
            )
            await db.commit()
            return
        await self._reconcile_with(db, source_id, name, connector, embedding_cls, trigger="scheduled")

    async def _reconcile_with(
        self,
        db: AsyncSession,
        source_id: UUID,
        name: str,
        connector: Any,
        embedding_cls: type,
        *,
        force: bool = False,
        trigger: str = "scheduled",
        actor_id: UUID | None = None,
    ) -> ReconcileResult:
        """Reconcile, record the outcome on the source and in the audit trail, commit."""
        result = await reconcile(
            db, source_id=source_id, connector=connector, embedding_cls=embedding_cls,
            sync_config=self._sync_settings(), force=force,
        )
        values: dict[str, Any] = {"syncs_since_reconcile": 0}
        if result.status == DONE:
            values.update(
                last_reconcile_at=datetime.now(timezone.utc),
                last_reconcile_deleted=result.deleted_documents,
                reconcile_warning=None,
            )
        elif result.status == ABORTED:
            values["reconcile_warning"] = result.reason
            logger.warning("Reconcile of source %s removed nothing: %s", source_id, result.reason)
        await db.execute(update(DataSource).where(DataSource.id == source_id).values(**values))

        if result.status in (DONE, ABORTED):
            from app.repositories.audit import AuditRepository

            await AuditRepository(db).record(
                actor_id, "source_reconciled", f"sources/{source_id}",
                {"name": name, "trigger": trigger, "forced": force, **result.as_dict()},
            )
        await db.commit()

        if result.deleted_rows:
            logger.info(
                "Reconciled source %s: %d document(s) no longer at the source removed (%d rows)",
                source_id, result.deleted_documents, result.deleted_rows,
            )
            try:
                from app import cache as answer_cache

                pid_rows = await db.execute(
                    select(ProjectSource.project_id).where(ProjectSource.source_id == source_id)
                )
                await answer_cache.bump_project_generation([str(p) for p in pid_rows.scalars().all()])
            except Exception:
                logger.debug("answer-cache invalidation failed for %s", source_id, exc_info=True)
        return result

    async def reconcile_source(
        self,
        source_id: UUID,
        *,
        force: bool = False,
        trigger: str = "manual",
        actor_id: UUID | None = None,
    ) -> ReconcileResult:
        """Remove what no longer exists at the source, now.

        Takes the same slot a sync would: raises ``SyncInProgressError`` when a
        sync (or another reconcile) of this source is running, and a sync
        started meanwhile is refused the same way.
        """
        if source_id in self._active:
            raise SyncInProgressError()
        sem = self._manual_sem if trigger == "manual" else self._scheduled_sem
        await sem.acquire()
        if source_id in self._active:
            sem.release()
            raise SyncInProgressError()
        self._active.add(source_id)

        connector: Any = None
        claimed = False
        try:
            async with self._session_factory() as db:
                source = await db.get(DataSource, source_id)
                if source is None:
                    raise SourceNotFoundError()
                # Read before the commit below expires the row.
                previous = source.sync_status
                source_type = source.type.value
                name = source.name
                stored_config = dict(source.config or {})
                # Claim the source in the database too, so another worker's
                # sync or reconcile sees it as busy.
                claim = await db.execute(
                    update(DataSource)
                    .where(DataSource.id == source_id, DataSource.sync_status != SyncStatus.running)
                    .values(sync_status=SyncStatus.running, sync_started_at=datetime.now(timezone.utc))
                    .returning(DataSource.id)
                )
                await db.commit()
                if claim.first() is None:
                    raise SyncInProgressError()
                claimed = True
                try:
                    embedding_cls = EMBEDDING_TABLE_MAP.get(source_type)
                    from app.secrets import decrypt_config

                    config = decrypt_config(stored_config, source_type)
                    connector_cls = _resolve_connector_cls(source_type, config)
                    if connector_cls is None or embedding_cls is None:
                        return ReconcileResult("unsupported", "This kind of source cannot list its documents.")
                    connector = connector_cls(source_id=source_id)
                    await connector.configure(config)
                    return await self._reconcile_with(
                        db, source_id, name, connector, embedding_cls,
                        force=force, trigger=trigger, actor_id=actor_id,
                    )
                finally:
                    await db.rollback()
                    if claimed:
                        # Hand the source back as it was (idle, or still showing its last error).
                        await db.execute(
                            update(DataSource)
                            .where(DataSource.id == source_id)
                            .values(sync_status=previous, sync_started_at=None)
                        )
                        await db.commit()
        finally:
            if connector is not None:
                try:
                    await connector.close()
                except Exception:
                    logger.debug("connector close failed", exc_info=True)
            self._active.discard(source_id)
            sem.release()

    async def _run_graph_extraction(
        self,
        db: AsyncSession,
        source_id: UUID,
        changed_chunks: list[ChunkInput],
        embed_provider: Any,
    ) -> tuple[int, int]:
        """Extract entities/relations from changed chunks and persist them.

        No-op unless ``graph.enabled`` is set. Failures are swallowed with a log
        line — a broken extraction must never fail an otherwise-successful sync.
        """
        cfg = self._graph_config
        if not cfg.enabled or not changed_chunks:
            return (0, 0)

        eligible = [c for c in changed_chunks if len(c.content) >= cfg.min_chunk_chars]
        if not eligible:
            return (0, 0)
        eligible = eligible[: cfg.max_chunks_per_sync]

        try:
            distill = self._registry.get_distill_provider()
        except Exception:
            logger.warning("Graph extraction skipped: no distill provider available")
            return (0, 0)

        extractor = GraphExtractor(distill, batch_size=cfg.extraction_batch_size)
        try:
            result = await extractor.extract(eligible)
        except Exception:
            logger.exception("Graph extraction failed for source %s", source_id)
            return (0, 0)

        try:
            return await persist_extraction(
                db, source_id=source_id, result=result, embed_provider=embed_provider,
            )
        except Exception:
            logger.exception("Graph persistence failed for source %s", source_id)
            return (0, 0)

    async def _mark_status(
        self,
        db: AsyncSession,
        source_id: UUID,
        status: SyncStatus,
        error: str | None = None,
    ) -> None:
        values: dict[str, Any] = {"sync_status": status}
        if status == SyncStatus.running:
            values["sync_started_at"] = datetime.now(timezone.utc)
        else:
            values["sync_started_at"] = None
        if error is not None:
            values["last_error"] = error
        elif status in (SyncStatus.idle, SyncStatus.running):
            values["last_error"] = None
        await db.execute(
            update(DataSource).where(DataSource.id == source_id).values(**values)
        )
        await db.commit()
