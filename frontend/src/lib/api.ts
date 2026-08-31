const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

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
  totalEmbeddings: number;
  queriesToday: number;
  activeProjects: number;
}

export interface RecentQuery {
  id: string;
  query: string;
  timestamp: string;
  projectName: string;
}

// --- Mock data for frontend-only rendering ---

export const MOCK_STATS: DashboardStats = {
  totalSources: 24,
  totalEmbeddings: 148_230,
  queriesToday: 312,
  activeProjects: 6,
};

export const MOCK_RECENT_QUERIES: RecentQuery[] = [
  {
    id: "1",
    query: "How do we handle authentication in the API gateway?",
    timestamp: "2 minutes ago",
    projectName: "Backend API",
  },
  {
    id: "2",
    query: "What is the onboarding flow for new team members?",
    timestamp: "15 minutes ago",
    projectName: "HR Docs",
  },
  {
    id: "3",
    query: "Where is the deployment pipeline configured?",
    timestamp: "1 hour ago",
    projectName: "DevOps",
  },
  {
    id: "4",
    query: "What are the rate limits for the search endpoint?",
    timestamp: "2 hours ago",
    projectName: "Backend API",
  },
  {
    id: "5",
    query: "How to set up local development environment?",
    timestamp: "3 hours ago",
    projectName: "Engineering Wiki",
  },
];

export const MOCK_SOURCES: Source[] = [
  {
    id: "1",
    name: "engineering-general",
    type: "slack",
    status: "healthy",
    lastSync: "5 min ago",
    schedule: "Every 15 min",
    documentCount: 12_400,
  },
  {
    id: "2",
    name: "cerebras-knowledge",
    type: "code",
    status: "healthy",
    lastSync: "10 min ago",
    schedule: "Every 30 min",
    documentCount: 3_240,
  },
  {
    id: "3",
    name: "Confluence - Engineering",
    type: "wiki",
    status: "warning",
    lastSync: "2 hours ago",
    schedule: "Every 1 hour",
    documentCount: 8_120,
  },
  {
    id: "4",
    name: "Product Specs",
    type: "custom",
    status: "healthy",
    lastSync: "30 min ago",
    schedule: "Every 2 hours",
    documentCount: 560,
  },
  {
    id: "5",
    name: "support-tickets",
    type: "slack",
    status: "error",
    lastSync: "1 day ago",
    schedule: "Every 15 min",
    documentCount: 45_200,
  },
  {
    id: "6",
    name: "Internal API Docs",
    type: "wiki",
    status: "healthy",
    lastSync: "45 min ago",
    schedule: "Every 1 hour",
    documentCount: 2_100,
  },
];

export const MOCK_PROJECTS: Project[] = [
  {
    id: "proj-1",
    name: "Backend API",
    description: "Core API services and microservices documentation",
    memberCount: 12,
    sourceCount: 8,
  },
  {
    id: "proj-2",
    name: "HR Docs",
    description: "Human resources policies and onboarding materials",
    memberCount: 5,
    sourceCount: 3,
  },
  {
    id: "proj-3",
    name: "DevOps",
    description: "Infrastructure, CI/CD pipelines, and deployment guides",
    memberCount: 8,
    sourceCount: 6,
  },
  {
    id: "proj-4",
    name: "Engineering Wiki",
    description: "Technical documentation and architecture decisions",
    memberCount: 24,
    sourceCount: 12,
  },
  {
    id: "proj-5",
    name: "Product Research",
    description: "User research, feature specs, and competitive analysis",
    memberCount: 7,
    sourceCount: 4,
  },
  {
    id: "proj-6",
    name: "Customer Support",
    description: "Support playbooks, FAQs, and escalation procedures",
    memberCount: 15,
    sourceCount: 5,
  },
];

// --- API functions ---

export async function fetchProjects(): Promise<Project[]> {
  try {
    const res = await fetch(`${API_BASE}/api/projects`);
    if (!res.ok) throw new Error(`Failed to fetch projects: ${res.status}`);
    return res.json();
  } catch {
    // Return mock data when backend is unavailable
    return MOCK_PROJECTS;
  }
}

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
          headers: { "Content-Type": "application/json" },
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
