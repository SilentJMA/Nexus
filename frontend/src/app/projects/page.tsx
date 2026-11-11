"use client";

import { Fragment, useState, useEffect, useCallback, useRef, useMemo } from "react";
import {
  fetchProjects,
  createProject,
  updateProject,
  deleteProject,
  fetchProjectSources,
  syncSource,
  type Project,
  type Source,
} from "@/lib/api";
import { sourceKindLabel } from "@/lib/sourceType";
import { useI18n } from "@/lib/i18n";
import { useCurrentUser } from "@/lib/useCurrentUser";

type SortKey = "name" | "sourceCount" | "memberCount";
type SortDir = "asc" | "desc";

export default function ProjectsPage() {
  const { t } = useI18n();
  const { canWrite } = useCurrentUser();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editTarget, setEditTarget] = useState<Project | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  const [bulkDeleteConfirm, setBulkDeleteConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [sortKey, setSortKey] = useState<SortKey>("name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  // Which project's sources are shown inline, and the sources themselves
  // (fetched the first time a project is opened).
  const [openId, setOpenId] = useState<string | null>(null);
  const [sourcesByProject, setSourcesByProject] = useState<Record<string, Source[]>>({});

  const toggleOpen = async (id: string) => {
    if (openId === id) { setOpenId(null); return; }
    setOpenId(id);
    if (!sourcesByProject[id]) {
      const list = await fetchProjectSources(id);
      setSourcesByProject((prev) => ({ ...prev, [id]: list }));
    }
  };

  const syncProject = async (id: string) => {
    setError(null);
    try {
      const list = sourcesByProject[id] ?? (await fetchProjectSources(id));
      await Promise.all(list.map((src) => syncSource(src.id)));
      setSuccess(t("projp.syncStarted", { n: list.length }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.sync"));
    }
  };

  const totals = useMemo(() => ({
    projects: projects.length,
    sources: projects.reduce((n, p) => n + p.sourceCount, 0),
    members: projects.reduce((n, p) => n + p.memberCount, 0),
    empty: projects.filter((p) => p.sourceCount === 0).length,
  }), [projects]);

  const loadProjects = useCallback(async () => {
    setLoading(true);
    const data = await fetchProjects();
    setProjects(data);
    setLoading(false);
  }, []);

  useEffect(() => { loadProjects(); }, [loadProjects]);

  useEffect(() => {
    if (success) {
      const timer = setTimeout(() => setSuccess(null), 3000);
      return () => clearTimeout(timer);
    }
  }, [success]);

  const filtered = useMemo(() => {
    let list = projects;
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          (p.description || "").toLowerCase().includes(q)
      );
    }
    list = [...list].sort((a, b) => {
      let cmp = 0;
      if (sortKey === "name") cmp = a.name.localeCompare(b.name);
      else if (sortKey === "sourceCount") cmp = a.sourceCount - b.sourceCount;
      else if (sortKey === "memberCount") cmp = a.memberCount - b.memberCount;
      return sortDir === "asc" ? cmp : -cmp;
    });
    return list;
  }, [projects, search, sortKey, sortDir]);

  const allSelected = filtered.length > 0 && filtered.every((p) => selected.has(p.id));
  const selectedEditable = projects.filter((p) => selected.has(p.id)).every((p) => p.canEdit);

  const toggleAll = () => {
    if (allSelected) {
      setSelected(new Set());
    } else {
      setSelected(new Set(filtered.map((p) => p.id)));
    }
  };

  const toggleOne = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
  };

  const handleCreate = async (name: string, description: string) => {
    setError(null);
    try {
      const newProject = await createProject({ name, description });
      setProjects((prev) => [...prev, newProject]);
      setShowCreateModal(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.create"));
    }
  };

  const handleEdit = async (name: string, description: string) => {
    if (!editTarget) return;
    setError(null);
    try {
      const updated = await updateProject(editTarget.id, { name, description });
      setProjects((prev) => prev.map((p) => (p.id === editTarget.id ? updated : p)));
      setEditTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.update"));
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setError(null);
    try {
      await deleteProject(deleteTarget.id);
      setProjects((prev) => prev.filter((p) => p.id !== deleteTarget.id));
      setSelected((prev) => { const next = new Set(prev); next.delete(deleteTarget.id); return next; });
      setDeleteTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.delete"));
    }
  };

  const handleBulkDelete = async () => {
    setError(null);
    const ids = [...selected];
    try {
      await Promise.all(ids.map((id) => deleteProject(id)));
      setProjects((prev) => prev.filter((p) => !selected.has(p.id)));
      setSelected(new Set());
      setBulkDeleteConfirm(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.delete"));
      setBulkDeleteConfirm(false);
    }
  };

  const handleBulkSync = async () => {
    setError(null);
    try {
      const ids = [...selected];
      const allSources = await Promise.all(ids.map((id) => fetchProjectSources(id)));
      const sourceIds = [...new Set(allSources.flat().map((s) => s.id))];
      await Promise.all(sourceIds.map((id) => syncSource(id)));
      setSuccess(t("projp.syncStarted", { n: sourceIds.length }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("projp.err.sync"));
    }
  };

  const SortIcon = ({ col }: { col: SortKey }) => (
    <svg className={`ms-1 inline h-3.5 w-3.5 ${sortKey === col ? "text-foreground" : "text-muted-foreground/40"}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      {sortKey === col && sortDir === "desc" ? (
        <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
      ) : (
        <path strokeLinecap="round" strokeLinejoin="round" d="M5 15l7-7 7 7" />
      )}
    </svg>
  );

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("nav.projects")}</h1>
          <p className="mt-1 text-2sm text-muted-foreground">
            {t("projp.subtitle")}{" "}
            <span className="text-muted-foreground/60">{t("projp.total", { n: projects.length })}</span>
          </p>
        </div>
        {canWrite && (
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:opacity-90"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
            </svg>
            {t("projp.create")}
          </button>
        )}
      </div>

      {/* At a glance */}
      {!loading && projects.length > 0 && (
        <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {([
            ["projp.stat.projects", totals.projects, false],
            ["projp.stat.sources", totals.sources, false],
            ["projp.stat.members", totals.members, false],
            ["projp.stat.empty", totals.empty, totals.empty > 0],
          ] as const).map(([key, value, attention]) => (
            <div key={key} className="rounded-xl border border-border bg-card px-5 py-4">
              <dt className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t(key)}</dt>
              <dd className={`mt-1 text-2xl font-semibold tabular-nums ${attention ? "text-warning" : "text-foreground"}`}>{value}</dd>
            </div>
          ))}
        </dl>
      )}

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-2sm text-destructive">
          {error}
        </div>
      )}

      {success && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-2sm text-emerald-700 dark:text-emerald-400">
          {success}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-border bg-card px-5 py-12 text-center text-2sm text-muted-foreground">
          {t("projp.loading")}
        </div>
      ) : projects.length === 0 ? (
        <div className="rounded-xl border border-border bg-card px-5 py-12 text-center">
          <p className="text-sm text-muted-foreground">{t("proj.noProjects")}</p>
          {canWrite && (
            <button
              onClick={() => setShowCreateModal(true)}
              className="mt-3 text-2sm font-medium text-primary hover:underline"
            >
              {t("projp.createFirst")}
            </button>
          )}
        </div>
      ) : (
        <div className="rounded-xl border border-border bg-card">
          {/* Toolbar: search + bulk actions */}
          <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3">
            <div className="relative flex-1">
              <svg className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
              </svg>
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t("projp.search")}
                className="w-full rounded-lg border border-border bg-background py-2 ps-10 pe-3 text-2sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
              />
            </div>
            {canWrite && selected.size > 0 && (
              <div className="flex items-center gap-2">
                <button
                  onClick={handleBulkSync}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
                >
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
                  </svg>
                  {t("projp.bulkSync", { n: selected.size })}
                </button>
                {selectedEditable && <button
                  onClick={() => setBulkDeleteConfirm(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-2 text-2sm font-medium text-destructive-foreground hover:opacity-90"
                >
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                  </svg>
                  {t("projp.bulkDelete", { n: selected.size })}
                </button>}
              </div>
            )}
          </div>

          {/* Table */}
          <div className="overflow-x-auto">
            <table className="w-full text-start">
              <thead>
                <tr className="border-b border-border text-start">
                  <th className="w-12 px-5 py-3">
                    <input
                      type="checkbox"
                      checked={allSelected}
                      onChange={toggleAll}
                      className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                    />
                  </th>
                  <th
                    className="cursor-pointer px-3 py-3 text-start text-2xs font-semibold uppercase tracking-wider text-muted-foreground hover:text-foreground"
                    onClick={() => handleSort("name")}
                  >
                    {t("projp.col.name")}
                    <SortIcon col="name" />
                  </th>
                  <th className="px-3 py-3 text-start text-2xs font-semibold uppercase tracking-wider text-muted-foreground">
                    {t("projp.col.description")}
                  </th>
                  <th
                    className="cursor-pointer px-3 py-3 text-start text-2xs font-semibold uppercase tracking-wider text-muted-foreground hover:text-foreground"
                    onClick={() => handleSort("sourceCount")}
                  >
                    {t("projp.col.sources")}
                    <SortIcon col="sourceCount" />
                  </th>
                  <th
                    className="cursor-pointer px-3 py-3 text-start text-2xs font-semibold uppercase tracking-wider text-muted-foreground hover:text-foreground"
                    onClick={() => handleSort("memberCount")}
                  >
                    {t("projp.col.members")}
                    <SortIcon col="memberCount" />
                  </th>
                  <th className="px-3 py-3 text-end text-2xs font-semibold uppercase tracking-wider text-muted-foreground">
                    {t("projp.col.actions")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {filtered.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-5 py-12 text-center text-2sm text-muted-foreground">
                      {t("projp.noResults")}
                    </td>
                  </tr>
                ) : (
                  filtered.map((project) => (
                    <Fragment key={project.id}>
                    <tr
                      key={project.id}
                      className={`border-b border-border last:border-b-0 transition-colors ${
                        selected.has(project.id) ? "bg-primary/5" : "hover:bg-secondary/50"
                      }`}
                    >
                      <td className="px-5 py-3">
                        <input
                          type="checkbox"
                          checked={selected.has(project.id)}
                          onChange={() => toggleOne(project.id)}
                          className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                        />
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center gap-3">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-bold text-primary">
                            {project.name.charAt(0)}
                          </div>
                          <button
                            type="button"
                            onClick={() => toggleOpen(project.id)}
                            aria-expanded={openId === project.id}
                            className="inline-flex items-center gap-1.5 text-2sm font-medium text-foreground hover:text-primary"
                          >
                            {project.name}
                            <svg className={`h-3.5 w-3.5 text-muted-foreground transition-transform ${openId === project.id ? "rotate-180" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
                            </svg>
                          </button>
                        </div>
                      </td>
                      <td className="max-w-xs truncate px-3 py-3 text-2sm text-muted-foreground">
                        {project.description || t("projp.noDescription")}
                      </td>
                      <td className="px-3 py-3">
                        <span className="inline-flex items-center gap-1.5 text-2sm text-muted-foreground">
                          <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                            <path strokeLinecap="round" strokeLinejoin="round" d="M20.25 6.375c0 2.278-3.694 4.125-8.25 4.125S3.75 8.653 3.75 6.375m16.5 0c0-2.278-3.694-4.125-8.25-4.125S3.75 4.097 3.75 6.375m16.5 0v11.25c0 2.278-3.694 4.125-8.25 4.125s-8.25-1.847-8.25-4.125V6.375" />
                          </svg>
                          {project.sourceCount}
                        </span>
                      </td>
                      <td className="px-3 py-3">
                        <span className="inline-flex items-center gap-1.5 text-2sm text-muted-foreground">
                          <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                            <path strokeLinecap="round" strokeLinejoin="round" d="M15 19.128a9.38 9.38 0 0 0 2.625.372 9.337 9.337 0 0 0 4.121-.952 4.125 4.125 0 0 0-7.533-2.493M15 19.128v-.003c0-1.113-.285-2.16-.786-3.07M15 19.128v.106A12.318 12.318 0 0 1 8.624 21c-2.331 0-4.512-.645-6.374-1.766l-.001-.109a6.375 6.375 0 0 1 11.964-3.07M12 6.375a3.375 3.375 0 1 1-6.75 0 3.375 3.375 0 0 1 6.75 0Zm8.25 2.25a2.625 2.625 0 1 1-5.25 0 2.625 2.625 0 0 1 5.25 0Z" />
                          </svg>
                          {project.memberCount}
                        </span>
                      </td>
                      <td className="px-3 py-3">
                        {project.canEdit && <div className="flex items-center justify-end gap-1">
                          <button
                            onClick={() => setEditTarget(project)}
                            className="rounded-md p-1.5 text-muted-foreground hover:bg-primary/10 hover:text-primary"
                            title={t("projp.editTitle")}
                          >
                            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L10.582 16.07a4.5 4.5 0 0 1-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 0 1 1.13-1.897l8.932-8.931Zm0 0L19.5 7.125M18 14v4.75A2.25 2.25 0 0 1 15.75 21H5.25A2.25 2.25 0 0 1 3 18.75V8.25A2.25 2.25 0 0 1 5.25 6H10" />
                            </svg>
                          </button>
                          <button
                            onClick={() => setDeleteTarget(project)}
                            className="rounded-md p-1.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                            title={t("projp.deleteTitle")}
                          >
                            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                            </svg>
                          </button>
                        </div>}
                      </td>
                    </tr>
                    {openId === project.id && (
                      <tr className="border-b border-border bg-background/60 last:border-b-0">
                        <td />
                        <td colSpan={5} className="px-3 py-4">
                          <div className="mb-2 flex items-center justify-between">
                            <p className="text-2xs font-semibold uppercase tracking-wider text-muted-foreground">{t("projp.detail.sources")}</p>
                            {project.canEdit && (sourcesByProject[project.id]?.length ?? 0) > 0 && (
                              <button onClick={() => syncProject(project.id)} className="rounded-md border border-border bg-card px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary">
                                {t("projp.detail.syncAll")}
                              </button>
                            )}
                          </div>
                          {!sourcesByProject[project.id] ? (
                            <p className="text-2sm text-muted-foreground">{t("projp.loading")}</p>
                          ) : sourcesByProject[project.id].length === 0 ? (
                            <p className="text-2sm text-muted-foreground">
                              {t("projp.detail.none")}{" "}
                              <a href="/sources" className="font-medium text-primary hover:underline">{t("projp.detail.goToSources")}</a>
                            </p>
                          ) : (
                            <ul className="divide-y divide-border rounded-lg border border-border bg-card">
                              {sourcesByProject[project.id].map((src) => (
                                <li key={src.id} className="flex items-center gap-3 px-3 py-2 text-2sm">
                                  <span
                                    aria-hidden
                                    className={`h-2 w-2 shrink-0 rounded-full ${src.status === "error" ? "bg-destructive" : src.status === "warning" ? "bg-warning" : "bg-success"}`}
                                  />
                                  <span className="min-w-0 flex-1 truncate font-medium text-foreground">{src.name}</span>
                                  <span className="hidden w-28 shrink-0 text-muted-foreground sm:block">{sourceKindLabel(src.type, src.config as Record<string, unknown>)}</span>
                                  <span className="w-24 shrink-0 text-end tabular-nums text-muted-foreground">{t("projp.detail.docs", { n: src.documentCount })}</span>
                                  <span className="hidden w-24 shrink-0 text-end text-muted-foreground md:block">{src.lastSync}</span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Create Project Modal */}
      {showCreateModal && (
        <ProjectFormModal
          title={t("projp.create")}
          subtitle={t("projp.createSub")}
          submitLabel={t("projp.create")}
          onClose={() => { setShowCreateModal(false); setError(null); }}
          onSubmit={handleCreate}
        />
      )}

      {/* Edit Project Modal */}
      {editTarget && (
        <ProjectFormModal
          title={t("projp.editHeading")}
          subtitle={t("projp.editSub")}
          submitLabel={t("common.saveChanges")}
          initialName={editTarget.name}
          initialDescription={editTarget.description || ""}
          onClose={() => { setEditTarget(null); setError(null); }}
          onSubmit={handleEdit}
        />
      )}

      {/* Single Delete Confirmation */}
      {deleteTarget && (
        <ConfirmModal
          title={t("projp.deleteHeading")}
          message={<>{t("projp.deleteConfirmPre")}<strong>{deleteTarget.name}</strong>{t("projp.deleteConfirmPost")}</>}
          confirmLabel={t("common.delete")}
          onClose={() => setDeleteTarget(null)}
          onConfirm={handleDelete}
          destructive
        />
      )}

      {/* Bulk Delete Confirmation */}
      {bulkDeleteConfirm && (
        <ConfirmModal
          title={t("projp.deleteHeading")}
          message={t("projp.bulkDeleteConfirm", { n: selected.size })}
          confirmLabel={t("projp.bulkDelete", { n: selected.size })}
          onClose={() => setBulkDeleteConfirm(false)}
          onConfirm={handleBulkDelete}
          destructive
        />
      )}
    </div>
  );
}

function ProjectFormModal({
  title,
  subtitle,
  submitLabel,
  initialName = "",
  initialDescription = "",
  onClose,
  onSubmit,
}: {
  title: string;
  subtitle: string;
  submitLabel: string;
  initialName?: string;
  initialDescription?: string;
  onClose: () => void;
  onSubmit: (name: string, description: string) => void;
}) {
  const { t } = useI18n();
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="mx-4 w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-lg font-semibold text-card-foreground">{title}</h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">{subtitle}</p>
        </div>
        <div className="space-y-4 px-6 py-5">
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("projp.nameLabel")}</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("projp.namePlaceholder")}
              className="form-input"
              autoFocus
            />
          </div>
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("projp.descLabel")}</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={t("projp.descPlaceholder")}
              rows={3}
              className="form-input !h-auto py-2.5"
            />
          </div>
        </div>
        <div className="flex justify-end gap-3 border-t border-border px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            {t("common.cancel")}
          </button>
          <button
            onClick={() => name.trim() && onSubmit(name.trim(), description.trim())}
            disabled={!name.trim()}
            className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            {submitLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

function ConfirmModal({
  title,
  message,
  confirmLabel,
  onClose,
  onConfirm,
  destructive = false,
}: {
  title: string;
  message: React.ReactNode;
  confirmLabel: string;
  onClose: () => void;
  onConfirm: () => void;
  destructive?: boolean;
}) {
  const { t } = useI18n();
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="mx-4 w-full max-w-md rounded-xl border border-border bg-card p-6 shadow-xl">
        <h2 className="text-lg font-semibold text-card-foreground">{title}</h2>
        <p className="mt-2 text-2sm text-muted-foreground">{message}</p>
        <div className="mt-6 flex justify-end gap-3">
          <button
            onClick={onClose}
            className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            {t("common.cancel")}
          </button>
          <button
            onClick={onConfirm}
            className={`rounded-lg px-4 py-2 text-2sm font-medium hover:opacity-90 ${
              destructive
                ? "bg-destructive text-destructive-foreground"
                : "bg-primary text-primary-foreground"
            }`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
