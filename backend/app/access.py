"""Read access: which projects, and therefore which sources, a user may see.

One question, answered in one place. Routes ask ``read_scope(db, user,
settings)`` once and use the result to narrow a query or a listing.

Off (``access.scope_by_project: false``, the default for existing installs)
nothing is narrowed: every signed-in user reads everything. On, a user reads
the projects they are a member of; administrators read all projects; a source
is readable when it is linked to a readable project.

Interface:

- ``read_scope(db, user, settings) -> ReadScope``
- ``ReadScope.query_projects(db, requested) -> QueryScope`` — the projects a
  question searches. Raises ``ProjectAccessDeniedError`` for a project the user
  cannot read.
- ``ReadScope.can_read_project`` / ``ReadScope.source_filter`` for listings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import AuditLog, DataSource, Project, ProjectSource, User
from app.repositories.errors import ProjectAccessDeniedError
from app.repositories.projects import ProjectsRepository


@dataclass(frozen=True)
class QueryScope:
    """The projects one question searches.

    ``restricted`` False: scoping is off and an empty list means "everything".
    ``restricted`` True: exactly ``project_ids`` — and an empty list means
    nothing at all, never "no filter".
    """

    project_ids: list[str]
    restricted: bool


@dataclass(frozen=True)
class ReadScope:
    enforced: bool                          # is access.scope_by_project on?
    project_ids: frozenset[UUID] | None     # None = every project
    user_id: UUID | None = None             # who is asking (for unlinked sources)

    @property
    def everything(self) -> bool:
        """True when nothing is hidden from this user."""
        return not self.enforced or self.project_ids is None

    def can_read_project(self, project_id: UUID) -> bool:
        return self.everything or project_id in (self.project_ids or ())

    def ensure_project(self, project_id: UUID) -> None:
        if not self.can_read_project(project_id):
            raise ProjectAccessDeniedError("You do not have access to this project")

    async def query_projects(self, db: AsyncSession, requested: list[str]) -> QueryScope:
        if not self.enforced:
            return QueryScope(list(requested), restricted=False)
        try:
            wanted = [UUID(str(p)) for p in requested]
        except ValueError as exc:
            raise ProjectAccessDeniedError("Unknown project") from exc
        if self.project_ids is None:
            ids = wanted or list((await db.scalars(select(Project.id))).all())
        else:
            if any(p not in self.project_ids for p in wanted):
                raise ProjectAccessDeniedError(
                    "You do not have access to one of the selected projects. "
                    "Ask a project admin to add you, or remove it from the selection."
                )
            ids = wanted or list(self.project_ids)
        return QueryScope(sorted(str(p) for p in ids), restricted=True)

    async def readable_source_ids(self, db: AsyncSession) -> set[UUID] | None:
        """Sources linked to a readable project; ``None`` means every source."""
        if self.everything:
            return None
        if not self.project_ids:
            return set()
        rows = await db.scalars(
            select(ProjectSource.source_id).where(ProjectSource.project_id.in_(self.project_ids))
        )
        return set(rows)

    async def can_touch_source(self, db: AsyncSession, source_id: UUID) -> bool:
        """May this user act on the source by id?

        Yes when it is readable. A source linked to no project at all (the
        moment between creating it and attaching it) is open only to the person
        who created it, never to every writer.
        """
        if self.everything:
            return True
        linked = set(await db.scalars(
            select(ProjectSource.project_id).where(ProjectSource.source_id == source_id)
        ))
        if linked:
            return bool(linked & (self.project_ids or frozenset()))
        return await self._created_by_caller(db, source_id)

    async def _created_by_caller(self, db: AsyncSession, source_id: UUID) -> bool:
        if self.user_id is None:
            return False
        source = await db.get(DataSource, source_id)
        if source is None:
            return False
        if source.approved_by == self.user_id:
            return True
        created = await db.scalar(
            select(AuditLog.id).where(
                AuditLog.user_id == self.user_id,
                AuditLog.action == "create_source",
                AuditLog.resource == f"sources/{source_id}",
            ).limit(1)
        )
        return created is not None


async def read_scope(db: AsyncSession, user: User, settings: Any) -> ReadScope:
    # A request made with a project-scoped API key is limited to that project,
    # whether or not project scoping is switched on for people.
    key_project = getattr(user, "key_project_id", None)
    if not settings.access.scope_by_project:
        if key_project is not None:
            return ReadScope(enforced=True, project_ids=frozenset({key_project}), user_id=user.id)
        return ReadScope(enforced=False, project_ids=None)
    ids = await ProjectsRepository(db).readable_project_ids(user)
    if key_project is not None:
        allowed = {key_project} if ids is None else ({key_project} & set(ids))
        return ReadScope(enforced=True, project_ids=frozenset(allowed), user_id=user.id)
    return ReadScope(enforced=True, project_ids=None if ids is None else frozenset(ids), user_id=user.id)


class AccessConfigurationError(RuntimeError):
    """A non-interactive client (the MCP server) cannot act as a user."""


async def scope_for_api_key(db: AsyncSession, api_key: str, settings: Any) -> ReadScope:
    """The read scope of the user who owns ``api_key`` (same hashing as the API)."""
    from app.api.auth import _hash_key
    from app.models.schema import ApiKey

    user = (await db.execute(
        select(User).join(ApiKey, ApiKey.user_id == User.id).where(ApiKey.key_hash == _hash_key(api_key))
    )).scalar_one_or_none()
    if user is None:
        raise AccessConfigurationError("NEXUS_MCP_API_KEY does not match an API key in this installation.")
    return await read_scope(db, user, settings)
