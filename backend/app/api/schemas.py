"""Pydantic request/response models for API routes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.schema import SourceType


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

class QueryFilters(BaseModel):
    source_types: list[str] | None = None
    source_ids: list[str] | None = None
    date_after: str | None = None
    date_before: str | None = None
    metadata: dict[str, Any] | None = None


class QueryRequest(BaseModel):
    query: str
    project_ids: list[str] = Field(default_factory=list)
    conversation_id: str | None = None
    tools: list[str] | None = None
    max_results: int = Field(default=10, ge=1, le=50)
    filters: QueryFilters | None = None


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

class ConversationSummary(BaseModel):
    id: str
    title: str
    project_ids: list[str]
    message_count: int
    created_at: str
    updated_at: str


class ConversationMessageResponse(BaseModel):
    id: str
    role: str
    content: str
    citations: list[dict[str, Any]]
    created_at: str
    evaluation_id: str | None = None
    feedback: int | None = None


class ConversationDetail(ConversationSummary):
    messages: list[ConversationMessageResponse]


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

class SourceCreateRequest(BaseModel):
    name: str
    type: SourceType
    config: dict[str, Any] = Field(default_factory=dict)
    sync_schedule: str | None = None
    # Governance: how sensitive, who answers for it, why it is indexed.
    classification: str = "internal"
    steward_email: str | None = Field(default=None, max_length=320)
    purpose: str | None = Field(default=None, max_length=500)


class SourceUpdateRequest(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    sync_schedule: str | None = None
    classification: str | None = None
    steward_email: str | None = Field(default=None, max_length=320)
    purpose: str | None = Field(default=None, max_length=500)


class SourceResponse(BaseModel):
    id: str
    name: str
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    sync_status: str
    sync_schedule: str | None
    last_sync_at: str | None
    last_error: str | None
    document_count: int
    project_ids: list[str] = Field(default_factory=list)
    classification: str = "internal"
    steward_email: str | None = None
    purpose: str | None = None
    approved_at: str | None = None
    # True when the installation requires approval and this source has none:
    # it will not sync until an administrator approves it.
    awaiting_approval: bool = False
    # Deletion propagation: the last comparison with the source, how many
    # documents it removed, and why the last one was refused (if it was).
    last_reconcile_at: str | None = None
    last_reconcile_deleted: int | None = None
    reconcile_warning: str | None = None

    model_config = {"from_attributes": True}


class TestConnectionRequest(BaseModel):
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    # Existing source whose stored secrets fill in redacted ("***") fields.
    source_id: str | None = None


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

class ProjectCreateRequest(BaseModel):
    name: str
    description: str = ""


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str
    created_at: str
    member_count: int
    source_count: int
    # Whether the caller may rename/delete it or change its sources.
    can_edit: bool = True

    model_config = {"from_attributes": True}


class ProjectSourceRequest(BaseModel):
    source_ids: list[str]


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DashboardStatsResponse(BaseModel):
    total_sources: int
    total_documents: int
    total_projects: int
    source_health: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------

class MeResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: str
    preferences: dict[str, Any]


class MeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    preferences: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Audit Log
# ---------------------------------------------------------------------------

class AuditLogResponse(BaseModel):
    id: str
    action: str
    resource: str
    details: dict[str, Any]
    created_at: str
    # Who acted. Only the admin audit log fills it; None for an erased user.
    user: str | None = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------------

class ApiKeyResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    created_at: str
    last_used_at: str | None
    expires_at: str | None = None

    model_config = {"from_attributes": True}


class ApiKeyCreateRequest(BaseModel):
    name: str
    project_id: str | None = None
    # A shorter life than the installation's maximum; never longer.
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class ApiKeyCreateResponse(BaseModel):
    id: str
    name: str
    key: str
    key_prefix: str
    created_at: str
    expires_at: str | None = None


# ---------------------------------------------------------------------------
# Settings (provider testing)
# ---------------------------------------------------------------------------

class ProviderTestRequest(BaseModel):
    capability: str = Field(pattern="^(embed|distill|rerank|synthesize)$")
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""


class ProviderModelsRequest(BaseModel):
    provider: str
    api_key: str = ""
    base_url: str = ""


# ---------------------------------------------------------------------------
# User management (admin)
# ---------------------------------------------------------------------------

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: str
    api_key_count: int
    last_active_at: str | None
    rate_limit_override: int | None = None
    token_budget_override: int | None = None


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(min_length=1, max_length=256)
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class UserUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    role: str | None = Field(default=None, pattern="^(admin|member|viewer)$")
    # Nullable overrides. Explicit `null` on either clears the override and
    # falls back to the role tier; a positive int replaces it.
    rate_limit_override: int | None = Field(default=None, ge=0)
    token_budget_override: int | None = Field(default=None, ge=0)


# ---------------------------------------------------------------------------
# Invitations (admin)
# ---------------------------------------------------------------------------

class InviteItem(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(default="", max_length=256)
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class InviteCreateRequest(BaseModel):
    invites: list[InviteItem] = Field(min_length=1, max_length=25)


class InviteResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    status: str
    token: str
    invited_by_name: str
    created_at: str
    expires_at: str | None
    accepted_at: str | None


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=256)
