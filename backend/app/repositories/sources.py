"""Sources repository.

A deep module over the ``data_sources`` aggregate. It hides the document-count
fan-out across the four per-type embedding tables, the project-association
lookup, and the delete cascade behind a small interface, so the /sources
handlers stop repeating those queries and constructing ``SourceResponse`` by
hand.

Like the users repository, methods ``flush`` but never ``commit`` -- the caller
owns the unit of work -- and audit logging stays in the API adapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    CodeEmbedding,
    CustomEmbedding,
    DataSource,
    ProjectSource,
    SlackEmbedding,
    SourceType,
    WikiEmbedding,
)
from app.secrets import encrypt_config, merge_config_for_update, reuses_secret_at_new_endpoint
from app.repositories.errors import CredentialReentryRequiredError, SourceNotFoundError

# The four per-type embedding tables share an identical schema; a source's
# documents may live in any of them.
_EMBEDDING_TABLES = [SlackEmbedding, CodeEmbedding, WikiEmbedding, CustomEmbedding]


@dataclass(frozen=True)
class SourceWithDetails:
    """A source plus the derived fields the sources table shows."""

    source: DataSource
    document_count: int
    project_ids: list[str] = field(default_factory=list)


class SourcesRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- derived counts ----------------------------------------------------

    async def document_count(self, source_id: UUID) -> int:
        """Documents for one source, summed across every embedding table."""
        total = 0
        for tbl in _EMBEDDING_TABLES:
            result = await self._db.execute(
                select(func.count(tbl.id)).where(tbl.source_id == source_id)
            )
            total += result.scalar() or 0
        return total

    async def total_documents(self) -> int:
        """Every document across every source and embedding table."""
        total = 0
        for tbl in _EMBEDDING_TABLES:
            result = await self._db.execute(select(func.count(tbl.id)))
            total += result.scalar() or 0
        return total

    async def project_ids(self, source_id: UUID) -> list[str]:
        result = await self._db.execute(
            select(ProjectSource.project_id).where(
                ProjectSource.source_id == source_id
            )
        )
        return [str(r) for r in result.scalars().all()]

    # --- reads -------------------------------------------------------------

    async def list_all(self) -> list[DataSource]:
        result = await self._db.execute(select(DataSource))
        return list(result.scalars().all())

    async def get(self, source_id: UUID) -> DataSource | None:
        result = await self._db.execute(
            select(DataSource).where(DataSource.id == source_id)
        )
        return result.scalar_one_or_none()

    async def _details_for(self, source: DataSource) -> SourceWithDetails:
        return SourceWithDetails(
            source=source,
            document_count=await self.document_count(source.id),
            project_ids=await self.project_ids(source.id),
        )

    async def list_with_details(self, only_ids: set[UUID] | None = None) -> list[SourceWithDetails]:
        """Every source, or only those in ``only_ids`` (an empty set lists none)."""
        sources = await self.list_all()
        if only_ids is not None:
            sources = [s for s in sources if s.id in only_ids]
        return [await self._details_for(s) for s in sources]

    async def list_for_project(self, project_id: UUID) -> list[SourceWithDetails]:
        result = await self._db.execute(
            select(DataSource)
            .join(ProjectSource, ProjectSource.source_id == DataSource.id)
            .where(ProjectSource.project_id == project_id)
        )
        return [await self._details_for(s) for s in result.scalars().all()]

    async def get_with_details(self, source_id: UUID) -> SourceWithDetails:
        source = await self.get(source_id)
        if source is None:
            raise SourceNotFoundError()
        return await self._details_for(source)

    # --- mutations ---------------------------------------------------------

    async def create(
        self,
        *,
        name: str,
        type: SourceType,
        config: dict | None = None,
        sync_schedule: str | None = None,
        classification: str = "internal",
        steward_email: str | None = None,
        purpose: str | None = None,
        approved_by: UUID | None = None,
        approved: bool = True,
    ) -> DataSource:
        """Create a source. ``approved=False`` leaves it waiting for an administrator."""
        # Encrypt any secret fields before flushing. Unknown source types /
        # non-secret keys pass through untouched.
        sealed_config = encrypt_config(config or {}, type.value)
        source = DataSource(
            name=name, type=type, config=sealed_config, sync_schedule=sync_schedule,
            classification=classification,
            steward_email=(steward_email or "").strip().lower() or None,
            purpose=(purpose or "").strip()[:500] or None,
            approved_at=datetime.now(timezone.utc) if approved else None,
            approved_by=approved_by if approved else None,
        )
        self._db.add(source)
        await self._db.flush()
        await self._db.refresh(source)
        return source

    async def update(
        self,
        source_id: UUID,
        *,
        name: str | None = None,
        config: dict | None = None,
        sync_schedule: str | None = None,
        classification: str | None = None,
        steward_email: str | None = None,
        purpose: str | None = None,
        reapprove_on_change: bool = False,
    ) -> DataSource:
        """Update a source.

        With ``reapprove_on_change`` (approval is required), changing what is
        indexed or how sensitive it is — the config or the classification —
        clears the approval. Renaming, rescheduling or naming a steward does not.
        """
        source = await self.get(source_id)
        if source is None:
            raise SourceNotFoundError()
        if reapprove_on_change and (
            config is not None or (classification is not None and classification != source.classification)
        ):
            source.approved_at = None
            source.approved_by = None
        if classification is not None:
            source.classification = classification
        if steward_email is not None:
            source.steward_email = steward_email.strip().lower() or None
        if purpose is not None:
            source.purpose = purpose.strip()[:500] or None
        if name is not None:
            source.name = name
        if config is not None:
            # An incoming config from the API may carry redaction sentinels
            # ("***") for secrets the operator hasn't changed. Merge those
            # against the stored (already encrypted) config so we don't
            # overwrite a live secret with the sentinel string.
            if reuses_secret_at_new_endpoint(config, source.config or {}, source.type.value):
                raise CredentialReentryRequiredError()
            merged = merge_config_for_update(config, source.config or {}, source.type.value)
            source.config = encrypt_config(merged, source.type.value)
        if sync_schedule is not None:
            source.sync_schedule = sync_schedule
        await self._db.flush()
        await self._db.refresh(source)
        return source

    async def approve(self, source_id: UUID, *, approved_by: UUID) -> DataSource:
        source = await self.get(source_id)
        if source is None:
            raise SourceNotFoundError()
        source.approved_at = datetime.now(timezone.utc)
        source.approved_by = approved_by
        # The "awaiting approval" note is no longer true.
        from app.governance import AWAITING_APPROVAL
        if source.last_error == AWAITING_APPROVAL:
            source.last_error = None
        await self._db.flush()
        await self._db.refresh(source)
        return source

    async def delete(self, source_id: UUID) -> DataSource:
        """Delete a source and the rows that reference it (associations + docs)."""
        source = await self.get(source_id)
        if source is None:
            raise SourceNotFoundError()
        await self._db.execute(
            delete(ProjectSource).where(ProjectSource.source_id == source_id)
        )
        for tbl in _EMBEDDING_TABLES:
            await self._db.execute(delete(tbl).where(tbl.source_id == source_id))
        await self._db.delete(source)
        await self._db.flush()
        return source
