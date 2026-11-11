"use client";

import { useState } from "react";
import type { ConversationSummary } from "@/lib/api";
import { useI18n, type TFunc } from "@/lib/i18n";

interface ConversationListProps {
  conversations: ConversationSummary[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  onRename: (id: string, title: string) => void;
  /** Delete every conversation; the list shows its own confirmation first. */
  onDeleteAll?: () => Promise<void> | void;
}

function groupLabel(iso: string, t: TFunc): string {
  const d = new Date(iso);
  const now = new Date();
  const days = Math.floor((now.setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days <= 0) return t("convo.group.today");
  if (days === 1) return t("convo.group.yesterday");
  if (days < 7) return t("convo.group.thisWeek");
  if (days < 30) return t("convo.group.thisMonth");
  return t("convo.group.older");
}

export default function ConversationList({ conversations, activeId, onSelect, onNew, onDelete, onRename, onDeleteAll }: ConversationListProps) {
  const [confirmingAll, setConfirmingAll] = useState(false);
  const [deletingAll, setDeletingAll] = useState(false);
  const { t } = useI18n();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  const beginEdit = (c: ConversationSummary) => {
    setEditingId(c.id);
    setDraft(c.title);
  };
  const commitEdit = () => {
    if (editingId && draft.trim()) onRename(editingId, draft.trim());
    setEditingId(null);
  };

  const groups: { label: string; items: ConversationSummary[] }[] = [];
  for (const c of conversations) {
    const label = groupLabel(c.updated_at || c.created_at, t);
    const g = groups.find((x) => x.label === label);
    if (g) g.items.push(c);
    else groups.push({ label, items: [c] });
  }

  return (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <button
          onClick={onNew}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-3 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90"
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
          </svg>
          {t("convo.newChat")}
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {conversations.length === 0 && (
          <p className="px-2 py-6 text-center text-2sm text-muted-foreground">
            {t("convo.empty")}
          </p>
        )}
        {groups.map((g) => (
          <div key={g.label} className="mb-3">
            <p className="px-2 pb-1 pt-2 text-2xs font-semibold uppercase tracking-wide text-muted-foreground">{g.label}</p>
            <ul className="space-y-0.5">
              {g.items.map((c) => {
                const active = c.id === activeId;
                if (editingId === c.id) {
                  return (
                    <li key={c.id} className="px-1 py-1">
                      <input
                        autoFocus
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        onBlur={commitEdit}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitEdit();
                          if (e.key === "Escape") setEditingId(null);
                        }}
                        className="w-full rounded-md border border-primary bg-background px-2 py-1.5 text-2sm text-foreground focus:outline-none"
                      />
                    </li>
                  );
                }
                return (
                  <li key={c.id} className="group relative">
                    <button
                      onClick={() => onSelect(c.id)}
                      onDoubleClick={() => beginEdit(c)}
                      title={t("convo.doubleClickRename")}
                      className={`w-full rounded-lg px-2.5 py-2 pr-14 text-left text-2sm transition-colors ${
                        active ? "bg-primary/10 font-medium text-primary" : "text-foreground hover:bg-secondary"
                      }`}
                    >
                      <span className="block truncate">{c.title}</span>
                      <span className="block text-2xs text-muted-foreground">
                        {t("dash.questions", { n: Math.ceil(c.message_count / 2) })}
                      </span>
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        beginEdit(c);
                      }}
                      title={t("convo.renameTitle")}
                      className="absolute right-7 top-2 hidden rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground group-hover:block"
                    >
                      <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L6.832 19.82a4.5 4.5 0 0 1-1.897 1.13l-2.685.8.8-2.685a4.5 4.5 0 0 1 1.13-1.897L16.863 4.487Zm0 0L19.5 7.125" />
                      </svg>
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onDelete(c.id);
                      }}
                      title={t("convo.deleteTitle")}
                      className="absolute right-1.5 top-2 hidden rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive group-hover:block"
                    >
                      <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                      </svg>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
      {onDeleteAll && conversations.length > 0 && (
        <div className="border-t border-border p-2">
          <button
            onClick={() => setConfirmingAll(true)}
            className="w-full rounded-md px-2 py-1.5 text-start text-2xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
          >
            {t("convo.deleteAll")}
          </button>
        </div>
      )}
      {confirmingAll && (
        <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="delete-all-title">
          <div className="w-full max-w-sm rounded-xl border border-border bg-card p-5 shadow-xl">
            <h2 id="delete-all-title" className="text-sm font-semibold text-card-foreground">{t("convo.deleteAllTitle")}</h2>
            <p className="mt-2 text-2sm text-muted-foreground">{t("convo.deleteAllBody", { n: conversations.length })}</p>
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setConfirmingAll(false)} disabled={deletingAll} autoFocus className="rounded-lg border border-border px-3 py-1.5 text-2sm text-foreground hover:bg-secondary">
                {t("common.cancel")}
              </button>
              <button
                disabled={deletingAll}
                onClick={async () => {
                  setDeletingAll(true);
                  try { await onDeleteAll?.(); } finally { setDeletingAll(false); setConfirmingAll(false); }
                }}
                className="rounded-lg bg-destructive px-3 py-1.5 text-2sm font-medium text-destructive-foreground hover:opacity-90 disabled:opacity-60"
              >
                {deletingAll ? t("common.saving") : t("convo.deleteAllConfirm")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
