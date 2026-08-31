"use client";

import { useState, useEffect, useCallback, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import SearchBar from "@/components/SearchBar";
import AnswerPanel from "@/components/AnswerPanel";
import CitationPanel from "@/components/CitationPanel";
import ProjectSelector from "@/components/ProjectSelector";
import { queryKnowledgeBase, type Citation } from "@/lib/api";

function QueryContent() {
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q") || "";

  const [projectId, setProjectId] = useState(() => {
    try {
      return localStorage.getItem("cerebras-kb-project") || "";
    } catch {
      return "";
    }
  });
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const executeQuery = useCallback(
    async (query: string) => {
      setAnswer("");
      setCitations([]);
      setError(null);
      setIsLoading(true);

      try {
        const stream = queryKnowledgeBase(query, projectId);
        const reader = stream.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (!line.startsWith("data: ")) continue;
            const data = line.slice(6);
            if (data === "[DONE]") continue;

            try {
              const parsed = JSON.parse(data);
              if (parsed.type === "token") {
                setAnswer((prev) => prev + parsed.content);
              } else if (parsed.type === "citations") {
                setCitations(parsed.citations);
              } else if (parsed.type === "error") {
                setError(parsed.message);
              }
            } catch {
              // Skip malformed SSE data
            }
          }
        }
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to get answer"
        );
      } finally {
        setIsLoading(false);
      }
    },
    [projectId]
  );

  useEffect(() => {
    if (initialQuery) {
      executeQuery(initialQuery);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="mx-auto max-w-7xl px-4 py-6">
      <div className="mb-6 flex items-center gap-4">
        <div className="flex-1">
          <SearchBar
            onSubmit={executeQuery}
            disabled={isLoading}
            placeholder="Ask a follow-up question..."
          />
        </div>
        <ProjectSelector value={projectId} onChange={setProjectId} />
      </div>

      <div className="flex gap-6">
        <div className="min-w-0 flex-1">
          <AnswerPanel
            answer={answer}
            isLoading={isLoading}
            error={error}
          />
          {!answer && !isLoading && !error && (
            <div className="py-16 text-center text-sm text-gray-400 dark:text-gray-500">
              Ask a question to get started
            </div>
          )}
        </div>

        <div className="hidden w-80 shrink-0 lg:block">
          <div className="sticky top-20">
            <CitationPanel citations={citations} />
          </div>
        </div>
      </div>

      {citations.length > 0 && (
        <div className="mt-6 lg:hidden">
          <CitationPanel citations={citations} />
        </div>
      )}
    </div>
  );
}

export default function QueryPage() {
  return (
    <Suspense>
      <QueryContent />
    </Suspense>
  );
}
