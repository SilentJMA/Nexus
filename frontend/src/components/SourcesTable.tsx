"use client";

import { useState, useRef, useEffect } from "react";
import type { Source } from "@/lib/api";
import { sourceKindLabel, sourceTypeMeta } from "@/lib/sourceType";
import { ClassificationBadge } from "@/components/SourceGovernanceDialog";
import { useI18n } from "@/lib/i18n";

const SCHEDULE_KEYS: Record<string, string> = {
  "Every 15 min": "srcs.sched.m15",
  "Every 30 min": "srcs.sched.m30",
  "Every 1 hour": "srcs.sched.h1",
  "Every 6 hours": "srcs.sched.h6",
  "Every 24 hours": "srcs.sched.daily",
  "Manual": "srcs.sched.manual",
};

interface SourcesTableProps {
  sources: Source[];
  projects?: { id: string; name: string }[];
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
  onGovernance?: (source: Source) => void;
  onBulkSync?: (ids: string[]) => void;
  onBulkDelete?: (ids: string[]) => void;
  /** Optional controlled status filter ("" = all). When provided with
   *  onStatusFilterChange, the table's status dropdown becomes controlled. */
  statusFilter?: string;
  onStatusFilterChange?: (value: string) => void;
}

const STATUS_CONFIG: Record<Source["status"], { labelKey: string; color: string }> = {
  healthy: { labelKey: "dash.status.active", color: "text-emerald-600 bg-emerald-500/10 dark:text-emerald-400" },
  warning: { labelKey: "dash.status.syncing", color: "text-amber-600 bg-amber-500/10 dark:text-amber-400" },
  error: { labelKey: "dash.status.error", color: "text-red-600 bg-red-500/10 dark:text-red-400" },
};

const DOT_COLORS: Record<Source["status"], string> = {
  healthy: "bg-emerald-500",
  warning: "bg-amber-500",
  error: "bg-red-500",
};

type SortKey = "name" | "type" | "status" | "documentCount" | "lastSync";

function ActionMenu({ source, onEdit, onDelete, onSync, onGovernance }: {
  source: Source;
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
  onGovernance?: (source: Source) => void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  if (!onEdit && !onDelete && !onSync && !onGovernance) return null;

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
              {t("srct.syncNow")}
            </button>
          )}
          {onGovernance && (
            <button
              onClick={() => { onGovernance(source); setOpen(false); }}
              className="flex w-full items-center gap-2.5 px-3 py-2 text-2sm text-foreground hover:bg-secondary"
            >
              <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75 11.25 15 15 9.75m-3-7.036A11.959 11.959 0 0 1 3.598 6 11.99 11.99 0 0 0 3 9.749c0 5.592 3.824 10.29 9 11.623 5.176-1.332 9-6.03 9-11.622 0-1.31-.21-2.571-.598-3.751h-.152c-3.196 0-6.1-1.248-8.25-3.285Z" />
              </svg>
              {source.awaitingApproval ? t("gov.review") : t("gov.menu")}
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
              {t("common.edit")}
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
                {t("common.delete")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default function SourcesTable({ sources, projects, onEdit, onDelete, onSync, onGovernance, onBulkSync, onBulkDelete, statusFilter: statusFilterProp, onStatusFilterChange }: SourcesTableProps) {
  const { t } = useI18n();
  const [search, setSearch] = useState("");
  const [statusFilterInternal, setStatusFilterInternal] = useState<string>("");
  const controlled = statusFilterProp !== undefined && onStatusFilterChange !== undefined;
  const statusFilter = controlled ? statusFilterProp : statusFilterInternal;
  const setStatusFilter = controlled ? onStatusFilterChange : setStatusFilterInternal;
  const [sortKey, setSortKey] = useState<SortKey>("name");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [groupByProject, setGroupByProject] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());
  const [expandedErrors, setExpandedErrors] = useState<Set<string>>(new Set());

  const projectMap = new Map((projects || []).map((p) => [p.id, p.name]));

  const toggleGroup = (key: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  };

  const toggleError = (id: string) => {
    setExpandedErrors((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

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

  const SortHeader = ({ label, sortField }: { label: string; sortField: SortKey }) => (
    <th className="px-6 py-3 text-start">
      <button
        onClick={() => toggleSort(sortField)}
        className="inline-flex items-center gap-1 text-2xs font-medium uppercase tracking-wider text-muted-foreground hover:text-foreground"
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
      {/* Card Header */}
      <div className="flex items-center justify-between border-b border-border px-6 py-4">
        <div>
          <h2 className="text-sm font-semibold text-card-foreground">{t("srct.allSources")}</h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">
            {t("srct.showing", { shown: filtered.length, total: sources.length })}
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          {selected.size > 0 && (
            <>
              {onBulkSync && (
                <button
                  onClick={() => onBulkSync([...selected])}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-2sm font-medium text-foreground hover:bg-secondary"
                >
                  <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
                  </svg>
                  {t("srct.bulkSync", { n: selected.size })}
                </button>
              )}
              {onBulkDelete && (
                <button
                  onClick={() => onBulkDelete([...selected])}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-2sm font-medium text-destructive-foreground hover:opacity-90"
                >
                  {t("srct.bulkDelete", { n: selected.size })}
                </button>
              )}
            </>
          )}
          {projects && projects.length > 0 && (
            <button
              onClick={() => setGroupByProject((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-2sm font-medium ${
                groupByProject ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground hover:bg-secondary"
              }`}
            >
              <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M2.25 7.125C2.25 6.504 2.754 6 3.375 6h6c.621 0 1.125.504 1.125 1.125v3.75c0 .621-.504 1.125-1.125 1.125h-6a1.125 1.125 0 0 1-1.125-1.125v-3.75ZM14.25 8.625c0-.621.504-1.125 1.125-1.125h5.25c.621 0 1.125.504 1.125 1.125v8.25c0 .621-.504 1.125-1.125 1.125h-5.25a1.125 1.125 0 0 1-1.125-1.125v-8.25ZM3.75 16.125c0-.621.504-1.125 1.125-1.125h5.25c.621 0 1.125.504 1.125 1.125v2.25c0 .621-.504 1.125-1.125 1.125h-5.25a1.125 1.125 0 0 1-1.125-1.125v-2.25Z" />
              </svg>
              {t("srct.groupByProject")}
            </button>
          )}
          <label className="relative">
            <svg className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
            </svg>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("srct.searchPlaceholder")}
              className="h-9 rounded-md border border-border bg-background ps-9 pe-3 text-2sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </label>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-2sm text-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
          >
            <option value="">{t("srct.allStatuses")}</option>
            <option value="healthy">{t("dash.status.active")}</option>
            <option value="warning">{t("dash.status.syncing")}</option>
            <option value="error">{t("dash.status.error")}</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-visible">
        <table className="w-full text-start">
          <thead>
            <tr className="border-b border-border">
              <th className="w-[52px] px-6 py-3 text-center">
                <input
                  type="checkbox"
                  checked={allSelected}
                  onChange={toggleAll}
                  className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                />
              </th>
              <SortHeader label={t("common.name")} sortField="name" />
              <SortHeader label={t("dash.col.type")} sortField="type" />
              <SortHeader label={t("dash.col.status")} sortField="status" />
              <SortHeader label={t("dash.col.documents")} sortField="documentCount" />
              <SortHeader label={t("dash.col.lastSync")} sortField="lastSync" />
              <th className="w-[52px]" />
            </tr>
          </thead>
          <tbody>
            {groupByProject ? (
              (() => {
                const groups = new Map<string, Source[]>();
                for (const s of filtered) {
                  const pid = s.projectIds?.[0] || "__none__";
                  if (!groups.has(pid)) groups.set(pid, []);
                  groups.get(pid)!.push(s);
                }
                const sortedKeys = [...groups.keys()].sort((a, b) => {
                  if (a === "__none__") return 1;
                  if (b === "__none__") return -1;
                  return (projectMap.get(a) || "").localeCompare(projectMap.get(b) || "");
                });
                return sortedKeys.map((key) => {
                  const groupSources = groups.get(key)!;
                  const collapsed = collapsedGroups.has(key);
                  const groupName = key === "__none__" ? t("srct.noProject") : (projectMap.get(key) || key);
                  return (
                    <SourceGroup key={key}>
                      <tr
                        className="cursor-pointer border-b border-border bg-secondary/50 hover:bg-secondary"
                        onClick={() => toggleGroup(key)}
                      >
                        <td colSpan={7} className="px-6 py-2.5">
                          <div className="flex items-center gap-2">
                            <svg className={`h-3.5 w-3.5 text-muted-foreground transition-transform ${collapsed ? "" : "rotate-90"}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="m8.25 4.5 7.5 7.5-7.5 7.5" />
                            </svg>
                            <span className="text-2sm font-semibold text-card-foreground">{groupName}</span>
                            <span className="text-2xs text-muted-foreground">({groupSources.length})</span>
                          </div>
                        </td>
                      </tr>
                      {!collapsed && groupSources.map((source) => (
                        <SourceRow
                          key={source.id}
                          source={source}
                          selected={selected.has(source.id)}
                          onToggle={() => toggleOne(source.id)}
                          onEdit={onEdit}
                          onDelete={onDelete}
                          onSync={onSync} onGovernance={onGovernance}
                          errorExpanded={expandedErrors.has(source.id)}
                          onToggleError={() => toggleError(source.id)}
                          t={t}
                        />
                      ))}
                    </SourceGroup>
                  );
                });
              })()
            ) : (
              filtered.map((source) => (
                <SourceRow
                  key={source.id}
                  source={source}
                  selected={selected.has(source.id)}
                  onToggle={() => toggleOne(source.id)}
                  onEdit={onEdit}
                  onDelete={onDelete}
                  onSync={onSync} onGovernance={onGovernance}
                  errorExpanded={expandedErrors.has(source.id)}
                  onToggleError={() => toggleError(source.id)}
                  t={t}
                />
              ))
            )}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={7} className="px-5 py-12 text-center text-2sm text-muted-foreground">
                  {t("srct.noMatch")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SourceGroup({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}

function SourceRow({
  source,
  selected,
  onToggle,
  onEdit,
  onDelete,
  onSync, onGovernance,
  errorExpanded,
  onToggleError,
  t,
}: {
  source: Source;
  selected: boolean;
  onToggle: () => void;
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
  onGovernance?: (source: Source) => void;
  errorExpanded: boolean;
  onToggleError: () => void;
  t: (key: string, vars?: Record<string, any>) => string;
}) {
  const typeInfo = sourceTypeMeta(source.type);
  const kindLabel = sourceKindLabel(source.type, source.config as Record<string, unknown>);
  const statusInfo = STATUS_CONFIG[source.status];

  return (
    <>
      <tr className={`border-b border-border transition-colors ${selected ? "bg-primary/5" : "hover:bg-muted/50"}`}>
        <td className="px-6 py-3.5 text-center">
          <input
            type="checkbox"
            checked={selected}
            onChange={onToggle}
            className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
          />
        </td>
        <td className="px-6 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${typeInfo.tint}`}>
              {typeInfo.icon("h-[18px] w-[18px]")}
            </span>
            <div className="flex flex-col">
              <span className="text-2sm font-medium text-card-foreground">
                {source.name}
              </span>
              <span className="text-2xs text-muted-foreground">
                {kindLabel} · {SCHEDULE_KEYS[source.schedule] ? t(SCHEDULE_KEYS[source.schedule]) : source.schedule}
              </span>
              <span className="mt-1"><ClassificationBadge level={source.classification} /></span>
            </div>
          </div>
        </td>
        <td className="px-6 py-3.5 text-2sm text-card-foreground">
          {kindLabel}
        </td>
        <td className="px-6 py-3.5">
          {source.awaitingApproval ? (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-warning/50 bg-warning/10 px-2.5 py-1 text-2xs font-medium text-warning">
              <span aria-hidden>⏸</span>
              {t("gov.awaiting")}
            </span>
          ) : (
          <button
            onClick={source.status === "error" && source.lastError ? onToggleError : undefined}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-2xs font-medium ${statusInfo.color} ${
              source.status === "error" && source.lastError ? "cursor-pointer hover:opacity-80" : ""
            }`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${DOT_COLORS[source.status]}`} />
            {t(statusInfo.labelKey)}
            {source.status === "error" && source.lastError && (
              <svg className={`h-3 w-3 transition-transform ${errorExpanded ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
              </svg>
            )}
          </button>
          )}
        </td>
        <td className="px-6 py-3.5 text-2sm text-card-foreground">
          {source.documentCount.toLocaleString()}
        </td>
        <td className="px-6 py-3.5 text-2sm text-muted-foreground">
          {source.lastSync}
        </td>
        <td className="px-6 py-3.5 text-center">
          <ActionMenu source={source} onEdit={onEdit} onDelete={onDelete} onSync={onSync} onGovernance={onGovernance} />
        </td>
      </tr>
      {errorExpanded && source.lastError && (
        <tr className="border-b border-border">
          <td colSpan={7} className="bg-red-50 px-6 py-3 dark:bg-red-950/20">
            <div className="flex items-start gap-2">
              <svg className="mt-0.5 h-4 w-4 shrink-0 text-red-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z" />
              </svg>
              <p className="text-2sm text-red-700 dark:text-red-400">{source.lastError}</p>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
