"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { fetchProjects, type Project } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface MultiProjectSelectorProps {
  /** Selected project ids. Empty means every project. */
  value: string[];
  onChange: (projectIds: string[]) => void;
}

/**
 * Scope picker for a question: a checklist with search, Select all / Clear,
 * and an explicit Apply. Changes are a draft until applied, so ticking five
 * boxes is one scope change, not five; closing the menu discards the draft.
 */
export default function MultiProjectSelector({ value, onChange }: MultiProjectSelectorProps) {
  const { t } = useI18n();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchProjects()
      .then(setProjects)
      .catch(() => setProjects([]))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const allIds = useMemo(() => projects.map((p) => p.id), [projects]);
  const allSelected = value.length === 0;

  const openMenu = () => {
    // "Every project" is shown as every box ticked.
    setDraft(new Set(allSelected ? allIds : value));
    setFilter("");
    setOpen(true);
  };

  const shown = filter.trim()
    ? projects.filter((p) => p.name.toLowerCase().includes(filter.trim().toLowerCase()))
    : projects;
  const shownIds = shown.map((p) => p.id);
  const allShownTicked = shownIds.length > 0 && shownIds.every((id) => draft.has(id));

  const toggle = (id: string) =>
    setDraft((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  // Select all / Clear act on what the search currently shows.
  const selectAll = () => setDraft((prev) => new Set([...prev, ...shownIds]));
  const clear = () => setDraft((prev) => new Set([...prev].filter((id) => !shownIds.includes(id))));

  const apply = () => {
    if (draft.size === 0) return;
    onChange(draft.size === allIds.length ? [] : allIds.filter((id) => draft.has(id)));
    setOpen(false);
  };

  const label = allSelected
    ? t("proj.all")
    : value.length === 1
      ? projects.find((p) => p.id === value[0])?.name ?? t("proj.oneProject")
      : t("proj.nProjects", { n: value.length });

  if (loading) return <div className="h-9 w-40 animate-pulse rounded-md bg-secondary" />;

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => (open ? setOpen(false) : openMenu())}
        aria-haspopup="listbox"
        aria-expanded={open}
        className="flex h-9 items-center gap-2 rounded-md border border-border bg-card px-3 text-2sm text-foreground hover:border-input"
      >
        <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8} aria-hidden>
          <path strokeLinecap="round" strokeLinejoin="round" d="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z" />
        </svg>
        <span className="font-medium">{label}</span>
        <svg className={`h-3.5 w-3.5 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2} aria-hidden>
          <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
        </svg>
      </button>

      {open && (
        <div className="absolute end-0 z-30 mt-1.5 w-72 overflow-hidden rounded-lg border border-border bg-popover shadow-lg">
          {projects.length > 6 && (
            <div className="border-b border-border p-2">
              <input
                autoFocus
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder={t("proj.search")}
                className="form-input h-8"
              />
            </div>
          )}

          <div className="flex items-center justify-between border-b border-border px-3 py-2 text-2xs">
            <span className="text-muted-foreground">{t("proj.nSelected", { n: draft.size })}</span>
            <span className="flex gap-3">
              <button type="button" onClick={selectAll} disabled={allShownTicked} className="font-medium text-primary hover:underline disabled:text-muted-foreground disabled:no-underline">
                {t("proj.selectAll")}
              </button>
              <button type="button" onClick={clear} disabled={!shownIds.some((id) => draft.has(id))} className="font-medium text-primary hover:underline disabled:text-muted-foreground disabled:no-underline">
                {t("proj.clear")}
              </button>
            </span>
          </div>

          <ul role="listbox" aria-multiselectable className="max-h-64 overflow-y-auto py-1">
            {shown.map((p) => {
              const checked = draft.has(p.id);
              return (
                <li key={p.id} role="option" aria-selected={checked}>
                  <label className="flex cursor-pointer items-center gap-2.5 px-3 py-2 text-2sm text-popover-foreground hover:bg-secondary">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggle(p.id)}
                      className="h-4 w-4 rounded border-input accent-[var(--primary)]"
                    />
                    <span className="min-w-0 flex-1 truncate">{p.name}</span>
                    <span className="text-2xs tabular-nums text-muted-foreground">{t("proj.src", { n: p.sourceCount })}</span>
                  </label>
                </li>
              );
            })}
            {shown.length === 0 && (
              <li className="px-3 py-2 text-2sm text-muted-foreground">{t("proj.noProjects")}</li>
            )}
          </ul>

          <div className="flex items-center justify-between gap-3 border-t border-border px-3 py-2">
            <span className="text-2xs text-warning">{draft.size === 0 ? t("proj.pickOne") : ""}</span>
            <span className="flex gap-2">
              <button type="button" onClick={() => setOpen(false)} className="rounded-md px-2.5 py-1.5 text-2sm text-muted-foreground hover:bg-secondary">
                {t("common.cancel")}
              </button>
              <button
                type="button"
                onClick={apply}
                disabled={draft.size === 0}
                className="rounded-md bg-primary px-3 py-1.5 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                {t("proj.apply")}
              </button>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
