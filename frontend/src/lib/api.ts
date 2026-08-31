const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface Project {
  id: string;
  name: string;
  description?: string;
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

export async function fetchProjects(): Promise<Project[]> {
  const res = await fetch(`${API_BASE}/api/projects`);
  if (!res.ok) {
    throw new Error(`Failed to fetch projects: ${res.status}`);
  }
  return res.json();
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
