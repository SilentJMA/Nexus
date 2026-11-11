"""Projects repository.

A deep module over the ``projects`` aggregate. It hides the member/source count
lookups, the creator-becomes-member rule on creation, the delete cascade, and
the project<->source association writes behind one interface. The cache-generation
bump that some association writes trigger stays in the API adapter (it is an
external side effect, not persistence).

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import Project, ProjectMember, ProjectMemberRole, ProjectSource, User, UserRole
from app.repositories.errors import ProjectAccessDeniedError, ProjectNotFoundError


@dataclass(frozen=True)
class ProjectWithCounts:
    project: Project
    member_count: int
    source_count: int


class ProjectsRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # --- counts ------------------------------------------------------------

    async def member_count(self, project_id: UUID) -> int:
        result = await self._db.execute(
            select(func.count(ProjectMember.user_id)).where(
                ProjectMember.project_id == project_id
            )
        )
        return int(result.scalar() or 0)

    async def source_count(self, project_id: UUID) -> int:
        result = await self._db.execute(
            select(func.count(ProjectSource.source_id)).where(
                ProjectSource.project_id == project_id
            )
        )
        return int(result.scalar() or 0)

    async def _with_counts(self, project: Project) -> ProjectWithCounts:
        return ProjectWithCounts(
            project=project,
            member_count=await self.member_count(project.id),
            source_count=await self.source_count(project.id),
        )

    # --- reads -------------------------------------------------------------

    async def get(self, project_id: UUID) -> Project | None:
        result = await self._db.execute(
            select(Project).where(Project.id == project_id)
        )
        return result.scalar_one_or_none()

    async def list_with_counts(self) -> list[ProjectWithCounts]:
        result = await self._db.execute(select(Project))
        return [await self._with_counts(p) for p in result.scalars().all()]

    async def get_with_counts(self, project_id: UUID) -> ProjectWithCounts:
        project = await self.get(project_id)
        if project is None:
            raise ProjectNotFoundError()
        return await self._with_counts(project)

    async def readable_project_ids(self, user: User) -> set[UUID] | None:
        """Projects ``user`` may read; ``None`` means every project (instance admins).

        Anyone else — viewers included — reads the projects they have a
        membership row in, whatever its role.
        """
        if user.role == UserRole.admin:
            return None
        rows = await self._db.scalars(
            select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        )
        return set(rows)

    async def editable_project_ids(self, user: User) -> set[UUID] | None:
        """Projects ``user`` may change; ``None`` means every project (instance admins)."""
        if user.role == UserRole.admin:
            return None
        if user.role == UserRole.viewer:
            return set()
        rows = await self._db.scalars(
            select(ProjectMember.project_id).where(
                ProjectMember.user_id == user.id,
                ProjectMember.role.in_((ProjectMemberRole.admin, ProjectMemberRole.member)),
            )
        )
        return set(rows)

    async def ensure_editable_by(self, project_id: UUID, user: User) -> None:
        """Raise unless ``user`` may change this project.

        Instance admins may change any project; anyone else needs an admin or
        member row in ``project_members`` (creators are enrolled on create).
        """
        if await self.get(project_id) is None:
            raise ProjectNotFoundError()
        if user.role == UserRole.admin:
            return
        role = await self._db.scalar(
            select(ProjectMember.role).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
            )
        )
        if role not in (ProjectMemberRole.admin, ProjectMemberRole.member):
            raise ProjectAccessDeniedError()

    # --- mutations ---------------------------------------------------------

    async def create(self, *, name: str, description: str, created_by: UUID) -> Project:
        """Create a project and enroll its creator as a member."""
        project = Project(name=name, description=description, created_by=created_by)
        self._db.add(project)
        await self._db.flush()
        self._db.add(ProjectMember(user_id=created_by, project_id=project.id))
        await self._db.flush()
        await self._db.refresh(project)
        return project

    async def update(
        self, project_id: UUID, *, name: str | None = None, description: str | None = None
    ) -> Project:
        project = await self.get(project_id)
        if project is None:
            raise ProjectNotFoundError()
        if name is not None:
            project.name = name
        if description is not None:
            project.description = description
        await self._db.flush()
        await self._db.refresh(project)
        return project

    async def delete(self, project_id: UUID) -> Project:
        project = await self.get(project_id)
        if project is None:
            raise ProjectNotFoundError()
        await self._db.execute(
            delete(ProjectMember).where(ProjectMember.project_id == project_id)
        )
        await self._db.execute(
            delete(ProjectSource).where(ProjectSource.project_id == project_id)
        )
        await self._db.delete(project)
        await self._db.flush()
        return project

    # --- source associations ----------------------------------------------

    async def set_sources(self, project_id: UUID, source_ids: list[str]) -> int:
        """Replace the project's source links. Returns the new link count."""
        if await self.get(project_id) is None:
            raise ProjectNotFoundError()
        await self._db.execute(
            delete(ProjectSource).where(ProjectSource.project_id == project_id)
        )
        for sid in source_ids:
            self._db.add(ProjectSource(project_id=project_id, source_id=UUID(sid)))
        await self._db.flush()
        return len(source_ids)

    async def add_source(self, project_id: UUID, source_id: UUID) -> bool:
        """Link a source to a project. Returns True if newly linked."""
        existing = await self._db.execute(
            select(ProjectSource).where(
                ProjectSource.project_id == project_id,
                ProjectSource.source_id == source_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return False
        self._db.add(ProjectSource(project_id=project_id, source_id=source_id))
        await self._db.flush()
        return True

    async def remove_source(self, project_id: UUID, source_id: UUID) -> None:
        await self._db.execute(
            delete(ProjectSource).where(
                ProjectSource.project_id == project_id,
                ProjectSource.source_id == source_id,
            )
        )
        await self._db.flush()
