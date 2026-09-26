"""Unit tests for the Sources repository.

Exercise the document-count fan-out, project associations, and delete cascade
directly through ``SourcesRepository`` -- no FastAPI, no HTTP. Each test runs in
the function-scoped ``db`` session and is rolled back on teardown.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    CodeEmbedding,
    Project,
    ProjectSource,
    SlackEmbedding,
    SourceType,
    User,
    UserRole,
)
from app.repositories.errors import SourceNotFoundError
from app.repositories.sources import SourcesRepository

# Sized from the model: the column dimension follows config (providers.embedding_dim).
_ZERO_VEC = [0.0] * SlackEmbedding.__table__.c.embedding.type.dim


async def _clean(db: AsyncSession) -> None:
    for tbl in ("slack_embeddings", "code_embeddings", "wiki_embeddings",
                "custom_embeddings", "project_sources", "projects",
                "data_sources", "users"):
        await db.execute(text(f"DELETE FROM {tbl}"))
    await db.flush()


async def _user(db: AsyncSession) -> User:
    u = User(email=f"{uuid.uuid4().hex}@ex.com", name="U", role=UserRole.admin)
    db.add(u)
    await db.flush()
    return u


async def _add_slack_doc(db: AsyncSession, source_id) -> None:
    # (source_id, source_ref) is unique per embedding table, so each doc gets its own ref.
    db.add(SlackEmbedding(source_id=source_id, source_ref=uuid.uuid4().hex, embedding=_ZERO_VEC, content="hi"))
    await db.flush()


# --- create / read ---------------------------------------------------------


async def test_create_then_list_with_details(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    created = await repo.create(name="Repo", type=SourceType.code)

    rows = await repo.list_with_details()
    assert len(rows) == 1
    assert rows[0].source.id == created.id
    assert rows[0].document_count == 0
    assert rows[0].project_ids == []


async def test_get_missing_returns_none_and_details_raises(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    assert await repo.get(uuid.uuid4()) is None
    with pytest.raises(SourceNotFoundError):
        await repo.get_with_details(uuid.uuid4())


# --- document counts (the fan-out) ----------------------------------------


async def test_document_count_sums_across_tables(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    source = await repo.create(name="Mixed", type=SourceType.slack)

    await _add_slack_doc(db, source.id)
    await _add_slack_doc(db, source.id)
    db.add(CodeEmbedding(source_id=source.id, source_ref="r", embedding=_ZERO_VEC, content="c"))
    await db.flush()

    assert await repo.document_count(source.id) == 3
    assert await repo.total_documents() == 3


async def test_total_documents_spans_sources(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    a = await repo.create(name="A", type=SourceType.slack)
    b = await repo.create(name="B", type=SourceType.slack)
    await _add_slack_doc(db, a.id)
    await _add_slack_doc(db, b.id)

    assert await repo.document_count(a.id) == 1
    assert await repo.total_documents() == 2


# --- project associations --------------------------------------------------


async def test_project_ids_and_list_for_project(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    owner = await _user(db)
    project = Project(name="P", created_by=owner.id)
    db.add(project)
    await db.flush()

    linked = await repo.create(name="Linked", type=SourceType.wiki)
    await repo.create(name="Unlinked", type=SourceType.wiki)
    db.add(ProjectSource(project_id=project.id, source_id=linked.id))
    await db.flush()

    assert await repo.project_ids(linked.id) == [str(project.id)]
    scoped = await repo.list_for_project(project.id)
    assert [d.source.id for d in scoped] == [linked.id]
    assert scoped[0].project_ids == [str(project.id)]


# --- update / delete -------------------------------------------------------


async def test_update_fields(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    source = await repo.create(name="Old", type=SourceType.custom, sync_schedule=None)

    updated = await repo.update(source.id, name="New", sync_schedule="0 * * * *", config={"k": "v"})
    assert updated.name == "New"
    assert updated.sync_schedule == "0 * * * *"
    assert updated.config == {"k": "v"}


async def test_update_missing_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(SourceNotFoundError):
        await SourcesRepository(db).update(uuid.uuid4(), name="x")


async def test_delete_cascades_docs_and_links(db: AsyncSession) -> None:
    await _clean(db)
    repo = SourcesRepository(db)
    owner = await _user(db)
    project = Project(name="P", created_by=owner.id)
    db.add(project)
    await db.flush()

    source = await repo.create(name="Doomed", type=SourceType.slack)
    await _add_slack_doc(db, source.id)
    db.add(ProjectSource(project_id=project.id, source_id=source.id))
    await db.flush()

    deleted = await repo.delete(source.id)
    assert deleted.id == source.id
    assert await repo.get(source.id) is None
    assert await repo.document_count(source.id) == 0
    assert await repo.project_ids(source.id) == []


async def test_delete_missing_raises(db: AsyncSession) -> None:
    await _clean(db)
    with pytest.raises(SourceNotFoundError):
        await SourcesRepository(db).delete(uuid.uuid4())
