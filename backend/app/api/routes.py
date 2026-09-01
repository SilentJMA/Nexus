"""API route definitions."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.models.schema import (
    DataSource,
    Project,
    ProjectMember,
    ProjectSource,
    SourceType,
    SyncStatus,
    User,
)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class QueryRequest(BaseModel):
    query: str
    project_id: str
    tools: list[str] | None = None
    max_results: int = Field(default=10, ge=1, le=50)


class SourceCreateRequest(BaseModel):
    name: str
    type: SourceType
    config: dict[str, Any] = Field(default_factory=dict)
    sync_schedule: str | None = None


class SourceUpdateRequest(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    sync_schedule: str | None = None


class ProjectCreateRequest(BaseModel):
    name: str
    description: str = ""


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class SourceResponse(BaseModel):
    id: str
    name: str
    type: str
    sync_status: str
    sync_schedule: str | None
    last_sync_at: str | None
    last_error: str | None
    document_count: int

    model_config = {"from_attributes": True}


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str
    created_at: str
    member_count: int
    source_count: int

    model_config = {"from_attributes": True}


class DashboardStatsResponse(BaseModel):
    total_sources: int
    total_documents: int
    total_projects: int
    source_health: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Dashboard stats
# ---------------------------------------------------------------------------

@router.get("/stats")
async def dashboard_stats(
    request: Request,
    user: User = Depends(get_current_user),
) -> DashboardStatsResponse:
    db: AsyncSession = request.state.db

    source_result = await db.execute(select(DataSource))
    sources = source_result.scalars().all()

    project_count_result = await db.execute(select(func.count(Project.id)))
    project_count = project_count_result.scalar() or 0

    source_health = []
    for s in sources:
        source_health.append({
            "id": str(s.id),
            "name": s.name,
            "type": s.type.value,
            "status": "healthy" if s.sync_status == SyncStatus.idle else (
                "error" if s.sync_status == SyncStatus.error else "warning"
            ),
            "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None,
        })

    return DashboardStatsResponse(
        total_sources=len(sources),
        total_documents=0,
        total_projects=project_count,
        source_health=source_health,
    )


# ---------------------------------------------------------------------------
# Query (SSE streaming)
# ---------------------------------------------------------------------------

@router.post("/query")
async def query(
    body: QueryRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Execute the planner + executor + synthesis pipeline, streaming results via SSE."""
    pipeline = request.app.state.search_pipeline

    async def _stream():
        yield _sse_event("status", {"stage": "searching"})

        results = await pipeline.search(
            query=body.query,
            project_id=body.project_id,
            tools=body.tools,
        )

        evidence = [
            {
                "content": r.content,
                "source_url": r.source_url,
                "source_type": r.source_type,
                "source_name": r.source_name,
                "score": r.score,
            }
            for r in results[: body.max_results]
        ]
        yield _sse_event("evidence", {"items": evidence})

        yield _sse_event("status", {"stage": "synthesizing"})

        try:
            synthesizer = request.app.state.provider_registry.get_synthesize_provider()
            messages = [
                {"role": "system", "content": "You are a knowledge base assistant. Answer the question using only the provided evidence."},
                {"role": "user", "content": f"Evidence:\n{json.dumps(evidence, indent=2)}\n\nQuestion: {body.query}"},
            ]

            async for chunk in synthesizer.complete(messages):
                yield _sse_event("token", {"text": chunk})

            yield _sse_event("done", {})
        except Exception as exc:
            yield _sse_event("error", {"message": str(exc)})

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ---------------------------------------------------------------------------
# Data Sources
# ---------------------------------------------------------------------------

@router.get("/sources")
async def list_sources(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[SourceResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource))
    sources = result.scalars().all()
    return [
        SourceResponse(
            id=str(s.id),
            name=s.name,
            type=s.type.value,
            sync_status=s.sync_status.value,
            sync_schedule=s.sync_schedule,
            last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
            last_error=s.last_error,
            document_count=0,
        )
        for s in sources
    ]


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(
    body: SourceCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> SourceResponse:
    db: AsyncSession = request.state.db
    source = DataSource(
        name=body.name,
        type=body.type,
        config=body.config,
        sync_schedule=body.sync_schedule,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return SourceResponse(
        id=str(source.id),
        name=source.name,
        type=source.type.value,
        sync_status=source.sync_status.value,
        sync_schedule=source.sync_schedule,
        last_sync_at=None,
        last_error=None,
        document_count=0,
    )


@router.put("/sources/{source_id}")
async def update_source(
    source_id: UUID,
    body: SourceUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> SourceResponse:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource).where(DataSource.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    if body.name is not None:
        source.name = body.name
    if body.config is not None:
        source.config = body.config
    if body.sync_schedule is not None:
        source.sync_schedule = body.sync_schedule

    await db.commit()
    await db.refresh(source)
    return SourceResponse(
        id=str(source.id),
        name=source.name,
        type=source.type.value,
        sync_status=source.sync_status.value,
        sync_schedule=source.sync_schedule,
        last_sync_at=source.last_sync_at.isoformat() if source.last_sync_at else None,
        last_error=source.last_error,
        document_count=0,
    )


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(select(DataSource).where(DataSource.id == source_id))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    await db.execute(delete(ProjectSource).where(ProjectSource.source_id == source_id))
    await db.delete(source)
    await db.commit()


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@router.get("/projects")
async def list_projects(
    request: Request,
    user: User = Depends(get_current_user),
) -> list[ProjectResponse]:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project))
    projects = result.scalars().all()

    responses = []
    for p in projects:
        member_count = await db.execute(
            select(func.count(ProjectMember.user_id)).where(ProjectMember.project_id == p.id)
        )
        source_count = await db.execute(
            select(func.count(ProjectSource.source_id)).where(ProjectSource.project_id == p.id)
        )
        responses.append(ProjectResponse(
            id=str(p.id),
            name=p.name,
            description=p.description,
            created_at=p.created_at.isoformat(),
            member_count=member_count.scalar() or 0,
            source_count=source_count.scalar() or 0,
        ))
    return responses


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    project = Project(
        name=body.name,
        description=body.description,
        created_by=user.id,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)

    member = ProjectMember(user_id=user.id, project_id=project.id)
    db.add(member)
    await db.commit()

    return ProjectResponse(
        id=str(project.id),
        name=project.name,
        description=project.description,
        created_at=project.created_at.isoformat(),
        member_count=1,
        source_count=0,
    )


@router.put("/projects/{project_id}")
async def update_project(
    project_id: UUID,
    body: ProjectUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> ProjectResponse:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    if body.name is not None:
        project.name = body.name
    if body.description is not None:
        project.description = body.description

    await db.commit()
    await db.refresh(project)

    member_count = await db.execute(
        select(func.count(ProjectMember.user_id)).where(ProjectMember.project_id == project.id)
    )
    source_count = await db.execute(
        select(func.count(ProjectSource.source_id)).where(ProjectSource.project_id == project.id)
    )

    return ProjectResponse(
        id=str(project.id),
        name=project.name,
        description=project.description,
        created_at=project.created_at.isoformat(),
        member_count=member_count.scalar() or 0,
        source_count=source_count.scalar() or 0,
    )


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    db: AsyncSession = request.state.db
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    await db.execute(delete(ProjectMember).where(ProjectMember.project_id == project_id))
    await db.execute(delete(ProjectSource).where(ProjectSource.project_id == project_id))
    await db.delete(project)
    await db.commit()
