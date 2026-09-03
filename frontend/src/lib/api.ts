const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface Project {
  id: string;
  name: string;
  description?: string;
  memberCount: number;
  sourceCount: number;
}

export interface Citation {
  id: string;
  source_type: "slack" | "code" | "wiki" | "document" | "other";
  source_name: string;
  url: string;
  snippet: string;
}

export interface QueryResponse {
  answer: string;
  citations: Citation[];
}

export interface SourceConfig {
  repos?: string[];
  token?: string;
  extensions?: string[];
  paths?: string[];
  urls?: string[];
  tags?: Record<string, string>;
  bot_token?: string;
  channels?: string[];
  team_id?: string;
}

export interface Source {
  id: string;
  name: string;
  type: "code" | "custom" | "slack" | "wiki";
  status: "healthy" | "warning" | "error";
  lastSync: string;
  schedule: string;
  documentCount: number;
  config?: SourceConfig;
  lastError?: string | null;
  projectIds?: string[];
}

export interface DashboardStats {
  totalSources: number;
  totalDocuments: number;
  totalProjects: number;
  sourceHealth: Array<{
    id: string;
    name: string;
    type: string;
    status: string;
    last_sync_at: string | null;
  }>;
}

export interface RecentQuery {
  id: string;
  query: string;
  timestamp: string;
  projectName: string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function apiHeaders(): HeadersInit {
  const headers: HeadersInit = { "Content-Type": "application/json" };
  try {
    const key = localStorage.getItem("nexus-api-key");
    if (key) headers["DK-API-Key"] = key;
  } catch {
    // localStorage unavailable
  }
  return headers;
}

function mapSyncStatus(syncStatus: string): Source["status"] {
  if (syncStatus === "error") return "error";
  if (syncStatus === "running") return "warning";
  return "healthy";
}

function formatTimeAgo(isoDate: string | null): string {
  if (!isoDate) return "Never";
  const diff = Date.now() - new Date(isoDate).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days > 1 ? "s" : ""} ago`;
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

export async function fetchDashboardStats(): Promise<DashboardStats> {
  try {
    const res = await fetch(`${API_BASE}/api/stats`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    const data = await res.json();
    return {
      totalSources: data.total_sources,
      totalDocuments: data.total_documents,
      totalProjects: data.total_projects,
      sourceHealth: data.source_health,
    };
  } catch {
    return { totalSources: 0, totalDocuments: 0, totalProjects: 0, sourceHealth: [] };
  }
}

// ---------------------------------------------------------------------------
// Sources CRUD
// ---------------------------------------------------------------------------

export async function fetchSources(): Promise<Source[]> {
  try {
    const res = await fetch(`${API_BASE}/api/sources`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    const data = await res.json();
    return data.map((s: any) => ({
      id: s.id,
      name: s.name,
      type: s.type,
      status: mapSyncStatus(s.sync_status),
      lastSync: formatTimeAgo(s.last_sync_at),
      schedule: s.sync_schedule || "Manual",
      documentCount: s.document_count || 0,
      config: s.config || {},
      lastError: s.last_error || null,
      projectIds: s.project_ids || [],
    }));
  } catch {
    return [];
  }
}

export async function createSource(body: { name: string; type: string; sync_schedule?: string; config?: Record<string, any> }): Promise<Source> {
  const res = await fetch(`${API_BASE}/api/sources`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to create source" }));
    throw new Error(err.detail || "Failed to create source");
  }
  const s = await res.json();
  return {
    id: s.id,
    name: s.name,
    type: s.type,
    status: mapSyncStatus(s.sync_status),
    lastSync: formatTimeAgo(s.last_sync_at),
    schedule: s.sync_schedule || "Manual",
    documentCount: s.document_count || 0,
    config: s.config || {},
    lastError: s.last_error || null,
    projectIds: s.project_ids || [],
  };
}

export async function updateSource(id: string, body: { name?: string; sync_schedule?: string; config?: SourceConfig }): Promise<Source> {
  const res = await fetch(`${API_BASE}/api/sources/${id}`, {
    method: "PUT",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error("Failed to update source");
  const s = await res.json();
  return {
    id: s.id,
    name: s.name,
    type: s.type,
    status: mapSyncStatus(s.sync_status),
    lastSync: formatTimeAgo(s.last_sync_at),
    schedule: s.sync_schedule || "Manual",
    documentCount: s.document_count || 0,
    config: s.config || {},
    lastError: s.last_error || null,
    projectIds: s.project_ids || [],
  };
}

export async function syncSource(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sources/${id}/sync`, {
    method: "POST",
    headers: apiHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to start sync" }));
    throw new Error(err.detail || "Failed to start sync");
  }
}

export async function deleteSource(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sources/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete source");
}

export interface TestConnectionResult {
  ok: boolean;
  error?: string | null;
  team?: string;
  bot_user?: string;
  channels?: { channel: string; ok: boolean; error?: string; has_messages?: boolean }[];
  repos?: { repo: string; ok: boolean; error?: string }[];
  urls?: { url: string; ok: boolean; status?: number; error?: string }[];
  message?: string;
}

export async function testConnection(type: string, config: Record<string, any>): Promise<TestConnectionResult> {
  const res = await fetch(`${API_BASE}/api/sources/test-connection`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify({ type, config }),
  });
  if (!res.ok) throw new Error("Failed to test connection");
  return res.json();
}

// ---------------------------------------------------------------------------
// Projects CRUD
// ---------------------------------------------------------------------------

export async function fetchProjects(): Promise<Project[]> {
  try {
    const res = await fetch(`${API_BASE}/api/projects`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    const data = await res.json();
    return data.map((p: any) => ({
      id: p.id,
      name: p.name,
      description: p.description,
      memberCount: p.member_count || 0,
      sourceCount: p.source_count || 0,
    }));
  } catch {
    return [];
  }
}

export async function createProject(body: { name: string; description: string }): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to create project" }));
    throw new Error(err.detail || "Failed to create project");
  }
  const p = await res.json();
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    memberCount: p.member_count || 0,
    sourceCount: p.source_count || 0,
  };
}

export async function updateProject(id: string, body: { name?: string; description?: string }): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects/${id}`, {
    method: "PUT",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error("Failed to update project");
  const p = await res.json();
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    memberCount: p.member_count || 0,
    sourceCount: p.source_count || 0,
  };
}

export async function fetchProjectSources(projectId: string): Promise<Source[]> {
  try {
    const res = await fetch(`${API_BASE}/api/projects/${projectId}/sources`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    const data = await res.json();
    return data.map((s: any) => ({
      id: s.id,
      name: s.name,
      type: s.type,
      status: mapSyncStatus(s.sync_status),
      lastSync: formatTimeAgo(s.last_sync_at),
      schedule: s.sync_schedule || "Manual",
      documentCount: s.document_count || 0,
      config: s.config || {},
      lastError: s.last_error || null,
      projectIds: s.project_ids || [],
    }));
  } catch {
    return [];
  }
}

export async function addSourceToProject(projectId: string, sourceId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/sources/${sourceId}`, {
    method: "POST",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to link source");
}

export async function removeSourceFromProject(projectId: string, sourceId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/sources/${sourceId}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to unlink source");
}

export async function deleteProject(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete project");
}

// ---------------------------------------------------------------------------
// Recent Queries
// ---------------------------------------------------------------------------

export async function fetchRecentQueries(): Promise<RecentQuery[]> {
  try {
    const res = await fetch(`${API_BASE}/api/queries/recent`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    const data = await res.json();
    return data.map((r: any) => ({
      id: r.id,
      query: r.details?.query || r.resource || "",
      timestamp: formatTimeAgo(r.created_at),
      projectName: r.details?.project_name || "",
    }));
  } catch {
    return [];
  }
}

// ---------------------------------------------------------------------------
// Audit Log
// ---------------------------------------------------------------------------

export interface AuditLogEntry {
  id: string;
  action: string;
  resource: string;
  details: Record<string, any>;
  created_at: string;
}

export async function fetchAuditLog(limit = 50, offset = 0): Promise<AuditLogEntry[]> {
  try {
    const res = await fetch(`${API_BASE}/api/audit-log?limit=${limit}&offset=${offset}`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    return await res.json();
  } catch {
    return [];
  }
}

// ---------------------------------------------------------------------------
// API Keys
// ---------------------------------------------------------------------------

export interface ApiKeyInfo {
  id: string;
  name: string;
  key_prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ApiKeyCreateResult {
  id: string;
  name: string;
  key: string;
  key_prefix: string;
  created_at: string;
}

export async function fetchApiKeys(): Promise<ApiKeyInfo[]> {
  try {
    const res = await fetch(`${API_BASE}/api/keys`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    return await res.json();
  } catch {
    return [];
  }
}

export async function createApiKey(name: string): Promise<ApiKeyCreateResult> {
  const res = await fetch(`${API_BASE}/api/keys`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify({ name }),
  });
  if (!res.ok) throw new Error("Failed to create API key");
  return await res.json();
}

export async function revokeApiKey(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/keys/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to revoke API key");
}

// ---------------------------------------------------------------------------
// Settings (read-only)
// ---------------------------------------------------------------------------

export interface AppSettings {
  general: Record<string, any>;
  llm_providers: Record<string, any>;
  search: Record<string, any>;
  auth: Record<string, any>;
  notifications: Record<string, any>;
}

export async function fetchSettings(): Promise<AppSettings | null> {
  try {
    const res = await fetch(`${API_BASE}/api/settings`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    return await res.json();
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Uploads
// ---------------------------------------------------------------------------

export interface UploadedFile {
  id: string;
  name: string;
  size: number;
  content_type: string;
  extension: string;
  tags: string[];
  uploaded_at: string;
  document_count: number;
  source_id: string;
}

export async function fetchUploads(): Promise<UploadedFile[]> {
  try {
    const res = await fetch(`${API_BASE}/api/uploads`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    return await res.json();
  } catch {
    return [];
  }
}

export async function uploadFile(file: File, tags: string[] = []): Promise<UploadedFile> {
  const formData = new FormData();
  formData.append("file", file);
  if (tags.length > 0) formData.append("tags", tags.join(","));

  const headers: HeadersInit = {};
  try {
    const key = localStorage.getItem("nexus-api-key");
    if (key) headers["DK-API-Key"] = key;
  } catch {}

  const res = await fetch(`${API_BASE}/api/uploads`, {
    method: "POST",
    headers,
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Upload failed" }));
    throw new Error(err.detail || "Upload failed");
  }
  return await res.json();
}

export async function deleteUpload(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/uploads/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete upload");
}

// ---------------------------------------------------------------------------
// Settings (update)
// ---------------------------------------------------------------------------

export interface ProviderTestResult {
  ok: boolean;
  latency_ms?: number;
  detail?: string;
  error?: string;
}

export async function testProvider(body: {
  capability: string;
  provider: string;
  model: string;
  api_key?: string;
  base_url?: string;
}): Promise<ProviderTestResult> {
  try {
    const res = await fetch(`${API_BASE}/api/settings/test-provider`, {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
      return { ok: false, error: err.detail || `HTTP ${res.status}` };
    }
    return await res.json();
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "Request failed" };
  }
}

export async function updateSettings(body: {
  app?: Record<string, any>;
  providers?: Record<string, any>;
  search?: Record<string, any>;
  server?: Record<string, any>;
  auth?: Record<string, any>;
  notifications?: Record<string, boolean>;
}): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/api/settings`, {
    method: "PUT",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to save settings" }));
    throw new Error(err.detail || "Failed to save settings");
  }
  return await res.json();
}

export interface ProviderModelsResult {
  ok: boolean;
  models: string[];
  error?: string;
}

export async function fetchProviderModels(body: {
  provider: string;
  api_key?: string;
  base_url?: string;
}): Promise<ProviderModelsResult> {
  try {
    const res = await fetch(`${API_BASE}/api/settings/provider-models`, {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
      return { ok: false, models: [], error: err.detail || `HTTP ${res.status}` };
    }
    return await res.json();
  } catch (err) {
    return { ok: false, models: [], error: err instanceof Error ? err.message : "Request failed" };
  }
}

// ---------------------------------------------------------------------------
// User management (admin)
// ---------------------------------------------------------------------------

export interface ManagedUser {
  id: string;
  email: string;
  name: string;
  role: "admin" | "member" | "viewer";
  created_at: string;
  api_key_count: number;
  last_active_at: string | null;
}

export async function fetchUsers(): Promise<ManagedUser[]> {
  const res = await fetch(`${API_BASE}/api/users`, { headers: apiHeaders() });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return await res.json();
}

export async function createUser(body: { email: string; name: string; role: string }): Promise<ManagedUser> {
  const res = await fetch(`${API_BASE}/api/users`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to create user" }));
    throw new Error(err.detail || "Failed to create user");
  }
  return await res.json();
}

export async function updateUser(id: string, body: { name?: string; role?: string }): Promise<ManagedUser> {
  const res = await fetch(`${API_BASE}/api/users/${id}`, {
    method: "PATCH",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to update user" }));
    throw new Error(err.detail || "Failed to update user");
  }
  return await res.json();
}

export async function deleteUser(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/users/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok && res.status !== 204) {
    const err = await res.json().catch(() => ({ detail: "Failed to delete user" }));
    throw new Error(err.detail || "Failed to delete user");
  }
}

// ---------------------------------------------------------------------------
// Invitations (admin)
// ---------------------------------------------------------------------------

export interface Invitation {
  id: string;
  email: string;
  name: string;
  role: "admin" | "member" | "viewer";
  status: "pending" | "accepted" | "revoked" | "expired";
  token: string;
  invited_by_name: string;
  created_at: string;
  expires_at: string | null;
  accepted_at: string | null;
}

export interface InviteInput {
  email: string;
  name?: string;
  role: string;
}

export interface CreateInvitationsResult {
  created: Invitation[];
  errors: { email: string; detail: string }[];
}

export async function fetchInvitations(statusFilter?: string): Promise<Invitation[]> {
  const qs = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
  const res = await fetch(`${API_BASE}/api/invitations${qs}`, { headers: apiHeaders() });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return await res.json();
}

export async function createInvitations(invites: InviteInput[]): Promise<CreateInvitationsResult> {
  const res = await fetch(`${API_BASE}/api/invitations`, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify({ invites }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to send invitations" }));
    throw new Error(err.detail || "Failed to send invitations");
  }
  return await res.json();
}

export async function resendInvitation(id: string): Promise<Invitation> {
  const res = await fetch(`${API_BASE}/api/invitations/${id}/resend`, {
    method: "POST",
    headers: apiHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to resend invitation" }));
    throw new Error(err.detail || "Failed to resend invitation");
  }
  return await res.json();
}

export async function revokeInvitation(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/invitations/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok && res.status !== 204) {
    const err = await res.json().catch(() => ({ detail: "Failed to revoke invitation" }));
    throw new Error(err.detail || "Failed to revoke invitation");
  }
}

export interface InvitationLookup {
  email: string;
  name: string;
  role: string;
  status: string;
  valid: boolean;
  expired: boolean;
}

export async function lookupInvitation(token: string): Promise<InvitationLookup> {
  const res = await fetch(`${API_BASE}/api/invitations/lookup/${encodeURIComponent(token)}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "This invitation link is not valid" }));
    throw new Error(err.detail || "This invitation link is not valid");
  }
  return await res.json();
}

export async function acceptInvitation(token: string, name?: string): Promise<{ ok: boolean; email: string; name: string; role: string }> {
  const res = await fetch(`${API_BASE}/api/invitations/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, name: name ?? "" }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to accept invitation" }));
    throw new Error(err.detail || "Failed to accept invitation");
  }
  return await res.json();
}

// ---------------------------------------------------------------------------
// Analytics
// ---------------------------------------------------------------------------

export interface AnalyticsData {
  period_days: number;
  total_queries: number;
  query_volume: Array<{ date: string; count: number }>;
  top_queries: Array<{ query: string; count: number }>;
  source_usage: Array<{ source_name: string; source_type: string; document_count: number }>;
}

export async function fetchAnalytics(days = 30): Promise<AnalyticsData | null> {
  try {
    const res = await fetch(`${API_BASE}/api/analytics?days=${days}`, { headers: apiHeaders() });
    if (!res.ok) throw new Error(`${res.status}`);
    return await res.json();
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Query (SSE streaming)
// ---------------------------------------------------------------------------

export interface ConversationSummary {
  id: string;
  title: string;
  project_ids: string[];
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: { source_url?: string; source_name?: string; source_type?: string; content?: string; score?: number }[];
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[];
}

export async function fetchConversations(): Promise<ConversationSummary[]> {
  try {
    const res = await fetch(`${API_BASE}/api/conversations`, { headers: apiHeaders() });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

export async function fetchConversation(id: string): Promise<ConversationDetail | null> {
  try {
    const res = await fetch(`${API_BASE}/api/conversations/${id}`, { headers: apiHeaders() });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function renameConversation(id: string, title: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/conversations/${id}`, {
    method: "PATCH",
    headers: apiHeaders(),
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error("Failed to rename conversation");
}

// ---------------------------------------------------------------------------
// Current user
// ---------------------------------------------------------------------------

export interface UserPreferences {
  timezone?: string;
  default_project_id?: string;
  results_per_query?: number;
  notifications?: Record<string, boolean>;
  notifications_read_at?: string;
}

export interface CurrentUser {
  id: string;
  email: string;
  name: string;
  role: string;
  created_at: string;
  preferences: UserPreferences;
}

export async function fetchMe(): Promise<CurrentUser | null> {
  try {
    const res = await fetch(`${API_BASE}/api/me`, { headers: apiHeaders() });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function updateMe(body: { name?: string; preferences?: UserPreferences }): Promise<CurrentUser> {
  const res = await fetch(`${API_BASE}/api/me`, {
    method: "PUT",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to save profile" }));
    throw new Error(err.detail || "Failed to save profile");
  }
  return await res.json();
}

// ---------------------------------------------------------------------------
// Notifications
// ---------------------------------------------------------------------------

export interface Notification {
  id: string;
  kind: "info" | "success" | "warning" | "error";
  title: string;
  description: string;
  created_at: string;
  read: boolean;
  href?: string;
}

export async function fetchNotifications(): Promise<{ items: Notification[]; unread: number } | null> {
  try {
    const res = await fetch(`${API_BASE}/api/notifications`, { headers: apiHeaders() });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function markNotificationsRead(): Promise<void> {
  await fetch(`${API_BASE}/api/notifications/read`, { method: "POST", headers: apiHeaders() }).catch(() => undefined);
}

export async function deleteConversation(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/conversations/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete conversation");
}

export function queryKnowledgeBase(
  query: string,
  projectIds: string[],
  conversationId?: string | null,
): ReadableStream<Uint8Array> {
  const controller = new AbortController();

  const stream = new ReadableStream<Uint8Array>({
    async start(streamController) {
      try {
        const res = await fetch(`${API_BASE}/api/query`, {
          method: "POST",
          headers: apiHeaders(),
          body: JSON.stringify({
            query,
            project_ids: projectIds,
            conversation_id: conversationId ?? null,
          }),
          signal: controller.signal,
        });

        if (!res.ok) {
          streamController.error(new Error(`Query failed: ${res.status}`));
          return;
        }

        const reader = res.body?.getReader();
        if (!reader) {
          streamController.error(new Error("No response body"));
          return;
        }

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          streamController.enqueue(value);
        }

        streamController.close();
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          streamController.error(err);
        }
      }
    },
    cancel() {
      controller.abort();
    },
  });

  return stream;
}
