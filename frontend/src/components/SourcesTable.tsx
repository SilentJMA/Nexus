"use client";

import { useState, useRef, useEffect } from "react";
import type { Source } from "@/lib/api";

interface SourcesTableProps {
  sources: Source[];
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
}

const TYPE_ICONS: Record<Source["type"], { icon: string; bg: string }> = {
  code: { icon: "</>", bg: "bg-indigo-100 text-indigo-600 dark:bg-indigo-900/30 dark:text-indigo-400" },
  custom: { icon: "D", bg: "bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400" },
  slack: { icon: "#", bg: "bg-violet-100 text-violet-600 dark:bg-violet-900/30 dark:text-violet-400" },
  wiki: { icon: "W", bg: "bg-emerald-100 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400" },
};

const TYPE_LABELS: Record<Source["type"], string> = {
  code: "GitHub",
  custom: "Custom",
  slack: "Slack",
  wiki: "Wiki",
};

const STATUS_CONFIG: Record<Source["status"], { label: string; color: string }> = {
  healthy: { label: "Active", color: "text-emerald-600 bg-emerald-50 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-800" },
  warning: { label: "Syncing", color: "text-amber-600 bg-amber-50 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-800" },
  error: { label: "Error", color: "text-red-600 bg-red-50 border-red-200 dark:bg-red-900/20 dark:text-red-400 dark:border-red-800" },
};

const DOT_COLORS: Record<Source["status"], string> = {
  healthy: "bg-emerald-500",
  warning: "bg-amber-500",
  error: "bg-red-500",
};

type SortKey = "name" | "type" | "status" | "documentCount" | "lastSync";

function ActionMenu({ source, onEdit, onDelete, onSync }: {
  source: Source;
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen(!open)}
        className="flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary hover:text-foreground"
      >
        <svg className="h-4 w-4" fill="currentColor" viewBox="0 0 16 16">
          <circle cx="8" cy="3" r="1.5" />
          <circle cx="8" cy="8" r="1.5" />
          <circle cx="8" cy="13" r="1.5" />
        </svg>
      </button>
      {open && (
        <div className="absolute end-0 top-full z-20 mt-1 w-44 rounded-lg border border-border bg-card py-1.5 shadow-lg">
          {onSync && (
            <button
              onClick={() => { onSync(source); setOpen(false); }}
              className="flex w-full items-center gap-2.5 px-3 py-2 text-2sm text-foreground hover:bg-secondary"
            >
              <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
              </svg>
              Sync Now
            </button>
          )}
          {onEdit && (
            <button
              onClick={() => { onEdit(source); setOpen(false); }}
              className="flex w-full items-center gap-2.5 px-3 py-2 text-2sm text-foreground hover:bg-secondary"
            >
              <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L10.582 16.07a4.5 4.5 0 0 1-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 0 1 1.13-1.897l8.932-8.931Zm0 0L19.5 7.125" />
              </svg>
              Edit
            </button>
          )}
          {onDelete && (
            <>
              <div className="my-1.5 border-t border-border" />
              <button
                onClick={() => { onDelete(source); setOpen(false); }}
                className="flex w-full items-center gap-2.5 px-3 py-2 text-2sm text-destructive hover:bg-destructive/10"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                </svg>
                Delete
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default function SourcesTable({ sources, onEdit, onDelete, onSync }: SourcesTableProps) {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortKey, setSortKey] = useState<SortKey>("name");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
  };

  const filtered = sources
    .filter((s) => {
      if (search && !s.name.toLowerCase().includes(search.toLowerCase())) return false;
      if (statusFilter && s.status !== statusFilter) return false;
      return true;
    })
    .sort((a, b) => {
      const mul = sortDir === "asc" ? 1 : -1;
      if (sortKey === "documentCount") return (a.documentCount - b.documentCount) * mul;
      const av = String(a[sortKey] ?? "");
      const bv = String(b[sortKey] ?? "");
      return av.localeCompare(bv) * mul;
    });

  const allSelected = filtered.length > 0 && filtered.every((s) => selected.has(s.id));

  const toggleAll = () => {
    if (allSelected) {
      setSelected(new Set());
    } else {
      setSelected(new Set(filtered.map((s) => s.id)));
    }
  };

  const toggleOne = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    setSelected(next);
  };

  const SortHeader = ({ label, sortField, minW }: { label: string; sortField: SortKey; minW?: string }) => (
    <th className={`px-5 py-3 ${minW || ""}`}>
      <button
        onClick={() => toggleSort(sortField)}
        className="inline-flex items-center gap-1 text-2sm font-semibold text-muted-foreground hover:text-foreground"
      >
        {label}
        <svg className={`h-3 w-3 transition-transform ${sortKey === sortField ? "text-foreground" : "text-muted-foreground/40"} ${sortKey === sortField && sortDir === "desc" ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
          <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 15.75 7.5-7.5 7.5 7.5" />
        </svg>
      </button>
    </th>
  );

  return (
    <div className="rounded-xl border border-border bg-card">
      {/* Card Header — count + filters */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
        <h3 className="text-sm font-medium text-foreground">
          Showing {filtered.length} of {sources.length} sources
        </h3>
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="relative">
            <svg className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
            </svg>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search sources"
              className="h-9 rounded-md border border-border bg-background ps-9 pe-3 text-2sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </label>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-2sm text-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
          >
            <option value="">All statuses</option>
            <option value="healthy">Active</option>
            <option value="warning">Syncing</option>
            <option value="error">Error</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-visible">
        <table className="w-full text-start">
          <thead>
            <tr className="border-b border-border">
              <th className="w-[52px] px-5 py-3 text-center">
                <input
                  type="checkbox"
                  checked={allSelected}
                  onChange={toggleAll}
                  className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                />
              </th>
              <SortHeader label="Name" sortField="name" minW="min-w-[220px]" />
              <SortHeader label="Type" sortField="type" minW="min-w-[120px]" />
              <SortHeader label="Status" sortField="status" minW="min-w-[130px]" />
              <SortHeader label="Documents" sortField="documentCount" minW="min-w-[120px]" />
              <SortHeader label="Last Sync" sortField="lastSync" minW="min-w-[150px]" />
              <th className="w-[52px]" />
            </tr>
          </thead>
          <tbody>
            {filtered.map((source) => {
              const typeInfo = TYPE_ICONS[source.type];
              const statusInfo = STATUS_CONFIG[source.status];

              return (
                <tr key={source.id} className="border-b border-border last:border-b-0 transition-colors hover:bg-muted/50">
                  <td className="px-5 py-3 text-center">
                    <input
                      type="checkbox"
                      checked={selected.has(source.id)}
                      onChange={() => toggleOne(source.id)}
                      className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                    />
                  </td>
                  <td className="px-5 py-3">
                    <div className="flex items-center gap-2.5">
                      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-mono font-semibold ${typeInfo.bg}`}>
                        {typeInfo.icon}
                      </span>
                      <div className="flex flex-col">
                        <span className="text-sm font-medium text-foreground hover:text-primary cursor-pointer">
                          {source.name}
                        </span>
                        <span className="text-2sm text-muted-foreground">
                          {TYPE_LABELS[source.type]} · {source.schedule}
                        </span>
                      </div>
                    </div>
                  </td>
                  <td className="px-5 py-3 text-sm text-foreground">
                    {TYPE_LABELS[source.type]}
                  </td>
                  <td className="px-5 py-3">
                    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-2xs font-medium ${statusInfo.color}`}>
                      <span className={`h-1.5 w-1.5 rounded-full ${DOT_COLORS[source.status]}`} />
                      {statusInfo.label}
                    </span>
                  </td>
                  <td className="px-5 py-3 text-sm text-foreground">
                    {source.documentCount.toLocaleString()}
                  </td>
                  <td className="px-5 py-3 text-sm text-muted-foreground">
                    {source.lastSync}
                  </td>
                  <td className="px-5 py-3 text-center">
                    <ActionMenu source={source} onEdit={onEdit} onDelete={onDelete} onSync={onSync} />
                  </td>
                </tr>
              );
            })}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={7} className="px-5 py-12 text-center text-2sm text-muted-foreground">
                  No sources match your filters
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
