"use client";

import { useCallback, useEffect, useState } from "react";
import {
  addMemoryNote, clearMemory, deleteMemoryNote, fetchMemory, setMemoryEnabled, type MemoryState,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function MemoryPanel() {
  const { t } = useI18n();
  const [state, setState] = useState<MemoryState | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setState(await fetchMemory());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const toggle = () => {
    if (!state) return;
    if (state.enabled && state.notes.length > 0 && !confirm(t("mem.offConfirm"))) return;
    run(() => setMemoryEnabled(!state.enabled));
  };

  if (!state) {
    return <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">{error ?? "…"}</div>;
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-6 py-4">
        <div>
          <h2 className="text-sm font-semibold text-card-foreground">{t("mem.title")}</h2>
          <p className="mt-1 max-w-prose text-2sm text-muted-foreground">{t("mem.private")}</p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={state.enabled}
          disabled={busy || (!state.available && !state.enabled)}
          onClick={toggle}
          className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-50 ${state.enabled ? "bg-primary" : "bg-muted"}`}
        >
          <span className="sr-only">{t("mem.title")}</span>
          <span className={`inline-block h-5 w-5 rounded-full bg-background shadow transition-transform ${state.enabled ? "translate-x-5" : "translate-x-0.5"}`} />
        </button>
      </div>

      <div className="space-y-4 px-6 py-5">
        {!state.available && <p className="text-2sm text-muted-foreground">{t("mem.unavailable")}</p>}
        {state.available && !state.enabled && <p className="text-2sm text-muted-foreground">{t("mem.offHelp")}</p>}
        {state.enabled && (
          <>
            <ul className="space-y-2 text-2sm text-muted-foreground">
              <li>{t("mem.notesHelp")}</li>
              {state.episodic && <li>{t("mem.episodicHelp")}</li>}
              {state.retention_days > 0 && <li>{t("mem.retention").replace("{days}", String(state.retention_days))}</li>}
            </ul>

            <form
              className="flex flex-col gap-2 sm:flex-row"
              onSubmit={(e) => {
                e.preventDefault();
                const text = draft.trim();
                if (!text) return;
                run(async () => { await addMemoryNote(text); setDraft(""); });
              }}
            >
              <input
                value={draft}
                maxLength={state.max_note_chars}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={t("mem.placeholder")}
                className="min-w-0 flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <button
                type="submit"
                disabled={busy || !draft.trim() || state.notes.length >= state.max_notes}
                className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
              >
                {t("mem.add")}
              </button>
            </form>

            {state.notes.length === 0 ? (
              <p className="text-2sm text-muted-foreground">{t("mem.empty")}</p>
            ) : (
              <ul className="divide-y divide-border rounded-md border border-border">
                {state.notes.map((n) => (
                  <li key={n.id} className="flex items-start justify-between gap-3 px-3 py-2.5">
                    <span className="min-w-0 break-words text-sm text-card-foreground">{n.content}</span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => run(() => deleteMemoryNote(n.id))}
                      className="shrink-0 text-2sm font-medium text-destructive hover:underline disabled:opacity-50"
                    >
                      {t("mem.delete")}
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {state.notes.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => { if (confirm(t("mem.clearConfirm"))) run(() => clearMemory()); }}
                className="text-2sm font-medium text-destructive hover:underline disabled:opacity-50"
              >
                {t("mem.clear")}
              </button>
            )}
          </>
        )}
        {error && <p role="alert" className="text-2sm text-destructive">{error}</p>}
      </div>
    </div>
  );
}
