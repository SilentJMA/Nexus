// Same origin by default: Next.js forwards /api/* to the backend (see the
// rewrite in next.config.ts). NEXT_PUBLIC_API_URL is only for the unusual
// case of an API on a different origin.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface Project {
  id: string;
  name: string;
  description?: string;
  memberCount: number;
  sourceCount: number;
  /** Whether the current user may rename/delete it or change its sources. */
  canEdit: boolean;
}

export interface Citation {
  id: string;
  source_type: "slack" | "code" | "wiki" | "document" | "other";
  source_name: string;
  url: string;
  snippet: string;
  /** Page or slide range in the source document, when the document has pages. */
  page_start?: number;
  page_end?: number;
  slide_start?: number;
  slide_end?: number;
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
  // Alternative document providers under source_type="custom"
  provider?: "url" | "google_drive" | "jira" | "linear";
  service_account_json?: Record<string, unknown>;
  folder_ids?: string[];
  max_file_size?: number;
  // Jira
  base_url?: string;
  email?: string;
  api_token?: string;
  projects?: string[];
  jql?: string;
  // Linear
  api_key?: string;
  team_ids?: string[];
  // Wiki: "urls" (crawl) or a first-party API integration
  platform?: "urls" | "confluence" | "notion";
  space_keys?: string[];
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
  /** public | internal | confidential | restricted */
  classification?: string;
  stewardEmail?: string | null;
  purpose?: string | null;
  /** Will not sync until an administrator approves it. */
  awaitingApproval?: boolean;
  /** When indexed content was last compared with what still exists at the source (ISO), if ever. */
  lastReconcileAt?: string | null;
  /** How many documents that comparison removed. */
  lastReconcileDeleted?: number | null;
  /** Why the last comparison removed nothing, when it was refused. */
  reconcileWarning?: string | null;
}

export interface ReconcileResult {
  status: "done" | "aborted" | "unsupported";
  reason: string;
  listed: number;
  documents: number;
  deletedDocuments: number;
  /** Refused only because too much would be removed; an administrator may force it. */
  canForce: boolean;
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
// Transport
// ---------------------------------------------------------------------------

/** An HTTP error from the API, carrying the server's `detail` and status. */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface RequestOptions<T> {
  method?: string;
  /** JSON request body; when present, sets Content-Type and is serialized. */
  body?: unknown;
  /** Send the DK-API-Key header (default true). Off for public endpoints. */
  auth?: boolean;
  /** When provided, ANY error (network or non-2xx) resolves to this instead of throwing. */
  fallback?: T;
  /** Error message used when the server response carries no `detail`. */
  errorMessage?: string;
}

function buildHeaders(auth: boolean, json: boolean): Record<string, string> {
  const headers: Record<string, string> = {};
  if (json) headers["Content-Type"] = "application/json";
  if (auth) {
    try {
      const key = localStorage.getItem("nexus-api-key");
      if (key) headers["DK-API-Key"] = key;
    } catch {
      // localStorage unavailable
    }
  }
  return headers;
}

/**
 * The single HTTP seam for the API. Owns header construction, error shaping
 * (prefers the server's `detail`), 204/empty handling, and the demo-friendly
 * "fall back to a default when the backend is unavailable" policy -- so every
 * endpoint function below is a one-liner and the policy lives in exactly one
 * place. Reads pass a `fallback`; mutations omit it and throw `ApiError`.
 */
async function request<T>(path: string, opts: RequestOptions<T> = {}): Promise<T> {
  const hasFallback = "fallback" in opts;
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      credentials: "include",
      method: opts.method ?? "GET",
      headers: buildHeaders(opts.auth !== false, opts.body !== undefined),
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
    if (!res.ok) {
      if (res.status === 401 && opts.auth !== false) {
        try {
          localStorage.removeItem("nexus-api-key");
          if (!window.location.pathname.startsWith("/setup")) window.location.href = "/setup";
        } catch { /* SSR guard */ }
      }
      let detail = opts.errorMessage ?? `Request failed (${res.status})`;
      try {
        const parsed = await res.json();
        if (parsed?.detail) detail = parsed.detail;
      } catch {
        // non-JSON error body — keep the default message
      }
      throw new ApiError(detail, res.status);
    }
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    return (text ? JSON.parse(text) : undefined) as T;
  } catch (err) {
    if (hasFallback) return opts.fallback as T;
    if (err instanceof ApiError) throw err;
    throw new ApiError(err instanceof Error ? err.message : "Network error", 0);
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Headers for the few callers that build their own fetch (uploads, SSE, provider probes). */
function apiHeaders(): HeadersInit {
  return buildHeaders(true, true);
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

function mapSource(s: any): Source {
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
    classification: s.classification || "internal",
    stewardEmail: s.steward_email ?? null,
    purpose: s.purpose ?? null,
    awaitingApproval: Boolean(s.awaiting_approval),
    lastReconcileAt: s.last_reconcile_at ?? null,
    lastReconcileDeleted: s.last_reconcile_deleted ?? null,
    reconcileWarning: s.reconcile_warning ?? null,
  };
}

function mapProject(p: any): Project {
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    memberCount: p.member_count || 0,
    sourceCount: p.source_count || 0,
    canEdit: p.can_edit ?? true,
  };
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

export async function fetchDashboardStats(): Promise<DashboardStats> {
  const data = await request<any>("/api/stats", { fallback: null });
  if (!data) {
    return { totalSources: 0, totalDocuments: 0, totalProjects: 0, sourceHealth: [] };
  }
  return {
    totalSources: data.total_sources,
    totalDocuments: data.total_documents,
    totalProjects: data.total_projects,
    sourceHealth: data.source_health,
  };
}

// ---------------------------------------------------------------------------
// Sources CRUD
// ---------------------------------------------------------------------------

export async function fetchSources(): Promise<Source[]> {
  const data = await request<any[]>("/api/sources", { fallback: [] });
  return data.map(mapSource);
}

export interface SourceGovernance { classification?: string; steward_email?: string; purpose?: string }

export async function createSource(body: { name: string; type: string; sync_schedule?: string; config?: Record<string, any> } & SourceGovernance): Promise<Source> {
  const s = await request<any>("/api/sources", { method: "POST", body, errorMessage: "Failed to create source" });
  return mapSource(s);
}

export async function updateSource(id: string, body: { name?: string; sync_schedule?: string; config?: SourceConfig } & SourceGovernance): Promise<Source> {
  const s = await request<any>(`/api/sources/${id}`, { method: "PUT", body, errorMessage: "Failed to update source" });
  return mapSource(s);
}

/** Approve indexing a source (administrators). */
export async function approveSource(id: string): Promise<Source> {
  const s = await request<any>(`/api/sources/${id}/approve`, { method: "POST", errorMessage: "Failed to approve source" });
  return mapSource(s);
}

/** Remove indexed documents that no longer exist at the source (administrators). */
export async function reconcileSource(id: string, force = false): Promise<ReconcileResult> {
  const r = await request<any>(`/api/sources/${id}/reconcile${force ? "?force=true" : ""}`, {
    method: "POST", errorMessage: "Failed to check the source for deleted content",
  });
  return {
    status: r.status, reason: r.reason || "", listed: r.listed || 0, documents: r.documents || 0,
    deletedDocuments: r.deleted_documents || 0,
    canForce: Boolean(r.can_force),
  };
}

export async function syncSource(id: string): Promise<void> {
  await request<void>(`/api/sources/${id}/sync`, { method: "POST", errorMessage: "Failed to start sync" });
}

export async function deleteSource(id: string): Promise<void> {
  await request<void>(`/api/sources/${id}`, { method: "DELETE", errorMessage: "Failed to delete source" });
}

export interface ConnectionCheck {
  name: string;
  ok: boolean;
  detail: string;
  /** What to do about a failed check. Empty when the check passed. */
  hint: string;
}

export interface TestConnectionResult {
  ok: boolean;
  error?: string | null;
  team?: string;
  bot_user?: string;
  channels?: { channel: string; ok: boolean; error?: string; has_messages?: boolean }[];
  repos?: { repo: string; ok: boolean; error?: string }[];
  urls?: { url: string; ok: boolean; status?: number; error?: string }[];
  message?: string | null;
  /** Every step the validator ran, in order. */
  checks?: ConnectionCheck[];
}

/**
 * Run the connection checks for a source config. Pass `sourceId` when editing
 * a saved source: redacted secrets ("***") are filled in server-side from the
 * stored credentials.
 */
export async function testConnection(
  type: string,
  config: Record<string, any>,
  sourceId?: string,
): Promise<TestConnectionResult> {
  return request<TestConnectionResult>("/api/sources/test-connection", {
    method: "POST",
    body: { type, config, source_id: sourceId ?? null },
    errorMessage: "Failed to test connection",
  });
}

/** Re-validate a saved source against its stored credentials. */
export async function validateSource(id: string): Promise<TestConnectionResult> {
  return request<TestConnectionResult>(`/api/sources/${id}/validate`, {
    method: "POST",
    errorMessage: "Failed to validate source",
  });
}

// ---------------------------------------------------------------------------
// Projects CRUD
// ---------------------------------------------------------------------------

export async function fetchProjects(): Promise<Project[]> {
  const data = await request<any[]>("/api/projects", { fallback: [] });
  return data.map(mapProject);
}

export async function createProject(body: { name: string; description: string }): Promise<Project> {
  const p = await request<any>("/api/projects", { method: "POST", body, errorMessage: "Failed to create project" });
  return mapProject(p);
}

export async function updateProject(id: string, body: { name?: string; description?: string }): Promise<Project> {
  const p = await request<any>(`/api/projects/${id}`, { method: "PUT", body, errorMessage: "Failed to update project" });
  return mapProject(p);
}

export async function fetchProjectSources(projectId: string): Promise<Source[]> {
  const data = await request<any[]>(`/api/projects/${projectId}/sources`, { fallback: [] });
  return data.map(mapSource);
}

export async function addSourceToProject(projectId: string, sourceId: string): Promise<void> {
  await request<void>(`/api/projects/${projectId}/sources/${sourceId}`, { method: "POST", errorMessage: "Failed to link source" });
}

export async function removeSourceFromProject(projectId: string, sourceId: string): Promise<void> {
  await request<void>(`/api/projects/${projectId}/sources/${sourceId}`, { method: "DELETE", errorMessage: "Failed to unlink source" });
}

export async function deleteProject(id: string): Promise<void> {
  await request<void>(`/api/projects/${id}`, { method: "DELETE", errorMessage: "Failed to delete project" });
}

// ---------------------------------------------------------------------------
// Recent Queries
// ---------------------------------------------------------------------------

export async function fetchRecentQueries(): Promise<RecentQuery[]> {
  const data = await request<any[]>("/api/queries/recent", { fallback: [] });
  return data.map((r: any) => ({
    id: r.id,
    query: r.details?.query || r.resource || "",
    timestamp: formatTimeAgo(r.created_at),
    projectName: r.details?.project_name || "",
  }));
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
  /** Who acted; null once that user has been deleted. */
  user?: string | null;
}

export async function fetchAuditLog(limit = 50, offset = 0): Promise<AuditLogEntry[]> {
  return request<AuditLogEntry[]>(`/api/audit-log?limit=${limit}&offset=${offset}`, { fallback: [] });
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
  /** null: the key does not expire. */
  expires_at?: string | null;
}

export interface ApiKeyCreateResult {
  id: string;
  name: string;
  key: string;
  key_prefix: string;
  created_at: string;
}

export async function fetchApiKeys(): Promise<ApiKeyInfo[]> {
  return request<ApiKeyInfo[]>("/api/keys", { fallback: [] });
}

export async function createApiKey(name: string): Promise<ApiKeyCreateResult> {
  return request<ApiKeyCreateResult>("/api/keys", { method: "POST", body: { name }, errorMessage: "Failed to create API key" });
}

export async function revokeApiKey(id: string): Promise<void> {
  await request<void>(`/api/keys/${id}`, { method: "DELETE", errorMessage: "Failed to revoke API key" });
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
  return request<AppSettings | null>("/api/settings", { fallback: null });
}

export interface ProviderStatus {
  ready: boolean;
  /** capability (embed/distill/rerank/synthesize) -> why it can't run yet */
  problems: Record<string, string>;
}

/** Null when the backend can't be reached, so callers don't warn about providers on a network error. */
export async function fetchProviderStatus(): Promise<ProviderStatus | null> {
  return request<ProviderStatus | null>("/api/providers/status", { fallback: null });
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
  /** Audio and video are transcribed in the background: "processing" until done. */
  status?: "ready" | "processing" | "error";
  error?: string | null;
  kind?: "document" | "audio" | "video";
  duration_seconds?: number | null;
}

/** Transcribe an audio / video upload again (after an error or a model change). */
export async function reprocessUpload(id: string): Promise<void> {
  await request<unknown>(`/api/uploads/${id}/reprocess`, { method: "POST", errorMessage: "Failed to restart transcription" });
}

export async function fetchUploads(): Promise<UploadedFile[]> {
  return request<UploadedFile[]>("/api/uploads", { fallback: [] });
}

export async function uploadFile(file: File, tags: string[] = []): Promise<UploadedFile> {
  // Multipart upload: builds its own request so the browser sets the
  // multipart boundary (request() is JSON-only).
  const formData = new FormData();
  formData.append("file", file);
  if (tags.length > 0) formData.append("tags", tags.join(","));

  const headers: HeadersInit = {};
  try {
    const key = localStorage.getItem("nexus-api-key");
    if (key) headers["DK-API-Key"] = key;
  } catch {}

  const res = await fetch(`${API_BASE}/api/uploads`, {
      credentials: "include",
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
  await request<void>(`/api/uploads/${id}`, { method: "DELETE", errorMessage: "Failed to delete upload" });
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
  // Result contract: never throws; failures come back as { ok: false, error }.
  try {
    const res = await fetch(`${API_BASE}/api/settings/test-provider`, {
      credentials: "include",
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
  return request<AppSettings>("/api/settings", { method: "PUT", body, errorMessage: "Failed to save settings" });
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
  // Result contract: never throws; failures come back as { ok: false, models: [], error }.
  try {
    const res = await fetch(`${API_BASE}/api/settings/provider-models`, {
      credentials: "include",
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
  return request<ManagedUser[]>("/api/users");
}

export async function createUser(body: { email: string; name: string; role: string }): Promise<ManagedUser> {
  return request<ManagedUser>("/api/users", { method: "POST", body, errorMessage: "Failed to create user" });
}

export async function updateUser(id: string, body: { name?: string; role?: string }): Promise<ManagedUser> {
  return request<ManagedUser>(`/api/users/${id}`, { method: "PATCH", body, errorMessage: "Failed to update user" });
}

export async function deleteUser(id: string): Promise<void> {
  await request<void>(`/api/users/${id}`, { method: "DELETE", errorMessage: "Failed to delete user" });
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
  return request<Invitation[]>(`/api/invitations${qs}`);
}

export async function createInvitations(invites: InviteInput[]): Promise<CreateInvitationsResult> {
  return request<CreateInvitationsResult>("/api/invitations", {
    method: "POST",
    body: { invites },
    errorMessage: "Failed to send invitations",
  });
}

export async function resendInvitation(id: string): Promise<Invitation> {
  return request<Invitation>(`/api/invitations/${id}/resend`, { method: "POST", errorMessage: "Failed to resend invitation" });
}

export async function revokeInvitation(id: string): Promise<void> {
  await request<void>(`/api/invitations/${id}`, { method: "DELETE", errorMessage: "Failed to revoke invitation" });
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
  return request<InvitationLookup>(`/api/invitations/lookup/${encodeURIComponent(token)}`, {
    auth: false,
    errorMessage: "This invitation link is not valid",
  });
}

export async function acceptInvitation(token: string, name?: string): Promise<{ ok: boolean; email: string; name: string; role: string }> {
  return request("/api/invitations/accept", {
    method: "POST",
    auth: false,
    body: { token, name: name ?? "" },
    errorMessage: "Failed to accept invitation",
  });
}

// ---------------------------------------------------------------------------
// Analytics
// ---------------------------------------------------------------------------

export interface AnalyticsData {
  period_days: number;
  total_queries: number;
  query_volume: Array<{ date: string; count: number }>;
  /** Absent unless the caller may see what other people asked. */
  top_queries?: Array<{ query: string; count: number }>;
  source_usage: Array<{ source_name: string; source_type: string; document_count: number }>;
}

export async function fetchAnalytics(days = 30): Promise<AnalyticsData | null> {
  return request<AnalyticsData | null>(`/api/analytics?days=${days}`, { fallback: null });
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
  evaluation_id?: string | null;
  feedback?: number | null;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[];
}

export async function fetchConversations(): Promise<ConversationSummary[]> {
  return request<ConversationSummary[]>("/api/conversations", { fallback: [] });
}

export async function fetchConversation(id: string): Promise<ConversationDetail | null> {
  return request<ConversationDetail | null>(`/api/conversations/${id}`, { fallback: null });
}

export async function renameConversation(id: string, title: string): Promise<void> {
  await request<void>(`/api/conversations/${id}`, { method: "PATCH", body: { title }, errorMessage: "Failed to rename conversation" });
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
  return request<CurrentUser | null>("/api/me", { fallback: null });
}

export async function updateMe(body: { name?: string; preferences?: UserPreferences }): Promise<CurrentUser> {
  return request<CurrentUser>("/api/me", { method: "PUT", body, errorMessage: "Failed to save profile" });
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
  return request<{ items: Notification[]; unread: number } | null>("/api/notifications", { fallback: null });
}

export async function markNotificationsRead(): Promise<void> {
  // Fire-and-forget: a failed read-marker should never surface to the user.
  await request<void>("/api/notifications/read", { method: "POST", fallback: undefined });
}

export async function deleteConversation(id: string): Promise<void> {
  await request<void>(`/api/conversations/${id}`, { method: "DELETE", errorMessage: "Failed to delete conversation" });
}

/** Delete every conversation of the signed-in user. Returns how many went. */
export async function deleteAllConversations(): Promise<number> {
  const res = await request<{ deleted: number }>("/api/me/conversations", {
    method: "DELETE",
    body: { confirm: true },
    errorMessage: "Failed to delete conversations",
  });
  return res.deleted;
}

export async function deleteMessages(conversationId: string, messageId: string, mode: "pair" | "from" = "pair"): Promise<void> {
  await request<void>(`/api/conversations/${conversationId}/messages/${messageId}?mode=${mode}`, {
    method: "DELETE",
    errorMessage: "Failed to delete message",
  });
}

export function queryKnowledgeBase(
  query: string,
  projectIds: string[],
  conversationId?: string | null,
): ReadableStream<Uint8Array> {
  // SSE stream: reads the response body incrementally, so it builds its own
  // fetch rather than going through request() (which parses a whole JSON body).
  const controller = new AbortController();

  const stream = new ReadableStream<Uint8Array>({
    async start(streamController) {
      try {
        const res = await fetch(`${API_BASE}/api/query`, {
      credentials: "include",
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

// ---------------------------------------------------------------------------
// Answer quality: feedback + admin console
// ---------------------------------------------------------------------------

/** Rate an answer: 1 = helpful, -1 = not helpful, 0 = clear. */
export async function submitFeedback(evaluationId: string, rating: 1 | -1 | 0, comment?: string): Promise<void> {
  await request<unknown>(`/api/evaluations/${evaluationId}/feedback`, {
    method: "POST",
    body: { rating, comment: comment ?? null },
    errorMessage: "Failed to save feedback",
  });
}

export interface QualityAverages {
  overall: number | null;
  groundedness: number | null;
  relevance: number | null;
  citation_coverage: number | null;
  citation_validity: number | null;
}

export interface QualitySummary {
  window_days: number;
  summary: {
    total: number;
    answered: number;
    answer_rate: number | null;
    cached: number;
    judged: number;
    judge_failed: number;
    thumbs_up: number;
    thumbs_down: number;
    needs_review: number;
    avg: QualityAverages;
    avg_latency_ms: number | null;
  };
  daily: { date: string; total: number; abstained: number; overall: number | null; groundedness: number | null }[];
  flags: { flag: string; count: number }[];
  unanswered: { query: string; count: number; last_asked: string }[];
  guardrails: { stage: string; rule: string; action: string; count: number }[];
  config: {
    evals_enabled: boolean;
    llm_judge: boolean;
    judge_sample_rate: number;
    low_score_threshold: number;
    guardrails_enabled: boolean;
    prompt_injection: string;
    evidence_injection: string;
  };
}

export interface EvaluationRow {
  id: string;
  created_at: string;
  user_email: string | null;
  /** The address, or a pseudonym when the installation hides identities. */
  user: string | null;
  pseudonymized: boolean;
  conversation_id: string | null;
  query: string | null;
  answer: string | null;
  overall: number | null;
  groundedness: number | null;
  relevance: number | null;
  citation_coverage: number | null;
  citation_validity: number | null;
  evidence_count: number;
  evidence_used: number;
  abstained: boolean;
  cached: boolean;
  flags: string[];
  judge_status: "skipped" | "pending" | "done" | "failed";
  judge_model: string;
  judge_rationale: string;
  unsupported_claims: string[];
  latency_ms: number | null;
  feedback: number | null;
  feedback_comment: string | null;
}

export interface GuardrailEventRow {
  id: number;
  created_at: string;
  stage: "input" | "evidence" | "output";
  rule: string;
  action: "block" | "redact" | "flag";
  detail: string;
  query_preview: string | null;
  evaluation_id: string | null;
  user_email: string | null;
  user: string | null;
  pseudonymized: boolean;
}

export async function fetchQualitySummary(days = 7): Promise<QualitySummary | null> {
  return request<QualitySummary | null>(`/api/admin/quality/summary?days=${days}`, { fallback: null });
}

export async function fetchEvaluations(opts: {
  days?: number;
  flag?: string;
  review?: boolean;
  feedback?: 1 | -1;
  limit?: number;
  offset?: number;
} = {}): Promise<EvaluationRow[]> {
  const q = new URLSearchParams({ days: String(opts.days ?? 7), limit: String(opts.limit ?? 50), offset: String(opts.offset ?? 0) });
  if (opts.flag) q.set("flag", opts.flag);
  if (opts.review) q.set("review", "true");
  if (opts.feedback) q.set("feedback", String(opts.feedback));
  return request<EvaluationRow[]>(`/api/admin/quality/evaluations?${q}`, { fallback: [] });
}

export async function fetchGuardrailEvents(days = 7, limit = 50): Promise<GuardrailEventRow[]> {
  return request<GuardrailEventRow[]>(`/api/admin/quality/guardrail-events?days=${days}&limit=${limit}`, { fallback: [] });
}

export interface VersionInfo {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string | null;
  release_date: string | null;
  release_name: string | null;
  /** Commits on the main branch this install does not have yet. */
  commits_behind?: number;
  /** What to run on the server to install the update. */
  update_command?: string;
}

export async function checkVersion(): Promise<VersionInfo | null> {
  try {
    return await request<VersionInfo>("/api/version", { errorMessage: "Version check failed" });
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Transparency: AI notice, privacy notice, acceptable-use policy
// ---------------------------------------------------------------------------

export interface PolicyInfo {
  /** Configured notice; empty means "use the translated default". */
  ai_notice: string;
  privacy_notice_url: string;
  /** Markdown; empty when none is configured. */
  acceptable_use: string;
  policy_version: string;
  /** The installation requires acceptance before asking. */
  required: boolean;
  accepted: boolean;
}

let policyPromise: Promise<PolicyInfo | null> | null = null;

/** The notice and policy for this user. One request per page load, shared. */
export function fetchPolicy(force = false): Promise<PolicyInfo | null> {
  if (!policyPromise || force) {
    policyPromise = request<PolicyInfo | null>("/api/policy", { fallback: null });
  }
  return policyPromise;
}

export async function acceptPolicy(policyVersion: string): Promise<void> {
  await request<unknown>("/api/me/policy-acceptance", {
    method: "POST",
    body: { policy_version: policyVersion },
    errorMessage: "Could not record acceptance",
  });
  policyPromise = null;
}

// ---------------------------------------------------------------------------
// Sign-in
// ---------------------------------------------------------------------------

export interface AuthConfig {
  sso_enabled: boolean;
  provider_label: string | null;
  login_url: string | null;
  api_keys_enabled: boolean;
  bootstrap_admin_configured: boolean;
}

export async function fetchAuthConfig(): Promise<AuthConfig | null> {
  return request<AuthConfig | null>("/api/auth/config", { auth: false, fallback: null });
}

/**
 * End the session. Clears a stored API key (key mode), ends the server-side
 * session (single sign-on), then leaves through the identity provider's
 * sign-out page when it has one.
 */
export async function signOut(): Promise<void> {
  let next = "/setup";
  try {
    const res = await request<{ end_session_url?: string | null }>("/api/auth/logout", { method: "POST", body: {} });
    if (res?.end_session_url) next = res.end_session_url;
  } catch {
    // Already signed out, or the server is unreachable: leave anyway.
  }
  try { localStorage.removeItem("nexus-api-key"); } catch { /* storage unavailable */ }
  window.location.href = next;
}

/** Look up who a pseudonym is. The reason is recorded in the audit log. */
export async function revealIdentity(pseudonym: string, reason: string): Promise<{ email: string; name: string }> {
  return request<{ email: string; name: string }>("/api/admin/privacy/reveal", {
    method: "POST",
    body: { pseudonym, reason },
    errorMessage: "Could not look up this identity",
  });
}

// ---------------------------------------------------------------------------
// Compliance report (administrators)
// ---------------------------------------------------------------------------

export interface ComplianceCheck {
  id: string;
  key: string;
  status: "PASS" | "FAIL" | "N/A";
  current: unknown;
  recommended: unknown;
  reason: string;
  /** Where the setting is changed in the interface; empty when it lives in config.yaml only. */
  link: string;
  from_profile: boolean;
}

export interface ComplianceReport {
  generated_at: string;
  version: string;
  commit: string;
  profile: string;
  strict_ready: boolean;
  checks: ComplianceCheck[];
}

export async function fetchComplianceReport(): Promise<ComplianceReport> {
  return request<ComplianceReport>("/api/admin/compliance/report", { errorMessage: "Failed to load the compliance report" });
}

/** The report as Markdown, for a record of processing. */
export async function fetchComplianceReportMarkdown(): Promise<string> {
  const res = await fetch(`${API_BASE}/api/admin/compliance/report?format=md`, {
    credentials: "include",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new ApiError(`Failed to download the report (${res.status})`, res.status);
  return res.text();
}

// ---------------------------------------------------------------------------
// Personal memory (each person sees only their own)
// ---------------------------------------------------------------------------

export interface MemoryNote {
  id: string;
  content: string;
  created_at: string;
}

export interface MemoryState {
  available: boolean;
  enabled: boolean;
  episodic: boolean;
  max_notes: number;
  max_note_chars: number;
  retention_days: number;
  notes: MemoryNote[];
}

export async function fetchMemory(): Promise<MemoryState> {
  return request<MemoryState>("/api/me/memory", { errorMessage: "Could not load your memory" });
}

export async function setMemoryEnabled(enabled: boolean): Promise<MemoryState> {
  return request<MemoryState>("/api/me/memory", { method: "PUT", body: { enabled }, errorMessage: "Could not change memory" });
}

export async function addMemoryNote(content: string): Promise<MemoryNote> {
  return request<MemoryNote>("/api/me/memory/notes", { method: "POST", body: { content }, errorMessage: "Could not save the note" });
}

export async function deleteMemoryNote(id: string): Promise<void> {
  await request<void>(`/api/me/memory/notes/${id}`, { method: "DELETE", errorMessage: "Could not delete the note" });
}

export async function clearMemory(): Promise<void> {
  await request<void>("/api/me/memory/notes", { method: "DELETE", errorMessage: "Could not delete your notes" });
}
