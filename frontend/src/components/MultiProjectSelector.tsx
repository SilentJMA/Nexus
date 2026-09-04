"use client";

import { useEffect, useRef, useState } from "react";
import { fetchProjects, type Project } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface MultiProjectSelectorProps {
  value: string[];
  onChange: (projectIds: string[]) => void;
}

export default function MultiProjectSelector({ value, onChange }: MultiProjectSelectorProps) {
  const { t } = useI18n();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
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
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  const allSelected = value.length === 0;
  const toggle = (id: string) => {
    const next = value.includes(id) ? value.filter((v) => v !== id) : [...value, id];
    onChange(next.length === projects.length ? [] : next);
  };

  const label = allSelected
    ? t("proj.all")
    : value.length === 1
      ? projects.find((p) => p.id === value[0])?.name ?? t("proj.oneProject")
      : t("proj.nProjects", { n: value.length });

  if (loading) return <div className="h-9 w-40 animate-pulse rounded-lg bg-secondary" />;

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex h-9 items-center gap-2 rounded-lg border border-border bg-card px-3 text-2sm text-foreground hover:border-primary/40 focus:outline-none focus:ring-1 focus:ring-primary"
      >
        <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z" />
        </svg>
        <span className="font-medium">{label}</span>
        <svg className={`h-3.5 w-3.5 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
        </svg>
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-1.5 w-64 overflow-hidden rounded-xl border border-border bg-card shadow-lg">
          <button
            type="button"
            onClick={() => onChange([])}
            className={`flex w-full items-center justify-between px-3 py-2.5 text-2sm hover:bg-secondary ${allSelected ? "font-semibold text-primary" : "text-foreground"}`}
          >
            {t("proj.all")}
            {allSelected && <CheckIcon />}
          </button>
          <div className="border-t border-border" />
          <ul className="max-h-64 overflow-y-auto py-1">
            {projects.map((p) => {
              const checked = allSelected || value.includes(p.id);
              return (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => toggle(p.id)}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-2sm text-foreground hover:bg-secondary"
                  >
                    <span
                      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${checked ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"}`}
                    >
                      {checked && <CheckIcon small />}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{p.name}</span>
                    <span className="text-2xs text-muted-foreground">{t("proj.src", { n: p.sourceCount })}</span>
                  </button>
                </li>
              );
            })}
            {projects.length === 0 && (
              <li className="px-3 py-2 text-2sm text-muted-foreground">{t("proj.noProjects")}</li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

function CheckIcon({ small = false }: { small?: boolean }) {
  return (
    <svg className={small ? "h-3 w-3" : "h-4 w-4"} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
    </svg>
  );
}
