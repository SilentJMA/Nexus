"use client";

import React, { useState, useEffect, useCallback, useRef, useMemo, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import SearchBar from "@/components/SearchBar";
import MultiProjectSelector from "@/components/MultiProjectSelector";
import ConversationList from "@/components/ConversationList";
import MarkdownMessage from "@/components/MarkdownMessage";
import AiNotice from "@/components/AiNotice";
import { sourceTypeMeta } from "@/lib/sourceType";
import { useI18n } from "@/lib/i18n";
import {
  queryKnowledgeBase,
  fetchConversations,
  fetchConversation,
  deleteConversation, deleteAllConversations,
  renameConversation,
  deleteMessages,
  submitFeedback,
  type Citation,
  type ConversationSummary,
} from "@/lib/api";

interface ChatMessage {
  id: string;
  serverMessageId?: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  error?: string | null;
  errorCode?: string | null;
  status?: string;
  statusDetail?: Record<string, unknown>;
  related?: string[];
  /** Server-side evaluation of this answer; the handle for thumbs up / down. */
  evaluationId?: string | null;
  feedback?: number | null;
}

type RawEvidence = {
  source_url?: string; source_name?: string; source_type?: string; content?: string; score?: number;
  page_start?: number; page_end?: number; slide_start?: number; slide_end?: number;
};

/** A PDF opens at the cited page: drop the chunk marker and add #page=N. */
function citationUrl(item: RawEvidence): string {
  const url = item.source_url || "";
  if (!item.page_start || !/^https?:/i.test(url)) return url;
  const base = url.replace(/#.*$/, "");
  return /\.pdf$/i.test(base) ? `${base}#page=${item.page_start}` : url;
}

function toCitations(items: RawEvidence[]): Citation[] {
  return items.map((item, idx) => ({
    id: String(idx),
    source_type: (item.source_type === "custom" ? "document" : item.source_type || "other") as Citation["source_type"],
    source_name: item.source_name || "Source",
    url: citationUrl(item),
    snippet: (item.content || "").slice(0, 200),
    page_start: item.page_start,
    page_end: item.page_end,
    slide_start: item.slide_start,
    slide_end: item.slide_end,
  }));
}

function parseSSE(
  stream: ReadableStream<Uint8Array>,
  handlers: {
    onConversation: (id: string, title: string) => void;
    onToken: (text: string) => void;
    onEvidence: (citations: Citation[]) => void;
    onStatus: (stage: string, detail?: Record<string, unknown>) => void;
    onError: (message: string, code?: string) => void;
    onRelated: (questions: string[]) => void;
    onEvaluation?: (id: string) => void;
    /** Hands back a function that stops reading (and so cancels the request). */
    onCancelable?: (cancel: () => void) => void;
  },
) {
  return (async () => {
    const reader = stream.getReader();
    handlers.onCancelable?.(() => { reader.cancel().catch(() => {}); });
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
            handlers.onStatus(parsed.stage, parsed.detail);
          } else if (currentEvent === "error" && parsed.message) {
            handlers.onError(parsed.message, parsed.code);
          } else if (currentEvent === "related" && parsed.questions) {
            handlers.onRelated(parsed.questions);
          } else if (currentEvent === "evaluation" && parsed.id) {
            handlers.onEvaluation?.(parsed.id);
          }
        } catch {
          // skip malformed
        }
      }
    }
  })();
}

// ---------------------------------------------------------------------------
// Search Steps
// ---------------------------------------------------------------------------

const STEP_ORDER = ["planning", "searching", "reading", "reranking", "synthesizing", "cached"] as const;
type StepStage = (typeof STEP_ORDER)[number];

interface StepInfo {
  stage: StepStage;
  detail?: Record<string, unknown>;
  done: boolean;
}

function SearchSteps({ currentStage, detail, isComplete }: { currentStage: string; detail?: Record<string, unknown>; isComplete: boolean }) {
  const { t } = useI18n();

  const steps = useMemo(() => {
    if (currentStage === "cached") {
      return [{ stage: "cached" as StepStage, detail, done: isComplete }];
    }
    const idx = STEP_ORDER.indexOf(currentStage as StepStage);
    const visible: StepInfo[] = [];
    for (let i = 0; i <= Math.max(idx, 0); i++) {
      const s = STEP_ORDER[i];
      if (s === "cached") continue;
      visible.push({ stage: s, detail: s === currentStage ? detail : undefined, done: i < idx || isComplete });
    }
    return visible;
  }, [currentStage, detail, isComplete]);

  if (isComplete && steps.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-2 text-2xs text-muted-foreground">
      {steps.map((step, i) => {
        const label = t(`query.step.${step.stage}`);
        const detailStr = step.stage === "searching" && step.detail?.retriever_count
          ? ` (${step.detail.retriever_count})`
          : step.stage === "reading" && step.detail?.result_count
            ? ` (${step.detail.result_count})`
            : "";
        const isActive = !step.done && i === steps.length - 1;
        return (
          <React.Fragment key={step.stage}>
            {i > 0 && <span className="text-border">›</span>}
            <span className={`inline-flex items-center gap-1 ${isActive ? "text-primary font-medium" : step.done ? "text-muted-foreground" : ""}`}>
              {step.done ? (
                <svg className="h-3 w-3 text-emerald-500" viewBox="0 0 16 16" fill="currentColor">
                  <path fillRule="evenodd" d="M12.416 3.376a.75.75 0 0 1 .208 1.04l-5 7.5a.75.75 0 0 1-1.154.114l-3-3a.75.75 0 0 1 1.06-1.06l2.353 2.353 4.493-6.74a.75.75 0 0 1 1.04-.207Z" clipRule="evenodd" />
                </svg>
              ) : isActive ? (
                <span className="flex gap-0.5">
                  <span className="h-1 w-1 animate-bounce rounded-full bg-primary [animation-delay:-0.3s]" />
                  <span className="h-1 w-1 animate-bounce rounded-full bg-primary [animation-delay:-0.15s]" />
                  <span className="h-1 w-1 animate-bounce rounded-full bg-primary" />
                </span>
              ) : null}
              {label}{detailStr}
            </span>
          </React.Fragment>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sources chip row
// ---------------------------------------------------------------------------

function SourcesChipRow({ citations }: { citations: Citation[] }) {
  const { t } = useI18n();
  if (citations.length === 0) return null;

  const grouped = useMemo(() => {
    const map = new Map<string, { citation: Citation; count: number }>();
    for (const c of citations) {
      const baseUrl = (c.url || "").replace(/#chunk-\d+$/, "").replace(/#summary$/, "");
      const key = c.source_name + baseUrl;
      const existing = map.get(key);
      if (existing) {
        existing.count++;
      } else {
        map.set(key, { citation: { ...c, url: baseUrl }, count: 1 });
      }
    }
    return Array.from(map.values());
  }, [citations]);

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-2xs font-medium text-muted-foreground">
        {t("query.sources", { n: grouped.length })}
      </span>
      {grouped.slice(0, 8).map(({ citation: c, count }, i) => {
        const meta = sourceTypeMeta(c.source_type);
        return (
          <a
            key={`${c.id}-${i}`}
            href={c.url || undefined}
            target="_blank"
            rel="noopener noreferrer"
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-2xs font-medium transition-colors hover:opacity-80 ${meta.tint}`}
          >
            {meta.icon("h-3 w-3")}
            <span className="max-w-[120px] truncate">{c.source_name}</span>
          </a>
        );
      })}
      {grouped.length > 8 && (
        <span className="text-2xs text-muted-foreground">+{grouped.length - 8}</span>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Strip RELATED block from streamed content (catches LLM format variations)
// ---------------------------------------------------------------------------

function stripRelatedBlock(text: string): string {
  const idx = text.search(/\n*-{0,3}RELATED-{2,3}\s*/i);
  return idx !== -1 ? text.slice(0, idx).trimEnd() : text;
}

// ---------------------------------------------------------------------------
// Related follow-up chips
// ---------------------------------------------------------------------------

function RelatedChips({ questions, onAsk }: { questions: string[]; onAsk: (q: string) => void }) {
  const { t } = useI18n();
  if (questions.length === 0) return null;

  return (
    <div className="space-y-1.5">
      <span className="text-2xs font-medium text-muted-foreground">{t("query.relatedQuestions")}</span>
      <div className="flex flex-wrap gap-1.5">
        {questions.map((q) => (
          <button
            key={q}
            onClick={() => onAsk(q)}
            className="rounded-lg border border-border bg-card px-3 py-1.5 text-start text-2sm text-foreground transition-colors hover:border-primary/40 hover:bg-primary/5"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Error display
// ---------------------------------------------------------------------------

const ERROR_ICONS: Record<string, string> = {
  provider_connection: "🔌",
  provider_timeout: "⏱",
  provider_auth: "🔑",
  provider_rate_limit: "🚦",
  provider_model: "🤖",
  no_provider: "⚙️",
  network: "📡",
  guardrail_blocked: "🛡️",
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
      <button onClick={onRetry} className="mt-2 text-2sm font-medium underline">
        {t("query.tryAgain")}
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Copy button
// ---------------------------------------------------------------------------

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
        } catch { /* clipboard unavailable */ }
      }}
      className="rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
      title={copied ? t("common.copied") : t("common.copy")}
    >
      {copied ? (
        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
        </svg>
      ) : (
        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M15.666 3.888A2.25 2.25 0 0 0 13.5 2.25h-3c-1.03 0-1.9.693-2.166 1.638m7.332 0c.055.194.084.4.084.612v0a.75.75 0 0 1-.75.75H9.75a.75.75 0 0 1-.75-.75v0c0-.212.03-.418.084-.612m7.332 0c.646.049 1.288.11 1.927.184 1.1.128 1.907 1.077 1.907 2.185V19.5a2.25 2.25 0 0 1-2.25 2.25H6.75A2.25 2.25 0 0 1 4.5 19.5V6.257c0-1.108.806-2.057 1.907-2.185a48.208 48.208 0 0 1 1.927-.184" />
        </svg>
      )}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Feedback (thumbs up / down)
// ---------------------------------------------------------------------------

function FeedbackButtons({ evaluationId, initial }: { evaluationId: string; initial?: number | null }) {
  const { t } = useI18n();
  const [rating, setRating] = useState<number | null>(initial ?? null);

  const rate = async (value: 1 | -1) => {
    const next = rating === value ? 0 : value; // clicking the active thumb clears it
    const previous = rating;
    setRating(next === 0 ? null : next);
    try {
      await submitFeedback(evaluationId, next as 1 | -1 | 0);
    } catch {
      setRating(previous);
    }
  };

  const base = "rounded-md p-1 hover:bg-secondary";
  return (
    <>
      <button
        onClick={() => rate(1)}
        aria-pressed={rating === 1}
        title={t("query.feedback.helpful")}
        className={`${base} ${rating === 1 ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground hover:text-foreground"}`}
      >
        <svg className="h-3.5 w-3.5" fill={rating === 1 ? "currentColor" : "none"} viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M6.633 10.25c.806 0 1.533-.446 2.031-1.08a9.041 9.041 0 0 1 2.861-2.4c.723-.384 1.35-.956 1.653-1.715a4.498 4.498 0 0 0 .322-1.672V2.75a.75.75 0 0 1 .75-.75 2.25 2.25 0 0 1 2.25 2.25c0 1.152-.26 2.243-.723 3.218-.266.558.107 1.282.725 1.282h3.126c1.026 0 1.945.694 2.054 1.715.045.422.068.85.068 1.285a11.95 11.95 0 0 1-2.649 7.521c-.388.482-.987.729-1.605.729H13.48c-.483 0-.964-.078-1.423-.23l-3.114-1.04a4.501 4.501 0 0 0-1.423-.23H5.904m10.598-9.75H14.25M5.904 18.5c.083.205.173.405.27.602.197.4-.078.898-.523.898h-.908c-.889 0-1.713-.518-1.972-1.368a12 12 0 0 1-.521-3.507c0-1.553.295-3.036.831-4.398C3.387 9.953 4.167 9.5 5 9.5h1.053c.472 0 .745.556.5.96a8.958 8.958 0 0 0-1.302 4.665c0 1.194.232 2.333.654 3.375Z" />
        </svg>
      </button>
      <button
        onClick={() => rate(-1)}
        aria-pressed={rating === -1}
        title={t("query.feedback.notHelpful")}
        className={`${base} ${rating === -1 ? "text-destructive" : "text-muted-foreground hover:text-foreground"}`}
      >
        <svg className="h-3.5 w-3.5" fill={rating === -1 ? "currentColor" : "none"} viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M7.498 15.25H4.372c-1.026 0-1.945-.694-2.054-1.715a12.137 12.137 0 0 1-.068-1.285c0-2.848.992-5.464 2.649-7.521C5.287 4.247 5.886 4 6.504 4h4.016a4.5 4.5 0 0 1 1.423.23l3.114 1.04a4.5 4.5 0 0 0 1.423.23h1.294M7.498 15.25c.618 0 .991.724.725 1.282A7.471 7.471 0 0 0 7.5 19.75 2.25 2.25 0 0 0 9.75 22a.75.75 0 0 0 .75-.75v-.633c0-.573.11-1.14.322-1.672.304-.76.93-1.33 1.653-1.715a9.04 9.04 0 0 0 2.86-2.4c.498-.634 1.226-1.08 2.032-1.08h.384m-10.253 1.5H9.7m8.075-9.75c.01.05.027.1.05.148.593 1.2.925 2.55.925 3.977 0 1.487-.36 2.89-.999 4.125m.023-8.25c-.076-.365.183-.75.575-.75h.908c.889 0 1.713.518 1.972 1.368.339 1.11.521 2.287.521 3.507 0 1.553-.295 3.036-.831 4.398-.306.774-1.086 1.227-1.918 1.227h-1.053c-.472 0-.745-.556-.5-.96a8.95 8.95 0 0 0 .303-.54" />
        </svg>
      </button>
    </>
  );
}

// ---------------------------------------------------------------------------
// Answer turn (answer-first layout)
// ---------------------------------------------------------------------------

function AnswerTurn({
  userMsg,
  assistantMsg,
  isStreaming,
  onFollowUp,
  onEdit,
  onDelete,
  conversationId,
}: {
  userMsg: ChatMessage;
  assistantMsg: ChatMessage | null;
  isStreaming: boolean;
  onFollowUp: (q: string) => void;
  onEdit: (msgId: string, newText: string) => void;
  onDelete: (msgId: string) => void;
  conversationId: string | null;
}) {
  const { t } = useI18n();
  const [isEditing, setIsEditing] = useState(false);
  const [editText, setEditText] = useState(userMsg.content);
  const editRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (isEditing && editRef.current) {
      editRef.current.focus();
      editRef.current.setSelectionRange(editRef.current.value.length, editRef.current.value.length);
    }
  }, [isEditing]);

  const hasAnswer = assistantMsg && (assistantMsg.content || assistantMsg.error);
  const showSteps = assistantMsg && !assistantMsg.error;

  return (
    <article className="group/turn">
      {/* User query bubble */}
      <div className="flex justify-end">
        {isEditing ? (
          <div className="w-full max-w-[85%] space-y-2">
            <textarea
              ref={editRef}
              value={editText}
              onChange={(e) => setEditText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  if (editText.trim() && editText.trim() !== userMsg.content) {
                    setIsEditing(false);
                    onEdit(userMsg.id, editText.trim());
                  }
                }
                if (e.key === "Escape") {
                  setIsEditing(false);
                  setEditText(userMsg.content);
                }
              }}
              className="form-input w-full resize-none text-base"
              rows={2}
            />
            <div className="flex gap-2">
              <button
                onClick={() => {
                  if (editText.trim() && editText.trim() !== userMsg.content) {
                    setIsEditing(false);
                    onEdit(userMsg.id, editText.trim());
                  }
                }}
                className="rounded-lg bg-primary px-3 py-1 text-2sm font-medium text-primary-foreground hover:bg-primary/90"
              >
                {t("query.editSubmit")}
              </button>
              <button
                onClick={() => { setIsEditing(false); setEditText(userMsg.content); }}
                className="rounded-lg px-3 py-1 text-2sm text-muted-foreground hover:bg-secondary"
              >
                {t("common.cancel")}
              </button>
            </div>
          </div>
        ) : (
          <div className="group/q relative max-w-[85%]">
            <div className="rounded-2xl rounded-ee-md bg-secondary px-4 py-2.5 text-sm text-foreground">
              {userMsg.content}
            </div>
            {!isStreaming && conversationId && (
              <div className="absolute -start-16 top-1 flex items-center gap-0.5 opacity-0 transition-opacity group-hover/q:opacity-100">
                <button
                  onClick={() => { setEditText(userMsg.content); setIsEditing(true); }}
                  className="rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
                  title={t("query.editQuestion")}
                >
                  <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L10.582 16.07a4.5 4.5 0 0 1-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 0 1 1.13-1.897l8.932-8.931Z" />
                  </svg>
                </button>
                <button
                  onClick={() => onDelete(userMsg.id)}
                  className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                  title={t("query.deleteQA")}
                >
                  <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                  </svg>
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Search steps */}
      {showSteps && assistantMsg.status && (
        <div className="mt-2">
          <SearchSteps
            currentStage={assistantMsg.status}
            detail={assistantMsg.statusDetail}
            isComplete={!isStreaming && Boolean(assistantMsg.content)}
          />
        </div>
      )}

      {/* Sources chip row */}
      {assistantMsg && assistantMsg.citations.length > 0 && (hasAnswer || isStreaming) && (
        <div className="mt-3">
          <SourcesChipRow citations={assistantMsg.citations} />
        </div>
      )}

      {/* Answer body */}
      {assistantMsg && (
        <div className="mt-3">
          {assistantMsg.error ? (
            <QueryError
              code={assistantMsg.errorCode}
              detail={assistantMsg.error}
              onRetry={() => onFollowUp("__retry__")}
            />
          ) : assistantMsg.content ? (
            <div className="relative">
              <div className="prose-nexus text-sm leading-relaxed">
                <MarkdownMessage content={stripRelatedBlock(assistantMsg.content)} citations={assistantMsg.citations} />
                {isStreaming && (
                  <span className="ms-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-primary align-middle" />
                )}
              </div>
              {!isStreaming && (
                <div className="mt-3 flex items-center gap-1">
                  <CopyButton text={assistantMsg.content} />
                  {assistantMsg.evaluationId && (
                    <FeedbackButtons
                      key={assistantMsg.evaluationId}
                      evaluationId={assistantMsg.evaluationId}
                      initial={assistantMsg.feedback}
                    />
                  )}
                </div>
              )}
            </div>
          ) : isStreaming ? (
            <div className="py-2">
              <SearchSteps currentStage={assistantMsg.status || "planning"} detail={assistantMsg.statusDetail} isComplete={false} />
            </div>
          ) : null}
        </div>
      )}

      {/* Related follow-ups */}
      {assistantMsg && !isStreaming && assistantMsg.related && assistantMsg.related.length > 0 && (
        <div className="mt-4">
          <RelatedChips questions={assistantMsg.related} onAsk={onFollowUp} />
        </div>
      )}
    </article>
  );
}

// ---------------------------------------------------------------------------
// Main content
// ---------------------------------------------------------------------------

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
  const [historyOpen, setHistoryOpen] = useState(true);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const lastQueryRef = useRef<string>("");
  const cancelRef = useRef<(() => void) | null>(null);
  const stoppedRef = useRef(false);

  const stopAnswer = useCallback(() => {
    stoppedRef.current = true;
    cancelRef.current?.();
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_PROJECTS, JSON.stringify(projectIds));
    } catch { /* ignore */ }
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
  }, []);

  const openConversation = useCallback(async (id: string) => {
    const detail = await fetchConversation(id);
    if (!detail) return;
    setConversationId(id);
    if (detail.project_ids.length) setProjectIds(detail.project_ids);
    const loaded: ChatMessage[] = detail.messages.map((m) => ({
      id: m.id,
      serverMessageId: m.id,
      role: m.role,
      content: m.content,
      citations: toCitations(m.citations),
      evaluationId: m.evaluation_id ?? null,
      feedback: m.feedback ?? null,
    }));
    setMessages(loaded);
  }, []);

  const removeConversation = useCallback(
    async (id: string) => {
      try {
        await deleteConversation(id);
        setConversations((prev) => prev.filter((c) => c.id !== id));
        if (id === conversationId) startNewChat();
      } catch { /* surface silently */ }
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

  const handleDeleteQA = useCallback(async (msgId: string) => {
    const msg = messages.find((m) => m.id === msgId);
    if (!msg || !conversationId || !msg.serverMessageId) return;
    try {
      await deleteMessages(conversationId, msg.serverMessageId, "pair");
      const idx = messages.indexOf(msg);
      if (idx === -1) return;
      setMessages((prev) => {
        const next = [...prev];
        next.splice(idx, msg.role === "user" ? 2 : 1);
        return next;
      });
    } catch { /* ignore */ }
  }, [messages, conversationId]);

  const handleEditAndRerun = useCallback(async (msgId: string, newText: string) => {
    const msg = messages.find((m) => m.id === msgId);
    if (!msg || !conversationId || !msg.serverMessageId) return;
    try {
      await deleteMessages(conversationId, msg.serverMessageId, "from");
      const idx = messages.indexOf(msg);
      if (idx === -1) return;
      setMessages((prev) => prev.slice(0, idx));
    } catch { /* ignore */ }
    executeQuery(newText);
  }, [messages, conversationId]); // eslint-disable-line react-hooks/exhaustive-deps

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

      const patch = (fn: (m: ChatMessage) => ChatMessage) =>
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));

      try {
        const stream = queryKnowledgeBase(query, projectIds, conversationId);
        await parseSSE(stream, {
          onConversation: (id) => setConversationId(id),
          onToken: (text) => patch((m) => ({ ...m, content: m.content + text })),
          onEvidence: (citations) => patch((m) => ({ ...m, citations })),
          onStatus: (stage, detail) => patch((m) => ({ ...m, status: stage, statusDetail: detail })),
          onError: (message, code) => patch((m) => ({ ...m, error: message, errorCode: code })),
          onRelated: (questions) => patch((m) => {
            const clean = stripRelatedBlock(m.content);
            return { ...m, content: clean, related: questions };
          }),
          onEvaluation: (id) => patch((m) => ({ ...m, evaluationId: id })),
          onCancelable: (cancel) => { cancelRef.current = cancel; },
        });
        if (stoppedRef.current) {
          // Keep whatever was written; say so if nothing had arrived yet.
          patch((m) => (m.content ? m : { ...m, content: t("query.stopped") }));
        }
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
        cancelRef.current = null;
        stoppedRef.current = false;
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

  // Build turn pairs: user + assistant
  const turns = useMemo(() => {
    const result: { user: ChatMessage; assistant: ChatMessage | null }[] = [];
    for (let i = 0; i < messages.length; i++) {
      const m = messages[i];
      if (m.role === "user") {
        const next = messages[i + 1];
        result.push({ user: m, assistant: next?.role === "assistant" ? next : null });
        if (next?.role === "assistant") i++;
      }
    }
    return result;
  }, [messages]);

  const questionCount = messages.filter((m) => m.role === "user").length;

  return (
    <div className="flex h-[calc(100vh-64px)]">
      {/* History sidebar */}
      <aside
        className={`hidden shrink-0 border-e border-border bg-card/40 transition-all md:block ${historyOpen ? "w-64" : "w-0 overflow-hidden border-e-0"}`}
      >
        <ConversationList
          conversations={conversations}
          activeId={conversationId}
          onSelect={openConversation}
          onNew={startNewChat}
          onDelete={removeConversation}
          onRename={renameChat}
          onDeleteAll={async () => {
            await deleteAllConversations();
            setConversations([]);
            startNewChat();
          }}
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

        {/* Content */}
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
            {messages.length === 0 ? (
              <EmptyState onAsk={executeQuery} />
            ) : (
              <div className="mx-auto max-w-3xl space-y-8">
                {turns.map((turn, i) => (
                  <AnswerTurn
                    key={turn.user.id}
                    userMsg={turn.user}
                    assistantMsg={turn.assistant}
                    isStreaming={isLoading && i === turns.length - 1}
                    onFollowUp={executeQuery}
                    onEdit={handleEditAndRerun}
                    onDelete={handleDeleteQA}
                    conversationId={conversationId}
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
                onStop={stopAnswer}
                placeholder={messages.length ? t("query.followupPlaceholder") : t("dash.askPlaceholder")}
                variant="chat"
              />
              <p className="mt-2 text-center text-2xs text-muted-foreground">
                {t("query.inputHint")}
              </p>
              <AiNotice className="mt-1 text-center" />
            </div>
          </div>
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
            className="rounded-xl border border-border bg-card px-3.5 py-2.5 text-start text-2sm text-foreground transition-colors hover:border-primary/40 hover:bg-primary/5"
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
