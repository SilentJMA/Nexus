"use client";

import React, { useState, useEffect, useCallback, useRef, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import SearchBar from "@/components/SearchBar";
import CitationPanel from "@/components/CitationPanel";
import ProjectSelector from "@/components/ProjectSelector";
import { queryKnowledgeBase, type Citation } from "@/lib/api";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  error?: string | null;
  status?: string;
}

function parseSSE(
  stream: ReadableStream<Uint8Array>,
  onToken: (text: string) => void,
  onEvidence: (citations: Citation[]) => void,
  onStatus: (stage: string) => void,
  onError: (message: string) => void,
) {
  return (async () => {
    const reader = stream.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let currentEvent = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (line.startsWith("event: ")) {
          currentEvent = line.slice(7).trim();
          continue;
        }
        if (!line.startsWith("data: ")) continue;
        const data = line.slice(6);
        if (data === "[DONE]") continue;

        try {
          const parsed = JSON.parse(data);

          if (currentEvent === "token" && parsed.text) {
            onToken(parsed.text);
          } else if (currentEvent === "evidence" && parsed.items) {
            const mapped: Citation[] = parsed.items.map(
              (item: { source_url?: string; source_name?: string; source_type?: string; content?: string; score?: number }, idx: number) => ({
                id: String(idx),
                source_type: (item.source_type === "custom" ? "document" : item.source_type || "other") as Citation["source_type"],
                source_name: item.source_name || "Source",
                url: item.source_url || "",
                snippet: (item.content || "").slice(0, 200),
              })
            );
            onEvidence(mapped);
          } else if (currentEvent === "status" && parsed.stage) {
            onStatus(parsed.stage);
          } else if (currentEvent === "error" && parsed.message) {
            onError(parsed.message);
          }

          if (parsed.type === "token" && parsed.content) {
            onToken(parsed.content);
          } else if (parsed.type === "citations") {
            onEvidence(parsed.citations);
          }
        } catch {
          // skip malformed
        }
      }
    }
  })();
}

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const regex = /(\*\*(.+?)\*\*|`(.+?)`|_(.+?)_)/g;
  let lastIndex = 0;
  let match;
  let key = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    if (match[2]) {
      parts.push(<strong key={key++} className="font-semibold">{match[2]}</strong>);
    } else if (match[3]) {
      parts.push(<code key={key++} className="rounded bg-secondary px-1 py-0.5 text-2sm font-mono">{match[3]}</code>);
    } else if (match[4]) {
      parts.push(<em key={key++}>{match[4]}</em>);
    }
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

function StatusIndicator({ stage }: { stage: string }) {
  const labels: Record<string, string> = {
    planning: "Planning search strategy...",
    searching: "Searching knowledge base...",
    synthesizing: "Generating answer...",
  };
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
      {labels[stage] || stage}
    </div>
  );
}

function MessageBubble({ message, isStreaming }: { message: ChatMessage; isStreaming: boolean }) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="max-w-[75%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm text-primary-foreground">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start">
      <div className="max-w-[85%] space-y-3">
        <div className="flex items-start gap-3">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-bold text-primary">
            N
          </div>
          <div className="min-w-0 space-y-2">
            {message.error ? (
              <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
                {message.error}
              </div>
            ) : message.content ? (
              <div className="rounded-2xl rounded-bl-md bg-card border border-border px-4 py-3 text-sm leading-relaxed text-card-foreground">
                {message.content.split("\n").map((paragraph, i) => (
                  <p key={i} className={paragraph ? "mb-2 last:mb-0" : "mb-2"}>
                    {paragraph ? renderInlineMarkdown(paragraph) : " "}
                  </p>
                ))}
                {isStreaming && (
                  <span className="inline-block h-4 w-1.5 animate-pulse bg-primary align-middle rounded-sm" />
                )}
              </div>
            ) : isStreaming && message.status ? (
              <div className="rounded-2xl rounded-bl-md bg-card border border-border px-4 py-3">
                <StatusIndicator stage={message.status} />
              </div>
            ) : isStreaming ? (
              <div className="rounded-2xl rounded-bl-md bg-card border border-border px-4 py-3">
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
                  Thinking...
                </div>
              </div>
            ) : null}

            {message.citations.length > 0 && (
              <CitationPanel citations={message.citations} collapsible />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function QueryContent() {
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q") || "";

  const [projectId, setProjectId] = useState(() => {
    try {
      return localStorage.getItem("nexus-project") || "";
    } catch {
      return "";
    }
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedCitations, setSelectedCitations] = useState<Citation[]>([]);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, scrollToBottom]);

  const executeQuery = useCallback(
    async (query: string) => {
      const userMsg: ChatMessage = {
        id: `user-${Date.now()}`,
        role: "user",
        content: query,
        citations: [],
      };
      const assistantId = `assistant-${Date.now()}`;
      const assistantMsg: ChatMessage = {
        id: assistantId,
        role: "assistant",
        content: "",
        citations: [],
        status: "planning",
      };

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setIsLoading(true);
      setSelectedCitations([]);

      try {
        const stream = queryKnowledgeBase(query, projectId);

        await parseSSE(
          stream,
          (text) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + text } : m
              )
            );
          },
          (citations) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, citations } : m
              )
            );
            setSelectedCitations(citations);
          },
          (stage) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, status: stage } : m
              )
            );
          },
          (message) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, error: message } : m
              )
            );
          },
        );
      } catch (err) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, error: err instanceof Error ? err.message : "Failed to get answer" }
              : m
          )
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
    <div className="flex h-[calc(100vh-64px)] flex-col">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-border px-6 py-3">
        <div className="flex items-center gap-2">
          <h1 className="text-sm font-semibold text-foreground">Knowledge Base</h1>
          <span className="rounded-full bg-primary/10 px-2 py-0.5 text-2xs font-medium text-primary">
            {messages.filter((m) => m.role === "user").length} questions
          </span>
        </div>
        <ProjectSelector value={projectId} onChange={setProjectId} />
      </div>

      <div className="flex min-h-0 flex-1">
        {/* Chat area */}
        <div className="flex min-w-0 flex-1 flex-col">
          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-6 py-4">
            {messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-4">
                <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10">
                  <svg className="h-7 w-7 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3H12m-9.75 1.51c0 1.6 1.123 2.994 2.707 3.227 1.087.16 2.185.283 3.293.369V21l4.076-4.076a1.526 1.526 0 0 1 1.037-.443 48.282 48.282 0 0 0 5.68-.494c1.584-.233 2.707-1.626 2.707-3.228V6.741c0-1.602-1.123-2.995-2.707-3.228A48.394 48.394 0 0 0 12 3c-2.392 0-4.744.175-7.043.513C3.373 3.746 2.25 5.14 2.25 6.741v6.018Z" />
                  </svg>
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-foreground">Ask your knowledge base</p>
                  <p className="mt-1 text-2sm text-muted-foreground">
                    Search across all your documents, code, and conversations
                  </p>
                </div>
                <div className="mt-2 flex flex-wrap justify-center gap-2">
                  {["What is the architecture?", "How does authentication work?", "What APIs are available?"].map((q) => (
                    <button
                      key={q}
                      onClick={() => executeQuery(q)}
                      className="rounded-full border border-border bg-card px-3 py-1.5 text-2sm text-muted-foreground transition-colors hover:border-primary/30 hover:text-foreground"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="mx-auto max-w-3xl space-y-4">
                {messages.map((msg) => (
                  <MessageBubble
                    key={msg.id}
                    message={msg}
                    isStreaming={isLoading && msg.id === messages[messages.length - 1]?.id}
                  />
                ))}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>

          {/* Input */}
          <div className="border-t border-border bg-background px-6 py-4">
            <div className="mx-auto max-w-3xl">
              <SearchBar
                onSubmit={executeQuery}
                disabled={isLoading}
                placeholder="Ask a follow-up question..."
                variant="chat"
              />
            </div>
          </div>
        </div>

        {/* Side panel for latest citations */}
        {selectedCitations.length > 0 && (
          <div className="hidden w-72 shrink-0 overflow-y-auto border-l border-border p-4 xl:block">
            <CitationPanel citations={selectedCitations} />
          </div>
        )}
      </div>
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
