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

export interface Source {
  id: string;
  name: string;
  type: "slack" | "code" | "wiki" | "custom";
  status: "healthy" | "warning" | "error";
  lastSync: string;
  schedule: string;
  documentCount: number;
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
// Mock data (fallback when backend is unavailable)
// ---------------------------------------------------------------------------

export const MOCK_STATS: DashboardStats = {
  totalSources: 6,
  totalDocuments: 0,
  totalProjects: 6,
  sourceHealth: [
    { id: "1", name: "engineering-general", type: "slack", status: "healthy", last_sync_at: null },
    { id: "2", name: "nexus-platform", type: "code", status: "healthy", last_sync_at: null },
    { id: "3", name: "Confluence - Engineering", type: "wiki", status: "warning", last_sync_at: null },
    { id: "4", name: "support-tickets", type: "slack", status: "error", last_sync_at: null },
  ],
};

export const MOCK_RECENT_QUERIES: RecentQuery[] = [
  { id: "1", query: "How do we handle authentication in the API gateway?", timestamp: "2 minutes ago", projectName: "Backend API" },
  { id: "2", query: "What is the onboarding flow for new team members?", timestamp: "15 minutes ago", projectName: "HR Docs" },
  { id: "3", query: "Where is the deployment pipeline configured?", timestamp: "1 hour ago", projectName: "DevOps" },
  { id: "4", query: "What are the rate limits for the search endpoint?", timestamp: "2 hours ago", projectName: "Backend API" },
  { id: "5", query: "How to set up local development environment?", timestamp: "3 hours ago", projectName: "Engineering Wiki" },
];

export const MOCK_SOURCES: Source[] = [
  { id: "1", name: "engineering-general", type: "slack", status: "healthy", lastSync: "5 min ago", schedule: "Every 15 min", documentCount: 12_400 },
  { id: "2", name: "nexus-platform", type: "code", status: "healthy", lastSync: "10 min ago", schedule: "Every 30 min", documentCount: 3_240 },
  { id: "3", name: "Confluence - Engineering", type: "wiki", status: "warning", lastSync: "2 hours ago", schedule: "Every 1 hour", documentCount: 8_120 },
  { id: "4", name: "Product Specs", type: "custom", status: "healthy", lastSync: "30 min ago", schedule: "Every 2 hours", documentCount: 560 },
  { id: "5", name: "support-tickets", type: "slack", status: "error", lastSync: "1 day ago", schedule: "Every 15 min", documentCount: 45_200 },
  { id: "6", name: "Internal API Docs", type: "wiki", status: "healthy", lastSync: "45 min ago", schedule: "Every 1 hour", documentCount: 2_100 },
];

export const MOCK_PROJECTS: Project[] = [
  { id: "proj-1", name: "Backend API", description: "Core API services and microservices documentation", memberCount: 12, sourceCount: 8 },
  { id: "proj-2", name: "HR Docs", description: "Human resources policies and onboarding materials", memberCount: 5, sourceCount: 3 },
  { id: "proj-3", name: "DevOps", description: "Infrastructure, CI/CD pipelines, and deployment guides", memberCount: 8, sourceCount: 6 },
  { id: "proj-4", name: "Engineering Wiki", description: "Technical documentation and architecture decisions", memberCount: 24, sourceCount: 12 },
  { id: "proj-5", name: "Product Research", description: "User research, feature specs, and competitive analysis", memberCount: 7, sourceCount: 4 },
  { id: "proj-6", name: "Customer Support", description: "Support playbooks, FAQs, and escalation procedures", memberCount: 15, sourceCount: 5 },
];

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
    return MOCK_STATS;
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
    }));
  } catch {
    return MOCK_SOURCES;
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
  };
}

export async function updateSource(id: string, body: { name?: string; sync_schedule?: string }): Promise<Source> {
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
  };
}

export async function deleteSource(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sources/${id}`, {
    method: "DELETE",
    headers: apiHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete source");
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
    return MOCK_PROJECTS;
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
    return MOCK_RECENT_QUERIES;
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
// Query (SSE streaming)
// ---------------------------------------------------------------------------

export function queryKnowledgeBase(
  query: string,
  projectId: string
): ReadableStream<Uint8Array> {
  const controller = new AbortController();

  const stream = new ReadableStream<Uint8Array>({
    async start(streamController) {
      try {
        const res = await fetch(`${API_BASE}/api/query`, {
          method: "POST",
          headers: apiHeaders(),
          body: JSON.stringify({ query, project_id: projectId }),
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
