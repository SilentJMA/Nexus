"""Unit tests for the Projects repository.

Exercise the member/source counts, the creator-becomes-member rule, the delete
cascade, and the source-association writes directly through
``ProjectsRepository``. No FastAPI, no HTTP. Each test runs in the
function-scoped ``db`` session and is rolled back on teardown.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    DataSource,
    ProjectMember,
    ProjectMemberRole,
    ProjectSource,
    SourceType,
    User,
    UserRole,
)
from app.repositories.errors import ProjectAccessDeniedError, ProjectNotFoundError
from app.repositories.projects import ProjectsRepository


async def _clean(db: AsyncSession) -> None:
    for tbl in ("project_members", "project_sources", "projects", "data_sources", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _user(db: AsyncSession, role: UserRole = UserRole.admin) -> User:
    u = User(email=f"{uuid.uuid4().hex}@ex.com", name="U", role=role)
    db.add(u)
    await db.flush()
    return u


async def _source(db: AsyncSession) -> DataSource:
    s = DataSource(name="S", type=SourceType.code, config={})
    db.add(s)
    await db.flush()
    return s


# --- create / read ---------------------------------------------------------


async def test_create_enrolls_creator_as_member(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)

    project = await repo.create(name="P", description="d", created_by=owner.id)
    assert await repo.member_count(project.id) == 1
    assert await repo.source_count(project.id) == 0

    membership = await db.execute(
        select(func.count(ProjectMember.user_id)).where(
            ProjectMember.project_id == project.id, ProjectMember.user_id == owner.id
        )
    )
    assert membership.scalar_one() == 1


async def test_list_with_counts(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)
    src = await _source(db)
    await repo.add_source(project.id, src.id)

    rows = await repo.list_with_counts()
    assert len(rows) == 1
    assert rows[0].member_count == 1
    assert rows[0].source_count == 1


async def test_get_with_counts_missing_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(ProjectNotFoundError):
        await ProjectsRepository(db).get_with_counts(uuid.uuid4())


# --- update / delete -------------------------------------------------------


async def test_update_fields(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="Old", description="old", created_by=owner.id)

    updated = await repo.update(project.id, name="New", description="new")
    assert updated.name == "New"
    assert updated.description == "new"


async def test_update_missing_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(ProjectNotFoundError):
        await ProjectsRepository(db).update(uuid.uuid4(), name="x")


async def test_delete_cascades_members_and_sources(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="Doomed", description="", created_by=owner.id)
    src = await _source(db)
    await repo.add_source(project.id, src.id)

    await repo.delete(project.id)
    assert await repo.get(project.id) is None
    remaining = await db.execute(
        select(func.count(ProjectSource.source_id)).where(ProjectSource.project_id == project.id)
    )
    assert remaining.scalar_one() == 0


async def test_delete_missing_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(ProjectNotFoundError):
        await ProjectsRepository(db).delete(uuid.uuid4())


# --- source associations ---------------------------------------------------


async def test_add_source_is_idempotent(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)
    src = await _source(db)

    assert await repo.add_source(project.id, src.id) is True
    assert await repo.add_source(project.id, src.id) is False  # already linked
    assert await repo.source_count(project.id) == 1


async def test_remove_source(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)
    src = await _source(db)
    await repo.add_source(project.id, src.id)

    await repo.remove_source(project.id, src.id)
    assert await repo.source_count(project.id) == 0


async def test_set_sources_replaces_links(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)
    s1, s2, s3 = await _source(db), await _source(db), await _source(db)
    await repo.add_source(project.id, s1.id)

    count = await repo.set_sources(project.id, [str(s2.id), str(s3.id)])
    assert count == 2
    assert await repo.source_count(project.id) == 2
    # s1 was replaced out
    still = await db.execute(
        select(func.count(ProjectSource.source_id)).where(
            ProjectSource.project_id == project.id, ProjectSource.source_id == s1.id
        )
    )
    assert still.scalar_one() == 0


async def test_set_sources_missing_project_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(ProjectNotFoundError):
        await ProjectsRepository(db).set_sources(uuid.uuid4(), [])


# --- edit permission -------------------------------------------------------


async def test_instance_admin_may_edit_any_project(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db, UserRole.member)
    admin = await _user(db)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)

    await repo.ensure_editable_by(project.id, admin)
    assert await repo.editable_project_ids(admin) is None


async def test_member_may_edit_only_projects_they_belong_to(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db, UserRole.member)
    outsider = await _user(db, UserRole.member)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)

    await repo.ensure_editable_by(project.id, owner)  # creator is enrolled
    with pytest.raises(ProjectAccessDeniedError):
        await repo.ensure_editable_by(project.id, outsider)
    assert await repo.editable_project_ids(owner) == {project.id}
    assert await repo.editable_project_ids(outsider) == set()


async def test_project_viewer_membership_does_not_grant_edit(db: AsyncSession) -> None:
    await _clean(db)
    owner = await _user(db, UserRole.member)
    reader = await _user(db, UserRole.member)
    repo = ProjectsRepository(db)
    project = await repo.create(name="P", description="", created_by=owner.id)
    db.add(ProjectMember(user_id=reader.id, project_id=project.id, role=ProjectMemberRole.viewer))
    await db.flush()

    with pytest.raises(ProjectAccessDeniedError):
        await repo.ensure_editable_by(project.id, reader)


async def test_edit_check_on_missing_project_is_not_found(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(ProjectNotFoundError):
        await ProjectsRepository(db).ensure_editable_by(uuid.uuid4(), await _user(db))
