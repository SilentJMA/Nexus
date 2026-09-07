"use client";

import React, { useState, useEffect, useCallback, useRef, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import SearchBar from "@/components/SearchBar";
import CitationPanel from "@/components/CitationPanel";
import MultiProjectSelector from "@/components/MultiProjectSelector";
import ConversationList from "@/components/ConversationList";
import MarkdownMessage from "@/components/MarkdownMessage";
import { useI18n } from "@/lib/i18n";
import {
  queryKnowledgeBase,
  fetchConversations,
  fetchConversation,
  deleteConversation,
  renameConversation,
  type Citation,
  type ConversationSummary,
} from "@/lib/api";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  error?: string | null;
  errorCode?: string | null;
  status?: string;
}

type RawEvidence = { source_url?: string; source_name?: string; source_type?: string; content?: string; score?: number };

function toCitations(items: RawEvidence[]): Citation[] {
  return items.map((item, idx) => ({
    id: String(idx),
    source_type: (item.source_type === "custom" ? "document" : item.source_type || "other") as Citation["source_type"],
    source_name: item.source_name || "Source",
    url: item.source_url || "",
    snippet: (item.content || "").slice(0, 200),
  }));
}

function parseSSE(
  stream: ReadableStream<Uint8Array>,
  handlers: {
    onConversation: (id: string, title: string) => void;
    onToken: (text: string) => void;
    onEvidence: (citations: Citation[]) => void;
    onStatus: (stage: string) => void;
    onError: (message: string, code?: string) => void;
  },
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
          if (currentEvent === "conversation" && parsed.id) {
            handlers.onConversation(parsed.id, parsed.title || "");
          } else if (currentEvent === "token" && parsed.text) {
            handlers.onToken(parsed.text);
          } else if (currentEvent === "evidence" && parsed.items) {
            handlers.onEvidence(toCitations(parsed.items));
          } else if (currentEvent === "status" && parsed.stage) {
            handlers.onStatus(parsed.stage);
          } else if (currentEvent === "error" && parsed.message) {
            handlers.onError(parsed.message, parsed.code);
          }
        } catch {
          // skip malformed
        }
      }
    }
  })();
}

const STATUS_KEYS: Record<string, string> = {
  planning: "query.status.planning",
  searching: "query.status.searching",
  synthesizing: "query.status.synthesizing",
};

function StatusIndicator({ stage }: { stage: string }) {
  const { t } = useI18n();
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <span className="flex gap-0.5">
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-primary [animation-delay:-0.3s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-primary [animation-delay:-0.15s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-primary" />
      </span>
      {STATUS_KEYS[stage] ? t(STATUS_KEYS[stage]) : stage}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          // clipboard unavailable
        }
      }}
      className="rounded-md px-2 py-1 text-2xs text-muted-foreground hover:bg-secondary hover:text-foreground"
    >
      {copied ? t("common.copied") : t("common.copy")}
    </button>
  );
}

const ERROR_ICONS: Record<string, string> = {
  provider_connection: "🔌",
  provider_timeout: "⏱",
  provider_auth: "🔑",
  provider_rate_limit: "🚦",
  provider_model: "🤖",
  no_provider: "⚙️",
  network: "📡",
};

function QueryError({ code, detail, onRetry }: { code?: string | null; detail: string; onRetry: () => void }) {
  const { t } = useI18n();
  const errorCode = code || "unknown";
  const titleKey = `query.error.${errorCode}`;
  const hintKey = `query.error.${errorCode}.hint`;
  const title = t(titleKey) !== titleKey ? t(titleKey) : t("query.somethingWrong");
  const hint = t(hintKey) !== hintKey ? t(hintKey) : null;
  const icon = ERROR_ICONS[errorCode] || "⚠️";

  return (
    <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
      <p className="font-medium">{icon} {title}</p>
      {hint && <p className="mt-1.5 text-2sm opacity-80">{hint}</p>}
      <details className="mt-2">
        <summary className="cursor-pointer text-2sm opacity-60 hover:opacity-80">{t("query.somethingWrong")}</summary>
        <pre className="mt-1 whitespace-pre-wrap break-all text-2xs font-mono opacity-60">{detail}</pre>
      </details>
      <button
        onClick={onRetry}
        className="mt-2 text-2sm font-medium underline"
      >
        {t("query.tryAgain")}
      </button>
    </div>
  );
}

function MessageBubble({
  message,
  isStreaming,
  onFollowUp,
}: {
  message: ChatMessage;
  isStreaming: boolean;
  onFollowUp: (q: string) => void;
}) {
  const { t } = useI18n();
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[75%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm text-primary-foreground shadow-sm">
          {message.content}
        </div>
      </div>
    );
  }

  const hasBody = Boolean(message.content) || Boolean(message.error);

  return (
    <div className="flex justify-start">
      <div className="flex max-w-[85%] items-start gap-3">
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-bold text-primary">
          N
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          {message.error ? (
            <QueryError
              code={message.errorCode}
              detail={message.error}
              onRetry={() => onFollowUp("__retry__")}
            />
          ) : message.content ? (
            <div className="group rounded-2xl rounded-bl-md border border-border bg-card px-4 py-3 text-card-foreground shadow-sm">
              <MarkdownMessage content={message.content} citations={message.citations} />
              {isStreaming && (
                <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-primary align-middle" />
              )}
              {!isStreaming && (
                <div className="mt-2 flex items-center justify-end gap-1 border-t border-border/60 pt-2 opacity-0 transition-opacity group-hover:opacity-100">
                  <CopyButton text={message.content} />
                </div>
              )}
            </div>
          ) : isStreaming ? (
            <div className="rounded-2xl rounded-bl-md border border-border bg-card px-4 py-3">
              <StatusIndicator stage={message.status || "planning"} />
            </div>
          ) : null}

          {hasBody && !isStreaming && message.citations.length > 0 && (
            <CitationPanel citations={message.citations} collapsible />
          )}
        </div>
      </div>
    </div>
  );
}

const STORAGE_PROJECTS = "nexus-query-projects";

function QueryContent() {
  const { t } = useI18n();
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q") || "";

  const [projectIds, setProjectIds] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_PROJECTS);
      if (raw) return JSON.parse(raw);
      const legacy = localStorage.getItem("nexus-project");
      return legacy ? [legacy] : [];
    } catch {
      return [];
    }
  });
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedCitations, setSelectedCitations] = useState<Citation[]>([]);
  const [historyOpen, setHistoryOpen] = useState(true);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const lastQueryRef = useRef<string>("");

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_PROJECTS, JSON.stringify(projectIds));
    } catch {
      // ignore
    }
  }, [projectIds]);

  const refreshConversations = useCallback(async () => {
    setConversations(await fetchConversations());
  }, []);

  useEffect(() => {
    refreshConversations();
  }, [refreshConversations]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const startNewChat = useCallback(() => {
    setConversationId(null);
    setMessages([]);
    setSelectedCitations([]);
  }, []);

  const openConversation = useCallback(async (id: string) => {
    const detail = await fetchConversation(id);
    if (!detail) return;
    setConversationId(id);
    if (detail.project_ids.length) setProjectIds(detail.project_ids);
    const loaded: ChatMessage[] = detail.messages.map((m) => ({
      id: m.id,
      role: m.role,
      content: m.content,
      citations: toCitations(m.citations),
    }));
    setMessages(loaded);
    const lastAssistant = [...loaded].reverse().find((m) => m.role === "assistant");
    setSelectedCitations(lastAssistant?.citations ?? []);
  }, []);

  const removeConversation = useCallback(
    async (id: string) => {
      try {
        await deleteConversation(id);
        setConversations((prev) => prev.filter((c) => c.id !== id));
        if (id === conversationId) startNewChat();
      } catch {
        // surface silently; list refresh will reconcile
      }
    },
    [conversationId, startNewChat],
  );

  const renameChat = useCallback(async (id: string, title: string) => {
    setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, title } : c)));
    try {
      await renameConversation(id, title);
    } finally {
      refreshConversations();
    }
  }, [refreshConversations]);

  const executeQuery = useCallback(
    async (query: string) => {
      if (query === "__retry__") query = lastQueryRef.current;
      if (!query) return;
      lastQueryRef.current = query;

      const userMsg: ChatMessage = { id: `user-${Date.now()}`, role: "user", content: query, citations: [] };
      const assistantId = `assistant-${Date.now()}`;
      const assistantMsg: ChatMessage = { id: assistantId, role: "assistant", content: "", citations: [], status: "planning" };

      setMessages((prev) => [...prev.filter((m) => !m.error), userMsg, assistantMsg]);
      setIsLoading(true);
      setSelectedCitations([]);

      const patch = (fn: (m: ChatMessage) => ChatMessage) =>
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));

      try {
        const stream = queryKnowledgeBase(query, projectIds, conversationId);
        await parseSSE(stream, {
          onConversation: (id) => setConversationId(id),
          onToken: (text) => patch((m) => ({ ...m, content: m.content + text })),
          onEvidence: (citations) => {
            patch((m) => ({ ...m, citations }));
            setSelectedCitations(citations);
          },
          onStatus: (stage) => patch((m) => ({ ...m, status: stage })),
          onError: (message, code) => patch((m) => ({ ...m, error: message, errorCode: code })),
        });
      } catch (err) {
        const msg = err instanceof Error ? err.message.toLowerCase() : "";
        const isNetwork = err instanceof TypeError || msg.includes("network") || msg.includes("failed to fetch") || msg.includes("load failed");
        const errorCode = isNetwork ? "network" : msg.includes("query failed: 4") ? "provider_auth" : "unknown";
        patch((m) => ({
          ...m,
          error: err instanceof Error ? err.message : t("query.failedAnswer"),
          errorCode,
        }));
      } finally {
        setIsLoading(false);
        refreshConversations();
      }
    },
    [projectIds, conversationId, refreshConversations, t],
  );

  useEffect(() => {
    const c = searchParams.get("c");
    if (c) openConversation(c);
    else if (initialQuery) executeQuery(initialQuery);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const questionCount = messages.filter((m) => m.role === "user").length;

  return (
    <div className="flex h-[calc(100vh-64px)]">
      {/* History sidebar */}
      <aside
        className={`hidden shrink-0 border-r border-border bg-card/40 transition-all md:block ${historyOpen ? "w-64" : "w-0 overflow-hidden border-r-0"}`}
      >
        <ConversationList
          conversations={conversations}
          activeId={conversationId}
          onSelect={openConversation}
          onNew={startNewChat}
          onDelete={removeConversation}
          onRename={renameChat}
        />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setHistoryOpen((o) => !o)}
              title={historyOpen ? t("query.hideHistory") : t("query.showHistory")}
              className="hidden rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground md:block"
            >
              <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25h16.5" />
              </svg>
            </button>
            <h1 className="text-sm font-semibold text-foreground">{t("nav.knowledgeBase")}</h1>
            {questionCount > 0 && (
              <span className="rounded-full bg-primary/10 px-2 py-0.5 text-2xs font-medium text-primary">
                {t("dash.questions", { n: questionCount })}
              </span>
            )}
          </div>
          <MultiProjectSelector value={projectIds} onChange={setProjectIds} />
        </div>

        <div className="flex min-h-0 flex-1">
          {/* Chat area */}
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="flex-1 overflow-y-auto px-4 py-4 sm:px-6">
              {messages.length === 0 ? (
                <EmptyState onAsk={executeQuery} />
              ) : (
                <div className="mx-auto max-w-3xl space-y-5">
                  {messages.map((msg, i) => (
                    <MessageBubble
                      key={msg.id}
                      message={msg}
                      isStreaming={isLoading && i === messages.length - 1}
                      onFollowUp={executeQuery}
                    />
                  ))}
                  <div ref={messagesEndRef} />
                </div>
              )}
            </div>

            <div className="border-t border-border bg-background px-4 py-4 sm:px-6">
              <div className="mx-auto max-w-3xl">
                <SearchBar
                  onSubmit={executeQuery}
                  disabled={isLoading}
                  placeholder={messages.length ? t("query.followupPlaceholder") : t("dash.askPlaceholder")}
                  variant="chat"
                />
                <p className="mt-2 text-center text-2xs text-muted-foreground">
                  {t("query.inputHint")}
                </p>
              </div>
            </div>
          </div>

          {selectedCitations.length > 0 && (
            <div className="hidden w-72 shrink-0 overflow-y-auto border-l border-border p-4 xl:block">
              <CitationPanel citations={selectedCitations} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function EmptyState({ onAsk }: { onAsk: (q: string) => void }) {
  const { t } = useI18n();
  const suggestions = [
    t("query.empty.s1"),
    t("query.empty.s2"),
    t("query.empty.s3"),
    t("query.empty.s4"),
  ];
  return (
    <div className="flex h-full flex-col items-center justify-center gap-5 px-4">
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10">
        <svg className="h-7 w-7 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3H12m-9.75 1.51c0 1.6 1.123 2.994 2.707 3.227 1.087.16 2.185.283 3.293.369V21l4.076-4.076a1.526 1.526 0 0 1 1.037-.443 48.282 48.282 0 0 0 5.68-.494c1.584-.233 2.707-1.626 2.707-3.228V6.741c0-1.602-1.123-2.995-2.707-3.228A48.394 48.394 0 0 0 12 3c-2.392 0-4.744.175-7.043.513C3.373 3.746 2.25 5.14 2.25 6.741v6.018Z" />
        </svg>
      </div>
      <div className="text-center">
        <p className="text-base font-semibold text-foreground">{t("query.empty.title")}</p>
        <p className="mt-1 text-2sm text-muted-foreground">
          {t("query.empty.subtitle")}
        </p>
      </div>
      <div className="grid w-full max-w-xl gap-2 sm:grid-cols-2">
        {suggestions.map((q) => (
          <button
            key={q}
            onClick={() => onAsk(q)}
            className="rounded-xl border border-border bg-card px-3.5 py-2.5 text-left text-2sm text-foreground transition-colors hover:border-primary/40 hover:bg-primary/5"
          >
            {q}
          </button>
        ))}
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
